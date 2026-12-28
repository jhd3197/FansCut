"""Better copies: a film's picture drawn again, cleaner, larger or in HDR.

What happens to it is a list of steps, each done by a tool that can be swapped (tools/). None of
the tools are part of FansCut.

A copy is as long as the film, picture for picture, with the film's own sound and subtitles:
where a scene starts and ends stays the same. Three things run side by side, a few hundred
pictures at a time: reading the film, the tools that draw, and writing the copy.
"""

from __future__ import annotations

import contextlib
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from collections.abc import Callable, Generator, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from fractions import Fraction
from pathlib import Path
from typing import Any, TypeVar

import numpy as np
from marcarr.common.errors import FFmpegError, JobCancelled
from PIL import Image, ImageChops

from ..config import FFmpegCfg
from ..render import ffmpeg
from . import cards, mkv
from .copies import (
    KEPT_SUBS,
    SAME_LENGTH,
    TEXT_SUBS,
    Source,
    _aspect,
    _picture,
)
from .errors import CopyError
from .fit import Trim
from .tools import STEPS, Pen, Program, Way
from .tools.base import IN_LINE, LAST_IN_LINE

VERSION = 2  # bump when copies come out differently: older ones are made again
SIZES = (480, 576, 720)  # lines of real detail that larger files often turn out to have
LOST = 0.13  # of a sharp edge: less than this gone means that the detail was not there
MOMENTS = 5  # looked at in each film to find that out
SMALL, LARGE = 1440, 2160  # lines of a copy: of a film with up to 720 lines of detail, or more
FIRST, MOST = 48, 400  # pictures for the tools at a time: few, until their pace is known
TURN = 12.0  # seconds that each turn should take
HELD = 2000  # pictures of the film in one turn, when most of them stand still
WIDE, SOME = 12, 5  # a picture is the same as the one before when no block of 8x8 is this many
SHARE = 0.33  # levels off, and at most this share of them is `SOME` (as ffmpeg's mpdecimate)
BLOCK = 4  # pixels of what the model saw, on each side: colours are put back in blocks this large
HANDS = max(2, min(8, (os.cpu_count() or 4) // 2))
BATCH = 24  # pictures got ready for the encoder side by side
SOFTER = 6  # added to the quality number of larger pictures: they hide more
BITS = {mkv.AVC: 0.065, mkv.HEVC: 0.045}  # for each pixel, as copies come out on average
OFF = 25.0  # levels a drawn picture may be off on average before something is wrong
TOLD = 240  # pictures between two words about how far it is
# what an HDR copy says about its colours
HDR = {"color_primaries": "bt2020", "color_transfer": "smpte2084", "color_space": "bt2020nc",
       "pix_fmt": "yuv420p10le"}
T = TypeVar("T")


# -- how large -------------------------------------------------------------------------------
def lines(size: tuple[int, int], pixels: Fraction = Fraction(1)) -> int:
    """What a picture is called by: 1920x800 is 1080, like the 16:9 frame it fills."""
    return max(size[1], round(size[0] * pixels * 9 / 16))


def _kept(cfg: FFmpegCfg, film: Source, at: float, small: list[tuple[int, int]]
          ) -> list[float] | None:
    """How much of its sharpest edges goes when a picture is made this small and large again."""
    (w, h), n = film.shape, len(small)
    graph = f"[0:v]format=gray,split={n + 1}[a]" + "".join(f"[b{i}]" for i in range(n)) + ";"
    graph += "".join(f"[b{i}]scale={a}:{b}:flags=lanczos,scale={w}:{h}:flags=lanczos[c{i}];"
                     for i, (a, b) in enumerate(small))
    graph += "[a]" + "".join(f"[c{i}]" for i in range(n)) + f"vstack=inputs={n + 1}[v]"
    raw = ffmpeg.run_capture(
        [cfg.binary, "-nostdin", "-v", "error", "-ss", f"{at:.2f}", "-i", film.path,
         "-filter_complex", graph, "-map", "[v]", "-frames:v", "1", "-f", "rawvideo", "-"],
        timeout=60)
    if len(raw) != w * h * (n + 1):
        return None
    all_ = np.frombuffer(raw, np.uint8).reshape(n + 1, h, w).astype(np.float32)
    own = all_[0]
    edge = np.maximum(np.abs(np.diff(own, axis=0))[:, :-1], np.abs(np.diff(own, axis=1))[:-1])
    sharp = edge > np.percentile(edge, 97)
    if not sharp.any() or edge[sharp].mean() < 6:
        return None  # a plain picture says nothing
    return [float(np.sqrt(((own - x)[:-1, :-1][sharp] ** 2).mean()) / edge[sharp].mean())
            for x in all_[1:]]


def detail(cfg: FFmpegCfg, film: Source) -> list[list[float]]:
    """For moments all through a film: how much each of `SIZES` would lose. What isn't smaller
    than its picture is left out."""
    (w, h), of = film.shape, lines(film.shape)
    small = [(round(w * s / of / 2) * 2, round(h * s / of / 2) * 2) for s in SIZES if s < of * .95]
    seconds = film.info.get("duration") or 0
    if not small:
        return []

    def look(k: int) -> list[float] | None:
        with contextlib.suppress(FFmpegError):  # one bad moment: the others will do
            return _kept(cfg, film, seconds * (k + 0.5) / MOMENTS, small)
        return None
    with ThreadPoolExecutor(MOMENTS) as ex:
        return [x for x in ex.map(look, range(MOMENTS)) if x]


def real(size: tuple[int, int], seen: list[list[float]]) -> int:
    """The lines of real detail in a picture of this size: DVDs are often sold as 720 or 1080,
    and a model draws better from what is really there."""
    of = lines(size)
    sizes = [s for s in SIZES if s < of * .95]
    if seen:
        for s, lost in zip(sizes, np.median(np.array(seen), axis=0), strict=True):
            if lost < LOST:
                return s
    return of


@dataclass(frozen=True)
class Plan:
    """What the tools get to see of a film, and what comes out."""

    steps: tuple[Way, ...]  # in the order they run
    detail: int
    crop: Trim | None  # what the movie hides at its edges goes, so that all are one size
    small: tuple[int, int]
    scale: int
    size: tuple[int, int]
    fps: str
    codec: str
    pixels: Fraction = Fraction(1)

    @property
    def drawn(self) -> tuple[Way, ...]:
        """The steps that turn pictures into other ones: all but the last look at the colours."""
        return tuple(w for w in self.steps if w.step != "hdr")

    @property
    def hdr(self) -> Way | None:
        return next((w for w in self.steps if w.step == "hdr"), None)

    def facts(self) -> list[Any]:
        """A copy is another one when this changes."""
        return [VERSION, [[w.id, *w.stamp] for w in self.steps], self.detail, self.crop,
                self.small, self.scale, self.size, self.fps, self.codec]

    def room(self, seconds: float, tracks: int, fps: float) -> int:
        """About how much disk a copy takes, in bytes."""
        w, h = self.size
        return round((BITS[self.codec] * w * h * fps + 256_000 * tracks) * seconds / 8)


def plan(film: Source, steps: Sequence[Way], lines_: int, crop: Trim | None = None,
         pixels: Fraction = Fraction(1)) -> Plan:
    """What becomes of a film, drawn from `lines_` lines of real detail where it gets larger.
    Raises CopyError."""
    v = film.video
    if (v.get("hdr") or "SDR") != "SDR":
        raise CopyError("FansCut can't work on HDR pictures yet")
    if v.get("pix_fmt") not in ("yuv420p", "yuv420p10le"):
        raise CopyError(f"FansCut can't work on {v.get('pix_fmt') or 'these'} pictures")
    w, h = film.shape
    if crop:
        w, h = w - crop[0] - crop[1], h - crop[2] - crop[3]
    of = lines((w, h), pixels)

    def sized(to: int) -> tuple[int, int]:
        return round(w * pixels * to / of / 2) * 2, round(h * to / of / 2) * 2
    order = [s.id for s in STEPS]
    steps = tuple(sorted(steps, key=lambda x: order.index(x.step)))
    larger = next((x for x in steps if x.step == "sharper"), None)
    if larger is None:  # its own size, however much of it is real
        if of > LARGE * 1.05:
            raise CopyError("its picture is larger than 4K")
        lines_, scale, small = of, 1, sized(of)
        size = small
    else:
        if of > LARGE * 0.55:
            raise CopyError("its picture is larger than 1080p already")
        lines_ = min(lines_, of)
        want = SMALL if lines_ <= 720 else LARGE
        scale = next((s for s in larger.scales if lines_ * s >= want), larger.scales[-1])
        want, small = min(want, lines_ * scale), sized(lines_)
        # as it is drawn, where that is the size wanted: a pixel's worth of shape is not seen
        size = (small[0] * scale, small[1] * scale) if lines_ * scale == want else sized(want)
    hevc = (v.get("codec") == "hevc" or size[1] > SMALL  # few players take H.264 that large
            or any(x.step == "hdr" for x in steps))
    return Plan(steps, lines_, crop, small, scale, size, cards.rate(v.get("fps") or 24),
                mkv.HEVC if hevc else mkv.AVC, pixels)


# -- the pictures ----------------------------------------------------------------------------
# ffmpeg's quick conversion of colours rounds down: pictures come out visibly darker.
EXACT = "lanczos+accurate_rnd+full_chroma_int+full_chroma_inp"


JPEG = "out_color_matrix=bt601:out_range=full,format=yuvj420p,setsar=1"  # as drawn ones come


def _named(matrix: str) -> str:
    return "bt709" if matrix == "bt709" else "bt601"


def _steady(how: Plan) -> str:
    """Filters for the film's pictures one by one, from 0:00 on and at an even pace: whoever
    reads them gets the same ones under the same numbers."""
    out = ["bwdif=mode=send_frame:deint=interlaced", f"fps={how.fps}:start_time=0"]
    if how.crop:
        left, right, top, bottom = how.crop
        out.append(f"crop=iw-{left + right}:ih-{top + bottom}:{left}:{top}")
    return ",".join(out)


def _seen(film: Source, how: Plan) -> str:
    """And one that makes of them what the tools get to see."""
    w, h = how.small
    matrix = _named(cards.colours(film.video)[2])
    return f"scale={w}:{h}:flags={EXACT}:in_color_matrix={matrix},format=rgb24"


def _finished(film: Source, how: Plan) -> str:
    """Filters that make the copy's pictures of the drawn ones, which come as JPEGs have them."""
    w, h = how.size
    if how.hdr:  # they come as HDR's lights and colours already
        return (f"scale=flags={EXACT}:out_color_matrix=bt2020:out_range=tv"
                f",format={HDR['pix_fmt']},setsar=1,setparams=range=tv:color_primaries=bt2020:color_trc=smpte2084"
                ":colorspace=bt2020nc")
    drawn = how.small[0] * how.scale, how.small[1] * how.scale
    primaries, transfer, matrix = cards.colours(film.video)
    out = [] if drawn == how.size else [f"scale={w}:{h}:flags=lanczos"]
    # only the way colours are written down changes: which ones they are is said by the film
    same = "primaries=bt709:trc=bt709:iprimaries=bt709:itrc=bt709"
    space = "bt709" if _named(matrix) == "bt709" else "smpte170m"
    return ",".join([*out, f"colorspace=space={space}:range=tv:ispace=smpte170m:irange=pc:{same}"
                     f":format=yuv420p,format={film.video['pix_fmt']}",
                     f"setsar=1,setparams=range=tv:color_primaries={primaries}"
                     f":color_trc={transfer}:colorspace={matrix}"])


Planes = tuple[Image.Image, Image.Image, Image.Image]


def _planes(path: Path) -> Planes:
    """A drawn picture as a video has it: its light, and its colours at half the size."""
    with Image.open(path) as im:
        im.draft("YCbCr", None)
        light, blue, red = im.convert("YCbCr").split()
    return light, blue.reduce(2), red.reduce(2)


def _fixed(drawn: Planes, own: Image.Image, how: Plan) -> bytes:
    """A drawn picture with the light and colours of the film's `own`, for the encoder. A model
    shifts them a little, and a slow fade goes on between pictures that count as the same. They
    are put back in blocks too large to bring the film's blur along."""
    out = []
    for k, (plane, want) in enumerate(zip(drawn, own.split(), strict=True)):
        each = BLOCK * how.scale // (2 if k else 1)
        off = ImageChops.subtract(want, plane.reduce(each), 1, 128)
        more = off.resize(plane.size, Image.Resampling.BICUBIC, box=(
            0, 0, plane.width / each, plane.height / each))
        out.append(ImageChops.add(plane, more, 1, -128).tobytes())
    return b"".join(out)


def _still(a: Image.Image, b: Image.Image) -> bool:
    """Whether two small pictures differ by no more than the noise of the film's own encoder."""
    off = np.asarray(ImageChops.difference(a, b))
    return bool(off.max(initial=0) <= 4 and off.mean() < 0.5)


def _frames(turn: _Turn, how: Plan, ex: ThreadPoolExecutor) -> Iterator[bytes]:
    """All pictures of a turn, ready for the encoder."""
    drawn: dict[int, Future[Planes]] = {}
    ready: deque[tuple[Future[bytes], int]] = deque()  # and how often each one is shown
    last: tuple[int, Image.Image] | None = None
    for n, own in turn.order:
        if last and last[0] == n and _still(last[1], own):
            job, times = ready.pop()
            ready.append((job, times + 1))
            continue
        last = (n, own)
        if n not in drawn:
            drawn = {n: ex.submit(_planes, turn.last / f"{n:05d}.jpg")}
        ready.append((ex.submit(lambda had, own=own: _fixed(had.result(), own, how), drawn[n]), 1))
        while len(ready) > BATCH:
            job, times = ready.popleft()
            yield from (job.result() for _ in range(times))
    for job, times in ready:
        yield from (job.result() for _ in range(times))


@dataclass
class _Turn:
    """Pictures that go through the tools together: folder 0 has the film's, 1 those of the
    first step, and so on."""

    folder: Path
    steps: int
    # for each of the film's: which one it is, and its light and colours, small
    order: list[tuple[int, Image.Image]] = field(default_factory=list)
    count: int = 0

    def after(self, step: int) -> Path:
        out = self.folder / str(step)
        out.mkdir(parents=True, exist_ok=True)
        return out

    @property
    def last(self) -> Path:
        return self.after(self.steps)


def _same(a: np.ndarray, b: np.ndarray) -> bool:
    """Whether nobody would tell two pictures apart: most of a drawn show stands still."""
    h, w = a.shape[0] // 8 * 8, a.shape[1] // 8 * 8
    off = np.abs(a[:h, :w].astype(np.int16) - b[:h, :w]).reshape(h // 8, 8, w // 8, 8).sum((1, 3))
    return bool(off.max(initial=0) <= WIDE * 64 and (off > SOME * 64).mean() <= SHARE)


def _own(picture: np.ndarray) -> Image.Image:
    return Image.fromarray(picture).reduce(BLOCK).convert("YCbCr")


def _read(cfg: FFmpegCfg, film: Source, how: Plan, work: Path, pace: list[float]
          ) -> Generator[_Turn, None, None]:
    """The film's pictures as the tools get them, each different one once."""
    w, h = how.small
    cmd = [cfg.binary, "-nostdin", "-v", "error", "-copyts", "-i", film.path, "-map", "0:v:0",
           "-vf", f"{_steady(how)},{_seen(film, how)}", "-f", "rawvideo", "-"]
    last: np.ndarray | None = None
    with Program(cmd, work, stdout=subprocess.PIPE) as reader, ThreadPoolExecutor(4) as ex:
        assert reader.p.stdout is not None
        ended = False
        for n in range(sys.maxsize):
            turn = _Turn(work / f"{n:05d}", len(how.drawn))
            before = turn.after(0)
            most = min(MOST, max(FIRST, round(pace[-1] * TURN))) if pace else FIRST
            jobs = []
            while turn.count < most and len(turn.order) < HELD:
                raw = reader.p.stdout.read(w * h * 3)
                if len(raw) < w * h * 3:
                    ended = True
                    break
                picture = np.frombuffer(raw, np.uint8).reshape(h, w, 3)
                # the first of a turn is always new: turns know nothing of each other
                if last is None or not turn.count or not _same(last, picture[:, :, 1]):
                    last = picture[:, :, 1]
                    jobs.append(ex.submit(Image.fromarray(picture).save, before
                                          / f"{turn.count:05d}.png", compress_level=1))
                    turn.count += 1
                turn.order.append((turn.count - 1, _own(picture)))
            for job in jobs:
                job.result()
            if turn.order:
                yield turn
            if ended:
                reader.done()
                return


def _checked(before: Path, after: Path, count: int, scale: int, said: str) -> None:
    """Did a tool draw all of them, and the same pictures?"""
    kind = next(after.iterdir()).suffix if any(after.iterdir()) else ""
    missing = count - len(list(after.glob(f"*{kind}")))
    if missing or not kind:
        raise CopyError(f"{missing} of {count} pictures did not come out: "
                        f"{said or 'the tool gave no reason'}")
    # a graphics driver that can't do it leaves black or torn pictures, without a word
    with Image.open(before / "00000.png") as a, Image.open(after / f"00000{kind}") as b:
        want = tuple(x * scale for x in a.size)
        if b.size != want:
            raise CopyError(f"the model drew {b.size[0]}x{b.size[1]} where {want[0]}x{want[1]} "
                            "was asked for")
        seen = [np.asarray(x.convert("RGB").resize((32, 24), Image.Resampling.BOX), np.float32)
                for x in (a, b)]
    if np.abs(seen[0] - seen[1]).mean() > OFF:
        raise CopyError("the model's pictures look nothing like the film's")


class Open:
    """Tools at work. Some take seconds to get ready, so they stay open until `close`."""

    def __init__(self, work: Path):
        self._work, self._all = work, contextlib.ExitStack()
        self._pens: dict[tuple[str, int], Pen] = {}
        self._passing: dict[tuple[str, tuple[int, int]], Program] = {}

    def draw(self, how: Plan, turn: _Turn, stop: threading.Event | None = None) -> None:
        """Send the pictures of a turn through all steps that draw."""
        for k, way in enumerate(how.drawn):
            scale = how.scale if way.step == "sharper" else 1
            pen = self._pens.get((way.id, scale))
            if pen is None:
                pen = self._pens[way.id, scale] = self._all.enter_context(
                    contextlib.closing(way.tool.pen(way, scale, self._work)))
            before, after = turn.after(k), turn.after(k + 1)
            said = pen.draw(before, after, "jpg" if k == turn.steps - 1 else "png", stop)
            _checked(before, after, turn.count, scale, said)

    def light(self, way: Way, size: tuple[int, int], picture: bytes) -> bytes:
        """One finished picture through the step that sees only those."""
        program = self._passing.get((way.id, size))
        if program is None:
            program = self._passing[way.id, size] = self._all.enter_context(Program(
                way.tool.passing(way, size), self._work, IN_LINE, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE))
        assert program.p.stdin is not None and program.p.stdout is not None
        with contextlib.suppress(OSError):  # it ended: that comes out below
            program.p.stdin.write(picture)
            program.p.stdin.flush()
        made = program.p.stdout.read(size[0] * size[1] * 4)
        if len(made) < size[0] * size[1] * 4:
            program.done()
            raise CopyError(f"{program.name} stopped: {program.said() or 'no reason given'}")
        return bytes(made)

    def close(self) -> None:
        self._pens, self._passing = {}, {}
        self._all.close()


def _drawn(how: Plan, work: Path, turns: Generator[_Turn, None, None], stop: threading.Event,
           pace: list[float]) -> Generator[_Turn, None, None]:
    with contextlib.closing(turns), contextlib.closing(Open(work)) as tools:
        for turn in turns:
            began = time.monotonic()
            tools.draw(how, turn, stop)
            pace.append(turn.count / max(0.01, time.monotonic() - began))
            for k in range(turn.steps):
                shutil.rmtree(turn.after(k), ignore_errors=True)
            yield turn


def _ahead(items: Generator[T, None, None], stop: threading.Event,
           cancel: threading.Event | None = None) -> Generator[T, None, None]:
    """The same items, each made ready in a thread while the one before it is in use. `stop`
    also ends the one that is being made; it is set when `cancel` is."""
    ready: queue.Queue[tuple[T | None, Exception | None]] = queue.Queue(1)
    over = threading.Event()  # nobody takes them any more

    def put(x: tuple[T | None, Exception | None]) -> bool:
        while not (stop.is_set() or over.is_set()):
            with contextlib.suppress(queue.Full):
                ready.put(x, timeout=0.2)
                return True
        return False

    def run() -> None:
        try:
            for item in items:
                if not put((item, None)):
                    break
            else:
                put((None, None))
        except Exception as exc:  # noqa: BLE001 - raised where the items are used
            put((None, exc))
        finally:
            items.close()  # the programs it reads from end here, not when it is collected
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        while True:
            try:
                item, wrong = ready.get(timeout=0.2)
            except queue.Empty:
                if stop.is_set() or cancel is not None and cancel.is_set():
                    stop.set()
                    raise JobCancelled("cancelled") from None
                if not thread.is_alive() and ready.empty():
                    raise CopyError("reading ahead ended without a word") from None
                continue
            if wrong is not None:
                raise wrong
            if item is None:
                return
            yield item
    finally:
        over.set()
        thread.join(30)


def _untouched(cfg: FFmpegCfg, film: Source, how: Plan, work: Path
               ) -> Generator[bytes, None, None]:
    """The film's own pictures the way drawn ones come: for when no step draws any."""
    w, h = how.size
    matrix = _named(cards.colours(film.video)[2])
    cmd = [cfg.binary, "-nostdin", "-v", "error", "-copyts", "-i", film.path, "-map", "0:v:0",
           "-vf", f"{_steady(how)},scale={w}:{h}:flags={EXACT}:in_color_matrix={matrix}:{JPEG}",
           "-f", "rawvideo", "-"]
    with Program(cmd, work, stdout=subprocess.PIPE) as reader:
        assert reader.p.stdout is not None
        while len(raw := reader.p.stdout.read(w * h * 3 // 2)) == w * h * 3 // 2:
            yield raw
        reader.done()


def _pictures(cfg: FFmpegCfg, film: Source, how: Plan, work: Path, stop: threading.Event,
              cancel: threading.Event | None) -> Generator[bytes, None, None]:
    """All pictures of the copy, as the encoder's side takes them."""
    if not how.drawn:
        yield from _untouched(cfg, film, how, work)
        return
    pace: list[float] = []
    turns = _ahead(_drawn(how, work, _ahead(_read(cfg, film, how, work, pace), stop), stop, pace),
                   stop, cancel)
    with contextlib.closing(turns), ThreadPoolExecutor(HANDS) as ex:
        for turn in turns:
            yield from _frames(turn, how, ex)
            shutil.rmtree(turn.folder, ignore_errors=True)


# -- the copy --------------------------------------------------------------------------------
def _tracks(film: Source) -> list[str]:
    """ffmpeg's options for the film's own sound and subtitles, in their own order."""
    try:
        head = mkv.read_head(film.path) if mkv.joinable(film.path) else None
    except mkv.MkvError:
        head = None
    maps = [["-map", f"1:a:{n}"] for n, _ in enumerate(film.info.get("audio_tracks") or [])]
    settings = ["-c:a", "copy"]
    for k, s in enumerate(x for x in film.info.get("subtitle_tracks") or []
                          if x["codec"] in KEPT_SUBS + TEXT_SUBS):
        maps.append(["-map", f"1:{s['index']}"])
        settings += [f"-c:s:{k}", "copy" if s["codec"] in KEPT_SUBS else "srt"]
    maps.insert(min(head.video.number - 1 if head else 0, len(maps)), ["-map", "0:v:0"])
    return [*(x for m in maps for x in m), *settings]


def _encoder(cfg: FFmpegCfg, film: Source, how: Plan) -> list[str]:
    w, h = how.size
    video = {**film.video, "width": w, "height": h,
             "codec": "hevc" if how.codec == mkv.HEVC else "h264", **(HDR if how.hdr else {})}
    most = round(4 * BITS[how.codec] * w * h * float(Fraction(how.fps)))
    out = _picture(cfg.model_copy(update={
        "crf": min(40, cfg.crf + (SOFTER if how.scale > 1 else 0))}),
                   Source(film.title, film.path, film.size, {**film.info, "video": video}), most)
    return [*out, "-color_range", "tv"]


class _Writer:
    """What takes the pictures: ffmpeg, or a chain of programs that ends with it when a tool
    has to see the finished ones."""

    def __init__(self, cfg: FFmpegCfg, film: Source, how: Plan, part: Path, work: Path):
        drawn = f"{how.small[0] * how.scale}x{how.small[1] * how.scale}"
        size = f"{how.size[0]}x{how.size[1]}"
        self._chain: list[Program] = []
        self._work, came = work, ["-pix_fmt", "yuvj420p", "-s", drawn]
        try:
            if how.hdr:
                self._add([cfg.binary, "-v", "error", "-f", "rawvideo", *came, "-framerate",
                           how.fps, "-i", "pipe:0", "-vf", _light(how), "-f", "rawvideo", "-"])
                self._add(how.hdr.tool.passing(how.hdr, how.size), IN_LINE)
                came = ["-pix_fmt", "x2bgr10le", "-s", size]
            self._add([cfg.binary, "-v", "error", "-y", "-filter_threads", "4", "-f", "rawvideo",
                       *came, "-framerate", how.fps, "-i", "pipe:0", "-copyts", "-i", film.path,
                       *_tracks(film), "-vf", _finished(film, how), *_encoder(cfg, film, how),
                       "-map_chapters", "-1", "-strict", "-2", "-max_interleave_delta", "0",
                       "-f", "matroska", "-write_crc32", "0", str(part)], last=True)
        except BaseException:
            self.close()
            raise

    def _add(self, cmd: list[str], turn: int = LAST_IN_LINE, last: bool = False) -> None:
        before = self._chain[-1].p.stdout if self._chain else subprocess.PIPE
        self._chain.append(Program(cmd, self._work, turn, stdin=before, **(
            {} if last else {"stdout": subprocess.PIPE})))
        if not isinstance(before, int) and before is not None:
            before.close()  # the next one has it: when that ends, the one before it notices

    def write(self, picture: bytes) -> None:
        assert self._chain[0].p.stdin is not None
        self._chain[0].p.stdin.write(picture)

    def done(self) -> None:
        """All are written. Raises with the words of the one that failed: the tool's or the
        encoder's before those of what they left with nowhere to write to."""
        with contextlib.suppress(OSError):
            if self._chain[0].p.stdin is not None:
                self._chain[0].p.stdin.close()
        for program in [*self._chain[1:], self._chain[0]]:
            program.done()

    def close(self) -> None:
        for program in reversed(self._chain):
            program.close()


def _light(how: Plan) -> str:
    """Filters that make of drawn pictures what an HDR tool takes."""
    w, h = how.size
    return f"scale={w}:{h}:flags={EXACT}:in_color_matrix=bt601:in_range=full,format=gbrp"


def make(cfg: FFmpegCfg, out: Path, film: Source, how: Plan, tick: Callable[[float], None],
         cancel: threading.Event | None = None) -> None:
    """Write the better copy and prove that it is the film, or raise CopyError."""
    total = max(1.0, (film.info.get("duration") or 0) * float(Fraction(how.fps)))
    stop, sent = threading.Event(), 0
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_suffix(".part")
    with tempfile.TemporaryDirectory(prefix="work-", dir=out.parent,
                                     ignore_cleanup_errors=True) as folder:
        work = Path(folder)
        pictures = _pictures(cfg, film, how, work, stop, cancel)
        try:
            with contextlib.closing(_Writer(cfg, film, how, part, work)) as writer:
                for picture in pictures:
                    if cancel is not None and cancel.is_set():
                        raise JobCancelled("cancelled")
                    try:
                        writer.write(picture)
                    except OSError:  # it ended before its time: it says why
                        writer.done()
                        raise CopyError("the copy could not be written") from None
                    sent += 1
                    if not sent % TOLD:
                        tick(min(0.99, sent / total))
                writer.done()
            mkv.no_delay(str(part))
            _prove(cfg, part, film, how, sent)
            part.replace(out)
        except FFmpegError as exc:
            raise CopyError(str(exc)) from exc
        finally:
            stop.set()
            pictures.close()
            part.unlink(missing_ok=True)
    tick(1.0)


def _prove(cfg: FFmpegCfg, path: Path, film: Source, how: Plan, sent: int) -> None:
    """Is it the same film: as long, with the same tracks, and the same picture at each time?"""
    info = ffmpeg.probe(cfg, str(path))
    long, want = info["duration"], film.info.get("duration") or 0
    if abs(long - want) > SAME_LENGTH:
        raise CopyError(f"it came out {long:.1f} s long instead of {want:.1f} s")
    if (info["video"]["width"], info["video"]["height"]) != how.size:
        raise CopyError("its picture came out in another size")
    kinds = [[(t["codec"], t["channels"]) for t in x.get("audio_tracks") or []]
             for x in (info, film.info)]
    if kinds[0] != kinds[1]:
        raise CopyError("its sound is not the film's")
    try:
        mkv.read_head(str(path))
    except mkv.MkvError as exc:
        raise CopyError(str(exc)) from exc
    seconds = sent / float(Fraction(how.fps))

    def seen(file: str, at: float, own: bool) -> np.ndarray:
        raw = ffmpeg.run_capture(
            [cfg.binary, "-nostdin", "-v", "error", "-ss", f"{at:.2f}", "-i", file, "-map", "0:v:0",
             "-vf", (f"crop=iw-{how.crop[0] + how.crop[1]}:ih-{how.crop[2] + how.crop[3]}"
                     f":{how.crop[0]}:{how.crop[2]}," if own and how.crop else "")
             + "scale=32:24:flags=area:out_range=tv,format=gray", "-frames:v", "6",
             "-f", "rawvideo", "-"], timeout=60)
        return np.frombuffer(raw, np.uint8).reshape(-1, 24, 32).astype(np.float32)
    def same(at: float) -> bool:
        a, b = seen(film.path, at, True), seen(str(path), at, False)
        n = min(len(a), len(b))
        return bool(n) and _alike(a[:n].mean(0), b[:n].mean(0), how.hdr is not None)
    times = [seconds * (k + 0.5) / 4 for k in range(4)]
    with ThreadPoolExecutor(4) as ex:
        for at, good in zip(times, ex.map(same, times), strict=True):
            if not good:
                raise CopyError(f"its picture is not the film's at {at:.0f} s")


def _alike(a: np.ndarray, b: np.ndarray, hdr: bool) -> bool:
    """Two tiny pictures of the same moment. In HDR other numbers stand for the same light:
    there it is enough that what is brighter in one is brighter in the other."""
    if not hdr:
        return bool(np.abs(a - b).mean() <= 8)
    return bool(a.std() < 4 or np.corrcoef(a.ravel(), b.ravel())[0, 1] > 0.8)


# -- a look at it ----------------------------------------------------------------------------
def sample(cfg: FFmpegCfg, tools: Open, film: Source, how: Plan, at: float, out: list[Path]
           ) -> None:
    """One picture of the film: as a player stretches it, and as it is after each step."""
    out[0].parent.mkdir(parents=True, exist_ok=True)
    (w, h), named = how.size, _named(cards.colours(film.video)[2])
    with tempfile.TemporaryDirectory(prefix="work-", dir=out[0].parent,
                                     ignore_cleanup_errors=True) as folder:
        turn, done = _Turn(Path(folder), len(how.drawn), [], 1), []
        first = turn.after(0) / "00000.png"

        def finish(cmd: list[str], picture: bytes, name: str) -> None:
            done.append(turn.folder / name)
            ffmpeg.run_piped([cfg.binary, "-v", "error", "-y", "-f", "rawvideo", *cmd,
                              "-frames:v", "1", str(done[-1])], picture, timeout=90)
        try:
            done.append(turn.folder / "a.jpg")
            ffmpeg.run_capture(
                [cfg.binary, "-nostdin", "-v", "error", "-y", "-ss", f"{at:.3f}", "-i", film.path,
                 "-filter_complex",
                 # from the moment asked for on, not from the film's beginning
                 f"[0:v]{_steady(how).replace(':start_time=0', '')},split[a][b];"
                 f"[a]{_seen(film, how)}[s];"
                 f"[b]scale={w}:{h}:flags=bicubic+accurate_rnd:in_color_matrix={named}:{JPEG}[l]",
                 "-map", "[s]", "-frames:v", "1", str(first),
                 "-map", "[l]", "-frames:v", "1", "-q:v", "3", str(done[0])], timeout=90)
            if not first.is_file():
                raise CopyError("there is no picture at that moment")
            with Image.open(first) as im:
                own = _own(np.asarray(im.convert("RGB")))
            size, picture = how.small, b"".join(p.tobytes() for p in _planes(first))
            tools.draw(how, turn)
            for k, way in enumerate(how.drawn, 1):
                scale = how.scale if any(x.step == "sharper" for x in how.drawn[:k]) else 1
                so_far = replace(how, steps=how.drawn[:k], scale=scale)
                path = next(turn.after(k).iterdir())
                picture = _fixed(_planes(path), own, so_far)
                size = how.small[0] * scale, how.small[1] * scale
                finish(["-pix_fmt", "yuvj420p", "-s", f"{size[0]}x{size[1]}", "-i", "pipe:0",
                        "-vf", f"{_finished(film, so_far)},scale=flags={EXACT}"
                               f":in_color_matrix={named}:{JPEG}", "-q:v", "3"],
                       picture, f"{way.step}.jpg")
            if how.hdr:
                light = ffmpeg.run_piped(
                    [cfg.binary, "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuvj420p", "-s",
                     f"{size[0]}x{size[1]}", "-i", "pipe:0", "-vf", _light(how), "-f", "rawvideo",
                     "-"], picture, timeout=90)
                light = tools.light(how.hdr, how.size, light)
                said = ("setparams=range=pc:color_primaries=bt2020:color_trc=smpte2084"
                        ":colorspace=gbr,format=rgb48be")
                finish(["-pix_fmt", "x2bgr10le", "-s", f"{w}x{h}", "-i", "pipe:0", "-vf", said],
                       light, "hdr.png")
        except FFmpegError as exc:
            raise CopyError(str(exc)) from exc
        for made, path in zip(done, out, strict=True):
            os.replace(made, path)


def pixels(cfg: FFmpegCfg, film: Source) -> Fraction:
    return _aspect(cfg, film.path)

