"""Local replay candidates in a finished film. Never cut on a match alone.

Use a rolling window so the cost grows linearly with the runtime. Comparing
only the two sides of an edit misses a recap already in a single source.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from marcarr.common.errors import AppError

from .. import procs
from ..config import FFmpegCfg
from .subs import Cue, parse_srt

HZ = 4
WIDTH, HEIGHT = 32, 18
WINDOW = 90 * HZ
BLOCK = 300 * HZ
VERSION = 2


@dataclass(frozen=True)
class Match:
    kind: str
    start: float
    end: float
    earlier: float | None = None
    join: float | None = None


def _runs(mask: np.ndarray) -> Iterator[tuple[int, int]]:
    """Bridge up to half a second of mismatches, e.g. a changed reaction shot."""
    hits = np.flatnonzero(mask)
    if len(hits) < 7:
        return
    for run in np.split(hits, np.flatnonzero(np.diff(hits) > 3) + 1):
        if len(run) >= 7:
            yield int(run[0]), int(run[-1] + 1)


def pictures(frames: np.ndarray, check: Callable[[], None]) -> list[Match]:
    """Changing images repeated 3–90 seconds later. Exclude holds and flat colors."""
    candidates: list[Match] = []
    # Each block owns the *beginning* of a match. Look ahead for a repeat
    # beyond the block, with extra room for the length of the matching run.
    for base in range(0, len(frames), BLOCK):
        check()
        raw = frames[base:base + BLOCK + 2 * WINDOW, 1:-1, 4:-4]
        x = raw.reshape(len(raw), -1).astype(np.float32)
        motion = np.abs(np.diff(x, axis=0)).mean(axis=1) > 7
        if not motion.any():
            continue
        x -= x.mean(axis=1, keepdims=True)
        x /= np.maximum(8 * np.sqrt(x.shape[1]), np.linalg.norm(x, axis=1, keepdims=True))
        for lag in range(3 * HZ, min(WINDOW + 1, len(x))):
            ok = np.einsum("ij,ij->i", x[:-lag], x[lag:]) >= .94
            for i, j in _runs(ok):
                # A running cycle can have many consecutive matches. Never report
                # an interval overlapping its own comparison, or a single pose.
                stop = min(j, i + lag)
                if i >= BLOCK or stop - i < 3 * HZ or ok[i:stop].mean() < .60:
                    continue
                changes = motion[i:stop - 1] & ok[i:stop - 1] & ok[i + 1:stop]
                if changes.sum() < 3:
                    continue
                candidates.append(Match("picture", (base + lag + i) / HZ,
                                        (base + lag + stop) / HZ, (base + i) / HZ))
    # A cycle can match itself at several offsets. Prefer the longest match.
    found: list[Match] = []
    for m in sorted(candidates, key=lambda c: c.start - c.end):
        if not any(min(m.end, q.end) - max(m.start, q.start) > (m.end - m.start) * .5
                   for q in found):
            found.append(m)
    return found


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


def lines(cues: list[Cue]) -> list[Match]:
    """Recognise repeated wording even after a change of camera or subtitle breaks."""
    words: list[tuple[str, int]] = []
    for i, c in enumerate(cues):
        text = re.sub(r"<[^>]*>|\{[^}]*\}", "", c.text.casefold())
        words.extend((w, i) for w in re.findall(r"\w+", text))
    result: list[Match] = []
    last: dict[tuple[str, ...], int] = {}
    for i in range(len(words) - 7):
        phrase = tuple(w for w, _ in words[i:i + 8])
        if len(set(phrase)) < 5:
            continue
        first = last.get(phrase)
        last[phrase] = i
        if first is None or first + 8 > i:
            continue
        a = cues[words[first][1]].start
        b, end = cues[words[i][1]].start, cues[words[i + 7][1]].end
        if not 2 <= b - a <= 125 or cues[words[first + 7][1]].end > b:
            continue
        if result and b <= result[-1].end + .5:
            prev = result[-1]
            result[-1] = Match("dialogue", prev.start, max(prev.end, end), prev.earlier)
        else:
            result.append(Match("dialogue", b, end, a))
    return result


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
    """One decode, ~8 MiB/hour in a temporary file. Keep only the timestamps."""
    cues = (parse_srt(sidecar.read_text(encoding="utf-8-sig", errors="replace"))
            if sidecar else [])
    cues = sorted((c for c in cues if c.text and c.end > c.start), key=lambda c: c.start)
    cmd = [cfg.binary, "-nostdin", "-v", "error", "-xerror", "-threads", "4",
           "-i", str(film.resolve()), "-map", "0:v:0", "-an", "-sn", "-dn",
           "-vf", f"fps={HZ},scale={WIDTH}:{HEIGHT}:flags=area,format=gray",
           "-threads", "1", "-f", "rawvideo", "-"]
    check()
    with tempfile.TemporaryFile() as tmp:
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
        frames = np.memmap(tmp, mode="r", dtype="uint8", shape=(count, HEIGHT, WIDTH))
        try:
            found = pictures(frames, check) + freezes(frames)
            found += lines(cues) + pauses(frames, cues, joins)
        finally:
            del frames
    check()
    return {"captions": bool(cues), "joins": len(joins),
            "matches": [asdict(m) for m in sorted(found, key=lambda m: m.start)]}
