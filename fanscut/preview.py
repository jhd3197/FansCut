"""Watching a cut on its page: before it is made it plays from the films, and after that the
finished movie itself. Both come as short clips that a browser can play, cut when they are asked
for and kept in <data_dir>/previews. A cut that isn't in My cuts yet can be watched too."""

from __future__ import annotations

import contextlib
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import AppError, NotFoundError

from . import community, onelook
from .render import ffmpeg
from .timeline import effects

if TYPE_CHECKING:
    from .core import Core

FIRST = 6.0  # seconds of the clip that has to be there before anything plays
NEXT = 20.0  # and of the ones after it, which are cut while that one plays
LONGEST = 60.0
HEARD = ("audio", "speed", "hold", "video", "title")  # what the clips of a film don't have
KEEP_BYTES = 2_000_000_000  # of clips; the ones not watched for longest go first
# Made smaller before the colours are changed: the other way round takes five times as long.
SMALL = "scale=-2:540"


def windows(start: float, end: float) -> list[tuple[float, float]]:
    out, a, long = [], start, FIRST
    while end - a > 0.05:
        b = end if end - a < long * 1.3 else a + long  # no crumb at the end
        out.append((round(a, 3), round(b, 3)))
        a, long = b, NEXT
    return out


class Previews:
    def __init__(self, core: Core,
                 newest: Callable[[community.Repo, str], tuple[dict[str, Any], str]]):
        self.core = core
        self._newest = newest  # a cut file of a repo, as it is on GitHub now
        self._locks: dict[str, threading.Lock] = {}
        self._lock = threading.Lock()

    def _cut(self, tid: str, url: str, extra: str = "") -> tuple[dict[str, Any], str]:
        if tid:
            return self.core._timeline_ctx(tid)[:2]
        if url:
            return self._newest(community.parse_repo(url), extra or community.MAIN)
        raise AppError("say which cut to play")

    def _made(self, tid: str, doc: dict[str, Any], key: str) -> Path | None:
        if len(doc["parts"]) != 1:
            return None
        if tid:
            return next(iter(self.core.built_in_plex.built(tid)), None)
        return self.core.made.find(doc, key)

    @onelook.once()
    def pieces(self, tid: str = "", url: str = "", extra: str = "") -> dict[str, Any]:
        """What to play, in order. `scenes`: which film is on when, for the bar. `rough`: it has
        effects or a sound of its own, which only the finished movie has."""
        doc, key = self._cut(tid, url, extra)
        files, kept = self.core.kept_scenes(doc, key)
        film = self._made(tid, doc, key)
        pieces: list[dict[str, Any]] = []
        scenes: list[dict[str, Any]] = []
        at = 0.0
        for g in kept:
            a, b, src = float(g["start"]), float(g["end"]), g["src"]
            here = bool(files.get(src, (None, None))[0])
            n = effects.out_duration(a, b, g) if film else b - a
            scenes.append({"src": src, "at": round(at, 3), "dur": round(n, 3),
                           "have": here or bool(film)})
            if here and not film:
                pieces += [{"src": src, "start": x, "end": y, "at": round(at + x - a, 3)}
                           for x, y in windows(a, b)]
            at += n
        total = at
        if film:
            with contextlib.suppress(ffmpeg.FFmpegError):
                total = float(self.core.prober(str(film)).get("duration") or at)
            pieces = [{"src": "", "start": x, "end": y, "at": x} for x, y in windows(0, total)]
        return {"made": bool(film), "total": round(total, 3), "scenes": scenes, "pieces": pieces,
                "rough": not film and any(g.get(k) for g in kept for k in HEARD)}

    def clip(self, tid: str, url: str, src: str, start: float, end: float,
             extra: str = "") -> Path:
        """A piece as an MP4. `src`: one of the cut's films, or empty for the finished movie."""
        if not 0 <= start < end:
            raise AppError("the end has to come after the start")
        doc, key = self._cut(tid, url, extra)
        file: str | None
        if src:
            if src not in doc["sources"]:
                raise NotFoundError(f"{src} is not a source of this cut")
            file = self.core._source_files(key, {"sources": {src: doc["sources"][src]}})[src][0]
        else:
            film = self._made(tid, doc, key)
            file = str(film) if film else None
        if not file or not Path(file).is_file():
            raise NotFoundError("that film isn't here")
        end = min(end, start + LONGEST)
        out = self.core._preview_path(file, f"cut|{start:.3f}|{end:.3f}", "mp4")
        with self._lock:
            lock = self._locks.setdefault(out.name, threading.Lock())
        with lock:  # two pages asking for the same one cut it once
            if out.is_file():
                with contextlib.suppress(OSError):
                    out.touch()  # watched just now, so it stays
            else:
                self._make(file, start, end, out)
                self._tidy(out)
        return out

    def still(self, tid: str, url: str, extra: str = "") -> Path:
        """A picture of the cut, for the player before it plays: a cut often starts in black."""
        doc, key = self._cut(tid, url, extra)
        out = self.core.posters.scenes.still(doc, key, self._made(tid, doc, key))
        if out is None:
            raise NotFoundError("none of its films are here")
        return out

    def _make(self, file: str, start: float, end: float, out: Path) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(f".{uuid.uuid4().hex}.tmp.mp4")
        hdr = (self.core.prober(file).get("video") or {}).get("hdr") not in (None, "", "SDR")

        def cut(chain: str) -> None:
            ffmpeg.run_capture([
                self.core.cfg.ffmpeg.binary, "-v", "error", "-nostdin", "-y",
                "-ss", f"{start:.3f}", "-i", file, "-t", f"{end - start:.3f}",
                "-map", "0:v:0", "-map", "0:a:0?", "-vf", chain, "-c:v", "libx264",
                "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ac", "2", "-b:a", "160k", "-sn", "-dn", "-map_chapters", "-1",
                "-movflags", "+faststart", str(tmp)])

        try:
            try:
                cut(f"{SMALL},{ffmpeg.HDR_TO_SDR}" if hdr else SMALL)
            except ffmpeg.FFmpegError:
                if not hdr:
                    raise
                cut(SMALL)  # an ffmpeg without zscale: the plain colours
            self.core._keep(tmp, out)
        finally:
            tmp.unlink(missing_ok=True)

    def _tidy(self, new: Path) -> None:
        clips = []
        for p in new.parent.glob("*.mp4"):
            with contextlib.suppress(OSError):
                clips.append((p.stat().st_mtime, p.stat().st_size, p))
        size = sum(n for _t, n, _p in clips)
        for _t, n, p in sorted(clips, key=lambda c: c[0]):
            if size <= KEEP_BYTES:
                break
            if p != new:
                with contextlib.suppress(OSError):  # being sent right now
                    p.unlink()
                    size -= n
