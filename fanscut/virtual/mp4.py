"""Let MP4 films be joined: each reads as the MKV it could have been.

`File` opens an MP4 and gives the bytes of an MKV with the same frames: a header and an
index made from the MP4's own tables, then clusters whose frames are read from the film when
they are asked for. Nothing is written anywhere, and the same film always gives the same
bytes, so everything in `mkv.py` works on it.

Times are the ones ffmpeg gives the film, because joins and credits are found with ffmpeg.
"""

from __future__ import annotations

import bisect
import io
import os
import struct
import zlib
from array import array
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, BinaryIO

import numpy as np

from .ebml import (
    AUDIO,
    AVC,
    DOLBY,
    HEVC,
    MAPPING,
    SUBTITLE,
    VIDEO,
    Blocks,
    MkvError,
    header,
    master,
    num,
    size,
    uint,
)

LONGEST = 1000  # ms in a cluster: where a film can stop, and how far apart its indexes are
SHORTEST = 200  # ms: in a film of keyframes only, a cluster still holds more than one
FILLER = 5000  # ms without a picture after which the sound gets clusters of its own
HIDDEN = 250  # ms of pictures from before the beginning that a film may have
NEAR = 1 << 17  # bytes: frames this close together are read in one go
CLUSTER_LEAD, BLOCK_LEAD = 18, 9  # bytes in front of a cluster's blocks, and of a frame
TEXT_MORE = 20  # bytes around a line of subtitles
DAMAGED = "the file is damaged or incomplete"
RATES = (96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000,
         7350)
