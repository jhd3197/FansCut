"""The scene index of a film (camera cuts, subtitle lines, automatic scenes) as FansCut makes it
when there is no Marcarr. It is Marcarr's own reader, which comes with its package, run here as a
job. There are no tags, faces or cast in it.

One JSON file per film in the data folder; it counts as long as the film's file is the same."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from marcarr.common.jobs import JobContext

    from ..core import Core

KIND = "scene_index"


class OwnIndex:
    def __init__(self, core: Core):
        self.core = core

    @property
    def folder(self) -> Path:
        return self.core.cfg.data_dir / "scenes" / "index"

    def _name(self, video: str) -> str:
        return f"{hashlib.sha256(video.encode()).hexdigest()[:20]}.json"

    def made(self) -> set[str]:
        """The films that have one, by file name: a listing of a thousand films reads one folder."""
        return {p.name for p in self.folder.glob("*.json")} if self.folder.is_dir() else set()

    def has(self, film: Any, made: set[str]) -> bool:
        return bool(film.file) and self._name(film.file) in made

    def read(self, film: Any) -> dict[str, Any] | None:
        from marcarr.stages.index import file_identity

        path = self.folder / self._name(film.file) if film.file else None
        if path is None or not path.is_file():
            return None
        doc: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        try:
            same = doc["file"] == file_identity(film.file)
        except OSError:  # the film's drive is away; its index is still right
            same = True
        if not same:
            return None
        doc["scenes"] = [{"start": s["start"], "end": s["end"], "n": n}
                         for n, s in enumerate(doc["scenes"], 1)]
        return doc

    def submit(self, film: Any) -> dict[str, Any]:
        job: dict[str, Any] = self.core.worker.submit(
            KIND, f"Index scenes of {film.title}", {"key": film.key})
        return job

    def job(self, key: str) -> dict[str, Any] | None:
        """The newest job that read this film."""
        rows: list[dict[str, Any]] = self.core.jobs.list(limit=200)
        return next((j for j in rows if j["kind"] == KIND and j["payload"].get("key") == key), None)

    def run(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        from marcarr.stages.index import build

        film, video = self.core.scenes.file_of(payload["key"])
        ff = self.core.cfg.ffmpeg
        doc = build(video, ffmpeg=ff.binary, ffprobe=ff.probe_binary, cancel=ctx.cancel,
                    progress=ctx.progress)
        ctx.check()
        self.folder.mkdir(parents=True, exist_ok=True)
        out = self.folder / self._name(video)
        tmp = out.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        tmp.replace(out)
        lines = len(doc["lines"])
        return {"message": f"{film.title}: {len(doc['scenes'])} scenes, "
                           + (f"{lines} lines" if lines else "no text subtitles")}
