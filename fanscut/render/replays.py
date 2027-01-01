"""Whole-film replay candidates. Never cut on a match alone."""

from __future__ import annotations

import html
import mmap
import re
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from marcarr.common.errors import AppError, FFmpegError

from .. import procs
from ..config import FFmpegCfg
from . import ffmpeg, replay_audio
from .subs import Cue, parse_srt

HZ = 4
WIDTH, HEIGHT = 32, 18
WINDOW = 90 * HZ
BLOCK = 300 * HZ
VERSION = 3


@dataclass(frozen=True)
class Match:
    kind: str
    start: float
    end: float
    earlier: float | None = None
    join: float | None = None
    also: tuple[str, ...] = ()


def _runs(mask: np.ndarray) -> Iterator[tuple[int, int]]:
    """Bridge up to half a second of mismatches, e.g. a changed reaction shot."""
    hits = np.flatnonzero(mask)
    if len(hits) < 7:
        return
    for run in np.split(hits, np.flatnonzero(np.diff(hits) > 3) + 1):
        if len(run) >= 7:
            yield int(run[0]), int(run[-1] + 1)


def _normal(raw: np.ndarray) -> np.ndarray:
    x = raw[:, 1:-1, 4:-4].reshape(len(raw), -1).astype(np.float32)
    x -= x.mean(axis=1, keepdims=True)
    x /= np.maximum(8 * np.sqrt(x.shape[1]), np.linalg.norm(x, axis=1, keepdims=True))
    return x


def _motion(x: np.ndarray) -> np.ndarray:
    """Use the same movement threshold on both sides of a potential match."""
    return np.linalg.norm(np.diff(x, axis=0), axis=1) >= .08


def _anchors(frames: np.ndarray, check: Callable[[], None]) -> Iterator[tuple[int, int]]:
    """Find distant candidate pairs without comparing every frame to every other one.

    Similar images tend to fall on the same side of random planes through the
    origin. Try three independent 16-bit keys, then check the pixels themselves.
    Bound the work even for a loop, keeping the first hit as well as recent ones.
    """
    planes = np.random.default_rng(17).standard_normal((48, (WIDTH - 8) * (HEIGHT - 2)),
                                                       dtype=np.float32)
    tables: list[dict[int, list[int]]] = [{}, {}, {}]
    for base in range(0, len(frames), BLOCK):
        check()
        x = _normal(frames[base:base + BLOCK + 1])
        # Index changes, not all the frames of a static pose or a fade to black.
        changing = _motion(x)
        ids = np.flatnonzero(changing & (np.einsum("ij,ij->i", x[:-1], x[:-1]) > .94))
        bits = np.einsum("ij,kj->ik", x[ids], planes) > 0
        keys = np.packbits(bits, axis=1).view("<u2")
        pairs: list[tuple[int, int]] = []
        for index, row in zip(ids.tolist(), keys.tolist(), strict=True):
            later = base + index
            hits: set[int] = set()
            for table, key in zip(tables, row, strict=True):
                previous = table.setdefault(key, [])
                hits.update(i for i in previous if later - i > WINDOW)
                if len(previous) == 6:
                    del previous[1]
                previous.append(later)
            pairs.extend((i, later) for i in hits)
        for offset in range(0, len(pairs), BLOCK):
            earlier, now = np.array(pairs[offset:offset + BLOCK]).T
            same = np.einsum("ij,ij->i", _normal(frames[earlier]), x[now - base]) >= .94
            for i in np.flatnonzero(same):
                yield int(earlier[i]), int(now[i])


def _distant(frames: np.ndarray, check: Callable[[], None]) -> Iterator[Match]:
    """Validate runs around indexed anchors at their original time separation."""
    by_lag: dict[int, list[int]] = {}
    for i, j in _anchors(frames, check):
        by_lag.setdefault(j - i, []).append(i)
    radius = 3 * HZ
    for lag, indices in by_lag.items():
        # Nearby anchors of one continuous replay need only one comparison.
        starts = np.asarray(indices)
        for group in np.split(starts, np.flatnonzero(np.diff(starts) > 2 * radius) + 1):
            check()
            a = max(0, int(group[0]) - radius)
            b = min(len(frames) - lag, int(group[-1]) + radius + 1)
            similar = np.empty(b - a, dtype=bool)
            changes = np.empty(b - a - 1, dtype=bool)
            for left in range(a, b, BLOCK):
                check()
                stop = min(b, left + BLOCK + 1)
                x = _normal(frames[left:stop])
                y = _normal(frames[left + lag:stop + lag])
                similar[left - a:stop - a] = np.einsum("ij,ij->i", x, y) >= .94
                # A held drawing with small movements can be part of a recap.
                changes[left - a:stop - a - 1] = _motion(x) & _motion(y)
            for start, end in _runs(similar):
                end = min(end, start + lag)
                if end - start < radius or similar[start:end].mean() < .60:
                    continue
                moving = changes[start:end - 1] & similar[start:end - 1] & similar[start + 1:end]
                if moving.sum() >= 2:
                    yield Match("picture", (a + start + lag) / HZ, (a + end + lag) / HZ,
                                (a + start) / HZ)


