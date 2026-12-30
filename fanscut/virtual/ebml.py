"""What an MKV is made of: its elements, and the header in front of a film's clusters.

`mkv.py` and `mp4.py` both build on this.
"""

from __future__ import annotations

import struct
import zlib
from array import array
from collections.abc import Iterator
from dataclasses import dataclass, field

from marcarr.common.errors import AppError

EBML, SEGMENT, CLUSTER, SEEKHEAD, VOID, CRC = (
    0x1A45DFA3, 0x18538067, 0x1F43B675, 0x114D9B74, 0xEC, 0xBF)
INFO, TRACKS, CUES, CHAPTERS = 0x1549A966, 0x1654AE6B, 0x1C53BB6B, 0x1043A770
SIMPLE_BLOCK, BLOCK_GROUP, BLOCK = 0xA3, 0xA0, 0xA1
TIMESTAMP, POSITION, PREV_SIZE = 0xE7, 0xA7, 0xAB
VIDEO, AUDIO, SUBTITLE = 1, 2, 17
AVC, HEVC = "V_MPEG4/ISO/AVC", "V_MPEGH/ISO/HEVC"
# What a track says about data next to its frames, and the kinds that are Dolby Vision's:
# its settings, and those of the second picture that discs carry for it.
MAPPING, DOLBY = 0x41E4, {b"dvcC", b"dvvC", b"dvwC"}
DOLBY_ALL = DOLBY | {b"hvcE", b"avcE"}


class MkvError(AppError):
    """This file cannot be joined; the text says why."""


def vint(b: bytes | bytearray, p: int, marker: bool = False) -> tuple[int | None, int]:
    """(value, next position). None = "unknown size". `marker` keeps the length bits (ids)."""
    if p >= len(b) or not b[p]:
        raise MkvError("the file is damaged or incomplete")
    n = 9 - b[p].bit_length()
    if p + n > len(b):
        raise MkvError("the file is damaged or incomplete")
    v = int.from_bytes(b[p:p + n], "big")
    if marker:
        return v, p + n
    v &= (1 << (7 * n)) - 1
    return (None if v == (1 << (7 * n)) - 1 else v), p + n


def elem(b: bytes | bytearray, p: int) -> tuple[int, int | None, int]:
    """(id, size, where the data starts) of the element at p."""
    i, p = vint(b, p, True)
    s, p = vint(b, p)
    return i or 0, s, p


def children(b: bytes) -> Iterator[tuple[int, bytes, bytes]]:
    """(id, data, whole element) for each child in a master element's data."""
    p = 0
    while p < len(b):
        i, s, q = elem(b, p)
        if s is None or q + s > len(b):
            raise MkvError("the file is damaged or incomplete")
        yield i, b[q:q + s], b[p:q + s]
        p = q + s


def size(n: int, width: int | None = None) -> bytes:
    if width is None:
        width = 1
        while n >= (1 << (7 * width)) - 1:
            width += 1
    return ((1 << (7 * width)) | n).to_bytes(width, "big")


def master(i: int, data: bytes) -> bytes:
    return i.to_bytes((i.bit_length() + 7) // 8, "big") + size(len(data)) + data


def uint(i: int, v: int, width: int | None = None) -> bytes:
    return master(i, v.to_bytes(width or max(1, (v.bit_length() + 7) // 8), "big"))


def num(b: bytes) -> int:
    return int.from_bytes(b, "big")


@dataclass
class Blocks:
    """One track's blocks: where each keeps its track number, and their bytes per cluster."""

    places: array[int] = field(default_factory=lambda: array("Q"))
    sizes: array[int] = field(default_factory=lambda: array("Q"))

    def dump(self) -> bytes:
        return zlib.compress(struct.pack("<Q", len(self.sizes)) + self.sizes.tobytes()
                             + self.places.tobytes(), 6)

    @staticmethod
    def load(blob: bytes) -> Blocks:
        raw = zlib.decompress(blob)
        end = 8 + 8 * struct.unpack_from("<Q", raw)[0]
        return Blocks(array("Q", raw[end:]), array("Q", raw[8:end]))


def header(tracks: list[bytes], video: int, duration: float, title: str,
           chapters: list[tuple[int, str]], cues: list[tuple[int, int]], body: int) -> bytes:
    """Everything in front of the clusters. `cues`: (ms, where in the `body` bytes of
    clusters) of each keyframe. One that plays a little before its cluster can be before
    0:00; an index has no such time, so it says 0."""
    info = master(INFO, uint(0x2AD7B1, 1_000_000)
                  + master(0x4489, struct.pack(">d", duration))
                  + (master(0x7BA9, title.encode()) if title else b"")
                  + master(0x4D80, b"FansCut") + master(0x5741, b"FansCut"))
    atoms = b"".join(
        master(0xB6, uint(0x73C4, n + 1) + uint(0x91, at * 1_000_000)
               + master(0x80, master(0x85, name.encode()) + master(0x437C, b"und")))
        for n, (at, name) in enumerate(chapters))
    front = (info + master(TRACKS, b"".join(tracks))
             + (master(CHAPTERS, master(0x45B9, atoms)) if atoms else b""))

    def index(base: int) -> bytes:
        return master(CUES, b"".join(
            master(0xBB, uint(0xB3, max(at, 0), 5)
                   + master(0xB7, uint(0xF7, video) + uint(0xF1, base + pos, 8)))
            for at, pos in cues))

    base = len(front) + len(index(0))  # fixed-width numbers: the real one is as long
    ebml = master(EBML, uint(0x4286, 1) + uint(0x42F7, 1) + uint(0x42F2, 4)
                  + uint(0x42F3, 8) + master(0x4282, b"matroska")
                  + uint(0x4287, 4) + uint(0x4285, 2))
    return ebml + b"\x18\x53\x80\x67" + size(base + body, 8) + front + index(base)
