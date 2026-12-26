"""A join clip: the last seconds of one episode and the first ones of the next, made into one
short new file that plays between them.

Most episodes fade to one plain colour, show their credits, and the next one fades in from
that colour again. Cut at the best places, a joined file still shows it. A clip can take the
colour out: a faded picture is `(1 - a) * shot + a * colour`, so with `a` measured the shot
can be had back and the next scene put where the colour was ("blend"), or the scenes switch
just before the fade begins ("cut"). The closing music jumps to its last hit when the scenes
change and rings out over the new one, which is heard half a second early.

A clip begins where a cluster of the one file ends and stops where a cluster of the other
begins, so the originals play untouched around it. Pictures pass through as streams."""

from __future__ import annotations

import contextlib
import json
import logging
import math
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field, replace
from itertools import pairwise
from pathlib import Path
from typing import IO, Any

import numpy as np
from marcarr.common.errors import FFmpegError

from .. import procs
from ..config import FFmpegCfg
from ..render import ffmpeg
from . import cards, mkv, sounds
from .check import Film, makeable, unmade
from .fit import Fit, fitted, renumbered

log = logging.getLogger("fanscut.virtual")

VERSION = 2  # bump when clips come out differently: older ones are made again
BEST, BLEND, CUT, STRAIGHT, CARD = "best", "blend", "cut", "straight", "intermission"
CHOICES = (BEST, BLEND, CUT, STRAIGHT, CARD)
MADE = (BEST, BLEND, CUT)  # with a clip
OVER = 1000  # ms a blend takes when the ending has no fade to follow
RING, SHORT_RING = 3600, 1200  # ms the ending is still heard over the new scene
EARLY = 450  # ms the new scene is heard before it is seen
ROOM = 900  # ms of the ending a clip has at least
LOOK = 4000  # ms around the end and the start in which fades are looked for
WIDE = 96  # pixels: small pictures to measure fades on
FLAT = 3.0  # how much a plain picture's brightness may vary (0-255)
SKIP = 9  # packets made in front of the first one that plays, so that that one is whole
NO_TIME = 2  # ms
PATIENCE = 300  # seconds for a clip; one takes about ten


class JoinError(Exception):
    """This clip can't be made; the text says why."""


@dataclass(frozen=True)
class Side:
    """One of the two files, with what the joined one changes about it."""

    film: Film
    fit: Fit
    index: mkv.Index
    sounds: dict[int, mkv.Sound] = field(default_factory=dict)  # of `fit.made`


# -- pictures ------------------------------------------------------------------------------
def _size(side: Side) -> tuple[int, int]:
    v, trim = side.film.info["video"], side.fit.trim or (0, 0, 0, 0)
    return v["width"] - trim[0] - trim[1], v["height"] - trim[2] - trim[3]


def _command(cfg: FFmpegCfg, side: Side, at: float, count: int, look: str = "") -> list[str]:
    """ffmpeg writing `count` pictures from the one at `at` ms on, as the joined file shows
    them."""
    w, h = _size(side)
    trim = side.fit.trim or (0, 0, 0, 0)
    frame = 1000 / side.film.info["video"]["fps"]
    seek = ["-seek_timestamp", "1", "-ss", f"{(at - 0.4 * frame) / 1000:.4f}"] \
        if at > frame else []
    return [cfg.binary, "-nostdin", "-v", "error", "-threads", "4", *seek, "-i",
            side.film.head.path, "-map", "0:v:0", "-frames:v", str(count), "-fps_mode",
            "passthrough", "-vf", f"crop={w}:{h}:{trim[0]}:{trim[2]}{look}", "-f", "rawvideo", "-"]