def pictures(frames: np.ndarray, check: Callable[[], None]) -> list[Match]:
    """Compare all nearby offsets and look up distant shots across the whole file."""
    candidates: list[Match] = []
    # Each block owns the *beginning* of a match. Look ahead for a repeat
    # beyond the block, with extra room for the length of the matching run.
    for base in range(0, len(frames), BLOCK):
        check()
        x = _normal(frames[base:base + BLOCK + 2 * WINDOW])
        motion = _motion(x)
        if not motion.any():
            continue
        for lag in range(3 * HZ, min(WINDOW + 1, len(x))):
            ok = np.einsum("ij,ij->i", x[:-lag], x[lag:]) >= .94
            for i, j in _runs(ok):
                # A running cycle can have many consecutive matches. Never report
                # an interval overlapping its own comparison, or a single pose.
                stop = min(j, i + lag)
                if i >= BLOCK or stop - i < 3 * HZ or ok[i:stop].mean() < .60:
                    continue
                changes = motion[i:stop - 1] & motion[i + lag:stop + lag - 1]
                if (changes & ok[i:stop - 1] & ok[i + 1:stop]).sum() < 2:
                    continue
                candidates.append(Match("picture", (base + lag + i) / HZ,
                                        (base + lag + stop) / HZ, (base + i) / HZ))
    if len(frames) > WINDOW:
        candidates.extend(_distant(frames, check))
    # A cycle can match itself at several offsets. Prefer the longest match.
    found: list[Match] = []
    covered = np.zeros(len(frames), dtype=bool)
    for m in sorted(candidates, key=lambda c: c.start - c.end):
        region = covered[round(m.start * HZ):round(m.end * HZ)]
        if region.mean() <= .5:
            region[:] = True
            found.append(m)
    return sorted(found, key=lambda m: m.start)


def freezes(frames: np.ndarray) -> list[Match]:
    """Find unusually long stills even when captions and sound carry on."""
    # Compare across block boundaries. Only the small motion mask spans the film.
    moving = np.empty(max(0, len(frames) - 1), dtype=bool)
    for i in range(0, len(moving), BLOCK):
        block = frames[i:i + BLOCK + 1].astype(np.int16)
        moving[i:i + BLOCK] = np.abs(np.diff(block, axis=0)).mean(axis=(1, 2)) > .2
    edges = np.r_[0, np.flatnonzero(moving) + 1, len(frames)]
    return [Match("freeze", float(edges[k]) / HZ, float(edges[k + 1]) / HZ)
            for k in np.flatnonzero(np.diff(edges) >= 45 * HZ)]


def combine(matches: list[Match]) -> list[Match]:
    """One review row for overlapping evidence pointing back to the same passage.

    Leave gaps between the repeats intact. A new reply can occur in that gap.
    """
    result: list[Match] = []
    active: list[int] = []
    for m in sorted(matches, key=lambda m: m.start):
        active = [i for i in active if result[i].end + .5 >= m.start]
        if m.earlier is not None:
            for i in active:
                prev = result[i]
                if prev.earlier is None:
                    continue
                # Caption boundaries and sampled frames rarely align exactly.
                if abs((m.start - m.earlier) - (prev.start - prev.earlier)) > 3:
                    continue
                if max(prev.earlier, m.earlier) >= prev.start:
                    continue
                earlier = min(prev.earlier, m.earlier)
                # A chain of short matches in a loop can otherwise grow until
                # the inferred original overlaps its own replay. Evidence for
                # the very same start may have different caption durations.
                if m.start > prev.start and m.end - prev.start > prev.start - earlier + .001:
                    continue
                kinds = dict.fromkeys((prev.kind, *prev.also, m.kind, *m.also))
                result[i] = Match(prev.kind, prev.start, max(prev.end, m.end),
                                  earlier, also=tuple(kinds)[1:])
                break
            else:
                active.append(len(result))
                result.append(m)
        else:
            result.append(m)
    return result


def lines(cues: list[Cue]) -> list[Match]:
    """Index phrases without limiting how far apart their two copies can be."""
    words: list[tuple[str, int]] = []
    for i, c in enumerate(cues):
        text = re.sub(r"<[^>]*>|\{[^}]*\}", "", html.unescape(c.text).casefold())
        words.extend((w, i) for w in re.findall(r"\w+", text))
    result: list[Match] = []
    first: dict[tuple[str, ...], int] = {}
    for i in range(len(words) - 6):
        phrase = tuple(w for w, _ in words[i:i + 7])
        if len(set(phrase)) < 5:
            # Keep the earlier eight-word test for a less diverse seven-word prefix.
            if i + 7 >= len(words) or len(set((*phrase, words[i + 7][0]))) < 5:
                continue
            phrase += (words[i + 7][0],)
        # In a sparse subtitle track two consecutive cards may be scenes
        # apart. Do not index a phrase that straddles such a break.
        if any(cues[words[j][1]].start - cues[words[j - 1][1]].end > 8
               for j in range(i + 1, i + len(phrase))):
            continue
        before = first.setdefault(phrase, i)
        if before + len(phrase) > i:
            continue
        a, b = cues[words[before][1]].start, cues[words[i][1]].start
        if b - a < 2 or cues[words[before + len(phrase) - 1][1]].end > b:
            continue
        result.append(Match("dialogue", b, cues[words[i + len(phrase) - 1][1]].end, a))
    return combine(result)


