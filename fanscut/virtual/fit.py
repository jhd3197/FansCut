"""Make a film match the others without touching its file.

Two things in the joined file's own bytes can say something else than the film does:

- the picture size. A film stored with black bars (1920x1080) matches one stored without
  them (1920x816) once its video header says to show only the middle. The frames stay as
  they are; every decoder cuts them, as it already does for the 8 spare lines of 1080p.
- track numbers. Spanish audio on track 2 plays as track 3 where the others have it there,
  and a film without Spanish audio plays its own language on that track.

A film whose sound is in another format plays a track made from it, out of a file beside it.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace

from .. import procs
from .mkv import (
    AVC,
    BLOCK,
    BLOCK_GROUP,
    CLUSTER,
    GAP_MS,
    HEVC,
    SIMPLE_BLOCK,
    VIDEO,
    Blocks,
    Head,
    Index,
    MkvError,
    Part,
    Reader,
    Sound,
    Track,
    children,
    elem,
    master,
    num,
    param_sets,
    uint,
)

SAMPLES = 48  # moments looked at for black bars: scenes in another shape must not be missed
Trim = tuple[int, int, int, int]  # pixels hidden on the left, right, top and bottom


@dataclass(frozen=True)
class Made:
    """A track to be made for a film from one of its own."""

    source: int  # its own track number
    track: Track  # what to make, as the film that has it describes it, under the new number


@dataclass
class Fit:
    """How a film is changed on the way out. Empty = not at all."""

    trim: Trim | None = None
    moves: dict[int, int] = field(default_factory=dict)  # its track number -> the joined one's
    echoes: dict[int, int] = field(default_factory=dict)  # a track it lacks -> its own to play
    made: dict[int, Made] = field(default_factory=dict)  # a track it lacks -> how to make it

    @property
    def scan(self) -> set[int]:
        """The tracks whose every block must be known."""
        return {*self.moves, *self.echoes.values()}


# -- the picture size in a video header ------------------------------------------------------
class _Bits:
    def __init__(self, data: bytes):
        self.s, self.p = "".join(f"{b:08b}" for b in data), 0

    def u(self, n: int) -> int:
        self.p += n
        if self.p > len(self.s):
            raise MkvError("its video header is not one FansCut can read")
        return int(self.s[self.p - n:self.p] or "0", 2)

    def ue(self) -> int:
        zeros = 0
        while not self.u(1):
            zeros += 1
        return (1 << zeros) - 1 + self.u(zeros)

    def se(self) -> int:
        v = self.ue()
        return (v + 1) // 2 if v & 1 else -(v // 2)


def _ue(v: int) -> str:
    b = f"{v + 1:b}"
    return "0" * (len(b) - 1) + b


def _plain(nal: bytes) -> bytes:
    return re.sub(rb"\x00\x00\x03", b"\x00\x00", nal)


def _escaped(data: bytes) -> bytes:
    out, zeros = bytearray(), 0
    for b in data:
        if zeros >= 2 and b <= 3:
            out.append(3)
            zeros = 0
        out.append(b)
        zeros = zeros + 1 if b == 0 else 0
    return bytes(out)


def _to_window_avc(b: _Bits) -> tuple[int, int]:
    """Read an H.264 SPS up to its cropping flag; (pixels per step across, down)."""
    profile, chroma = b.u(8), 1
    b.u(16)
    b.ue()
    if profile in (100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135):
        chroma = b.ue()
        if chroma == 3:
            b.u(1)
        b.ue()
        b.ue()
        b.u(1)
        if b.u(1):
            for i in range(12 if chroma == 3 else 8):
                last = scale = 8
                for _ in range((16 if i < 6 else 64) if b.u(1) else 0):
                    if scale:
                        scale = (last + b.se()) % 256
                    last = scale or last
    b.ue()
    order = b.ue()
    if order == 0:
        b.ue()
    elif order == 1:
        b.u(1)
        b.se()
        b.se()
        for _ in range(b.ue()):
            b.se()
    b.ue()
    b.u(1)
    b.ue()
    b.ue()
    whole = b.u(1)  # whole frames only, not fields
    if not whole:
        b.u(1)
    b.u(1)
    return 2 if chroma in (1, 2) else 1, (2 if chroma == 1 else 1) * (2 - whole)


def _to_window_hevc(b: _Bits) -> tuple[int, int]:
    """Read an HEVC SPS up to its conformance window flag; (pixels per step across, down)."""
    b.u(4)
    layers = b.u(3)
    b.u(1 + 88 + 8)
    flags = [(b.u(1), b.u(1)) for _ in range(layers)]
    if layers:
        b.u(2 * (8 - layers))
    for profile, level in flags:
        b.u(88 * profile + 8 * level)
    b.ue()
    chroma = b.ue()
    if chroma == 3:
        b.u(1)
    b.ue()
    b.ue()
    return 2 if chroma in (1, 2) else 1, 2 if chroma == 1 else 1


def _trim_sps(codec: str, nal: bytes, trim: Trim) -> bytes:
    lead = 1 if codec == AVC else 2
    b = _Bits(_plain(nal[lead:]))
    across, down = (_to_window_avc if codec == AVC else _to_window_hevc)(b)
    start = b.p
    old = [b.ue() for _ in range(4)] if b.u(1) else [0] * 4
    if any(px % step for px, step in zip(trim, (across, across, down, down), strict=True)):
        raise MkvError("its picture can't be trimmed to that size")
    new = [o + px // step for o, px, step in zip(old, trim, (across, across, down, down),
                                                 strict=True)]
    rest = b.s[b.p:].rstrip("0")  # ends with the stop bit
    s = b.s[:start] + "1" + "".join(map(_ue, new)) + rest
    s += "0" * (-len(s) % 8)
    return nal[:lead] + _escaped(int(s, 2).to_bytes(len(s) // 8, "big"))


def hidden(t: Track) -> Trim | None:
    """What an H.264 film's own header already hides of the picture as it is stored: whole
    blocks of 16 pixels. None = it can't be read."""
    if t.codec != AVC:
        return None
    try:
        b = _Bits(_plain(t.private[9:8 + num(t.private[6:8])]))
        across, down = _to_window_avc(b)
        left, right, top, bottom = [b.ue() for _ in range(4)] if b.u(1) else [0] * 4
    except (IndexError, MkvError):
        return None
    return left * across, right * across, top * down, bottom * down


