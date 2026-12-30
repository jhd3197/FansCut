"""A trailer, a song or a short in Plex: under its film or show, and not a film of its own.

Plex takes one only from a folder "Trailers" or "Shorts" in the film's own folder, so Add to
Plex puts a copy there. It is the one place where FansCut writes in a library: a new file, which
goes away again with the cut, and never over a file that was there. One that came as an extra
with another cut goes under the movie of that cut, wherever its scenes are from."""

from __future__ import annotations

import contextlib
import logging
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import AppError, ClientError, FFmpegError

from ..library.paths import remote_path, tail
from ..library.service import Library, same_show
from ..render import subs
from ..render.plan import safe_name
from ..virtual import plex as plexes
from .recipe import cut_type

if TYPE_CHECKING:
    from marcarr.common.jobs import JobContext

    from ..core import Core

log = logging.getLogger(__name__)

TRAILER = "trailer"


@dataclass(frozen=True)
class Kind:
    folder: str  # in the film's folder, as Plex and Jellyfin look for it
    suffix: str  # of a file next to a film, so no media server takes it for one
    word: str  # what it is called when its title is the film's own name
    said: re.Pattern[str]  # a title that says it already
    stereo: bool = True  # a few minutes that people also play in a browser or a chat


KINDS = {TRAILER: Kind("Trailers", "-trailer", "Teaser",
                       re.compile(r"\b(teaser|trailer)\b", re.I)),
         "song": Kind("Shorts", "-short", "Song", re.compile(r"\bsong\b", re.I)),
         # one side of the story, up to an hour, watched like a film; any title of its own will do
         "short": Kind("Shorts", "-short", "Short", re.compile(""), stereo=False)}
FOLDERS = {k.folder for k in KINDS.values()}
IGNORE = ".plexignore"  # in a folder of a library: what Plex leaves out when it lists the films
GONE_IN = 30.0  # seconds Plex gets to drop the old copy before the new one takes its name
SEASON = re.compile(r"(season|series|staffel|saison|temporada|stagione|specials|s)[\s._-]*\d*",
                    re.I)


def is_teaser(doc: dict[str, Any]) -> bool:
    return cut_type(doc) == TRAILER


def is_short(doc: dict[str, Any]) -> bool:
    """Whether it goes with a film, and is none itself."""
    return cut_type(doc) in KINDS


def in_stereo(doc: dict[str, Any]) -> bool:
    kind = KINDS.get(cut_type(doc))
    return kind is not None and kind.stereo


def goes_under(doc: dict[str, Any]) -> dict[str, Any] | None:
    """The film a trailer, song or short is of, as its source, {} for a show, or {"extra_of": repo}
    for one that came with another cut. None: it is no such thing, or one of several films,
    which has none to go under."""
    if not is_short(doc) or len(doc["parts"]) != 1:
        return None
    if doc.get("extra_of"):
        return {"extra_of": doc["extra_of"]}
    used = {s["src"]: doc["sources"][s["src"]] for s in doc["parts"][0]["segments"]}
    films = {str(s.get("tmdb") or src): s for src, s in used.items() if s.get("kind") == "movie"}
    if used and not films:
        return {}
    alone = len(films) == 1 and all(s.get("kind") == "movie" for s in used.values())
    return next(iter(films.values())) if alone else None


def name(doc: dict[str, Any]) -> str:
    """What the finished file is called: often the title alone is the film's own name."""
    title, kind = str(doc["title"]), KINDS[cut_type(doc)]
    return safe_name(title if kind.said.search(title) else f"{title} {kind.word.lower()}")


def set_aside(folder: Path) -> bool:
    """Has Plex leave the trailers and shorts in that folder out of the list of films. It still
    finds them for the film. Lines somebody wrote there stay. Whether there was one to add."""
    at = folder / IGNORE
    was = at.read_bytes() if at.is_file() else b""
    have = {line.strip() for line in was.splitlines()}
    new = [line for name in sorted(FOLDERS) if (line := f"{name}/*".encode()) not in have]
    if new:
        start = was if not was or was.endswith(b"\n") else was + b"\n"
        at.write_bytes(start + b"\n".join(new) + b"\n")
    return bool(new)


@dataclass
class Place:
    title: str  # the film or show
    section: dict[str, Any]
    item: str  # its page in Plex
    folder: Path
    remote: str  # that folder as Plex names it