def pauses(frames: np.ndarray, cues: list[Cue], joins: list[float]) -> list[Match]:
    """A long gap *across* a source change, with little motion, merits a look.

    Gaps must be bounded on both sides by actual captions. Neither absence of
    subtitles nor an uncaptioned ending is evidence of silence.
    """
    result = []
    end = 0.0
    for cue in cues:
        if end and cue.start - end >= 30:
            seam = next((j for j in joins if end < j < cue.start), None)
            if seam is not None and cue.start <= len(frames) / HZ + .5:
                block = frames[round(end * HZ):round(cue.start * HZ), 1:-1, 4:-4]
                change = np.abs(np.diff(block.astype(np.int16), axis=0)).mean(axis=(1, 2))
                if (change < 6).mean() >= .45:
                    result.append(Match("pause", end, cue.start, join=seam))
        end = max(end, cue.end)
    return result


def subtitles(film: Path, language: str) -> Path | None:
    """A forced-only track can leave hours of apparently empty dialogue."""
    choices = [p for p in film.parent.iterdir() if p.name.startswith(film.stem + ".")
               and p.suffix.lower() == ".srt" and p.is_file()
               and "forced" not in p.name[len(film.stem):].lower().split(".")]
    def order(p: Path) -> tuple[int, str]:
        tag = p.name[len(film.stem) + 1:-4].lower()
        return (0 if language and tag.split(".")[0] == language.lower() else
                1 if tag in {"en", "eng", ""} else 2, tag)
    return min(choices, key=order, default=None)


def scan(cfg: FFmpegCfg, film: Path, sidecar: Path | None, joins: list[float],
         check: Callable[[], None] = lambda: None) -> dict[str, Any]:
    """One decode, ~36 MiB/hour with sound. Keep only the timestamps."""
    check()
    try:
        audio = bool(ffmpeg.probe(cfg, str(film.resolve())).get("audio"))
    except FFmpegError as exc:
        raise AppError("FFmpeg could not identify the streams for the replay check") from exc
    cues = (parse_srt(sidecar.read_text(encoding="utf-8-sig", errors="replace"))
            if sidecar else [])
    cues = sorted((c for c in cues if c.text and c.end > c.start), key=lambda c: c.start)
    cmd = [cfg.binary, "-nostdin", "-v", "error", "-xerror", "-threads", "4",
           "-i", str(film.resolve()), "-map", "0:V:0", "-an", "-sn", "-dn",
           "-vf", f"fps={HZ}:start_time=0,scale={WIDTH}:{HEIGHT}:flags=area,format=gray",
           "-threads", "1", "-f", "rawvideo", "-"]
    check()
    with tempfile.TemporaryFile() as tmp, tempfile.TemporaryDirectory() as folder:
        track = Path(folder) / "sound.pcm"
        if audio:
            # Keep both sampled streams on the film clock, including an initial delay.
            cmd.extend(["-map", "0:a:0", "-ac", "1", "-af",
                        f"aresample={replay_audio.RATE}:async=1:first_pts=0",
                        "-f", "s16le", str(track)])
        with procs.start(cmd, stdout=tmp, stderr=subprocess.DEVNULL) as run:
            try:
                deadline = time.monotonic() + 6 * 3600
                while run.proc.poll() is None:
                    check()
                    if time.monotonic() > deadline:
                        raise AppError("The replay check timed out")
                    try:
                        run.proc.wait(timeout=.35)
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if run.proc.poll() is None:
                    run.stop()
        count, extra = divmod(tmp.seek(0, 2), WIDTH * HEIGHT)
        if run.proc.returncode or extra or not count:
            raise AppError("FFmpeg could not read the whole film for the replay check")
        with mmap.mmap(tmp.fileno(), 0, access=mmap.ACCESS_READ) as mapped:
            frames = np.ndarray((count, HEIGHT, WIDTH), dtype="uint8", buffer=mapped)
            found = pictures(frames, check) + freezes(frames)
            found += lines(cues) + pauses(frames, cues, joins)
            del frames
        if audio:
            size = track.stat().st_size
            if size == 0 or size % 2:
                raise AppError("FFmpeg could not read the sound for the replay check")
            check()
            with (track.open("rb") as raw,
                  mmap.mmap(raw.fileno(), 0, access=mmap.ACCESS_READ) as pcm):
                samples = np.ndarray(size // 2, dtype="<i2", buffer=pcm)
                found.extend(Match("audio", *m) for m in replay_audio.matches(samples, check))
                del samples
    check()
    return {"audio": audio, "captions": bool(cues), "joins": len(joins),
            "matches": [{**asdict(m), "also": list(m.also)} for m in combine(found)]}
