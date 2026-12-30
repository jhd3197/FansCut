"""Join MKV files without copying them. An MP4 is read as an MKV: see `mp4.py`.

A joined file is a small generated header (tracks, chapters, seek index) followed by
clusters that still live in the original films. `Layout.read` answers any byte range by
reading the originals; only each cluster's own header (its timestamp and size) is made
here, plus the video's parameter sets before each keyframe when the films were encoded
differently. The films are opened for reading and never changed.

`read_head` is quick (a few reads). `read_index` finds every cluster and keyframe, which
takes a read per cluster: seconds on a local disk, up to a minute on a network share.
"""

from __future__ import annotations

import base64
import bisect
import json
import math
import os
import struct
import threading
import zlib
from array import array
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import BinaryIO, cast

from . import mp4
from .ebml import (
    AUDIO,
    AVC,
    BLOCK,
    BLOCK_GROUP,
    CLUSTER,
    CRC,
    CUES,
    DOLBY,
    DOLBY_ALL,
    HEVC,
    INFO,
    MAPPING,
    POSITION,
    PREV_SIZE,
    SEEKHEAD,
    SEGMENT,
    SIMPLE_BLOCK,
    SUBTITLE,
    TIMESTAMP,
    TRACKS,
    VIDEO,
    VOID,
    Blocks,
    MkvError,
    children,
    elem,
    header,
    master,
    num,
    size,
    uint,
    vint,
)

INDEX_VERSION = 2  # bump when read_index learns something new; older indexes are re-read
THREADS = 48  # a cluster hop is one round trip on a network share, so many at once
GAP_MS = 200  # after each part: its last audio must not overlap the next part
BLOCK_HEAD = 256  # bytes kept of each key block: its headers and the parameter sets
CHUNK = 1 << 20

# HEVC keyframes: "clean random access" (frames shown before it may need earlier pictures)
# and "broken link" (the same, and those earlier pictures are gone)
CRA, BLA = 21, 16


# -- reading a film -----------------------------------------------------------------
def _open(path: str) -> BinaryIO:
    """A film as the bytes of an MKV, whatever it is."""
    f = open(path, "rb", buffering=0)  # noqa: SIM115 - whoever asked closes it
    try:
        if mp4.is_mp4(f.read(8)):
            return cast(BinaryIO, mp4.File(path, cast(BinaryIO, f)))
        f.seek(0)
    except BaseException:
        f.close()
        raise
    return cast(BinaryIO, f)


def _as_mp4(path: str) -> mp4.Film | None:
    """What is where in a film, when it is an MP4: its own tables say so."""
    with open(path, "rb") as f:
        return mp4.film(path) if mp4.is_mp4(f.read(8)) else None


class Reader:
    """Reads one film from many threads: a handle per thread, all closed at the end."""

    def __init__(self, path: str):
        self.path = path
        with _open(path) as f:
            self.size = f.seek(0, os.SEEK_END)
        self._local = threading.local()
        self._open: list[BinaryIO] = []
        self._lock = threading.Lock()

    def at(self, offset: int, n: int) -> bytes:
        """Up to n bytes from offset; fewer only at the end of the file."""
        f = getattr(self._local, "f", None)
        if f is None:
            f = self._local.f = _open(self.path)
            with self._lock:
                self._open.append(f)
        f.seek(offset)
        out = b""
        while len(out) < n:
            piece = f.read(n - len(out))
            if not piece:
                break
            out += piece
        return out

    def __enter__(self) -> Reader:
        return self

    def __exit__(self, *_exc: object) -> None:
        for f in self._open:
            f.close()


@dataclass
class Track:
    number: int
    kind: int  # VIDEO | AUDIO | SUBTITLE | ...
    codec: str
    raw: bytes  # the whole TrackEntry, reused in the joined file
    private: bytes = b""
    language: str = ""
    channels: int = 0
    rate: float = 0.0
    encodings: bytes = b""  # compression inside the file (mkvmerge's zlib or header stripping)


def _inside(entry: bytes) -> list[tuple[int, bytes, bytes]]:
    return list(children(next(d for _, d, _ in children(entry))))


def _mapping(data: bytes) -> tuple[bytes, bytes]:
    """(kind, settings) of the data next to the frames."""
    found = {i: d for i, d, _ in children(data)}
    return found.get(0x41E7, b"").lstrip(b"\0"), found.get(0x41ED, b"")


def dolby(t: Track) -> tuple[int, int] | None:
    """(profile, what the picture is without it: 0 = nothing a player can show) of a
    track's Dolby Vision, or None when it has none."""
    for i, data, _ in _inside(t.raw):
        if i == MAPPING:
            kind, settings = _mapping(data)
            if kind in DOLBY and len(settings) > 4:
                return settings[2] >> 1, settings[4] >> 4
    return None


def commentary(t: Track) -> bool:
    """Is it people talking about the film?"""
    about = {i: d for i, d, _ in _inside(t.raw)}
    return bool(num(about.get(0x55AF, b""))) or b"comment" in about.get(0x536E, b"").lower()


def _without_dolby(t: Track) -> Track:
    """The track, saying nothing of Dolby Vision. The frames keep their data for it, which
    players then skip."""
    return replace(t, raw=master(0xAE, b"".join(
        whole for i, data, whole in _inside(t.raw)
        if i != MAPPING or _mapping(data)[0] not in DOLBY_ALL)))


@dataclass
class Head:
    """What a film says about itself before its first cluster."""

    path: str
    size: int
    mtime: float
    start: int  # offset of the segment's data; every position in the file counts from here
    end: int
    duration: float  # ms
    tracks: list[Track]
    cues: list[tuple[int, int, int, int | None]]  # (ms, track, cluster position, block offset)
    first_cluster: int
    made_by: str = ""  # the programs that wrote the file

    @property
    def video(self) -> Track:
        return next(t for t in self.tracks if t.kind == VIDEO)