class Trailers:
    def __init__(self, core: Core):
        self.core = core
        self._asked: set[str] = set()  # copies that were made again for Plex

    def under(self, doc: dict[str, Any], key: str) -> str:
        """What the teaser goes under. "" = it is a film of its own."""
        film = goes_under(doc)
        if film is None:
            return ""
        if repo := film.get("extra_of"):
            return self.core.main_cut(repo)[1]
        if not film:
            return self.core._timeline_series_title(key, doc)
        m = self.core.library.find_movie(film.get("tmdb"), edition=film.get("edition", ""))
        return m.title if m else str(film.get("note") or doc["title"])

    # -- where it goes ----------------------------------------------------------------
    def place(self, doc: dict[str, Any], key: str) -> Place:
        film = goes_under(doc)
        if film and film.get("extra_of"):
            return self._cut(film["extra_of"])
        return self._film(film) if film else self._show(doc, key)

    def waits(self, doc: dict[str, Any]) -> bool:
        """Whether it came with a cut that is not in Plex: it goes there once that one does."""
        repo = (goes_under(doc) or {}).get("extra_of")
        return self._cut_there(repo) is None if repo else False

    def _cut_there(self, repo: str) -> dict[str, Any] | None:
        tid = self.core.main_cut(repo)[0]
        item = self.core.built_in_plex.there(tid) if tid else None
        return item if item and item["detail"].get("seen", True) else None

    def _cut(self, repo: str) -> Place:
        """The movie of the cut it came with. FansCut put it in Plex, so it knows where."""
        tid, title = self.core.main_cut(repo)
        item = self._cut_there(repo)
        if item is None or tid is None:
            raise AppError(f"{title} is not in Plex yet, and this goes under it. Put {title} "
                           "there first")
        at, plex = item["detail"], self.core.in_plex
        films = [Path(at["file"])] if at.get("file") else self.core.built_in_plex.built(tid)
        if not films or not films[0].parent.is_dir():
            raise AppError(f"The folder with {title} isn't there, and this goes in it")
        folder = films[0].parent
        remote = at.get("folder") or remote_path(str(folder), self.core.cfg.library.path_mappings)
        if at.get("section"):
            section = {"key": at["section"], "title": at.get("library", "")}
        else:  # it was found in a library that has the output folder
            about = plex.client.metadata(item["rating_key"])
            section = {"key": str(about.get("librarySectionID") or ""),
                       "title": str(about.get("librarySectionTitle") or "")}
        return Place(title, section, str(item["rating_key"]), folder, remote)

    def ready(self, doc: dict[str, Any], key: str) -> None:
        """Fails before a build when the teaser could not go there after it."""
        at = self.place(doc, key)
        try:
            with tempfile.TemporaryFile(dir=at.folder):
                pass
        except OSError as exc:
            raise AppError(f"FansCut can't write in {at.folder}, where Plex looks for what "
                           f"belongs to {at.title}. Build it without Plex and put the "
                           "file there yourself, or let FansCut write in that folder") from exc

    def _film(self, film: dict[str, Any]) -> Place:
        library, plex = self.core.library, self.core.in_plex
        m = library.find_movie(film.get("tmdb"), edition=film.get("edition", ""))
        if m is None or not m.file:
            raise AppError("The film it is made from is not in your library")
        here = Path(m.file).parent
        shared = any(x.file and Path(x.file).parent == here and x.title != m.title
                     and x.tmdb_id != m.tmdb_id for x in library.list_movies()[0])
        for section in plex.sections():
            for entry in plex.client.movies(section["key"]):
                file = next((str(p["file"]) for media in entry.get("Media") or []
                             for p in media.get("Part") or []
                             if p.get("file") and tail(str(p["file"])) == tail(m.file)), None)
                if file is None:
                    continue
                remote = re.sub(r"[\\/][^\\/]*$", "", file)
                if shared or any(plexes.same_folder(root, remote)
                                 for root in plexes.folders(section)):
                    raise AppError(f"{m.title} shares its folder with other films. Plex shows a "
                                   "trailer only for a film in a folder of its own")
                return Place(m.title, section, str(entry["ratingKey"]), here, remote)
        raise AppError(f"{m.title} is not in Plex, so this can't go under it")

    def _show(self, doc: dict[str, Any], key: str) -> Place:
        library, plex = self.core.library, self.core.in_plex
        show = library.get_series(key)
        files = self.core._source_files(key, doc)
        file = next((f for s in doc["parts"][0]["segments"] if (f := files[s["src"]][0])), None)
        if file is None:
            raise AppError(f"The episodes it is made from are not in your library: {show.title}")
        about = {"title": show.title, "year": show.year, "tvdb_id": show.tvdb_id}
        for section in plex.sections("show"):
            found = same_show([Library._plex_series(s) for s in plex.client.shows(section["key"])],
                              about)
            if found is None:
                continue
            item = found.key.split(":", 1)[1]
            folder, remote = self._show_folder(Path(file),
                                               plexes.folders(plex.client.metadata(item)))
            if any(plexes.same_folder(root, remote) for root in plexes.folders(section)):
                raise AppError(f"{show.title} has no folder of its own, so Plex would not show "
                               "a trailer for it")
            return Place(show.title, section, item, folder, remote)
        raise AppError(f"{show.title} is not in Plex, so this can't go under it")

    def _show_folder(self, file: Path, has: list[str]) -> tuple[Path, str]:
        """The show's folder with that episode, here and in Plex. `has`: its folders there."""
        maps = self.core.cfg.library.path_mappings
        for up in file.parents:
            same = [at for at in has if tail(at).split("/")[-1] == up.name.lower()]
            if up.name and same:
                there = remote_path(str(up), maps)
                return up, next((at for at in same if plexes.below(at, there)), same[0])
        up = file.parent
        while SEASON.fullmatch(up.name):
            up = up.parent
        return up, remote_path(str(up), maps)

    # -- the copy ---------------------------------------------------------------------
    def add(self, tid: str, doc: dict[str, Any], key: str, film: Path, before: dict[str, Any],
            ctx: JobContext, kind: str) -> str:
        """Puts it there and waits until Plex shows it. What to say about it."""
        ctx.phase(1, 3, "Finding its place in Plex")
        at = self.place(doc, key)
        ctx.phase(2, 3, f"Copying it into the folder of {at.title}")
        try:
            if self._is_library(at.remote):
                set_aside(at.folder)
            copy = self._copy(film, at, doc, before)
        except OSError as exc:
            raise AppError(f"FansCut can't write in {at.folder / KINDS[cut_type(doc)].folder} "
                           f"({exc.strerror or exc}). Put {film} there yourself, then choose "
                           f"Refresh Metadata for {at.title} in Plex") from exc
        detail = {"section": at.section["key"], "library": at.section["title"], "file": str(film),
                  "remote": at.remote, "seen": False, **copy}
        self.core._remember_plex(kind, tid, at.item, at.title, detail)
        if before.get("folder"):  # up to 0.1.10 a trailer was a film of its own there
            self.core.in_plex.leave(before["section"], before["folder"])
        ctx.phase(3, 3, "Plex is looking at it")
        if not self._shown(at, copy, ctx):
            raise AppError(f"It is in {Path(copy['copy']).parent} now, but Plex does not show it "
                           "yet. Choose Add to Plex again in a minute, or Refresh Metadata "
                           f"for {at.title} in Plex")
        self.core._remember_plex(kind, tid, at.item, at.title, {**detail, "seen": True})
        return f"It is in Plex, under {at.title}"

    def _copy(self, film: Path, at: Place, doc: dict[str, Any], before: dict[str, Any]
              ) -> dict[str, Any]:
        kind, title = KINDS[cut_type(doc)], doc["title"]
        box = next((d for d in at.folder.iterdir()
                    if d.is_dir() and d.name.lower() == kind.folder.lower()),
                   at.folder / kind.folder)
        new = not box.is_dir()
        box.mkdir(exist_ok=True)
        mine = self._mine(before)
        said, own = (re.sub(r"\W", "", t).lower() for t in (title, at.title))
        base = kind.word if said == own else safe_name(title)
        taken = {p.stem.lower() for p in box.iterdir() if p != mine}
        stem, n = base, 1
        while stem.lower() in taken:
            n += 1
            stem = f"{base} {n}"
        to = box / f"{stem}{film.suffix}"
        half = to.with_name(f"{to.name}.part")  # Plex never sees half a file
        try:
            told = self._with_subtitles(film, half)
            if mine:
                mine.unlink(missing_ok=True)
            self._let_go(at, to)
            os.replace(half, to)
        finally:
            with contextlib.suppress(OSError):
                half.unlink(missing_ok=True)
        now = to.stat()
        return {"copy": str(to), "size": now.st_size, "mtime": now.st_mtime_ns,
                "subtitles": told, "made_folder": new or bool(before.get("made_folder"))}

    def _let_go(self, at: Place, copy: Path) -> None:
        """Waits until Plex has dropped the file of that name, which is gone by now. Plex knows
        a trailer by its name alone, and would show another one there as the old one for good."""
        until, ask = time.monotonic() + GONE_IN, 0.0
        with contextlib.suppress(ClientError):  # Plex is off: _shown says so
            while tail(str(copy)) in self._listed(at.item) and (now := time.monotonic()) <= until:
                if now >= ask:
                    self.core.in_plex.client.refresh_item(at.item)
                    ask = now + GONE_IN / 3
                time.sleep(2)

    def _listed(self, item: str) -> dict[str, int]:
        """What Plex shows under that film: the files (by their tail()) and how big each was
        when Plex read it, 0 when it does not say."""
        found = (self.core.in_plex.client.request("GET", f"/library/metadata/{item}/extras").get(
            "MediaContainer") or {}).get("Metadata") or []
        return {tail(str(p.get("file", ""))): int(p.get("size") or 0) for x in found
                for media in x.get("Media") or [] for p in media.get("Part") or []}

    def _with_subtitles(self, film: Path, to: Path) -> int:
        """Plex reads no subtitle files next to a trailer or a short, only what is in the video."""
        try:
            return subs.copy_with(self.core.cfg.ffmpeg, film, to)
        except FFmpegError:
            log.warning("no subtitles in the copy of %s for Plex", film.name, exc_info=True)
            shutil.copyfile(film, to)
            return 0

    def _is_library(self, remote: str) -> bool:
        """Whether that folder is one of a library, as the one of a cut FansCut built is. Plex
        knows a folder Trailers only inside a film's folder. Right in the library's own it
        takes it for more films, and each trailer is there twice."""
        return any(plexes.same_folder(root, remote) for section in self.core.in_plex.sections()
                   for root in plexes.folders(section))

    def mend(self) -> None:
        """Up to 0.1.17 a trailer under a cut was a film of its own there too: not any more."""
        if not self.core.in_plex.set_up():
            return
        copies = [i["detail"] for i in self.core.plex_items("cut") if i["detail"].get("copy")]
        for at in {str(Path(d["copy"]).parent.parent): d for d in copies}.values():
            with contextlib.suppress(OSError, AppError, ClientError):  # next time, then
                folder = Path(at["copy"]).parent.parent
                if folder.is_dir() and self._is_library(at["remote"]) and set_aside(folder):
                    self.core.in_plex.scan(at["section"], at["remote"])
        # and it had no subtitles there. Up to 0.1.18 Plex kept the old one when FansCut made it
        # again. Either way the copy is made once more
        listed: dict[str, dict[str, int]] = {}
        for item in self.core.plex_items("cut"):
            at, tid, film = item["detail"], item["ref"], item["rating_key"]
            if tid in self._asked or self._mine(at) is None:
                continue
            with contextlib.suppress(OSError, AppError, ClientError):
                if "subtitles" in at:
                    if film not in listed:
                        listed[film] = self._listed(film)
                    again = listed[film].get(tail(at["copy"])) not in (None, 0, at["size"])
                else:
                    again = any(f == Path(at["file"]) and subs.written_for(f)
                                for f in self.core.built_in_plex.built(tid))
                if again:
                    self._asked.add(tid)
                    self.core.built_in_plex.submit(tid)

    @staticmethod
    def _mine(detail: dict[str, Any]) -> Path | None:
        """The copy made before, unless it is gone or someone put another file in its place."""
        if not detail.get("copy"):
            return None
        at = Path(detail["copy"])
        try:
            now = at.stat()
        except OSError:
            return None
        return at if (now.st_size, now.st_mtime_ns) == (detail["size"], detail["mtime"]) else None

    def _shown(self, at: Place, copy: dict[str, Any], ctx: JobContext) -> bool:
        """Has Plex look at the folder, and at the film again: a scan alone finds no trailer.
        One of another size is the copy from before."""
        plex, name = self.core.in_plex, tail(copy["copy"])
        until, ask = time.monotonic() + plexes.FOUND_IN, 0.0
        while True:
            now = time.monotonic()
            if now >= ask:
                plex.scan(at.section["key"], at.remote)
                plex.client.refresh_item(at.item)
                ask = now + 2 * plexes.ASK_AGAIN
            if self._listed(at.item).get(name) in (0, copy["size"]):
                return True
            if now > until:
                return False
            ctx.check()
            time.sleep(2)

    def remove(self, item: dict[str, Any]) -> None:
        """Takes the copy away again. What was built stays in the output folder."""
        detail = item["detail"]
        mine = self._mine(detail)
        if mine is None:
            return
        with contextlib.suppress(OSError):  # the drive is off: the file stays
            mine.unlink()
            if detail.get("made_folder"):
                mine.parent.rmdir()  # only when nothing else is in it
        if self.core.in_plex.set_up():
            with contextlib.suppress(ClientError):  # Plex is off: it finds out at its next scan
                self.core.in_plex.scan(detail["section"], detail["remote"])
                self.core.in_plex.client.refresh_item(item["rating_key"])


__all__ = ["FOLDERS", "KINDS", "TRAILER", "Place", "Trailers", "goes_under", "in_stereo",
           "is_short", "is_teaser", "name"]
