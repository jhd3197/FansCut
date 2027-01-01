"""A local, file-specific review before FansCut asks Plex to see a render."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from marcarr.common.errors import AppError, JobCancelled
from marcarr.common.fileio import atomic_write
from marcarr.common.jobs import JobContext

from .config import Config
from .models import Segment
from .render import replays

WAIT = "Check the marked scenes before adding this build to Plex."


def boundaries(scenes: list[Segment]) -> list[float]:
    elapsed = 0.0
    times = []
    for i, scene in enumerate(scenes):
        if i and scene.episode_id != scenes[i - 1].episode_id:
            times.append(round(elapsed, 3))
        elapsed += scene.duration
    return times


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _stamp(path: Path) -> tuple[str, int, int, int]:
    info = path.stat()
    return str(path.resolve()), info.st_size, info.st_mtime_ns, info.st_ino


def _identity(cfg: Config, file: Path) -> tuple[str, Path | None]:
    side = replays.subtitles(file, cfg.render.language)
    # The renderer rewrites an unchanged SRT even on a cache hit.
    caption = (side.name, hashlib.sha256(side.read_bytes()).hexdigest()) if side else None
    key = _digest([replays.VERSION, _stamp(file), caption])
    return key, side


def _path(cfg: Config, movie: Path) -> Path:
    return cfg.data_dir / "replay-checks" / (_digest(str(movie.resolve())) + ".json")


def _cached(cfg: Config, file: Path) -> dict[str, Any] | None:
    try:
        item = json.loads(_path(cfg, file).read_bytes())
        if (isinstance(item, dict) and item.get("video") == _digest(_stamp(file))
                and isinstance(item.get("boundaries"), list)
                and isinstance(item.get("report"), dict)
                and isinstance(item["report"].get("matches"), list)):
            return item
    except (OSError, ValueError):
        # An absent or unreadable cache requires a fresh check before publishing.
        return None
    return None


def _review(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not any(x["report"]["matches"] for x in items):
        return None
    return {"id": _digest(items), "parts": [x["report"] for x in items]}


def _approval(cfg: Config, files: list[Path]) -> Path:
    name = _digest([str(f.resolve()) for f in files])
    return cfg.data_dir / "replay-checks" / (name + ".approved")


def accept(cfg: Config, files: list[Path], review: str) -> None:
    """Keep the decision outside the prunable job history."""
    if review:
        atomic_write(_approval(cfg, files), review)


def _outstanding(cfg: Config, files: list[Path],
                 report: dict[str, Any] | None) -> dict[str, Any] | None:
    if report:
        try:
            if _approval(cfg, files).read_text(encoding="ascii") == report["id"]:
                return None
        except (OSError, UnicodeError):
            # Missing or unreadable approval leaves this review outstanding.
            return report
    return report


def pending(cfg: Config, files: list[Path]) -> dict[str, Any] | None:
    """The GET routes never start a decode."""
    if not cfg.render.plex_review:
        return None
    items = []
    try:
        for file in files:
            item = _cached(cfg, file)
            if item is None or item.get("key") != _identity(cfg, file)[0]:
                return None
            items.append(item)
    except OSError:
        return None
    return _outstanding(cfg, files, _review(items))


def inspect(cfg: Config, files: list[Path], ctx: JobContext | None,
            joins: list[list[float]] | None = None) -> dict[str, Any] | None:
    """Recheck a replacement even if it has the old film's name."""
    items = []
    check = ctx.check if ctx else lambda: None
    for i, file in enumerate(files):
        check()
        key, side = _identity(cfg, file)
        item = _cached(cfg, file)
        times = joins[i] if joins is not None else (item or {}).get("boundaries", [])
        if item is None or item.get("key") != key or item["boundaries"] != times:
            if ctx:
                ctx.phase(5, 5, "Checking for replays", f"File {i + 1} of {len(files)}")
            report = replays.scan(cfg.ffmpeg, file, side, times or [], check)
            if key != _identity(cfg, file)[0]:
                raise AppError("The film or its subtitles changed during the replay check")
            item = {"key": key, "video": _digest(_stamp(file)),
                    "boundaries": times or [], "report": report}
            cache = _path(cfg, file)
            cache.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(cache, json.dumps(item))
        items.append(item)
    check()
    if any(_identity(cfg, f)[0] != x["key"] for f, x in zip(files, items, strict=True)):
        raise AppError("The files changed during the replay check")
    return _review(items)


def hold(cfg: Config, files: list[Path], ctx: JobContext,
         joins: list[list[float]] | None = None, approved: str = "") -> dict[str, Any] | None:
    """Leave the render usable if checking fails, but don't request publication."""
    if not approved and (not cfg.render.plex_review or not files):
        return None
    try:
        report = inspect(cfg, files, ctx, joins)
    except JobCancelled:
        raise
    except (OSError, AppError, ValueError) as exc:
        if approved:
            raise AppError("Cannot verify the reviewed files. Run the check again.") from exc
        return {"plex_added": False, "plex": "Replay check failed. Plex update paused.",
                "replay_review": {"error": str(exc)}}
    if approved:
        if not report or report["id"] != approved:
            raise AppError("This review is out of date. Check the current build again.")
        return None
    if _outstanding(cfg, files, report) is not None:
        return {"plex_added": False, "plex": WAIT, "replay_review": report}
    return None
