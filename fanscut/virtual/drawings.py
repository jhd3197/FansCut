"""Drawn intermissions: the scenes in ui/src/lib/intermissions/cards.js, as short films.

A scene names the film that comes next, so each one is drawn for its film. The browser does
the drawing (it is canvas code) and sends the frames; they are kept here as one small file
per scene and title. Joining films then fits that file to the films' own format, which needs
no browser. Until a scene is drawn, the plain card (cards.py) stands in for it.
"""

from __future__ import annotations

import functools
import hashlib
import json
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import AppError

from ..render import ffmpeg

if TYPE_CHECKING:
    from ..core import Core

PLAIN = "plain"
VERSION = 1  # raise when a scene changes: it is drawn again
WIDTH, HEIGHT, FRAMES, RATE = 1920, 816, 288, "24000/1001"
SECONDS = FRAMES * 1001 / 24000
MOST = 300_000_000  # bytes of frames for one scene
UNUSED = 86_400  # seconds a drawing nobody uses is kept: it may be on its way into a movie


@functools.lru_cache(maxsize=1)
def styles() -> tuple[dict[str, str], ...]:
    """Every scene: {id, name, group}."""
    return tuple(json.loads((Path(__file__).parent / "intermissions.json").read_text("utf-8")))


def known(style: str) -> str:
    if style != PLAIN and style not in {s["id"] for s in styles()}:
        raise AppError(f"there is no intermission called {style!r}")
    return style


class Drawings:
    def __init__(self, core: Core):
        self.core = core

    @property
    def folder(self) -> Path:
        return self.core.cfg.data_dir / "virtual" / "drawings"

    def _path(self, style: str, title: str) -> Path:
        name = json.dumps([VERSION, known(style), " ".join(title.split())])
        return self.folder / f"{hashlib.sha256(name.encode()).hexdigest()[:20]}.mkv"

    def find(self, style: str, title: str) -> Path | None:
        """The scene for the film called `title`, when it has been drawn."""
        if style == PLAIN:
            return None
        path = self._path(style, title)
        return path if path.is_file() else None

    def missing(self, style: str, titles: list[str]) -> list[str]:
        if style == PLAIN:
            return []
        return [t for t in dict.fromkeys(titles) if not self.find(style, t)]

    def keep(self, style: str, title: str, frames: Path) -> None:
        """Keep a scene from its frames: JPEG pictures, one after the other in one file."""
        if style == PLAIN or not title.strip():
            raise AppError("which intermission, and for which film?")
        out = self._path(style, title)
        part = out.with_name(f"{out.stem}.{time.time_ns()}.part.mkv")
        cfg = self.core.cfg.ffmpeg
        try:
            ffmpeg.run_capture([
                cfg.binary, "-nostdin", "-v", "error", "-y", "-f", "image2pipe",
                "-c:v", "mjpeg", "-framerate", RATE, "-i", str(frames), "-an",
                "-vf", "scale=out_color_matrix=bt709:out_range=tv,setsar=1,format=yuv420p",
                "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "15", "-g", "48", str(part)])
            info: dict[str, Any] = ffmpeg.probe(cfg, str(part))
            video = info.get("video") or {}
            if (video.get("width"), video.get("height")) != (WIDTH, HEIGHT) \
                    or abs((info.get("duration") or 0) - SECONDS) > 0.1:
                raise AppError(f"an intermission is {FRAMES} pictures of {WIDTH} x {HEIGHT}")
            part.replace(out)
        except ffmpeg.FFmpegError as exc:
            raise AppError("these are not the pictures of an intermission") from exc
        finally:
            part.unlink(missing_ok=True)

    def clean(self, used: set[tuple[str, str]]) -> None:
        """Delete the scenes no virtual movie uses (`used`: style and title of each)."""
        if not self.folder.is_dir():
            return
        kept = {self._path(style, title).name for style, title in used if style != PLAIN}
        for p in self.folder.iterdir():
            if p.name not in kept and time.time() - p.stat().st_mtime > UNUSED:
                p.unlink(missing_ok=True)