class _Reel:
    """The part of a file a join looks at."""

    def __init__(self, cfg: FFmpegCfg, side: Side, start: float, stop: float):
        self.cfg, self.side, head = cfg, side, side.film.head
        self.video = head.video.number
        self.frames = mkv.read_frames(head, side.index, start, stop, {self.video})
        for n, sound in side.sounds.items():
            self.frames[-n] = mkv.read_sound(sound, side.index, start, stop)
        times = sorted(f.ms for f in self.frames[self.video])
        # without those an MP4 hides: they pass in no time, and ffmpeg leaves them out
        self.times = [t for t, after in pairwise([*times, math.inf]) if after - t > NO_TIME]
        if len(self.times) < 2:
            raise JoinError("there is no picture there")
        self.frame = 1000 / side.film.info["video"]["fps"]

    def at(self, ms: float) -> int:
        """The first picture at or after a moment."""
        return int(np.searchsorted(self.times, ms - self.frame * 0.25))

    def when(self, i: int) -> float:
        """When picture `i` shows, or would if there was one more."""
        return self.times[i] if i < len(self.times) else self.times[-1] + self.frame

    def small(self, first: int, last: int) -> np.ndarray:
        """Pictures [first, last) as rows of brightness and colour, without the parts that are
        always black."""
        w, h = _size(self.side)
        high = max(2, round(WIDE * h / w / 2) * 2)
        raw = ffmpeg.run_capture(_command(
            self.cfg, self.side, self.times[first], last - first,
            f",scale={WIDE}:{high}:flags=area,format=yuv444p"))
        x: np.ndarray = np.frombuffer(raw, np.uint8)
        n = len(x) // (3 * WIDE * high)
        if n < (last - first) - 1:
            raise JoinError("its pictures could not be read")
        x = x[:n * 3 * WIDE * high].reshape(n, 3, -1).astype(np.float32)
        lit = x[:, 0].max(0) > 24
        # only bars all along the edge count as bars: a night scene is dark in the middle too
        rows = lit.reshape(high, WIDE)
        a, b = np.flatnonzero(rows.any(1)), np.flatnonzero(rows.any(0))
        if len(a) and len(b):
            keep = np.zeros_like(rows)
            keep[a[0] + (a[0] > 0):a[-1] + 1 - (a[-1] < high - 1),
                 b[0] + (b[0] > 0):b[-1] + 1 - (b[-1] < WIDE - 1)] = True
            if keep.sum() > keep.size / 4:
                x = x[:, :, keep.ravel()]
        return x


# -- fades ---------------------------------------------------------------------------------
@dataclass
class _Fade:
    """How much of each picture is plain colour, 0 to 1. Pictures that are something else
    altogether (what follows the ending) count as 1."""

    mix: np.ndarray
    plain: tuple[int, int] | None  # the pictures that are nothing but colour


def _breaks(x: np.ndarray) -> np.ndarray:
    """Where one shot is cut to another: True at the new shot's first picture."""
    change = np.abs(np.diff(x[:, 0], axis=0)).mean(1)
    out = np.zeros(len(x), bool)
    for i, c in enumerate(change):
        around = np.concatenate([change[max(0, i - 5):i], change[i + 1:i + 6]])
        out[i + 1] = c > 8 and (not len(around) or c > 3 * np.median(around) + 2)
    return out


def _ending(x: np.ndarray, times: list[float], end: float) -> _Fade:
    """The fade at the end of an episode, whose story ends at about `end`."""
    shots, still = _breaks(x), x.std(2)
    flat = (still[:, 0] < FLAT) & (still[:, 1:].max(1) < FLAT)
    n, i = len(x), 0
    while i < n:
        j = i
        while j < n and flat[j]:
            j += 1
        if j - i >= 3 and times[j - 1] >= end - 500 and times[i] <= end + 2500 and i:
            colour = x[i:min(j, i + 8)].mean(0)
            far = np.sqrt(((x[:i + 1] - colour) ** 2).mean((1, 2)))
            k = i  # back to where the picture is at full strength
            while k and times[i] - times[k] < 3000 and not (shots[k] and k < i) \
                    and far[max(0, k - 6):k].max() > far[k] * 1.015:
                k -= 1
            whole = float(np.median(far[max(0, k - 1):k + 1])) if k < i else 1.0
            mix = np.ones(n)
            mix[:i] = 0
            if k < i and whole > 0:
                mix[k:i] = np.maximum.accumulate(np.clip(1 - far[k:i] / whole, 0, 1))
                mix[:i][mix[:i] <= 0.03] = 0
            return _Fade(mix, (i, j))
        i = j + 1
    mix = np.zeros(n)
    after = [k for k in np.flatnonzero(shots) if times[k] >= end - 250]
    if after:
        mix[after[0]:] = 1
    return _Fade(mix, None)


def _opening(x: np.ndarray, times: list[float], start: float) -> _Fade:
    """The same at an episode's start: an ending seen backwards."""
    f = _ending(x[::-1], [-t for t in reversed(times)], -start)
    n = len(x)
    return _Fade(f.mix[::-1], (n - f.plain[1], n - f.plain[0]) if f.plain else None)