@dataclass
class Index:
    """Where a film's clusters and keyframes are."""

    # (offset, ms, where the blocks start, end)
    clusters: list[tuple[int, int, int, int]] = field(default_factory=list)
    # cluster offset -> [(ms, block offset, the block's first bytes)]
    keys: dict[int, list[tuple[int, int, bytes]]] = field(default_factory=dict)

    def dump(self) -> bytes:
        doc = {"clusters": self.clusters,
               "keys": [[c, t, o, base64.b64encode(h).decode()]
                        for c, ks in self.keys.items() for t, o, h in ks]}
        return zlib.compress(json.dumps(doc, separators=(",", ":")).encode(), 6)

    @classmethod
    def load(cls, blob: bytes) -> Index:
        doc = json.loads(zlib.decompress(blob))
        out = cls([(a, b, c, d) for a, b, c, d in doc["clusters"]])
        for c, t, o, h in doc["keys"]:
            out.keys.setdefault(c, []).append((t, o, base64.b64decode(h)))
        return out


def _track(raw: bytes, data: bytes) -> Track:
    t = {i: d for i, d, _ in children(data)}
    audio = {i: d for i, d, _ in children(t.get(0xE1, b""))}
    rate = audio.get(0xB5, b"")
    return Track(
        number=num(t.get(0xD7, b"")), kind=num(t.get(0x83, b"")),
        codec=t.get(0x86, b"").rstrip(b"\0").decode("ascii", "replace"), raw=raw,
        private=t.get(0x63A2, b""),
        language=(t.get(0x22B59D) or t.get(0x22B59C) or b"eng").rstrip(b"\0").decode(
            "ascii", "replace"),
        channels=num(audio.get(0x9F, b"\x01")) if audio else 0,
        rate=struct.unpack(">f" if len(rate) == 4 else ">d", rate)[0] if len(rate) in (4, 8)
        else 8000.0 if audio else 0.0,
        encodings=t.get(0x6D80, b""))


def read_track(raw: bytes) -> Track:
    """A track from its description, as `Track.raw` has it."""
    return _track(raw, next(d for _, d, _ in children(raw)))


def _cues(data: bytes) -> list[tuple[int, int, int, int | None]]:
    out = []
    for i, point, _ in children(data):
        if i != 0xBB:
            continue
        ms = 0
        for j, d, _ in children(point):
            if j == 0xB3:
                ms = num(d)
            elif j == 0xB7:
                y = {k: num(v) for k, v, _ in children(d) if k in (0xF7, 0xF1, 0xF0)}
                if 0xF7 in y and 0xF1 in y:
                    out.append((ms, y[0xF7], y[0xF1], y.get(0xF0)))
    return out


def joinable(path: str) -> bool:
    """Is it a kind of file that can be joined: an MKV or an MP4?"""
    with open(path, "rb") as f:
        b = f.read(8)
    return b[:4] == b"\x1A\x45\xDF\xA3" or mp4.is_mp4(b)


def read_head(path: str) -> Head:
    """Tracks, length and seek index of a film. Raises MkvError when it cannot be joined."""
    st = os.stat(path)
    with Reader(path) as r:
        b = r.at(0, 4096)
        if b[:4] != b"\x1A\x45\xDF\xA3":
            raise MkvError("not an MKV file")
        _, s, p = elem(b, 0)
        p += s or 0
        i, s, q = elem(r.at(p, 16), 0)
        if i != SEGMENT:
            raise MkvError("the file is damaged or incomplete")
        start = p + q
        end = min(start + s, r.size) if s is not None else r.size
        found: dict[int, bytes] = {}
        seen: set[int] = set()
        todo: list[int] = []

        def take(pos: int) -> tuple[int, int | None, int]:
            """Read the element at pos if it is one we need; (id, size, data start)."""
            i, n, q = elem(r.at(pos, 16), 0)
            seen.add(pos)
            if n is None or i not in (SEEKHEAD, INFO, TRACKS, CUES):
                return i, n, pos + q
            data = r.at(pos + q, n)
            if len(data) < n:
                raise MkvError("the file is damaged or incomplete")
            if i != SEEKHEAD:
                found.setdefault(i, data)
                return i, n, pos + q
            for j, d, _ in children(data):
                if j == 0x4DBB:
                    y = {k: num(v) for k, v, _ in children(d)}
                    if y.get(0x53AB) in (SEEKHEAD, INFO, TRACKS, CUES) and 0x53AC in y:
                        todo.append(start + y[0x53AC])
            return i, n, pos + q

        pos, first = start, 0
        while pos < end:  # everything in front of the first cluster
            i, n, data = take(pos)
            if i == CLUSTER:
                first = pos
                break
            if n is None:
                raise MkvError("a live recording without sizes; remux it with mkvmerge first")
            pos = data + n
        while todo:  # the seek index usually sits behind the last cluster
            pos = todo.pop()
            if pos not in seen and pos < r.size:
                take(pos)
    if INFO not in found or TRACKS not in found or not first:
        raise MkvError("the file is damaged or incomplete")
    info = {i: d for i, d, _ in children(found[INFO])}
    if num(info.get(0x2AD7B1, b"\x0F\x42\x40")) != 1_000_000:
        raise MkvError("its timestamps are not in milliseconds; remux it with mkvmerge first")
    d = info.get(0x4489, b"")
    if len(d) not in (4, 8):
        raise MkvError("the file does not say how long it is; remux it with mkvmerge first")
    head = Head(path=path, size=st.st_size, mtime=st.st_mtime, start=start, end=end,
                duration=struct.unpack(">f" if len(d) == 4 else ">d", d)[0],
                tracks=[_track(raw, x) for i, x, raw in children(found[TRACKS]) if i == 0xAE],
                cues=_cues(found.get(CUES, b"")), first_cluster=first,
                made_by=b" ".join(info.get(i, b"") for i in (0x4D80, 0x5741)).decode(
                    "utf-8", "replace"))
    if not any(t.kind == VIDEO for t in head.tracks):
        raise MkvError("the file has no video")
    if not any(c[1] == head.video.number for c in head.cues):
        raise MkvError("the file has no seek index; remux it with mkvmerge first")
    return head


