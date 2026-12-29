"""The movie of a cut that is there already, so that one press doesn't make it twice.

FansCut remembers a build by the cut in My cuts it was made for. The same cut added once more,
or a FansCut that was set up anew, knows nothing of it. The film itself does: it carries the
mark of its cut in its comment. One from before 0.1.14 has no mark, but its chapters end where
the cut goes from one film to the next, to the millisecond."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from collections.abc import Iterable, Iterator
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..render import ffmpeg
from .effects import FX_KEYS, out_duration
from .teaser import FOLDERS

if TYPE_CHECKING:
    from ..core import Core

VIDEO = (".mkv", ".mp4")
SIGN = "FansCut "  # what a mark starts with
NEAR = 0.5  # seconds a chapter may be off: lining up the films moves a cut point a little
ROUGH = 10.0  # the same for the whole film, when only its length is known
COPIED = 12.0  # seconds a scene that is copied can start before its time
LEAST = 4_000  # bytes a second: a smaller file can't be a film this long, so it isn't opened


def _kept(doc: dict[str, Any], off: set[tuple[int, int]]) -> list[dict[str, Any]]:
    return [g for si, g in enumerate(doc["parts"][0]["segments"], 1) if (1, si) not in off]


def mark(doc: dict[str, Any], off: set[tuple[int, int]]) -> str:
    """The same for every copy of a cut, whatever it is called and whoever adds it. A scene
    that is moved, or gets another sound, changes it; a note or a fingerprint doesn't."""
    films = {src: [s.get("tmdb"), s.get("edition") or ""] if s.get("kind") == "movie"
             else [doc["series"].get("title"), src] for src, s in doc["sources"].items()}
    scenes = []
    for g in _kept(doc, off):
        extra = {k: g[k] for k in (*FX_KEYS, "xfade_ms") if g.get(k)}
        if (sound := extra.get("audio")) and sound.get("src"):
            extra["audio"] = {**sound, "src": films.get(sound["src"])}
        scenes.append([films[g["src"]], float(g["start"]), float(g["end"]), extra])
    return SIGN + hashlib.sha256(json.dumps(scenes, sort_keys=True).encode()).hexdigest()[:24]


def _ends(scenes: list[dict[str, Any]]) -> list[float]:
    """Where each chapter ends: there is one for every stretch out of the same film."""
    at, out = 0.0, []
    for _src, run in groupby(scenes, key=lambda g: g["src"]):
        at += sum(out_duration(g["start"], g["end"], g) for g in run)
        out.append(at)
    return out


class Made:
    def __init__(self, core: Core):
        self.core = core
        self._read: dict[tuple[str, int, int], tuple[str, list[float]]] = {}
        self._long: dict[tuple[str, int, int], float] = {}

    def which(self, cuts: Iterable[tuple[str, dict[str, Any], str]]) -> list[str]:
        """Those of the cuts (id, doc, key) that have a finished film. For a list: the folders
        are read once for all of them."""
        films = list(self._films())
        return [tid for tid, doc, key in cuts if self.find(doc, key, films)]

    def find(self, doc: dict[str, Any], key: str,
             films: Iterable[tuple[Path, tuple[str, int, int]]] | None = None) -> Path | None:
        """The finished film of this cut. Only for a cut that is one film."""
        if len(doc["parts"]) != 1:
            return None
        # only a cut with switches has to know which films are here
        off = (self.core._toggle_state(doc, self.core._source_files(key, doc), None, None)[0]
               if doc.get("toggles") else set())
        if not (scenes := _kept(doc, off)):
            return None
        sign, ends, name = mark(doc, off), _ends(scenes), self.core._timeline_name(key, doc)
        old = None
        for film, now in self._films() if films is None else films:
            try:
                if now[2] < ends[-1] * LEAST:
                    continue
                if abs(self._length(now) - ends[-1]) > ROUGH + COPIED * len(scenes):
                    continue
                says, there = self._look(now)
            except (ffmpeg.FFmpegError, OSError, ValueError):
                continue  # it is being written, or it is no film
            if says.startswith(SIGN):
                if says == sign:
                    return film
                continue
            if len(there) != len(ends) or any(
                    abs(a - b) > NEAR for a, b in zip(there, ends, strict=True)):
                continue
            if len(ends) == 1 and name not in (film.stem, film.parent.name):
                continue  # one length is too little to tell two cuts of a film apart
            old = self._outdated() if old is None else old
            if film not in old:
                return film
        return None

    def _length(self, now: tuple[str, int, int]) -> float:
        if now not in self._long:
            self._long[now] = float(self.core.prober(now[0]).get("duration") or 0)
        return self._long[now]

    def _look(self, now: tuple[str, int, int]) -> tuple[str, list[float]]:
        if now not in self._read:
            self._read[now] = ffmpeg.comment_and_chapters(self.core.cfg.ffmpeg, now[0])
        return self._read[now]

    def _films(self) -> Iterator[tuple[Path, tuple[str, int, int]]]:
        """What FansCut may have made, each with its path, time and size: first what it put in
        Plex, then the output folder."""
        folders = [Path(i["detail"]["file"]).parent for i in self.core.plex_items("cut")
                   if i["detail"].get("file")]
        # not renders.all(): that forgets the films on a drive that is off right now
        rows = [Path(r["path"]) for r in self.core.db.query("SELECT path FROM renders")]
        seen: set[Path] = set()
        for film in (*(f for d in folders for f in _videos(d, 0)), *rows,
                     *_videos(self.core.cfg.output_dir, 2)):
            film = film.resolve()
            if film not in seen and film.suffix.lower() in VIDEO:
                seen.add(film)
                with contextlib.suppress(OSError):  # it is gone since
                    at = film.stat()
                    yield film, (str(film), at.st_mtime_ns, at.st_size)

    def _outdated(self) -> set[Path]:
        """Films without a mark whose cut was changed after they were made."""
        changed = {r["id"]: r["updated_at"] for r in
                   self.core.db.query("SELECT id, updated_at FROM timelines")}
        return {Path(f).resolve() for j in self.core.jobs.list(limit=500)
                if j["kind"] == "timeline_render" and j["status"] == "done"
                and changed.get(j["payload"].get("timeline_id"), "") > j["updated_at"]
                for f in (j["result"] or {}).get("outputs") or []}


def _videos(folder: Path, deep: int) -> Iterator[Path]:
    """The films in a folder and `deep` levels below it. Episodes and unfinished ones are not."""
    try:
        inside = sorted(os.scandir(folder), key=lambda e: e.name)
    except OSError:
        return
    for e in inside:
        if e.name.startswith("."):
            continue
        if e.is_dir():
            # what goes under a movie is a copy of a film that is somewhere else
            if deep and e.name not in FOLDERS and not e.name.startswith("Season "):
                yield from _videos(Path(e.path), deep - 1)
        elif e.name.lower().endswith(VIDEO) and not Path(e.name).stem.endswith(".part"):
            yield Path(e.path)