# -- the plan ------------------------------------------------------------------------------
@dataclass
class _Scene:
    """One side of the change: which pictures play, and how to clean them."""

    reel: _Reel
    first: int  # the reel's picture that the small ones start at
    fade: _Fade
    change: int = 0  # the ending: the first picture not shown any more; the next: the first

    def mix(self, i: int) -> float:
        k = i - self.first
        return float(self.fade.mix[min(max(k, 0), len(self.fade.mix) - 1)])

    def time(self, k: int) -> float:
        return self.reel.when(self.first + k)


def _plan(a: _Scene, b: _Scene, end: float, start: float, mode: str
          ) -> tuple[bool, np.ndarray, dict[str, bool]]:
    """Set where both scenes change; (does the ending fade?, how strong the ending is in the
    pictures around the change, is each point held by a fade?). The middle of that array is
    the change; it is empty when they just switch. The best join is a blend where there is a
    fade to follow, or else a cut. A held point can't move into the plain colour."""
    over = round(OVER / a.reel.frame)
    half = over // 2
    n = len(a.fade.mix)
    dirty = np.flatnonzero(a.fade.mix > 0)
    c = int(dirty[0]) if len(dirty) else n
    fades = bool(a.fade.plain) and a.time(c) <= end + 300
    want = a.reel.at(end) - a.first
    whole = np.flatnonzero(b.fade.mix > 0)
    clean = int(whole[-1]) + 1 if len(whole) else 0
    asked = b.reel.at(start) - b.first
    late = b.time(asked) > b.time(clean) + 300
    held = {"end": fades, "begin": bool(b.fade.plain) and not late}

    if mode == CUT or mode == BEST and not fades:
        a.change = a.first + (c if a.time(c) <= end + 300 else want)
        b.change = b.first + (asked if late else clean)
        return fades, np.array([]), held

    steps = np.clip(0.5 - np.arange(-half, over - half) / over, 0, 1)
    shape = steps * steps * (3 - 2 * steps)
    if fades and a.fade.plain:
        full = a.fade.plain[0]
        if 200 <= a.time(full) - a.time(c) <= 2000:
            middle = (c + full) // 2
            around = max(middle - c, full - middle) + 1
            a.change = a.first + middle
            shape = np.array([1 - a.mix(a.change + k) for k in range(-around, around)])
        else:
            a.change = a.first + max(0, c - half)
    else:
        a.change = a.first + (min(want, max(0, c - half)) if c < want + half else want)
    if b.fade.plain and not late and b.time(clean) - b.time(b.fade.plain[1]) >= 200:
        b.change = b.first + b.fade.plain[1] + int(
            np.argmax(b.fade.mix[b.fade.plain[1]:] <= 0.5))
    else:
        b.change = b.first + max(clean + half if whole.size else 0, asked)
    return fades, shape, held


def _boundary(reel: _Reel, before: float) -> int:
    """The last cluster (ms) that can be left out from there on, with every picture before
    `before` ms and nothing missing: none of the earlier clusters shows a later picture."""
    video = reel.frames[reel.video]
    for ms in sorted({f.cluster for f in video}, reverse=True):
        rest = [f.ms for f in video if f.cluster >= ms]
        kept = [f.ms for f in video if f.cluster < ms]
        if kept and min(rest) <= before and max(kept) < min(rest):
            return ms
    raise JoinError("the ending has no place to continue from")


# -- making it -----------------------------------------------------------------------------
class _Pipe:
    """An ffmpeg that is read from or written to, one picture at a time."""

    def __init__(self, cmd: list[str], work: Path, write: bool = False):
        self._errors: IO[bytes] = tempfile.TemporaryFile(dir=work)  # noqa: SIM115 - see close
        try:
            self._run = procs.start(
                cmd, stdin=subprocess.PIPE if write else subprocess.DEVNULL,
                stdout=subprocess.DEVNULL if write else subprocess.PIPE, stderr=self._errors)
        except FileNotFoundError as exc:
            self._errors.close()
            raise FFmpegError(f"{cmd[0]} not found") from exc
        self.p = self._run.proc
        self._timer = threading.Timer(PATIENCE, self._run.stop)
        self._timer.start()

    def read(self, n: int) -> bytes:
        assert self.p.stdout is not None
        out = self.p.stdout.read(n)
        if len(out) < n:
            raise JoinError("its pictures could not be read")
        return out

    def write(self, data: bytes) -> None:
        assert self.p.stdin is not None
        try:
            self.p.stdin.write(data)
        except OSError:
            self.finish()
            raise

    def finish(self) -> None:
        """Wait for it to end by itself; raise with its own words when it failed."""
        if self.p.stdin:
            with contextlib.suppress(OSError):
                self.p.stdin.close()
        code = self.p.wait()
        self._errors.seek(0)
        said = self._errors.read().decode("utf-8", "replace").strip()
        if code:
            raise FFmpegError(f"ffmpeg exited {code}: {said[-300:]}")

    def close(self) -> None:
        self._timer.cancel()
        for s in (self.p.stdin, self.p.stdout):
            if s:
                with contextlib.suppress(OSError):
                    s.close()
        if self.p.poll() is None:
            self._run.stop()
        self.p.wait()
        self._run.close()
        self._errors.close()

    def __enter__(self) -> _Pipe:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