def _block(b: bytes) -> tuple[int, int | None, int, int, int]:
    """(element id, its size, start of the block's data, frame start, relative ms)."""
    i, n, d = elem(b, 0)
    if i == BLOCK_GROUP:
        j, _, d = elem(b, d)
        if j != BLOCK:
            raise MkvError("an unusual block layout; remux it with mkvmerge first")
    elif i != SIMPLE_BLOCK:
        raise MkvError("its seek index points to the wrong place; remux it with mkvmerge first")
    _, p = vint(b, d)
    return i, n, d, p + 3, struct.unpack(">h", b[p:p + 2])[0]


def _find_key(r: Reader, a: int, end: int, track: int, rel: int, zero: bool) -> int:
    """The block of `track` at `rel` ms in a cluster: for cues that don't say where it is.
    `zero`: the cue says 0:00, which is also said of a block that plays before that."""
    while a < end:
        b = r.at(a, BLOCK_HEAD)
        i, n, q = elem(b, 0)
        if n is None:
            break
        if i in (SIMPLE_BLOCK, BLOCK_GROUP):
            _, _, d, _, ms = _block(b)
            if vint(b, d)[0] == track and (abs(ms - rel) <= 1 or zero and ms < rel):
                return a
        a += q + n
    raise MkvError("its seek index points to the wrong place; remux it with mkvmerge first")


def read_index(head: Head, tick: Callable[[float], None] | None = None) -> Index:
    """Every cluster and keyframe of a film, walking from each known cluster to the next.

    `tick` gets how much is done (0..1); if it raises, the reading stops."""
    if (film := _as_mp4(head.path)) is not None:  # it says itself where everything is
        whole = Index(film.clusters())
        keys = film.keys()
        with Reader(head.path) as r, ThreadPoolExecutor(THREADS) as ex:
            heads = ex.map(lambda k: r.at(k[2], BLOCK_HEAD), keys)
            for i, ((cluster, ms, at), h) in enumerate(zip(keys, heads, strict=True)):
                whole.keys.setdefault(cluster, []).append((ms, at, h))
                if tick is not None and i % 100 == 0:
                    tick(i / len(keys))
        return whole
    halt = threading.Event()
    video = head.video.number
    cues: dict[int, dict[int, int | None]] = {}
    for ms, tr, pos, rel in head.cues:
        if tr == video:
            cues.setdefault(head.start + pos, {}).setdefault(ms, rel)
    known = {head.start + c[2] for c in head.cues}
    starts = sorted({head.first_cluster} | {p for p in known if p >= head.first_cluster})

    with Reader(head.path) as r:
        def walk(a: int, stop: int) -> Index:
            out = Index()
            while a < stop:
                if halt.is_set():
                    return out
                b = r.at(a, 512)
                i, n, q = elem(b, 0)
                if n is None:
                    raise MkvError("a live recording without sizes; remux it with mkvmerge first")
                if a + q + n > r.size:
                    raise MkvError("the file is damaged or incomplete")
                if i == CLUSTER:
                    k, ts = q, None
                    while k < q + n:
                        if k + 12 > len(b):  # a long run of padding before the blocks
                            b = r.at(a, k + 128)
                        j, m, d = elem(b, k)
                        if j not in (TIMESTAMP, POSITION, PREV_SIZE, VOID, CRC) or m is None:
                            break
                        if j == TIMESTAMP:
                            ts = num(b[d:d + m])
                        k = d + m
                    if ts is None:
                        raise MkvError("the file is damaged or incomplete")
                    out.clusters.append((a, ts, a + k, a + q + n))
                    for ms, rel in sorted(cues.get(a, {}).items()):
                        o = a + q + (rel or 0)
                        h = b[o - a:o - a + BLOCK_HEAD]  # usually read along with the cluster
                        if len(h) < BLOCK_HEAD:
                            h = r.at(o, BLOCK_HEAD)
                        try:
                            fits = rel is not None and vint(h, _block(h)[2])[0] == video
                        except MkvError:
                            fits = False
                        if not fits:
                            o = _find_key(r, a + k, a + q + n, video, ms - ts, ms == 0)
                            h = r.at(o, BLOCK_HEAD)
                        out.keys.setdefault(a, []).append((ts + _block(h)[4], o, h))
                    out.keys.get(a, []).sort(key=lambda x: x[1])
                a += q + n
            if a != stop and stop != head.end:
                raise MkvError("its seek index points to the wrong place; "
                               "remux it with mkvmerge first")
            return out

        whole = Index()
        with ThreadPoolExecutor(THREADS) as ex:
            try:
                for i, part in enumerate(ex.map(walk, starts, [*starts[1:], head.end])):
                    whole.clusters += part.clusters
                    whole.keys.update(part.keys)
                    if tick is not None and i % 100 == 0:
                        tick(i / len(starts))
            except BaseException:  # cancelled, or a damaged file: let the other walks end
                halt.set()
                raise
    return whole


def _blocks_of(b: bytes, numbers: set[int]) -> Iterator[tuple[int, int, int, int]]:
    """(track, where its number is, element start, element end) of these tracks' blocks."""
    p = 0
    while p < len(b):
        i, n, q = elem(b, p)
        if n is None or q + n > len(b):
            raise MkvError("the file is damaged or incomplete")
        at = q if i == SIMPLE_BLOCK else -1
        for j, x, _ in _spans(b, q, q + n) if i == BLOCK_GROUP else ():
            at = x if j == BLOCK else at
        if at >= 0 and b[at] & 127 in numbers and b[at] & 128:
            yield b[at] & 127, at, p, q + n
        p = q + n