MODES = (2, 1, 2, 3, 3, 4, 4, 5)  # channels in each of AC3's
FIRST = {b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide", b"pnot"}
VIDEOS = {b"avc1": AVC, b"avc3": AVC, b"dva1": AVC, b"dvav": AVC, b"hvc1": HEVC, b"hev1": HEVC,
          b"dvh1": HEVC, b"dvhe": HEVC, b"mp4v": "V_MPEG4/ISO/ASP", b"av01": "V_AV1",
          b"vp09": "V_VP9"}


# -- boxes --------------------------------------------------------------------------------
def is_mp4(first: bytes) -> bool:
    """Do these first 8 bytes of a file start an MP4?"""
    return first[4:8] in FIRST


def _boxes(b: bytes) -> Iterator[tuple[bytes, bytes]]:
    p = 0
    while p + 8 <= len(b):
        n, kind, q = num(b[p:p + 4]), b[p + 4:p + 8], p + 8
        if n == 1:
            n, q = num(b[p + 8:p + 16]), p + 16
        elif not n:
            n = len(b) - p
        if n < q - p or p + n > len(b):
            raise MkvError(DAMAGED)
        yield kind, b[q:p + n]
        p += n


def _box(b: bytes | None, *path: bytes) -> bytes | None:
    """The first box at this path."""
    for kind in path:
        b = None if b is None else next((d for k, d in _boxes(b) if k == kind), None)
    return b


def _need(b: bytes, *path: bytes) -> bytes:
    found = _box(b, *path)
    if found is None:
        raise MkvError(DAMAGED)
    return found


def _rows(b: bytes, kind: str, columns: int = 1, at: int = 4) -> np.ndarray:
    """A table: how many rows it has is at `at`."""
    n = num(b[at:at + 4])
    return np.frombuffer(b, kind, n * columns, at + 4).reshape(n, columns).astype(np.int64)


def _moov(f: BinaryIO, end: int) -> bytes:
    """The box that says where everything is. It can be behind the film itself."""
    p = 0
    while p + 8 <= end:
        f.seek(p)
        h = f.read(16)
        n, q = num(h[:4]), 8
        if n == 1:
            n, q = num(h[8:16]), 16
        elif not n:
            n = end - p
        if n < q:
            break
        if h[4:8] == b"moof":
            raise MkvError("it is an MP4 in pieces, as made for streaming")
        if h[4:8] == b"moov":
            f.seek(p + q)
            data = bytearray()
            while len(data) < n - q and (more := f.read(n - q - len(data))):
                data += more
            if len(data) < n - q:
                break
            return bytes(data)
        p += n
    raise MkvError(DAMAGED)


# -- tracks --------------------------------------------------------------------------------
def _esds(b: bytes) -> tuple[int, bytes]:
    """(what an `mp4a` track really is, its settings)."""
    p, kind, private = 4, 0, b""
    while p < len(b):
        tag, p, n = b[p], p + 1, 0
        while True:
            n, p = n << 7 | b[p] & 127, p + 1
            if not b[p - 1] & 128:
                break
        if tag == 3:  # what follows is inside it
            flags, p = b[p + 2], p + 3
            p += 2 * bool(flags & 128) + 2 * bool(flags & 32)
            if flags & 64:
                p += 1 + b[p]
        elif tag == 4:
            kind, p = b[p], p + 13
        elif tag == 5:
            private = b[p:p + n]
            break
        else:
            p += n
    return kind, private


def _bits(b: bytes) -> Any:
    whole, n = num(b), len(b) * 8

    def at(first: int, count: int) -> int:
        return whole >> (n - first - count) & ((1 << count) - 1) if first + count <= n else 0
    return at


def _sound(kind: bytes, entry: bytes) -> tuple[str, bytes, int, float]:
    """(codec, settings, channels, rate) of an audio track."""
    version, channels, rate = num(entry[8:10]), num(entry[16:18]), num(entry[24:26])
    if version == 2:
        rate, channels = int(struct.unpack(">d", entry[32:40])[0]), num(entry[40:44])
    more = entry[28 + {1: 16, 2: 36}.get(version, 0):]
    esds = _box(more, b"esds") or _box(more, b"wave", b"esds")
    if kind == b"mp4a" and esds is not None:
        what, private = _esds(esds)
        if what in (0x40, 0x66, 0x67, 0x68) and len(private) > 1:
            at = _bits(private)
            if at(5, 4) < len(RATES) and 0 < at(9, 4) < 8:
                return "A_AAC", private, at(9, 4) + (at(9, 4) == 7), RATES[at(5, 4)]
        kind = {0x69: b".mp3", 0x6B: b".mp3", 0xA5: b"ac-3", 0xA6: b"ec-3", 0xA9: b"dtsc"
                }.get(what, kind)
    if kind == b"ac-3":
        if (d := _box(more, b"dac3")) is not None:
            at = _bits(d)
            channels = MODES[at(10, 3)] + at(13, 1)
        return "A_AC3", b"", channels, rate
    if kind == b"ec-3":
        if (d := _box(more, b"dec3")) is not None:
            at = _bits(d)  # a second stream next to it has the rest of 7.1
            channels = 8 if at(35, 4) else MODES[at(28, 3)] + at(31, 1)
        return "A_EAC3", b"", channels, rate
    if kind in (b"dtsc", b"dtsh", b"dtsl", b"dtse"):
        return "A_DTS", b"", channels, rate
    if kind in (b".mp3", b"mp3 "):
        return "A_MPEG/L3", b"", channels, rate
    raise MkvError(f"it is an MP4 with {_word(kind)} sound, which FansCut can't read yet")


def _word(kind: bytes) -> str:
    return kind.decode("latin-1").strip()


def _colour(more: bytes) -> bytes:
    """What a picture's colours mean, as an MKV says it."""
    out = b""
    colr = _box(more, b"colr")
    if colr is not None and colr[:4] in (b"nclx", b"nclc"):
        out += (uint(0x55BB, num(colr[4:6])) + uint(0x55BA, num(colr[6:8]))
                + uint(0x55B1, num(colr[8:10])))
        if colr[:4] == b"nclx" and len(colr) > 10:
            out += uint(0x55B9, 2 if colr[10] & 128 else 1)
    if (light := _box(more, b"clli")) is not None:
        out += uint(0x55BC, num(light[:2])) + uint(0x55BD, num(light[2:4]))
    if (screen := _box(more, b"mdcv")) is not None:
        *points, most, least = struct.unpack(">8H2I", screen[:24])
        # there it is green, blue, red and white; here red comes first
        values = [x / 50000 for x in points[4:6] + points[:4] + points[6:]]
        out += master(0x55D0, b"".join(
            master(0x55D1 + k, struct.pack(">d", x))
            for k, x in enumerate([*values, most / 10000, least / 10000])))
    return master(0x55B0, out) if out else b""


def _picture(kind: bytes, entry: bytes, matrix: bytes) -> tuple[bytes, bytes, bytes]:
    """(codec, settings, everything else) that an MKV says about a video track."""
    codec, more = VIDEOS.get(kind, f"V_{_word(kind)}"), entry[78:]
    private = _box(more, b"avcC" if codec == AVC else b"hvcC")
    if codec in (AVC, HEVC) and private is None:
        raise MkvError(DAMAGED)
    across, turned = struct.unpack(">2i", matrix[:8])
    if across < 0 or turned:
        raise MkvError("it is an MP4 whose picture is stored turned")
    wide, high = num(entry[24:26]), num(entry[26:28])
    shape = uint(0xB0, wide) + uint(0xBA, high)
    if (pixel := _box(more, b"pasp")) is not None:
        x, y = num(pixel[:4]), num(pixel[4:8])
        if x and y and x != y:
            shape += uint(0x54B0, round(wide * x / y)) + uint(0x54BA, high)
    dolby = b"".join(
        master(MAPPING, master(0x41A4, b"Dolby Vision configuration") + master(0x41E7, k)
               + master(0x41ED, d)) for k, d in _boxes(more) if k in DOLBY)
    return codec.encode(), private or b"", master(0xE0, shape + _colour(more)) + dolby


# -- where the frames are --------------------------------------------------------------------
@dataclass
class Track:
    number: int
    kind: int
    raw: bytes  # as an MKV describes it
    ms: np.ndarray  # when each frame is shown
    at: np.ndarray  # where it is in the film
    sizes: np.ndarray
    keys: np.ndarray
    lasts: np.ndarray  # ms


def _later(trak: bytes, scale: int, movie: int) -> tuple[int, float]:
    """(how much later a track plays than its own clock says, how much of it plays), by that
    clock: its edit list."""
    b = _box(trak, b"edts", b"elst")
    late, begin, shown = 0, -1, 0
    for k in range(num(b[4:8]) if b else 0):
        assert b is not None
        length, at = struct.unpack_from(">Qq", b, 8 + 20 * k) if b[0] == 1 \
            else struct.unpack_from(">Ii", b, 8 + 12 * k)
        if at >= 0 and begin >= 0:
            raise MkvError("it is an MP4 with cuts inside it")
        if at >= 0:
            begin, shown = at, length
        elif begin < 0:
            late += length
    return round(late * scale / movie) - max(begin, 0), shown * scale / movie or float("inf")


def _frames(trak: bytes, kind: int, movie: int, end: int
            ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, float]:
    """(when, where, size, is it a keyframe, for how long) of each frame, and how many ms
    one usually lasts (0 = that differs)."""
    scale = num(_mdhd(trak)[0])
    table = _need(trak, b"mdia", b"minf", b"stbl")
    b = _need(table, b"stsz")
    n = num(b[8:12])
    sizes = np.full(n, num(b[4:8]), np.int64) if num(b[4:8]) else _rows(b, ">u4", 1, 8)[:, 0]
    times = _rows(_need(table, b"stts"), ">u4", 2)
    lasts = np.repeat(times[:, 1], times[:, 0])[:n]
    if len(lasts) < n or not n:
        raise MkvError(DAMAGED)
    when = np.cumsum(lasts) - lasts
    if (order := _box(table, b"ctts")) is not None:
        rows = _rows(order, ">i4", 2)
        more = np.repeat(rows[:, 1], rows[:, 0])[:n]
        when[:len(more)] += more
    later, shown = _later(trak, scale, movie)
    if when.max() - when.min() > shown + scale:
        raise MkvError("it is an MP4 with cuts inside it")
    when += later

    wide = _box(table, b"co64")
    chunks = (_rows(_need(table, b"stco"), ">u4") if wide is None else _rows(wide, ">u8"))[:, 0]
    runs = _rows(_need(table, b"stsc"), ">u4", 3)
    held = np.repeat(runs[:, 1], np.diff(runs[:, 0] - 1, append=len(chunks)))
    if held.sum() < n:
        raise MkvError(DAMAGED)
    if len(set(runs[:, 2].tolist())) > 1:
        raise MkvError("it is an MP4 that changes format inside")
    chunk = np.repeat(np.arange(len(chunks)), held)[:n]
    before = np.append(np.cumsum(sizes) - sizes, 0)
    at = chunks[chunk] + before[:n] - before[np.minimum(np.cumsum(held) - held, n)[chunk]]
    if (at + sizes).max() > end:
        raise MkvError(DAMAGED)

    keys = np.ones(n, bool)
    if kind == VIDEO and (marked := _box(table, b"stss")) is not None:
        keys[:] = False
        keys[_rows(marked, ">u4")[:, 0] - 1] = True
    alike = abs(lasts - np.median(lasts)) <= max(1, scale / 1000)
    return ((when * 2000 + scale) // (2 * scale), at, sizes, keys,
            (lasts * 2000 + scale) // (2 * scale),
            float(lasts[alike].mean()) * 1000 / scale if alike.mean() > 0.95 else 0)


def _mdhd(trak: bytes) -> tuple[bytes, str]:
    """(its clock's ticks a second, its language)."""
    b = _need(trak, b"mdia", b"mdhd")
    p = 20 if b[0] == 1 else 12
    code = num(b[p + (12 if b[0] == 1 else 8):][:2])
    letters = "".join(chr(0x60 + (code >> k & 31)) for k in (10, 5, 0))
    return b[p:p + 4], letters if 0x400 <= code < 0x7FFF and letters.isalpha() else "und"


def _name(trak: bytes) -> str:
    """A name someone gave the track, not one that its program did."""
    said = (_box(trak, b"udta", b"name") or b"").strip(b"\0")
    return said.decode("utf-8", "replace")


def _track(trak: bytes, number: int, movie: int, end: int, mark: int) -> Track | None:
    """A track as an MKV has it. None = nothing a player needs, such as chapter names."""
    kind = {b"vide": VIDEO, b"soun": AUDIO, b"sbtl": SUBTITLE, b"text": SUBTITLE,
            b"subt": SUBTITLE}.get(_need(trak, b"mdia", b"hdlr")[8:12])
    table = _need(trak, b"mdia", b"minf", b"stbl")
    first = next(_boxes(_need(table, b"stsd")[8:]), None)
    if kind is None or first is None or kind == SUBTITLE and first[0] != b"tx3g":
        return None
    what, entry = first
    if what in (b"encv", b"enca", b"drms", b"drmi"):
        raise MkvError("it is copy protected")
    tkhd = _need(trak, b"tkhd")
    on = tkhd[3] & 1
    settings, more = b"", b""
    if kind == VIDEO:
        codec, settings, more = _picture(what, entry, tkhd[52 if tkhd[0] == 1 else 40:])
    elif kind == AUDIO:
        name, settings, channels, rate = _sound(what, entry)
        codec, more = name.encode(), master(
            0xE1, master(0xB5, struct.pack(">d", rate)) + uint(0x9F, channels))
    else:  # players show a track that is on, and here the first one always is
        codec, on = b"S_TEXT/UTF8", 0
        more = uint(0x55AA, 1) if entry[8] & 0x80 else b""
    ms, at, sizes, keys, lasts, usual = _frames(trak, kind, movie, end)
    if kind == VIDEO:
        if ms.min() < -HIDDEN:
            raise MkvError("it is an MP4 that starts in the middle of its first scene")
        # An MKV can't hide pictures from before the beginning: they get a millisecond each.
        number, ms = 1, np.maximum(ms, np.argsort(np.argsort(ms, kind="stable")))
    # sound from before it is what an encoder needs to get going, and an empty line of text
    # is the time between two others
    real = (ms >= 0) & (sizes > (2 if kind == SUBTITLE else 0))
    if not real.any():
        return None
    title = _name(trak)
    raw = master(0xAE, uint(0xD7, number) + uint(0x73C5, mark << 8 | number) + uint(0x83, kind)
                 + uint(0x88, on) + uint(0x9C, 0) + master(0x22B59C, _mdhd(trak)[1].encode())
                 + (master(0x536E, title.encode()) if title else b"") + master(0x86, codec)
                 + (master(0x63A2, settings) if settings else b"")
                 + (uint(0x23E383, round(usual * 1e6)) if usual and kind != SUBTITLE else b"")
                 + more)
    return Track(number, kind, raw, ms[real], at[real], sizes[real], keys[real], lasts[real])


# -- the film as an MKV ------------------------------------------------------------------------
class Film:
    """The MKV an MP4 could have been: what is where in it."""

    def __init__(self, path: str, tracks: list[Track] | None = None):
        self.path = path
        try:
            self._lay(tracks if tracks is not None else self.read_tracks(path))
        except (ArithmeticError, IndexError, ValueError, struct.error) as exc:
            raise MkvError(DAMAGED) from exc

    @staticmethod
    def read_tracks(path: str) -> list[Track]:
        """The sample tables, before the frames are grouped into MKV clusters."""
        end = os.path.getsize(path)
        with open(path, "rb") as f:
            moov = _moov(f, end)
        try:
            return Film._tracks(moov, end, zlib.crc32(moov))
        except (ArithmeticError, IndexError, ValueError, struct.error) as exc:
            raise MkvError(DAMAGED) from exc

    @staticmethod
    def _tracks(moov: bytes, end: int, mark: int) -> list[Track]:
        if _box(moov, b"mvex") is not None:
            raise MkvError("it is an MP4 in pieces, as made for streaming")
        b = _need(moov, b"mvhd")
        movie = num(b[20:24] if b[0] == 1 else b[12:16])
        chapters: set[int] = set()  # tracks with chapter names or pictures
        traks = [d for k, d in _boxes(moov) if k == b"trak"]
        for trak in traks:
            names = _box(trak, b"tref", b"chap") or b""
            chapters |= {num(names[k:k + 4]) for k in range(0, len(names), 4)}
        out: list[Track] = []
        for trak in traks:
            b = _need(trak, b"tkhd")
            if num(b[20:24] if b[0] == 1 else b[12:16]) not in chapters:
                # the picture first, like in most MKVs: films need it on the same track
                found = _track(trak, sum(t.kind != VIDEO for t in out) + 2, movie, end, mark)
                if found and all(t.number != found.number for t in out):
                    out.append(found)
        return sorted(out, key=lambda t: t.number)

    def _lay(self, tracks: list[Track]) -> None:
        """Put the frames in clusters: one from each keyframe, and in between one a second."""
        video = next((t for t in tracks if t.kind == VIDEO), None)
        if video is None:
            raise MkvError("the file has no video")
        # the earliest picture still to come: frames are stored in the order they are decoded
        ahead = np.minimum.accumulate(video.ms[::-1])[::-1]
        cut = np.zeros(len(ahead), bool)
        cut[0], last = True, ahead[0]
        for k in np.flatnonzero(video.keys).tolist():
            if ahead[k] - last >= SHORTEST:
                cut[k], last = True, ahead[k]
        into = ahead - ahead[np.flatnonzero(cut)][np.cumsum(cut) - 1]
        cut |= np.diff(into // LONGEST, prepend=0) != 0

        others = [t for t in tracks if t is not video]
        heard = [t.ms for t in others if t.kind == AUDIO]
        starts = ahead[cut]
        starts[0] = min(int(ms.min()) for ms in [starts, *heard])
        stop = max(int(ms.max()) for ms in [starts, *heard])
        gaps = [np.arange(a + FILLER, b, FILLER) for a, b in zip(
            starts.tolist(), [*starts[1:].tolist(), stop], strict=True) if b - a > FILLER]
        starts = np.unique(np.concatenate([starts, *gaps]))

        cluster = [np.searchsorted(starts, ahead[cut], "right")[np.cumsum(cut) - 1] - 1]
        order = [ahead.copy()]
        order[0][np.diff(cluster[0], prepend=-1) != 0] = -1  # the picture comes first
        for t in others:
            cluster.append(np.maximum(np.searchsorted(starts, t.ms, "right") - 1, 0))
            order.append(t.ms)
        every, placed = [video, *others], np.concatenate(cluster)
        sort = np.lexsort((np.concatenate(order), placed))

        def together(of: list[np.ndarray], kind: str) -> np.ndarray:
            return np.concatenate(of)[sort].astype(kind)
        self._at = together([t.at for t in every], "i8")
        self._sizes = together([t.sizes for t in every], "i4")
        self._lasts = together([t.lasts for t in every], "i4")
        self._keys = together([t.keys for t in every], "?")
        self._numbers = together([np.full(len(t.ms), t.number) for t in every], "u1")
        self._text = together([np.full(len(t.ms), t.kind == SUBTITLE) for t in every], "?")
        ms, placed = together([t.ms for t in every], "i8"), placed[sort]
        self._opens = np.diff(placed, prepend=-1) != 0
        self._clusters = np.append(np.flatnonzero(self._opens), len(ms))
        self._which = np.cumsum(self._opens, dtype="i4") - 1
        self._starts = starts[placed[self._clusters[:-1]]]
        since = ms - self._starts[self._which]
        if since.min() < -32768 or since.max() > 32767 or max(t.sizes.max() for t in every) >> 28:
            raise MkvError("it is an MP4 with a gap inside it")
        self._ms = since.astype("i2")

        whole = self._sizes.astype("i8") + np.where(self._text, TEXT_MORE - 2, BLOCK_LEAD)
        self._begin = np.append(0, np.cumsum(whole + CLUSTER_LEAD * self._opens))
        self._block = self._begin[:-1] + CLUSTER_LEAD * self._opens  # behind the cluster's own
        self._video = video.number
        shown = np.flatnonzero(self._keys & (self._numbers == video.number))
        body = int(self._begin[-1])
        opened = self._begin[self._clusters[self._which[shown]]]
        self.duration = max(int((t.ms + t.lasts).max()) for t in tracks if t.kind != SUBTITLE)
        self.head = header([t.raw for t in tracks], video.number, float(self.duration), "", [],
                           list(zip(ms[shown].tolist(), opened.tolist(), strict=True)), body)
        self.size = len(self.head) + body

    # -- what `mkv.py` would find by looking for it
    def clusters(self) -> list[tuple[int, int, int, int]]:
        """(offset, ms, where the blocks start, end) of each."""
        begin = (self._begin[self._clusters] + len(self.head)).tolist()
        return [(a, ms, a + CLUSTER_LEAD, b) for a, b, ms in zip(
            begin, begin[1:], self._starts.tolist(), strict=False)]

    def keys(self) -> list[tuple[int, int, int]]:
        """(its cluster, ms, where the block is) of each picture that needs no other."""
        k = np.flatnonzero(self._keys & (self._numbers == self._video))
        which = self._which[k]
        return list(zip((self._begin[self._clusters[which]] + len(self.head)).tolist(),
                        (self._ms[k] + self._starts[which]).tolist(),
                        (self._block[k] + len(self.head)).tolist(), strict=True))

    def blocks(self, number: int) -> Blocks:
        """Where a track's blocks are."""
        k = np.flatnonzero(self._numbers == number)
        places = self._block[k] + len(self.head) + np.where(self._text[k], 10, 5)
        sizes = np.bincount(self._which[k], self._begin[k + 1] - self._block[k],
                            len(self._starts))
        return Blocks(array("Q", places.astype("u8").tobytes()),
                      array("Q", sizes.astype("u8").tobytes()))

    # -- reading
    def read(self, f: BinaryIO, offset: int, n: int) -> bytes:
        """The bytes [offset, offset + n). `f`: the MP4."""
        stop = min(offset + n, self.size)
        out = bytearray(self.head[offset:stop])
        a, b = max(offset - len(self.head), 0), stop - len(self.head)
        if a >= b:
            return bytes(out)
        i = int(np.searchsorted(self._begin, a, "right")) - 1
        j = int(np.searchsorted(self._begin, b, "left"))
        begin = self._begin[i:j + 1].tolist()
        todo: list[bytes | tuple[int, int, int]] = []  # or (where, how much, the line's block)
        for k, at, m, text in zip(range(i, j), self._at[i:j].tolist(), self._sizes[i:j].tolist(),
                                  self._text[i:j].tolist(), strict=True):
            lead = self._lead(k, m, text)
            x, y = max(a - begin[k - i], 0), min(b, begin[k - i + 1]) - begin[k - i]
            todo.append(lead[x:y])
            x, y = max(x - len(lead), 0), y - len(lead)
            if y > x:
                todo.append((at, m, k) if text else (at + x, y - x, -1))
        got = _Pieces(f, [(x[0], x[1]) for x in todo if not isinstance(x, bytes)])
        for x in todo:
            if isinstance(x, bytes):
                out += x
            elif x[2] < 0:
                out += got.at(x[0], x[1])
            else:
                k, whole = x[2], self._line(x[2], got.at(x[0], x[1]))
                skip = max(a - begin[k - i + 1] + len(whole), 0)
                out += whole[skip:len(whole) - max(begin[k - i + 1] - b, 0)]
        return bytes(out)

    def _lead(self, k: int, m: int, text: bool) -> bytes:
        """What is in front of a frame: its block's header, and its cluster's."""
        out = b""
        if self._opens[k]:
            c = int(self._which[k])
            whole = int(self._begin[self._clusters[c + 1]] - self._begin[k])
            out = (b"\x1F\x43\xB6\x75" + size(whole - 12, 8)
                   + b"\xE7\x84" + int(self._starts[c]).to_bytes(4, "big"))
        if text:
            return out + self._lead_of_text(m)
        return (out + b"\xA3" + size(m + 4, 4) + bytes((0x80 | int(self._numbers[k]),))
                + struct.pack(">h", int(self._ms[k])) + (b"\x80" if self._keys[k] else b"\0"))

    @staticmethod
    def _lead_of_text(m: int) -> bytes:
        """The rest depends on what it says."""
        return b"\xA0" + size(m + TEXT_MORE - 7, 4)

    def _line(self, k: int, data: bytes) -> bytes:
        """A line of subtitles behind its lead: the text, how long it stays, and as much
        padding as the MP4 has notes on its looks."""
        room, n = len(data) - 2, num(data[:2])
        text = data[2:2 + min(n, room)]
        if text[:2] in (b"\xFE\xFF", b"\xFF\xFE"):
            text = text.decode("utf-16", "replace").encode()[:room]
        text += b" " * (room - len(text) == 1)  # padding takes two bytes at least
        left = room - len(text)
        void = b"" if not left else b"\xEC" + (size(left - 2) if left < 129 else size(left - 5, 4))
        return (b"\xA1" + size(len(text) + 4, 4) + bytes((0x80 | int(self._numbers[k]),))
                + struct.pack(">h", int(self._ms[k])) + b"\0" + text
                + b"\x9B\x84" + int(self._lasts[k]).to_bytes(4, "big")
                + void.ljust(left, b"\0"))


class _Pieces:
    """Bytes from all over a film, read in as few goes as it takes."""

    def __init__(self, f: BinaryIO, wanted: list[tuple[int, int]]):
        self._starts: list[int] = []
        self._data: list[bytes] = []
        ends: list[int] = []
        for at, n in sorted(wanted):
            if ends and at <= ends[-1] + NEAR:
                ends[-1] = max(ends[-1], at + n)
            else:
                self._starts.append(at)
                ends.append(at + n)
        for at, end in zip(self._starts, ends, strict=True):
            f.seek(at)
            data = f.read(end - at)
            while len(data) < end - at:
                more = f.read(end - at - len(data))
                if not more:
                    raise OSError("the film is shorter than when it was read")
                data += more
            self._data.append(data)

    def at(self, at: int, n: int) -> bytes:
        k = bisect.bisect_right(self._starts, at) - 1
        return self._data[k][at - self._starts[k]:at - self._starts[k] + n]


@lru_cache(maxsize=4)  # some 20 MB for a film
def _film(path: str, _size: int, _changed: int) -> Film:
    return Film(path)


def film(path: str) -> Film:
    st = os.stat(path)
    return _film(path, st.st_size, st.st_mtime_ns)


class File(io.RawIOBase):
    """An open MP4 that reads as an MKV."""

    def __init__(self, path: str, f: BinaryIO):
        self.film, self._f, self._place = film(path), f, 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = 0, /) -> int:
        self._place = offset + (0, self._place, self.film.size)[whence]
        return self._place

    def tell(self) -> int:
        return self._place

    def read(self, n: int = -1, /) -> bytes:
        data = self.film.read(self._f, self._place, self.film.size if n < 0 else n)
        self._place += len(data)
        return data

    def close(self) -> None:
        self._f.close()
        super().close()
