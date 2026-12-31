"""Expose one chapter of an MP4 as a seekable MKV without copying its media.

A keyframe can share a cluster with the preceding shot. Select samples from the
MP4 tables first, then let the usual virtual film writer make new clusters and cues.
Adjacent chapters use the same boundary for each track so no packets are repeated.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import mkv, mp4
from .ebml import AUDIO, AVC, HEVC, SUBTITLE, VIDEO, MkvError

TOLERANCE = 25  # ms, at most half a frame at 20 fps


@dataclass(frozen=True)
class _Source:
    path: Path
    size: int
    modified: int
    inode: int

    def check(self, st: os.stat_result) -> None:
        if (st.st_size, st.st_mtime_ns, st.st_ino) != (self.size, self.modified, self.inode):
            raise OSError("the chapter's source file has changed")


@dataclass(frozen=True)
class Chapter:
    source: _Source
    film: mp4.Film

    @property
    def size(self) -> int:
        return self.film.size

    @property
    def duration(self) -> int:
        """Playback length in milliseconds, including the last audio packet."""
        return self.film.duration

    def read(self, offset: int, length: int) -> Iterator[bytes]:
        """Read a byte range. Each request has its own handle for concurrent seeks."""
        if offset < 0 or length < 0:
            raise ValueError("negative chapter byte range")
        stop = min(self.size, offset + length)
        with self.source.path.open("rb", buffering=0) as f:
            self.source.check(os.fstat(f.fileno()))
            while offset < stop:
                n = min(mkv.CHUNK, stop - offset)
                data = self.film.read(f, offset, n)
                if len(data) != n:
                    raise OSError("the chapter's source file is incomplete")
                yield data
                offset += n


@lru_cache(maxsize=4)
def _tracks(source: _Source) -> list[mp4.Track]:
    with source.path.open("rb") as f:
        if not mp4.is_mp4(f.read(8)):
            raise ValueError("virtual chapters need an MP4 or MOV file")
    tracks = mp4.Film.read_tracks(str(source.path))
    if not any(t.kind == VIDEO for t in tracks) or not any(t.kind == AUDIO for t in tracks):
        raise ValueError("virtual chapters need both picture and sound")
    return tracks


def _boundary(source: _Source, track: mp4.Track, at: int) -> int:
    """The nearest sample must itself start an independent group of pictures."""
    delta = np.abs(track.ms - at)
    i = int(delta.argmin())
    if delta[i] > TOLERANCE:
        raise ValueError(f"no sample close to the chapter mark at {at} ms")
    if track.kind == VIDEO:
        video = mkv.read_track(track.raw)
        if video.codec not in (AVC, HEVC):
            raise ValueError("virtual chapters need H.264 or HEVC video")
        # The sync flag alone can describe an open GOP, with dependencies across the cut.
        if track.keys[i]:
            width = mkv.param_sets(video.codec, video.private)[1]
            with source.path.open("rb") as f:
                f.seek(int(track.at[i]))
                block = f.read(min(int(track.sizes[i]), mkv.CHUNK))
            _, nal = next(mkv._pictures(block, video.codec, width), (0, -1))
            independent = nal == 5 if video.codec == AVC else 16 <= nal <= 20
            if independent:
                return int(track.ms[i])
        raise ValueError(f"no independent keyframe at the chapter mark at {at} ms")
    return int(track.ms[i])


@lru_cache(maxsize=32)
def _chapter(source: _Source, start: int, end: int) -> Chapter:
    tracks = _tracks(source)
    media = [t for t in tracks if t.kind != SUBTITLE]
    duration = max(int((t.ms + t.lasts).max()) for t in media)
    if end > duration + TOLERANCE:
        raise ValueError("chapter ends after the film")
    # A chapter can end with the last audio packet, a fraction of a frame from EOF.
    last = end >= duration - TOLERANCE
    first = {t.number: _boundary(source, t, start) for t in media}
    base = min(first.values())
    selected = []
    for t in tracks:
        if t.kind == SUBTITLE:
            # A line may already be on screen at the start of this episode.
            a, b = base, duration if last else end
            keep = (t.ms < b) & (t.ms + t.lasts > a)
            if not keep.any():
                continue
            ms = np.maximum(a, t.ms[keep])
            lasts = np.minimum(b, t.ms[keep] + t.lasts[keep]) - ms
        else:
            a, b = first[t.number], duration if last else _boundary(source, t, end)
            keep = (t.ms >= a) & (t.ms < b)
            ms, lasts = t.ms[keep], t.lasts[keep]
            if not len(ms) or ms[0] != a or abs(int((ms + lasts).max()) - b) > TOLERANCE:
                raise ValueError("the chapter does not contain complete picture and sound")
        selected.append(mp4.Track(t.number, t.kind, t.raw, ms - base, t.at[keep],
                                  t.sizes[keep], t.keys[keep], lasts))
    source.check(source.path.stat())
    return Chapter(source, mp4.Film(str(source.path), selected))


def chapter(path: Path, start_ms: int, end_ms: int) -> Chapter:
    """Open one half-open interval. Raise ValueError if it cannot play independently."""
    if not 0 <= start_ms < end_ms:
        raise ValueError("invalid chapter start or end")
    try:
        path = path.resolve()
        st = path.stat()
        source = _Source(path, st.st_size, st.st_mtime_ns, st.st_ino)
        return _chapter(source, start_ms, end_ms)
    except (MkvError, OSError) as exc:
        raise ValueError(f"could not open this chapter: {exc}") from exc