def read_blocks(head: Head, index: Index, numbers: set[int],
                tick: Callable[[float], None] | None = None) -> dict[int, Blocks]:
    """Where the blocks of these tracks are, for `Part.moves` and `Part.echoes`.

    Every block of an MKV has to be found, so this reads the whole film once."""
    if (film := _as_mp4(head.path)) is not None:
        return {n: film.blocks(n) for n in numbers}
    halt = threading.Event()

    def look(r: Reader, start: int, end: int) -> list[tuple[int, int, int]]:
        if halt.is_set():
            return []
        return [(n, start + at, stop - p)
                for n, at, p, stop in _blocks_of(r.at(start, end - start), numbers)]

    found = {n: Blocks() for n in numbers}
    with Reader(head.path) as r, ThreadPoolExecutor(4) as ex:
        try:
            for k, blocks in enumerate(ex.map(lambda c: look(r, c[2], c[3]), index.clusters)):
                for b in found.values():
                    b.sizes.append(0)
                for n, at, whole in blocks:
                    found[n].places.append(at)
                    found[n].sizes[-1] += whole
                if tick is not None and k % 20 == 0:
                    tick(k / len(index.clusters))
        except BaseException:
            halt.set()
            raise
    return found


# -- single frames ----------------------------------------------------------------------
@dataclass(slots=True)
class Frame:
    ms: int
    data: bytes
    key: bool = False
    duration: int | None = None  # how long a subtitle stays
    cluster: int = 0  # when the cluster it was read from starts