def trim_private(codec: str, private: bytes, trim: Trim) -> bytes:
    """The film's video header (avcC or hvcC), saying to show less of the picture."""
    out = bytearray()

    def copy(p: int, count: int, sps: bool) -> int:
        for _ in range(count):
            n = num(private[p:p + 2])
            nal = private[p + 2:p + 2 + n]
            if sps:
                nal = _trim_sps(codec, nal, trim)
            out.extend(len(nal).to_bytes(2, "big") + nal)
            p += 2 + n
        return p
    try:
        if codec == AVC:
            out += private[:6]
            p = copy(6, private[5] & 31, True)
        elif codec == HEVC:
            out += private[:23]
            p = 23
            for _ in range(private[22]):
                out += private[p:p + 3]
                p = copy(p + 3, num(private[p + 1:p + 3]), private[p] & 63 == 33)
        else:
            raise MkvError(f"{codec} video cannot be trimmed")
    except IndexError as exc:
        raise MkvError("its video header is not one FansCut can read") from exc
    return bytes(out) + private[p:]


def _square_sps(nal: bytes) -> bytes:
    """An H.264 SPS that says "1:1" where it said nothing about the shape of its pixels."""
    b = _Bits(_plain(nal[1:]))
    _to_window_avc(b)
    if b.u(1):
        for _ in range(4):
            b.ue()
    start, square = b.p, "1" + f"{1:08b}"
    if not b.u(1):  # says nothing about how to show it: now that, and no to the other eight
        said = "1" + square + "0" * 8
    elif not b.u(1):
        said = "1" + square
    else:
        shape = b.u(8)
        sides = (b.u(16), b.u(16)) if shape == 255 else (1, 1)
        if shape and (shape != 255 or (all(sides) and sides[0] != sides[1])):
            return nal
        said = "1" + square
    s = b.s[:start] + said + b.s[b.p:].rstrip("0")
    s += "0" * (-len(s) % 8)
    return nal[:1] + _escaped(int(s, 2).to_bytes(len(s) // 8, "big"))


def _square(t: Track) -> Track:
    private = t.private
    try:
        out, p = bytearray(private[:6]), 6
        for _ in range(private[5] & 31):
            n = num(private[p:p + 2])
            nal = _square_sps(private[p + 2:p + 2 + n])
            out += len(nal).to_bytes(2, "big") + nal
            p += 2 + n
    except (IndexError, MkvError):  # it plays as it is, as before
        return t
    new = bytes(out) + private[p:]
    return t if new == private else replace(t, private=new, raw=master(0xAE, b"".join(
        master(i, new) if i == 0x63A2 else whole
        for i, _, whole in children(next(d for _, d, _ in children(t.raw))))))


def alike(parts: list[Part]) -> list[Part]:
    """Parts that say "square pixels" in the same words, when their video headers differ.

    Players take "1:1" and nothing at all for the same shape. A decoder does not: it starts
    anew where one follows the other, and Plex's conversion on a graphics card ends there."""
    if len({p.head.video.private for p in parts}) < 2:
        return parts
    out = []
    for p in parts:
        old = p.head.video
        new = _square(old) if old.codec == AVC else old
        if new is not old:
            p = replace(p, trimmed=True, head=replace(p.head, tracks=[
                new if t is old else t for t in p.head.tracks]))
        out.append(p)
    return out


# -- the track list ----------------------------------------------------------------------------
def _trimmed(t: Track, trim: Trim) -> Track:
    private = trim_private(t.codec, t.private, trim)
    raw = b""
    for i, data, whole in children(next(d for _, d, _ in children(t.raw))):
        if i == 0x63A2:
            whole = master(i, private)
        elif i == 0xE0:
            v = {j: num(d) for j, d, _ in children(data)}
            wide, high = v.get(0xB0, 0), v.get(0xBA, 0)
            to = {0xB0: wide - trim[0] - trim[1], 0xBA: high - trim[2] - trim[3]}
            if 0x54B0 in v and wide:  # the size to show it at shrinks with it
                to[0x54B0] = round(v[0x54B0] * to[0xB0] / wide)
            if 0x54BA in v and high:
                to[0x54BA] = round(v[0x54BA] * to[0xBA] / high)
            whole = master(i, b"".join(
                uint(j, to[j]) if j in to else w for j, _, w in children(data)
                if j not in (0x54AA, 0x54BB, 0x54CC, 0x54DD)))  # a crop of its own
        raw += whole
    return replace(t, private=private, raw=master(0xAE, raw))


def renumbered(t: Track, number: int) -> Track:
    raw = b"".join(uint(i, number) if i == 0xD7 else whole for i, _, whole in children(
        next(d for _, d, _ in children(t.raw))))
    return replace(t, number=number, raw=master(0xAE, raw))


def described(like: Track, number: int, lang: str) -> Track:
    """A track to be made like this one: without its name and delay, which are about how
    that one was made."""
    raw = b"".join(whole for i, _, whole in children(
        next(d for _, d, _ in children(renumbered(like, number).raw)))
        if i not in (0x536E, 0x22B59C, 0x22B59D, 0x56AA))
    return replace(like, number=number, language=lang, raw=master(
        0xAE, raw + master(0x22B59C, lang.encode())))


def fitted(head: Head, fit: Fit) -> Head:
    """The film's track list as the joined file shows it."""
    tracks = []
    for t in head.tracks:
        if t.kind == VIDEO and fit.trim and t is head.video:
            t = _trimmed(t, fit.trim)
        if t.number in fit.moves:
            t = renumbered(t, fit.moves[t.number])
        tracks.append(t)
    return replace(head, tracks=[*tracks, *(m.track for m in fit.made.values())])


def part(head: Head, index: Index, fit: Fit, blocks: dict[int, Blocks],
         stop: float | None = None, chapter: str = "", start: int = 0, gap: int = GAP_MS,
         mark: int = 0, sounds: dict[int, Sound] | None = None) -> Part:
    """A film as it goes into the joined file. `blocks`: of the tracks in `fit.scan`,
    `sounds`: of those in `fit.made`."""
    return Part(fitted(head, fit), index, stop, chapter, fit.trim is not None,
                {new: blocks[old].places for old, new in fit.moves.items()},
                {new: (own, blocks[own].sizes) for new, own in fit.echoes.items()}, start, gap,
                mark, sounds or {})


# -- black bars ---------------------------------------------------------------------------------
def _keyframe(r: Reader, head: Head, cue: tuple[int, int, int, int | None], codec: str,
              width: int) -> bytes:
    """The keyframe a cue points at, as a raw video stream; b"" when it isn't there."""
    at = head.start + cue[2]
    i, n, q = elem(r.at(at, 16), 0)
    if i != CLUSTER or n is None:
        return b""
    p, end = at + q + (cue[3] or 0), at + q + n
    for _ in range(400):  # without the block's place in the cue: walk to it
        if p >= end:
            return b""
        i, n, q = elem(b := r.at(p, 64), 0)
        if n is None:
            return b""
        if i == BLOCK_GROUP:
            p, (i, n, q) = p + q, elem(b, q)
        if i in (SIMPLE_BLOCK, BLOCK) and n and b[q] & 127 == head.video.number:
            data, out, k = r.at(p + q + 4, n - 4), bytearray(), 0
            while k + width < len(data):
                size = num(data[k:k + width])
                out += b"\x00\x00\x00\x01" + data[k + width:k + width + size]
                k += width + size
            return bytes(out)
        p += q + (n or 0)
    return b""


def _lit(ffmpeg: str, before: list[str], source: str, data: bytes | None = None
         ) -> list[tuple[int, int, int, int]]:
    """What isn't black in each frame ffmpeg reads: (left, right, top, bottom)."""
    r = procs.run(
        [ffmpeg, *([] if data else ["-nostdin"]), "-hide_banner", *before, "-i", source,
         "-map", "0:v:0", "-fps_mode", "passthrough",
         "-vf", "cropdetect=limit=0.094:round=2:skip=0:reset=1", "-f", "null", "-"],
        timeout=180, input=data)
    return [(int(m[1]), int(m[2]), int(m[3]), int(m[4])) for m in re.finditer(
        r"x1:(-?\d+) x2:(-?\d+) y1:(-?\d+) y2:(-?\d+)", r.stderr.decode(errors="replace"))]


def picture_area(ffmpeg: str, head: Head) -> tuple[int, int, int, int] | None:
    """(x, y, width, height) of what is ever lit, over moments all through the film.

    The keyframes are read straight from the file and go through one ffmpeg: opening a film
    on a hard disk for every one of them takes ten times as long."""
    video = head.video
    cues = [c for c in head.cues if c[1] == video.number]
    seen: list[tuple[int, int, int, int]] = []
    if cues and video.codec in (AVC, HEVC) and not video.encodings:
        nals, width = param_sets(video.codec, video.private)
        with Reader(head.path) as r, ThreadPoolExecutor(6) as ex:
            wanted = sorted({len(cues) * (2 * i + 1) // (2 * SAMPLES) for i in range(SAMPLES)})
            frames = list(ex.map(
                lambda i: _keyframe(r, head, cues[i], video.codec, width), wanted))
        sets, k = bytearray(), 0
        while k < len(nals):
            n = num(nals[k:k + width])
            sets += b"\x00\x00\x00\x01" + nals[k + width:k + width + n]
            k += width + n
        if all(frames):
            seen = _lit(ffmpeg, ["-f", "h264" if video.codec == AVC else "hevc"], "-",
                        b"".join(bytes(sets) + f for f in frames))
    if len(seen) < min(len(cues), SAMPLES) / 2 or not seen:
        return lit_area(ffmpeg, head.path, head.duration / 1000)
    return _around(seen)


def lit_area(ffmpeg: str, path: str, seconds: float) -> tuple[int, int, int, int] | None:
    """The same for a file of any kind: ffmpeg opens it for every moment."""
    with ThreadPoolExecutor(4) as ex:
        return _around([b for bs in ex.map(lambda i: _lit(ffmpeg, [
            "-skip_frame", "nokey", "-noaccurate_seek", "-ss",
            f"{seconds * (i + 0.5) / SAMPLES:.2f}", "-t", "1"], path), range(SAMPLES))
            for b in bs])


def _around(seen: list[tuple[int, int, int, int]]) -> tuple[int, int, int, int] | None:
    """The (x, y, width, height) that holds all of these."""
    seen = [b for b in seen if b[1] > b[0] and b[3] > b[2]]  # an all-black frame says nothing
    if not seen:
        return None
    x, y = min(b[0] for b in seen), min(b[2] for b in seen)
    return x, y, max(b[1] for b in seen) + 1 - x, max(b[3] for b in seen) + 1 - y