class _Clean:
    """A scene's pictures one after the other, with the plain colour taken out. While a
    picture is mostly colour, the nearest good one is shown."""

    def __init__(self, scene: _Scene, first: int, count: int, most: float, forward: bool,
                 work: Path):
        self.scene, self.next, self.end = scene, first, first + count
        self.most, self.forward = most, forward
        w, h = _size(scene.reel.side)
        self.deep = 2 if "10" in scene.reel.side.film.info["video"]["pix_fmt"] else 1
        self.bytes = w * h * 3 // 2 * self.deep
        self.type = "<u2" if self.deep == 2 else "u1"
        cfg, side = scene.reel.cfg, scene.reel.side
        self.colour: np.ndarray | None = None
        plain = scene.fade.plain
        if plain and any(0 < scene.mix(i) < 1 for i in range(first, self.end)):
            n = min(4, plain[1] - plain[0])
            at = plain[0] if forward else plain[1] - n
            raw = ffmpeg.run_capture(_command(cfg, side, scene.time(at), n))
            whole = raw[:len(raw) // self.bytes * self.bytes]
            self.colour = np.frombuffer(whole, self.type).reshape(-1, self.bytes // self.deep
                                                                  ).mean(0, np.float32)
        self.held: np.ndarray | None = None
        self.ahead: list[tuple[bytes, float]] = []
        self.pipe = _Pipe(_command(cfg, side, scene.reel.times[first], count), work) \
            if count else None

    def _read(self) -> tuple[bytes, float]:
        assert self.pipe is not None
        got = self.pipe.read(self.bytes), self.scene.mix(self.next)
        self.next += 1
        return got

    def _shot(self, raw: bytes, mix: float) -> np.ndarray:
        x = np.frombuffer(raw, self.type).astype(np.float32)
        return x if mix <= 0 or self.colour is None else (x - mix * self.colour) / (1 - mix)

    def good(self) -> np.ndarray | None:
        """The picture to show while there is no better one: the last good one of an ending,
        the first good one of a scene that begins."""
        if self.held is None and not self.forward:
            while self.next < self.end and (not self.ahead or self.ahead[-1][1] > self.most):
                self.ahead.append(self._read())
            if self.ahead and self.ahead[-1][1] <= self.most:
                self.held = self._shot(*self.ahead[-1])
        return self.held

    def take(self) -> tuple[bytes | None, np.ndarray | None]:
        """The next picture: as it is when there is nothing to take out, or cleaned."""
        shown = self.good()
        if not self.ahead:
            if self.next >= self.end:
                return None, shown
            self.ahead.append(self._read())
        raw, mix = self.ahead.pop(0)
        if mix <= 0:
            if self.forward:
                self.held = np.frombuffer(raw, self.type)
            return raw, None
        if mix <= self.most:
            self.held = self._shot(raw, mix)
        return None, self.held

    def whole(self, raw: bytes | None, shot: np.ndarray | None) -> np.ndarray:
        if raw is not None:
            return np.frombuffer(raw, self.type).astype(np.float32)
        if shot is None:
            raise JoinError("there is no clean picture there")
        return shot.astype(np.float32)

    def close(self) -> None:
        if self.pipe:
            self.pipe.close()


def _sources(side: Side) -> dict[int, mkv.Track]:
    """The file's own track that plays on each of the joined file's audio tracks."""
    own = {t.number: t for t in side.film.head.tracks if t.kind == mkv.AUDIO}
    out = {side.fit.moves.get(n, n): t for n, t in own.items()}
    return out | {n: own[k] for n, k in side.fit.echoes.items()} | {
        n: replace(side.fit.made[n].track, number=-n) for n in side.sounds}  # as in `_Reel`


def _sound(cfg: FFmpegCfg, number: int, a: _Scene, b: _Scene, stop: int, start: int,
           length: float, rings: bool, last_hit: list[float | None]
           ) -> tuple[mkv.Track, np.ndarray, int, float, bytes]:
    """One track's sound: (what it is, the samples to encode, how many packets of them play,
    when the first one does, one of its own packets)."""
    ours, theirs = _sources(a.reel.side).get(number), _sources(b.reel.side).get(number)
    track = ours or theirs
    assert track is not None
    codec = sounds.CODECS[track.codec]
    size = codec.packet
    per = track.rate / 1000

    def load(reel: _Reel, t: mkv.Track | None, cluster: int) -> tuple[np.ndarray, int, float]:
        """(its samples, the first one in or after this cluster, when that one plays)."""
        packets = reel.frames[t.number] if t else []
        if not packets or not t:
            return np.zeros((0, track.channels), np.float32), 0, cluster
        first = next((i for i, f in enumerate(packets) if f.cluster >= cluster), len(packets))
        x, each = sounds.decode(cfg.binary, t, packets)
        at = packets[first].ms if first < len(packets) else packets[-1].ms + each / per
        return x, first * each, at

    x, x0, from_ = load(a.reel, ours, stop)
    y, y0, to = load(b.reel, theirs, start)
    change = a.reel.when(a.change)
    n = max(1, round(((to - start + length) - (from_ - stop)) * per / size))
    lead = SKIP * size - codec.delay
    at = (change - from_) * per  # the change, counted from the first sample that plays
    t = (np.arange(lead + n * size + 4096) - lead - at) / track.rate

    def rise(first: float, last: float) -> np.ndarray:
        return np.sin(np.clip((t - first) / (last - first), 0, 1) * np.pi / 2)[:, None]

    here = sounds.cut(x, x0 - lead, len(t))
    if rings and not last_hit:  # the first track decides, for all of them
        shown = a.fade.plain
        assert shown is not None
        mono = x.mean(1)

        def sample(ms: float) -> int:
            return round(x0 + (ms - from_) * per)
        card = a.time(shown[1])
        where, force = sounds.hit(mono, track.rate, sample(card - 100), sample(card + 300))
        if force < 0.1 and card > change + 300:
            where, force = sounds.hit(mono, track.rate, sample(change), sample(card))
        last_hit.append(from_ + (where - x0) / per - 10 if force >= 0.1 else None)
    hit = last_hit[0] if last_hit else None
    if hit is not None and abs(hit - change) > 60:  # the music jumps there
        jumped = sounds.cut(x, round(x0 + (hit - from_) * per - at) - lead, len(t))
        new = rise(-0.09, -0.015)
        here = here * np.sqrt(1 - new ** 2) + jumped * new
    ring = (RING if rings else SHORT_RING) / 1000
    fall = np.cos(np.clip((t - ring * 0.75) / (ring * 0.25), 0, 1) * np.pi / 2)[:, None]
    out = here * fall + sounds.cut(y, y0 - n * size - lead, len(t)) * rise(-EARLY / 1000, 0.12)
    peak = float(np.abs(out).max()) if len(out) else 0
    out = out * (0.97 / peak) if peak > 1.2 else np.clip(out, -1, 1)
    some = next(f.data for r, s in ((a, ours), (b, theirs)) if s
                for f in r.reel.frames[s.number][:1])
    return track, out.astype(np.float32), n, from_ - stop, some


def _words(a: _Scene, b: _Scene, stop: int, start: int, length: float
           ) -> tuple[dict[int, bytes], list[tuple[int, mkv.Frame]]]:
    """The text subtitles of those seconds: (their tracks, the lines)."""
    tracks: dict[int, bytes] = {}
    out: list[tuple[int, mkv.Frame]] = []
    end, begin = a.reel.when(a.change), b.reel.when(b.change)
    for scene, ending in ((a, True), (b, False)):
        side = scene.reel.side
        for own, t in zip(side.film.head.tracks, fitted(side.film.head, side.fit).tracks,
                          strict=False):  # made tracks come last: they are no subtitles
            if t.kind != mkv.SUBTITLE or not t.codec.startswith("S_TEXT"):
                continue
            tracks.setdefault(t.number, t.raw)
            for f in scene.reel.frames[own.number]:
                if f.duration is None:
                    continue
                if ending and f.cluster >= stop and f.ms < end:
                    out.append((t.number, replace(f, ms=f.ms - stop, duration=round(
                        min(f.duration, end - f.ms)))))
                elif not ending and f.cluster < start and f.ms + f.duration > begin:
                    at = round(max(f.ms, begin))
                    out.append((t.number, replace(f, ms=round(at - start + length),
                                                  duration=f.ms + f.duration - at)))
    return tracks, out


def _small(raw: bytes, w: int, h: int, deep: int) -> np.ndarray:
    """A picture's brightness in blocks of 8, to compare with what comes out."""
    y = np.frombuffer(raw, "<u2" if deep == 2 else "u1", w * h).reshape(h, w)
    blocks = y[:h // 8 * 8, :w // 8 * 8].reshape(h // 8, 8, w // 8, 8)
    return np.asarray(blocks.mean((1, 3), np.float32) / (4 if deep == 2 else 1))


def _make(cfg: FFmpegCfg, out: Path, before: Side, after: Side, end: float, start: float,
          mode: str) -> dict[str, Any]:
    a_head, b_head = before.film.head, after.film.head
    ahead = mkv.next_start(b_head, after.index, start + RING + LOOK)
    enough = ahead[0] if ahead else float("inf")
    old = _Reel(cfg, before, end - 14_000, end + 8500)
    new = _Reel(cfg, after, start - 6000, enough + 1500)
    looks = []
    for reel, at in ((old, end), (new, start)):
        i, j = reel.at(at - LOOK), max(reel.at(at + LOOK), reel.at(at - LOOK) + 2)
        x = reel.small(i, min(j, len(reel.times)))
        times = [reel.when(i + k) for k in range(len(x))]
        looks.append(_Scene(reel, i, (_ending if reel is old else _opening)(x, times, at)))
    a, b = looks
    fades, shape, held = _plan(a, b, end, start, mode)
    half = len(shape) // 2
    change, begin = old.when(a.change), new.when(b.change)

    # where the originals stop and go on
    stop = _boundary(old, change - max(ROOM, half * old.frame + 100))
    ring = RING if fades else SHORT_RING
    place = mkv.next_start(b_head, after.index, begin + max(ring + 300, half * new.frame + 100))
    if place is None or place[0] > enough:
        raise JoinError("the next episode has no place to continue from")
    resume, seen = place
    k1 = old.at(min(f.ms for f in old.frames[old.video] if f.cluster >= stop))
    before_change, k2 = a.change - k1, new.at(seen)
    count = before_change + k2 - b.change
    length = round((change - stop) + (resume - begin))
    if before_change < 1 or k2 <= b.change or length > 60_000:
        raise JoinError("there is no good place to continue from")
    shown = [round(old.when(k1 + j) - stop) if j < before_change
             else round(new.when(b.change + j - before_change) - resume + length)
             for j in range(count)]

    v = {**before.film.info["video"]}
    v["width"], v["height"] = w, h = _size(before)
    deep = 2 if "10" in v["pix_fmt"] else 1
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="join-", dir=out.parent) as folder:
        work = Path(folder)
        # an extra track FansCut can't write, such as a commentary, is silent for the clip
        numbers = sorted(n for n, t in (_sources(after) | _sources(before)).items()
                         if makeable(t))
        hits: list[float | None] = []
        audio = [(n, *_sound(cfg, n, a, b, stop, resume, length, fades, hits)) for n in numbers]
        cmd = [cfg.binary, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", v["pix_fmt"],
               "-s", f"{w}x{h}", "-r", cards.rate(v["fps"]), "-i", "pipe:0"]
        for i, (_, track, samples, _, _, _) in enumerate(audio):
            (work / f"{i}.f32").write_bytes(samples.tobytes())
            cmd += ["-f", "f32le", "-ar", str(int(track.rate)), "-ac", str(track.channels),
                    "-i", str(work / f"{i}.f32")]
        cmd += ["-map", "0:v", *(x for i in range(len(audio)) for x in ("-map", f"{i + 1}:a")),
                *cards.picture(v, a_head.video.codec), "-preset", "medium", "-crf", "17",
                "-bf", "2", "-threads", "4", "-color_range", "tv",
                # the chapter mark is where the scenes change: players begin there
                "-force_key_frames", f"expr:eq(n,{before_change})", "-vf",
                # said about what goes in too, or ffmpeg converts it to what comes out
                "setparams=range=tv:color_primaries={}:color_trc={}:colorspace={}".format(
                    *cards.colours(v))]
        for i, (_, track, _, _, _, some) in enumerate(audio):
            cmd += sounds.arguments(track, i, some)
        cmd += ["-strict", "-2", "-f", "matroska", str(work / "made.mkv")]
        sent = _pictures(cmd, work, a, b, k1, k2, shape, (w, h, deep))
        if len(sent) != count:
            raise JoinError("pictures are missing from the clip")
        tracks, lines = _words(a, b, stop, resume, length)
        _mux(out, work / "made.mkv", a_head.video.number, shown, v["fps"],
             [(n, fitted_raw, packets, at, track) for (n, track, _, packets, at, _), fitted_raw in
              zip(audio, _raws(before, after, numbers), strict=True)], tracks, lines, length)
        _check(cfg, out, sent, audio, (w, h), fades and half > 0, before_change)
    return {"mode": BLEND if half else CUT, "stop": stop, "start": resume,
            "at": round(change - stop), "length": length, "end": round(change),
            "begin": round(begin), "held": held}


def _raws(before: Side, after: Side, numbers: list[int]) -> list[bytes]:
    """The joined file's description of each audio track."""
    found: dict[int, bytes] = {}
    for side in (before, after):
        for t in fitted(side.film.head, side.fit).tracks:
            if t.kind == mkv.AUDIO:
                found.setdefault(t.number, t.raw)
        own = {t.number: t for t in side.film.head.tracks}
        for n, k in side.fit.echoes.items():
            found.setdefault(n, renumbered(own[k], n).raw)
    return [found[n] for n in numbers]


def _pictures(cmd: list[str], work: Path, a: _Scene, b: _Scene, k1: int, k2: int,
              shape: np.ndarray, size: tuple[int, int, int]) -> list[np.ndarray]:
    """Send every picture of the clip to the encoder; what was sent, small."""
    w, h, deep = size
    kind, half = "<u2" if deep == 2 else "u1", len(shape) // 2
    lead = min(half, b.change)
    more = min(len(shape) - half, len(a.reel.times) - a.change) if len(shape) else 0
    count = a.change - k1 + k2 - b.change
    first = _Clean(a, k1, a.change - k1 + more, 0.8, True, work)
    second = None
    sent = []
    try:
        second = _Clean(b, b.change - lead, lead + k2 - b.change, 0.55, False, work)
        with _Pipe(cmd, work, write=True) as encoder:
            for j in range(count):
                k = j - (a.change - k1)
                weight = float(shape[k + half]) if -half <= k < len(shape) - half \
                    else float(k < 0)
                old = first.take() if weight > 0.001 else (None, None)
                new = second.take() if k >= -lead else (None, None)
                if weight >= 0.999 and old[0] is not None:
                    picture = old[0]
                elif weight <= 0.001 and new[0] is not None:
                    picture = new[0]
                else:
                    x = np.zeros(w * h * 3 // 2, np.float32)
                    if weight > 0.001:
                        x += (weight if weight < 0.999 else 1) * first.whole(*old)
                    if weight < 0.999:
                        if k < -lead:  # the file begins here: its first picture, held
                            new = None, second.good()
                        x += (1 - weight if weight > 0.001 else 1) * second.whole(*new)
                    picture = np.clip(x + 0.5, 16 * deep ** 2, 240 * deep ** 2).astype(
                        kind).tobytes()
                encoder.write(picture)
                sent.append(_small(picture, w, h, deep))
            encoder.finish()
    finally:
        first.close()
        if second:
            second.close()
    return sent


def _mux(out: Path, made: Path, video: int, times: list[int], fps: float,
         audio: list[tuple[int, bytes, int, float, mkv.Track]], words: dict[int, bytes],
         lines: list[tuple[int, mkv.Frame]], length: int) -> None:
    """The clip with the films' own track numbers, every picture at its own time, and only
    the audio packets that play."""
    head = mkv.read_head(str(made))
    found = mkv.read_frames(head, mkv.read_index(head), 0, float("inf"), set())
    pictures = found.pop(head.video.number)
    places = [round(f.ms * fps / 1000) for f in pictures]
    if sorted(places) != list(range(len(times))):
        raise JoinError("pictures are missing from the clip")
    order = sorted(times)
    todo = [(float(order[i]), video, replace(f, ms=times[p]))
            for i, (f, p) in enumerate(zip(pictures, places, strict=True))]
    own = [t for t in head.tracks if t.kind == mkv.AUDIO]
    for t, (n, _, count, at, track) in zip(own, audio, strict=True):
        packets = found[t.number][SKIP:SKIP + count]
        if len(packets) < count:
            raise JoinError("sound is missing from the clip")
        each = sounds.CODECS[track.codec].packet * 1000 / track.rate
        todo += [(at + k * each, n, replace(f, ms=round(at + k * each), key=True, duration=None))
                 for k, f in enumerate(packets)]
    todo += [(float(f.ms), n, f) for n, f in lines]
    todo.sort(key=lambda x: x[0])
    tracks = {video: renumbered(head.video, video).raw, **{n: raw for n, raw, *_ in audio},
              **words}
    part = made.with_name("clip.mkv")
    mkv.write(str(part), [tracks[n] for n in sorted(tracks)], video,
              [(n, f) for _, n, f in todo], length)
    part.replace(out)


def _check(cfg: FFmpegCfg, out: Path, sent: list[np.ndarray],
           audio: list[tuple[int, mkv.Track, np.ndarray, int, float, bytes]],
           size: tuple[int, int], fades: bool, change: int) -> None:
    """Read the clip back: is it what was meant?"""
    w, h = size
    high, wide = sent[0].shape
    raw = ffmpeg.run_capture(
        [cfg.binary, "-nostdin", "-v", "error", "-xerror", "-i", str(out), "-map", "0:v",
         "-fps_mode", "passthrough", "-vf", "extractplanes=y,"
         f"crop={w // 8 * 8}:{h // 8 * 8}:0:0,scale={wide}:{high}:flags=area"
         ":in_range=full:out_range=full,format=gray",
         "-f", "rawvideo", "-"])
    got: np.ndarray = np.frombuffer(raw, np.uint8)
    if len(got) != len(sent) * wide * high:
        raise JoinError("pictures are missing from the clip")
    got = got.reshape(-1, high, wide).astype(np.float32)
    off = np.abs(got - np.stack(sent)).mean((1, 2))
    if off.max() > 3:
        raise JoinError("its pictures came out wrong")
    if fades:
        run = longest = 0
        for x in sent[max(0, change - 36):change + 36]:
            run = run + 1 if x.std() < FLAT else 0
            longest = max(longest, run)
        if longest > 5:
            raise JoinError("a plain picture is left between the scenes")
    head = mkv.read_head(str(out))
    found = mkv.read_frames(head, mkv.read_index(head), 0, float("inf"), {head.video.number})
    for n, track, samples, count, _, _ in audio:
        codec = sounds.CODECS[track.codec]
        lead = SKIP * codec.packet - codec.delay
        want = samples[lead + codec.packet:lead + count * codec.packet]
        x, each = sounds.decode(cfg.binary, track, found[n])
        x = x[codec.packet:]
        if each != codec.packet or len(x) != len(want):
            raise JoinError("sound is missing from the clip")
        loud = float((want ** 2).mean()) if len(want) else 0
        if loud > 1e-7:
            alike = float((x * want).mean() / np.sqrt(loud * (x ** 2).mean() + 1e-12))
            if alike < 0.9:
                raise JoinError("its sound came out wrong")


def make(cfg: FFmpegCfg, out: Path, before: Side, after: Side, end: float | None, start: float,
         mode: str) -> dict[str, Any]:
    """Make the clip and say what it is: {mode, stop, start, at, length, end, begin, why}.

    `end` and `start` are where the stories end and begin (ms; None = at the file's end).
    `stop` and `start` in the answer are the clusters where the first file ends and the second
    goes on, `at` when the scenes change in the clip. What can't be blended is cut, and what
    can't be cut stays "straight", without a clip; `why` then says so.

    The answer is kept next to the clip, so that asking again costs nothing; but not one
    that a drive or a program was to blame for, which is tried again the next time."""
    note = out.with_suffix(".json")
    if note.is_file():
        with contextlib.suppress(ValueError, OSError):
            known: dict[str, Any] = json.loads(note.read_text("utf-8"))
            if known["mode"] == STRAIGHT or out.is_file():
                return known
    why, passing = "", False
    what = unmade([before.film, after.film], [before.fit, after.fit], extras=False)
    made: dict[str, Any] | None = None
    if what:
        why = f"New pictures and sound can't match {what} yet, so one just follows the other."
    else:
        until = before.film.head.duration if end is None else end
        for kind in dict.fromkeys((mode, CUT)):
            try:
                made = _make(cfg, out, before, after, until, start, kind)
                break
            except (JoinError, FFmpegError, ValueError, OSError, mkv.MkvError) as exc:
                log.warning("no %s into %s: %s", kind, after.film.title, exc)
                why = why or str(exc)
                passing = passing or isinstance(exc, FFmpegError | OSError)
        if made is None:
            why = f"No join could be made here ({why}), so one just follows the other."
        elif why:
            why = f"It is a cut because it could not be blended: {why}."
    made = {**(made or {"mode": STRAIGHT}), "why": why}
    if not passing:
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(json.dumps(made), "utf-8")
    return made