def _laced(data: bytes, flags: int) -> list[bytes]:
    """The frames of one block: small audio frames often share one."""
    kind = flags >> 1 & 3
    if not kind:
        return [data]
    count, p = data[0] + 1, 1
    sizes: list[int] = []
    if kind == 1:  # Xiph
        for _ in range(count - 1):
            n = 0
            while data[p] == 255:
                n, p = n + 255, p + 1
            sizes.append(n + data[p])
            p += 1
    elif kind == 3:  # EBML: the first size, then differences
        for k in range(count - 1):
            q = p
            v, p = vint(data, p)
            v = v or 0
            sizes.append(sizes[-1] + v - ((1 << (7 * (p - q) - 1)) - 1) if k else v)
    else:
        sizes = [(len(data) - p) // count] * (count - 1)
    out = []
    for n in sizes:
        out.append(data[p:p + n])
        p += n
    return [*out, data[p:]]


def read_frames(head: Head, index: Index, start: float, stop: float, bare: set[int]
                ) -> dict[int, list[Frame]]:
    """The frames in the clusters that begin within [start, stop) ms, by track, as they are
    stored. Those of the `bare` tracks come without their bytes."""
    out: dict[int, list[Frame]] = {t.number: [] for t in head.tracks}
    with Reader(head.path) as r:
        for _, ms, a, end in (c for c in index.clusters if start <= c[1] < stop):
            b = r.at(a, end - a)
            for i, q, last in _spans(b, 0, len(b)):
                at, length, key = q, None, False
                if i == BLOCK_GROUP:
                    inside = {j: (x, y) for j, x, y in _spans(b, q, last)}
                    if BLOCK not in inside:
                        continue
                    at, last = inside[BLOCK]
                    key = 0xFB not in inside  # nothing it refers to
                    if 0x9B in inside:
                        length = num(b[slice(*inside[0x9B])])
                elif i != SIMPLE_BLOCK:
                    continue
                n, p = vint(b, at)
                flags, rel = b[p + 2], struct.unpack(">h", b[p:p + 2])[0]
                if n not in out:
                    continue
                key = key or i == SIMPLE_BLOCK and bool(flags & 0x80)
                data = [b""] if n in bare else _laced(b[p + 3:last], flags)
                out[n] += [Frame(ms + rel, d, key, length, ms) for d in data]
    return out


def read_sound(sound: Sound, index: Index, start: float, stop: float) -> list[Frame]:
    """The same for a track made for the film."""
    out: list[Frame] = []
    clusters = index.clusters
    with open(sound.path, "rb") as f:
        for k, (_, ms, _, _) in enumerate(clusters):
            if start <= ms < stop:
                a = sound.since(ms)
                b = sound.since(clusters[k + 1][1]) if k + 1 < len(clusters) else sound.count
                f.seek(sound.place(a))
                data = f.read(sound.place(b) - sound.place(a))
                out += [Frame(sound.at(a + n), packet, True, None, ms)
                        for n, packet in enumerate(sound.cut(a, data))]
    return out


LISTS_ALL = ("mkvmerge", "Lavf")  # these put every subtitle line in the seek index
LINE = 2048  # bytes: most subtitle lines are shorter
NEAR = 1 << 16  # bytes: lines this close, as those of two languages are, are read at once


def _lines(b: bytearray, p: int, numbers: set[int], more: Callable[[int], None]
           ) -> Iterator[tuple[int, int, Frame]]:
    """(where it starts, track, line) of the subtitle lines from p on, as long as nothing else
    comes; their times count from the cluster's. `more` makes b at least that long."""
    while True:
        more(p + 32)
        if p + 8 > len(b):
            return  # the end of the file
        i, n, q = elem(b, p)
        if i != BLOCK_GROUP or n is None:
            return
        j, _, x = elem(b, q)
        track, x = vint(b, x)
        if j != BLOCK or track not in numbers:
            return
        more(q + n)
        inside = {j: (x, y) for j, x, y in _spans(b, q, q + n)}
        if 0x9B not in inside or b[x + 2] & 6:
            return
        yield p, track, Frame(struct.unpack(">h", b[x:x + 2])[0],
                              bytes(b[x + 3:inside[BLOCK][1]]), True,
                              num(bytes(b[slice(*inside[0x9B])])))
        p = q + n


def read_lines(head: Head, numbers: set[int]) -> dict[int, list[Frame]] | None:
    """Every line of these subtitle tracks, found by the film's seek index: small reads instead
    of the whole film. None when the index may not have them all."""
    cues = [c for c in head.cues if c[1] in numbers]
    if (not any(x in head.made_by for x in LISTS_ALL) or {c[1] for c in cues} != numbers
            or any(c[3] is None for c in cues)):
        return None

    def begins(cluster: int) -> int:
        i, _, q = elem(r.at(cluster, 16), 0)
        if i != CLUSTER:
            raise MkvError("its seek index points to the wrong place; remux it with mkvmerge first")
        return cluster + q

    def look(group: list[tuple[int, int, int]]) -> list[tuple[int, int, Frame]]:
        first = group[0][0]
        b, out = bytearray(r.at(first, group[-1][0] - first + LINE)), []

        def more(end: int) -> None:
            if end > len(b):
                b.extend(r.at(first + len(b), end - len(b) + LINE))

        for at, ms, n in group:
            base = None
            # two lines of one moment can share an entry: the second is right behind the first
            for start, track, f in _lines(b, at - first, numbers, more):
                if base is None:
                    if track != n:
                        break
                    base = ms - f.ms
                out.append((track, first + start, replace(f, ms=base + f.ms)))
            if base is None:
                raise MkvError("an unusual block layout; remux it with mkvmerge first")
        return out

    with Reader(head.path) as r, ThreadPoolExecutor(THREADS) as ex:
        clusters = sorted({head.start + c[2] for c in cues})
        blocks = dict(zip(clusters, ex.map(begins, clusters), strict=True))
        groups: list[list[tuple[int, int, int]]] = []
        for cue in sorted((blocks[head.start + c[2]] + (c[3] or 0), c[0], c[1]) for c in cues):
            if not groups or cue[0] - groups[-1][-1][0] > NEAR:
                groups.append([])
            groups[-1].append(cue)
        found = {(n, at): f for lines in ex.map(look, groups) for n, at, f in lines}
    out: dict[int, list[Frame]] = {n: [] for n in numbers}
    for (n, _), f in sorted(found.items(), key=lambda x: (x[1].ms, x[0][1])):
        out[n].append(f)
    return out


def write(path: str, tracks: list[bytes], video: int, frames: list[tuple[int, Frame]],
          duration: float) -> None:
    """A small file from frames in the order given: (track number, frame). It starts a
    cluster at each of the video's keyframes."""
    groups: list[list[tuple[int, Frame]]] = []
    for n, f in frames:
        if not groups or n == video and f.key and any(m == video for m, _ in groups[-1]) \
                or f.ms - groups[-1][0][1].ms > 5000:
            groups.append([])
        groups[-1].append((n, f))
    body = bytearray()
    cues: list[tuple[int, int]] = []
    for group in groups:
        base = max(0, min(f.ms for _, f in group))
        blocks = b""
        for n, f in group:
            if n == video and f.key:
                cues.append((f.ms, len(body)))
            block = bytes((0x80 | n,)) + struct.pack(">h", f.ms - base)
            blocks += master(SIMPLE_BLOCK, block + bytes((f.key << 7,)) + f.data) \
                if f.duration is None else master(BLOCK_GROUP, master(BLOCK, block + b"\0" + f.data)
                                                  + uint(0x9B, f.duration))
        body += master(CLUSTER, uint(TIMESTAMP, base) + blocks)
    head = header(tracks, video, duration, "", [], cues, len(body))
    with open(path, "wb") as out:
        out.write(head + body)


# -- video parameter sets ------------------------------------------------------------
def param_sets(codec: str, private: bytes) -> tuple[bytes, int]:
    """(the parameter sets as length-prefixed NALs, bytes per length) from avcC or hvcC.

    A file keeps them once, in its header. The joined file has one header, so where films
    differ each keyframe carries its own film's sets."""
    out = b""
    try:
        if codec == AVC:
            width, p = (private[4] & 3) + 1, 5
            for mask in (31, 255):  # the SPS list, then the PPS list
                count, p = private[p] & mask, p + 1
                for _ in range(count):
                    n = num(private[p:p + 2])
                    out += n.to_bytes(width, "big") + private[p + 2:p + 2 + n]
                    p += 2 + n
        elif codec == HEVC:
            width, p = (private[21] & 3) + 1, 23
            for _ in range(private[22]):
                kind, count, p = private[p] & 63, num(private[p + 1:p + 3]), p + 3
                for _ in range(count):
                    n = num(private[p:p + 2])
                    if kind in (32, 33, 34):  # VPS, SPS, PPS
                        out += n.to_bytes(width, "big") + private[p + 2:p + 2 + n]
                    p += 2 + n
        else:
            raise MkvError(f"{codec} video cannot be joined yet")
    except (IndexError, OverflowError) as exc:
        raise MkvError("its video header is not one FansCut can read") from exc
    return out, width


def _is_delimiter(codec: str, nal: int) -> bool:
    """An access unit delimiter: it has to stay in front of the parameter sets."""
    return nal & 31 == 9 if codec == AVC else (nal >> 1) & 63 == 35


def _is_sps(codec: str, nal: int) -> bool:
    return nal & 31 == 7 if codec == AVC else (nal >> 1) & 63 == 33


def _is_prologue(codec: str, nal: int) -> bool:
    """What may stand in front of a keyframe's picture: parameter sets and messages."""
    return nal & 31 in (6, 7, 8, 9) if codec == AVC else (nal >> 1) & 63 in (32, 33, 34, 35, 39)


def _with_params(h: bytes, codec: str, nals: bytes, width: int, own: bool = False
                 ) -> tuple[bytes, int]:
    """(a key block's new first bytes with `nals` inside, how many old bytes they replace).

    `own`: the film's own copy of its picture size (SPS) goes, or it would undo ours."""
    i, n, d, frame, _ = _block(h)
    assert n is not None
    if h[frame - 1] & 0x06:
        raise MkvError("its video frames are packed together; remux it with mkvmerge first")
    keep = b""
    if _is_delimiter(codec, h[frame + width]):
        m = width + num(h[frame:frame + width])
        if frame + m > len(h):
            raise MkvError("its video header is not one FansCut can read")
        keep = h[frame:frame + m]
    used, after = len(keep), b""
    while own and frame + used + width < len(h) and _is_prologue(codec, h[frame + used + width]):
        m = width + num(h[frame + used:frame + used + width])
        sps = _is_sps(codec, h[frame + used + width])
        if frame + used + m > len(h):
            if sps:
                raise MkvError("its video header is not one FansCut can read")
            break
        after += b"" if sps else h[frame + used:frame + used + m]
        used += m
    nals += after
    grow = len(keep) + len(nals) - used
    if i == BLOCK_GROUP:
        _, _, outer = elem(h, 0)
        _, inner, _ = elem(h, outer)
        assert inner is not None
        lead = (b"\xA0" + size(n - (d - outer) + 9 + grow, 8)
                + b"\xA1" + size(inner + grow, 8))
    else:
        lead = b"\xA3" + size(n + grow, 8)
    return lead + h[d:frame] + keep + nals, frame + used


# -- starting in the middle -----------------------------------------------------------
JUST_AFTER = 60  # ms, a frame and a half: a start found in another release can be a frame early


def _pictures(frame: bytes, codec: str, width: int) -> Iterator[tuple[int, int]]:
    """(where its header byte is, NAL type) of each slice in a frame, or in its first bytes."""
    p = 0
    while p + width < len(frame):
        nal = frame[p + width]
        kind = nal & 31 if codec == AVC else (nal >> 1) & 63
        if kind < 32 if codec == HEVC else 1 <= kind <= 5:
            yield p + width, kind
        p += width + num(frame[p:p + width])


def _restarts(r: Reader, block: int, codec: str, width: int) -> bool:
    """Can a decoder start at this key block, with nothing before it?

    A keyframe is not enough: with "open" groups of pictures, frames around it lean on
    earlier ones. H.264 needs an IDR picture; HEVC can also be told that they are gone."""
    b = r.at(block, BLOCK_HEAD)
    _, n, _, frame, _ = _block(b)
    _, _, q = elem(b, 0)
    found = list(_pictures(r.at(block, q + (n or 0))[frame:], codec, width))
    kinds = [k for _, k in found]
    if codec == AVC:
        return kinds[:1] == [5]
    if kinds == [CRA]:  # `_broken_link` changes its type, in the bytes the index keeps
        return frame + found[0][0] < BLOCK_HEAD
    return bool(kinds) and all(BLA <= k <= 20 for k in kinds)


def _opens(r: Reader, video: Track, blocks: int, key: int) -> bool:
    """Is this keyframe the first picture of its cluster, and does it need no other?"""
    before = r.at(blocks, key - blocks) if key > blocks else b""
    return next(_blocks_of(before, {video.number}), None) is None and _restarts(
        r, key, video.codec, param_sets(video.codec, video.private)[1])


def start_point(head: Head, index: Index, at: float) -> int:
    """The last moment (ms) at or before `at` where playing can start: a cluster that opens
    with a picture that needs no other. 0 = the film's beginning. For `Part.start`.

    One just after `at` will do: the one before it can be seconds earlier, in another shot."""
    with Reader(head.path) as r:
        for offset, ms, blocks, _ in reversed(index.clusters[1:]):
            keys = index.keys.get(offset)
            if keys and keys[0][0] <= at + JUST_AFTER and _opens(r, head.video, blocks, keys[0][1]):
                return ms
    return 0


def next_start(head: Head, index: Index, at: float) -> tuple[int, int] | None:
    """The first such moment whose picture shows at or after `at`: (ms, that picture's ms)."""
    with Reader(head.path) as r:
        for offset, ms, blocks, _ in index.clusters[1:]:
            keys = index.keys.get(offset)
            if keys and keys[0][0] >= at and _opens(r, head.video, blocks, keys[0][1]):
                return ms, keys[0][0]
    return None


def _broken_link(h: bytes, width: int, new: bytes, used: int) -> tuple[bytes, int]:
    """A part's first key block, when frames after it need pictures that are not played:
    says so, and decoders leave those frames out. `new` stands for its first `used` bytes."""
    frame = _block(h)[3]
    at, kind = next(_pictures(h[frame:], HEVC, width), (0, 0))
    if kind != CRA:
        return new, used
    at += frame
    return new + h[used:at] + bytes((h[at] & 0x81 | BLA << 1,)), at + 1


# -- the joined file ------------------------------------------------------------------
@dataclass(frozen=True)
class Sound:
    """A track made for a film that lacks it: a file of packets."""

    path: str
    packet: int  # bytes in each; 0 = they differ, and `places` says where each begins
    count: int
    each: float  # ms that one plays
    late: float  # ms that everything in it comes late: encoders put something in front
    places: array[int] | None = field(default=None, repr=False, compare=False)
    skip: int = 0  # bytes in front of each packet in the file that don't belong to it

    def at(self, n: int) -> int:
        """When packet `n` plays, in ms of the film."""
        return max(0, round(n * self.each - self.late))

    def since(self, ms: float) -> int:
        """The first packet that plays at or after a moment."""
        n = max(math.ceil(self.late / self.each - 0.5),  # without what is only an encoder's
                math.floor((ms + self.late) / self.each) - 1)
        while n < self.count and self.at(n) < ms:
            n += 1
        return n

    def place(self, n: int) -> int:
        """Where packet `n` is in the file."""
        return n * self.packet if self.places is None else self.places[n]

    def cut(self, first: int, data: bytes) -> Iterator[bytes]:
        """The packets in what the file has from packet `first` on."""
        p, base = 0, self.place(first)
        while p < len(data):
            first += 1
            end = self.place(first) - base
            yield data[p + self.skip:end]
            p = end


@dataclass
class Part:
    head: Head
    index: Index
    stop: float | None = None  # ms: leave out what starts after this; None = the whole file
    chapter: str = ""  # "" = no chapter mark
    trimmed: bool = False  # the head says another picture size or shape than the film's frames
    # track numbers changed on the way out: new number -> where the old one is in the file
    moves: dict[int, array[int]] = field(default_factory=dict)
    # tracks this film lacks: number -> (the one of its own to play there, that one's bytes
    # per cluster). A silent track makes some players wait for sound that never comes.
    echoes: dict[int, tuple[int, array[int]]] = field(default_factory=dict)
    start: int = 0  # ms, from `start_point`: leave out what comes before; 0 = nothing
    gap: int = GAP_MS  # ms of nothing after this part
    mark: int = 0  # ms from its beginning to its chapter mark; less than 0 = in the part before
    sounds: dict[int, Sound] = field(default_factory=dict)  # tracks made for it, by number


@dataclass(frozen=True, slots=True)
class Echo:
    """A cluster's blocks of one track once more, under another track number."""

    part: int
    start: int  # the cluster's blocks in the film
    end: int
    source: int
    number: int
    size: int

    def make(self, data: bytes) -> bytes:
        out = bytearray()
        for _, at, p, end in _blocks_of(data, {self.source}):
            out += data[p:at] + bytes((0x80 | self.number,)) + data[at + 1:end]
        if len(out) != self.size:
            raise OSError("a film has changed since it was read")
        return bytes(out)


@dataclass(frozen=True, slots=True)
class Packets:
    """The packets of a made track that play during one cluster."""

    sound: Sound
    number: int
    first: int
    count: int
    ms: int  # when the cluster starts

    @property
    def where(self) -> tuple[int, int]:
        """(where they are in the track's file, how many bytes that is)."""
        a = self.sound.place(self.first)
        return a, self.sound.place(self.first + self.count) - a

    @property
    def size(self) -> int:
        return self.where[1] + self.count * (8 - self.sound.skip)

    def make(self, data: bytes) -> bytes:
        s = self.sound
        if len(data) != self.where[1]:
            raise OSError(f"{s.path} is shorter than when it was made")
        return b"".join(b"\xA3" + size(len(packet) + 4, 3) + bytes((0x80 | self.number,))
                        + struct.pack(">hB", s.at(self.first + k) - self.ms, 0x80) + packet
                        for k, packet in enumerate(s.cut(self.first, data)))


def _exactly(f: BinaryIO, at: int, n: int) -> bytes:
    """These bytes: one read may give fewer. Fewer only at the end of the file."""
    f.seek(at)
    data = bytearray()
    while len(data) < n and (more := f.read(n - len(data))):
        data += more
    return bytes(data)


def _chosen(raw: bytes, on: bool) -> bytes:
    """A track's description, saying whether players should pick it by themselves."""
    return master(0xAE, b"".join(whole for i, _, whole in _inside(raw) if i != 0x88)
                  + uint(0x88, int(on)))


# generated bytes, (part, offset, length) of a film, a track played twice, or a made one
Piece = bytes | tuple[int, int, int] | Echo | Packets


def _one_label(parts: list[Part]) -> list[Part]:
    """The joined file has one label for all of it: Dolby Vision only when every film (what
    has a chapter) has the same."""
    if len({dolby(p.head.video) for p in parts if p.chapter}) < 2:
        return parts
    return [replace(p, head=replace(p.head, tracks=[
        _without_dolby(t) if t.kind == VIDEO else t for t in p.head.tracks])) for p in parts]


class Layout:
    """The joined file: where every byte comes from."""

    def __init__(self, parts: list[Part], title: str = ""):
        parts = _one_label(parts)
        self.paths = [p.head.path for p in parts]
        self.moves = [p.moves for p in parts]
        self.starts: list[float] = []  # ms, where each part begins
        inject = len({p.head.video.private for p in parts}) > 1 or any(p.trimmed for p in parts)
        body: list[Piece] = []
        cues: list[tuple[int, int]] = []
        chapters: list[tuple[int, str]] = []
        shift = pos = 0
        for n, part in enumerate(parts):
            self.starts.append(shift)
            if part.chapter:
                chapters.append((max(0, shift + part.mark), part.chapter))
            video = part.head.video
            nals, width = param_sets(video.codec, video.private) if inject or part.start \
                else (b"", 4)
            stop = part.stop if part.stop is not None else math.inf
            length = float(part.head.duration)
            first = next((c for c in part.index.clusters if c[1] >= part.start), None)
            if (inject or part.start) and first and not part.index.keys.get(first[0]):
                raise MkvError("its seek index misses the first frame; "
                               "remux it with mkvmerge first")
            base = first[1] if part.start and first else 0  # times count from here
            if not n and part.start and first:
                # its first picture can play just before its cluster, but not before 0:00
                shift = max(0, base - part.index.keys[first[0]][0][0])
            for k, (offset, ms, blocks, end) in enumerate(part.index.clusters):
                if ms < part.start:
                    continue
                if ms >= stop:
                    length = ms
                    break
                pieces: list[Piece] = []
                cur = blocks
                for i, (at, block, h) in enumerate(part.index.keys.get(offset, [])):
                    cues.append((shift + at - base, pos))
                    new, used = b"", 0
                    if inject:
                        new, used = _with_params(h, video.codec, nals, width, part.trimmed)
                    if part.start and ms == base and not i and video.codec == HEVC:
                        new, used = _broken_link(h, width, new, used)
                    if new:
                        if block > cur:
                            pieces.append((n, cur, block - cur))
                        pieces.append(new)
                        cur = block + used
                if end > cur:
                    pieces.append((n, cur, end - cur))
                pieces += [Echo(n, blocks, end, source, number, sizes[k])
                           for number, (source, sizes) in part.echoes.items() if sizes[k]]
                if part.sounds:
                    after = part.index.clusters[k + 1][1] if k + 1 < len(part.index.clusters) \
                        else math.ceil(length)
                    for number, sound in part.sounds.items():
                        # a block can't say that it plays later than this in its cluster
                        a, b = sound.since(ms), sound.since(min(after, ms + 32_000))
                        if b > a:
                            pieces.append(Packets(sound, number, a, b - a, ms))
                total = sum(_len(x) for x in pieces)
                body.append(b"\x1F\x43\xB6\x75" + size(total + 6, 8)
                            + b"\xE7\x84" + (shift + ms - base).to_bytes(4, "big"))
                body += pieces
                pos += _len(body[-len(pieces) - 1]) + total
            shift += math.ceil(length - base) + part.gap
        self.duration = shift - parts[-1].gap

        tracks: dict[int, bytes] = {}
        # every track number any part uses, or players drop its cluster; films first: what
        # plays between them does not say which language a track is in
        for p in sorted(parts, key=lambda p: not p.chapter):
            for t in p.head.tracks:
                tracks.setdefault(t.number, t.raw)
        made = {n for p in parts for n in p.sounds}
        if made:  # the one all of them have: not one that is silent in most
            tracks |= {t.number: _chosen(tracks[t.number], t.number == min(made))
                       for p in parts for t in p.head.tracks if t.kind == AUDIO}
        head = header([tracks[k] for k in sorted(tracks)], parts[0].head.video.number,
                       self.duration, title, chapters, cues, pos)
        self.offsets = [0]
        self.pieces: list[Piece] = [head]
        at = len(head)
        for x in body:
            self.offsets.append(at)
            self.pieces.append(x)
            at += _len(x)
        self.size = at
        self.generated = sum(len(x) for x in self.pieces if isinstance(x, bytes))

    def read(self, offset: int, length: int) -> Iterator[bytes]:
        """The bytes [offset, offset + length), a chunk at a time."""
        k = bisect.bisect_right(self.offsets, offset) - 1
        files: dict[int | str, BinaryIO] = {}
        try:
            while length > 0 and k < len(self.pieces):
                x, skip = self.pieces[k], offset - self.offsets[k]
                if isinstance(x, bytes):
                    out = x[skip:skip + length]
                    yield out
                    offset += len(out)
                    length -= len(out)
                elif isinstance(x, Packets):
                    s = x.sound
                    if s.path not in files:
                        files[s.path] = open(s.path, "rb", buffering=0)  # noqa: SIM115
                    out = x.make(_exactly(files[s.path], *x.where))[skip:skip + length]
                    yield out
                    offset += len(out)
                    length -= len(out)
                else:
                    n, at, total = (x.part, x.start, x.end - x.start) if isinstance(x, Echo) else x
                    if n not in files:
                        for f in files.values():  # playback moves on: one film open at a time
                            f.close()
                        files = {n: _open(self.paths[n])}
                    if isinstance(x, Echo):
                        out = x.make(_exactly(files[n], at, total))[skip:skip + length]
                        yield out
                        offset += len(out)
                        length -= len(out)
                        k += 1
                        continue
                    here = at + skip
                    files[n].seek(here)
                    left = min(total - skip, length)
                    offset += left
                    length -= left
                    while left:
                        out = files[n].read(min(left, CHUNK))
                        if not out:
                            raise OSError(f"{self.paths[n]} is shorter than when it was read")
                        left -= len(out)
                        yield self._moved(n, here, out)
                        here += len(out)
                k += 1
        finally:
            for f in files.values():
                f.close()

    def _moved(self, part: int, at: int, data: bytes) -> bytes:
        """`data`, read from `at` in a film, with that film's track numbers changed."""
        new: bytearray | None = None
        for number, places in self.moves[part].items():
            k = bisect.bisect_left(places, at)
            while k < len(places) and places[k] < at + len(data):
                new = bytearray(data) if new is None else new
                new[places[k] - at] = 0x80 | number
                k += 1
        return data if new is None else bytes(new)


def _len(x: Piece) -> int:
    if isinstance(x, Echo | Packets):
        return x.size
    return len(x) if isinstance(x, bytes) else x[2]


def _spans(b: bytes | bytearray, p: int, end: int) -> Iterator[tuple[int, int, int]]:
    """(id, where its data starts, where it ends) for each element in b[p:end]."""
    while p < end:
        i, n, q = elem(b, p)
        if n is None:
            raise MkvError("the file is damaged or incomplete")
        yield i, q, q + n
        p = q + n


def no_delay(path: str) -> None:
    """Take out the notes that a track has to play earlier than its times say: ffmpeg writes
    one for sound it encodes, and a joined file has one per track for all its films."""
    tracks = read_head(path).tracks
    with open(path, "r+b") as f:
        front = f.read(1 << 20)
        for t in tracks:
            for i, p, end in _spans(t.raw, elem(t.raw, 0)[2], len(t.raw)):
                if i == 0x56AA and (at := front.find(t.raw)) >= 0:
                    f.seek(at + p)
                    f.write(bytes(end - p))


def renumber(path: str, numbers: dict[int, int]) -> None:
    """Change a small file's track numbers in place (an intermission made to match films)."""
    if any(not 0 < n < 127 for n in [*numbers, *numbers.values()]):
        raise MkvError("too many tracks")
    head = read_head(path)
    with open(path, "rb") as f:
        b = bytearray(f.read())
    for i, p, end in _spans(b, head.start, head.end):
        inside = list(_spans(b, p, end)) if i in (TRACKS, CLUSTER, CUES) else []
        for j, q, stop in inside:
            if i == TRACKS and j == 0xAE:
                for k, at, _ in _spans(b, q, stop):
                    if k == 0xD7:
                        b[at] = numbers.get(b[at], b[at])
            elif i == CLUSTER and j in (SIMPLE_BLOCK, BLOCK_GROUP):
                at = q if j == SIMPLE_BLOCK else elem(b, q)[2]
                b[at] = 0x80 | numbers.get(b[at] & 127, b[at] & 127)
            elif i == CUES and j == 0xBB:
                for k, at, last in _spans(b, q, stop):
                    for m, x, _ in _spans(b, at, last) if k == 0xB7 else ():
                        if m == 0xF7:
                            b[x] = numbers.get(b[x], b[x])
    with open(path, "wb") as f:
        f.write(b)


__all__ = ["AUDIO", "AVC", "HEVC", "SUBTITLE", "VIDEO", "Blocks", "Echo", "Frame", "Head",
           "Index", "Layout", "MkvError", "Packets", "Part", "Sound", "Track", "joinable",
           "next_start", "no_delay", "param_sets", "read_blocks", "read_frames", "read_head",
           "read_index", "read_sound", "read_track", "renumber", "start_point", "write"]
