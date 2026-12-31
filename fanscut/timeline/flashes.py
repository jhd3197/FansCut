"""Scenes that go on a moment too long: the picture went black, and then something else shows for a
blink, like the start of the end credits. The same at a scene's start, the other way round. In a
finished cut that is a flash between two scenes, and easy to miss in a list of times."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
from marcarr.common.errors import FFmpegError

from ..config import FFmpegCfg
from ..render import ffmpeg
from .render import corrected_map

if TYPE_CHECKING:
    from marcarr.common.jobs import JobContext

    from ..core import Core

KIND = "timeline_flashes"
FPS, WIDE, HIGH = 24, 32, 18  # small pictures are enough to tell black from not black
LOOK = 2.5  # seconds read at each edge
DARK = 24  # of 255: no spot of a black picture is brighter
BLINK = 1.0  # seconds; what shows for longer than this is meant to be there
BLACK = 0.08  # and the black before it lasts this long
AIR = 0.1  # seconds of the black that stay with the scene
HALF = 0.5 / FPS  # a picture that starts later than this before a scene's end is not in a build
AT_ONCE = 3


def flash(frames: np.ndarray) -> tuple[float, float] | None:
    """(how long something shows at the edge, how long the black behind it lasts), in seconds.
    `frames` start at the edge and go into the scene."""
    lit = frames.max(axis=(1, 2)) > DARK
    shows = int(np.argmin(lit)) if not lit.all() else len(lit)
    if not 0 < shows <= BLINK * FPS:
        return None
    black = int(np.argmax(lit[shows:])) if lit[shows:].any() else len(lit) - shows
    return (shows / FPS, black / FPS) if black >= BLACK * FPS else None


def _frames(cfg: FFmpegCfg, path: str, start: float, seconds: float) -> np.ndarray:
    # -t alone counts from the first picture it reads, which can be up to one later than `start`
    raw = ffmpeg.run_capture(
        [cfg.binary, "-v", "error", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}", "-i", path,
         "-an", "-sn", "-vf",
         f"trim=end={seconds:.4f},fps={FPS},scale={WIDE}:{HIGH}:flags=area,format=gray",
         "-f", "rawvideo", "-"], timeout=120)
    return np.frombuffer(raw, dtype=np.uint8).reshape(-1, HIGH, WIDE)


def _edges(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Where the picture jumps: not at a film's own start or end, and not where a scene goes on
    in the next one."""
    out = []
    for p, part in enumerate(doc["parts"], 1):
        segs = part["segments"]
        for n, seg in enumerate(segs, 1):
            for side, other, near in (("start", "end", segs[n - 2] if n > 1 else {}),
                                      ("end", "start", segs[n] if n < len(segs) else {})):
                t = seg.get(side)
                if t and not (near.get("src") == seg["src"] and near.get(other) == t):
                    out.append({"part": p, "segment": n, "side": side, "src": seg["src"], "t": t})
    return out


def submit(core: Core, tid: str) -> dict[str, Any]:
    title = core.get_timeline(tid)["title"]
    return core.worker.submit(KIND, f"Look for flashes in {title}", {"timeline_id": tid})


def find(core: Core, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    """Every flash in a cut, each with `better`, the time to put that edge instead."""
    doc, key, report = core._timeline_ctx(payload["timeline_id"])
    files, matched = core._source_files(key, doc), corrected_map(report)
    away = {src for src, (file, _) in files.items() if not file or not Path(file).is_file()}
    edges = [e for e in _edges(doc) if e["src"] not in away]

    def look(e: dict[str, Any]) -> dict[str, Any] | None:
        ctx.check()
        at = matched.get((e["part"], e["segment"], e["side"]), e["t"])  # in the file that is here
        first = e["side"] == "start"
        start = at if first else max(0.0, at - LOOK)
        try:
            frames = _frames(core.cfg.ffmpeg, str(files[e["src"]][0]), start,
                             LOOK if first else at - HALF - start)
        except FFmpegError:
            return {**e, "unread": True}
        hit = flash(frames if first else frames[::-1])
        if not hit:
            return None
        move = hit[0] + min(AIR, hit[1] / 2)
        return {**e, "shows": round(hit[0], 2),
                "better": round(e["t"] + (move if first else -move), 3)}

    found = _all(look, edges, ctx)
    flashes = [e for e in found if "better" in e]
    away |= {e["src"] for e in found if "unread" in e}
    many = f"{len(flashes) or 'No'} {'flash' if len(flashes) == 1 else 'flashes'}"
    return {"flashes": flashes, "not_read": sorted(away),
            "message": f"{many} at the edges of the scenes"}


def _all(look: Callable[[dict[str, Any]], dict[str, Any] | None], edges: list[dict[str, Any]],
         ctx: JobContext) -> list[dict[str, Any]]:
    found = []
    with ThreadPoolExecutor(AT_ONCE) as pool:
        for n, hit in enumerate(pool.map(look, edges), 1):
            ctx.progress(n / len(edges), f"scene edge {n} of {len(edges)}")
            if hit:
                found.append(hit)
    return found
