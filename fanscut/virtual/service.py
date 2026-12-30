"""Virtual movies as the app sees them: saved choices, preparing, and the served files.

"Prepare" is a job: it checks that the films fit together, reads where everything is in
each file (once per file) and makes the intermissions. Its result names the exact files
and cut times, so playing one later needs no library, only the films themselves.

A show can be one too: its "films" are then episodes, and a second job finds where each
one's story starts and ends. That is a suggestion; nothing is left out until it is saved.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from email.utils import formatdate
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import AppError, FFmpegError, NotFoundError
from marcarr.common.jobs import JobContext

from ..art import art_ref
from ..categories.lists import scene_for
from ..library import known, scan
from ..library.check import TEMP_NAME
from ..models import Movie
from ..render import ffmpeg
from ..render.plan import safe_name
from ..schema import dumps
from ..timeline import anchors, recipe
from . import (
    cards,
    covers,
    drawings,
    finder,
    joins,
    mkv,
    points,
    sharing,
    soundtracks,
)
from . import copies as converting
from .check import Area, Film, Report, check
from .episodes import EpisodeFile, files_of, ident
from .fit import Fit, alike, fitted, lit_area, picture_area
from .fit import part as fit_part
from .readymade import ReadyMade
from .sharper import KIND as SHARPER
from .sharper import Sharper

if TYPE_CHECKING:
    from ..core import Core

log = logging.getLogger("fanscut.virtual")

KIND = "virtual_prepare"
POINTS = "virtual_points"
COPIES = "virtual_copies"
CUT_FILE = "cut.json"  # what a movie was made from, in its folder
MAX_FILMS = 500  # a long show; films are never near it
KEPT_LAYOUTS = 4  # joined files held in memory; each is a few MB
DEFAULTS: dict[str, Any] = {"credits_seconds": 15, "intermission": True, "style": drawings.PLAIN,
                            "intermission_seconds": 12}
COVER = "slices"
LOOK_AGAIN = 20  # seconds a played movie's files are taken to be the same; players ask often
EARLY = 6.0  # seconds: a start this much before the picked one is worth a word
AT_ONCE = 32  # files looked at side by side: on a network drive nearly all of it is waiting
SAME_LENGTH = 1.0  # seconds: a replaced episode this close keeps its start and end
MAKERS = max(1, min(6, (os.cpu_count() or 4) // 4))  # join clips made side by side
AROUND = 5000  # ms before and after a join that its preview shows
EXTRA = re.compile(r"\b(sample|trailer|featurette|behind the scenes|deleted)\b", re.IGNORECASE)


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def _hash(facts: Any) -> str:
    return hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()[:20]


def _stats(paths: list[str]) -> list[tuple[int, float] | OSError]:
    """(size, modified) of each file, or why not. Side by side: a busy network drive takes
    half a second for each, and a player waits for this when somebody jumps."""
    def look(path: str) -> tuple[int, float] | OSError:
        try:
            st = os.stat(path)
            return st.st_size, st.st_mtime
        except OSError as exc:
            return exc
    with ThreadPoolExecutor(AT_ONCE) as ex:
        return list(ex.map(look, paths))


def _choices(title: str, doc: dict[str, Any]) -> str:
    """Changes with everything that means preparing again: all but the cover, and whether
    better copies are wanted, which plays once they are made."""
    return _hash([title, {k: v for k, v in doc.items()
                          if k not in ("cover", "own_cover", "sharper")}])


def _name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def _called(cut: dict[str, Any], src: str) -> str:
    """What to call an entry of a cut file that isn't here. A cut file may leave titles out."""
    about = cut["sources"][src]
    return str(about.get("note") or finder.title_of(about.get("tmdb")) or src)


def _is_card(part: dict[str, Any]) -> bool:
    """An intermission among the parts; movies prepared before shows could be joined have
    no `kind`."""
    return str(part.get("kind") or ("film" if part["chapter"] else "card")) == "card"


def _join(doc: dict[str, Any], i: int) -> str:
    """How film `i` follows the one before it: as chosen, or by itself. A show's episodes
    get a join clip once the end of the one before is saved: until then nothing is left out.
    Many open cold, so a start is not needed."""
    f = doc["films"][i]
    if f.get("join"):
        return str(f["join"])
    if doc["intermission"]:
        return joins.CARD
    ready = doc.get("series") and doc["films"][i - 1]["credits"] is not None
    return joins.BEST if ready else joins.STRAIGHT


def _asked(doc: dict[str, Any], i: int) -> list[Any]:
    """What the join into film `i` was made from: it is another one when this changes."""
    before, f = doc["films"][i - 1], doc["films"][i]
    end = before["credits"]
    return [ident(before), ident(f), _join(doc, i), f.get("start"),
            None if end is None else end + doc["credits_seconds"]]


def _carded(doc: dict[str, Any]) -> list[str]:
    """The films with an intermission in front of them."""
    return [f["title"] for i, f in enumerate(doc["films"]) if i and _join(doc, i) == joins.CARD]


@lru_cache(maxsize=64)  # the finder tries the same films in many arrangements
def _head(path: str, _size: int, _changed: int) -> mkv.Head:
    return mkv.read_head(path)


@dataclass
class Stamp:
    """A file as it was when something was found out about it."""

    path: str
    size: int
    mtime: float


@dataclass
class Picked:
    """The file to play for each film, and whether they fit together."""

    paths: list[str]
    films: list[Film]  # empty when a file can't be used at all
    report: Report
    copies: list[list[str]]  # per film: every file it could play
    titles: list[str]


class VirtualService:
    def __init__(self, core: Core):
        self.core = core
        self._layouts: dict[str, mkv.Layout] = {}  # signature -> layout, oldest first
        self._looked: dict[str, float] = {}  # signature -> when its files were last compared
        self._lengths: dict[str, float | None] = {}  # film -> its length, for busy moments
        self._renewed: dict[str, str] = {}  # show -> the files it was last prepared again for
        self._lock = threading.Lock()
        self._drawing = threading.Lock()
        self.drawings = drawings.Drawings(core)
        self.converted = converting.Copies(core)
        self.soundtracks = soundtracks.Soundtracks(core)
        self.sharper = Sharper(core)
        self.readymade = ReadyMade(lambda: core.community_list()[1], core.community_file)

    # -- saved choices ----------------------------------------------------------------
    def _row(self, vid: str) -> dict[str, Any]:
        r = self.core.db.one("SELECT * FROM virtuals WHERE id = ?", (vid,))
        if r is None:
            raise NotFoundError(f"virtual movie {vid} not found")
        return {**dict(r), "doc": {**DEFAULTS, **json.loads(r["doc"])},
                "built": json.loads(r["built"]), "points": json.loads(r["points"])}

    def _title(self, title: str, vid: str = "") -> str:
        """The title, made unique: it names the folder and file a player sees."""
        title = title.strip()
        if not title:
            raise AppError("give it a name")
        taken = {safe_name(r["title"]).lower() for r in self.core.db.query(
            "SELECT title FROM virtuals WHERE id != ?", (vid,))}
        out, n = title, 2
        while safe_name(out).lower() in taken:
            out, n = f"{title} ({n})", n + 1
        return out

    def _films(self, films: list[dict[str, Any]], using: dict[str, Any] | None = None,
               saved: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """The films as saved. `using`: what is played for each one now, so that a credits
        point stays with the file it was picked in. `saved`: how they were before; points
        that are sent back as they were belong to the file they were picked in, which may
        not be the one that is there now."""
        before = {ident(f): f for f in saved or []}
        lengths = {k: u["duration"] for k, u in (using or {}).items()}
        if not 2 <= len(films) <= MAX_FILMS:
            raise AppError(f"pick between 2 and {MAX_FILMS} films or episodes")
        library = self._entries(films)
        out: list[dict[str, Any]] = []
        for f in films:
            m = library.get(ident(f))
            if m is None:
                raise NotFoundError(f"episode {f['episode']} not found" if f.get("episode")
                                    else f"movie {f['key']} not found")
            start, at = f.get("start") or None, f.get("credits")
            length = lengths.get(ident(f)) or self._duration(m, False)
            at = None if at is None else round(float(at), 3)
            start = None if start is None else round(float(start), 3)
            old = before.get(ident(f))
            same = old is not None and (start, at) == (old.get("start"), old["credits"])
            if at is not None and length and at >= length and not same:
                raise AppError(f"{m.title} ends before {at:.0f} s")
            if start is not None and not same \
                    and start >= min(x for x in (at, length, start + 1) if x):
                raise AppError(f"{m.title} would start after its end")
            name = f.get("file") or ""
            if name and name not in [_name(p) for p in self.copies(m, library.values())]:
                raise NotFoundError(f"{m.title} has no file called {name!r}")
            row = {"key": m.key, "title": m.title, "year": m.year, "credits": at, "file": name,
                   "tmdb": m.tmdb_id if isinstance(m, EpisodeFile) else finder.tmdb_of(m)}
            if start is not None:
                row["start"] = start
            if isinstance(m, EpisodeFile):
                row |= {"episode": m.episode, "season": m.season}
                if start is not None or at is not None:
                    # another file later: are they still right?
                    row["length"] = old["length"] if same and old and old.get("length") else length
            if f.get("join") and out:  # nothing comes before the first one
                row["join"] = f["join"]
            out.append(row)
        if len({ident(f) for f in out}) < len(out):
            raise AppError("a film is in the list twice")
        return out

    def _show(self, key: str) -> dict[str, EpisodeFile]:
        return {e.episode: e for e in files_of(key, self.core.library.episodes(key))}

    def _entries(self, films: list[dict[str, Any]]) -> dict[str, Any]:
        """The library's entry for each film and episode, by `ident`."""
        out: dict[str, Any] = {}
        if not all(f.get("episode") for f in films):
            out = {m.key: m for m in self.core.library.list_movies(merged=False)[0]}
        for key in dict.fromkeys(f["key"] for f in films if f.get("episode")):
            out |= {ident({"key": key, "episode": k}): e for k, e in self._show(key).items()}
        return out

    def create(self, title: str, movies: list[str], collection: str = "",
               intermission: bool | None = None, series: str = "",
               seasons: list[int] | None = None, copies: bool = False) -> dict[str, Any]:
        """From films, a whole collection, or a show's episodes (all but the specials, or
        the `seasons` asked for). `copies`: make a copy that fits of each one that doesn't."""
        if collection:
            name, found = self.core._collection_movies(collection)
            title, movies = title or name, movies or [m.key for m in found if m.file]
        doc = {**DEFAULTS, "intermission": intermission is not False}
        if series:
            title = title or self.core.library.get_series(series).title
            doc |= {"series": series, "intermission": bool(intermission), "credits_seconds": 0,
                    "cover": f"film:{series}", "films": self._films([
                        {"key": series, "episode": e.episode} for e in self._show(series).values()
                        if e.file and (e.season in seasons if seasons else e.season > 0)])}
        else:
            doc["films"] = self._films([{"key": k} for k in movies])
            doc["style"] = scene_for(f["tmdb"] for f in doc["films"])
        vid = self._insert(title, doc)
        self.submit(vid, copies)
        if series:
            self.submit_points(vid)
        return self.view(vid)

    def _insert(self, title: str, doc: dict[str, Any]) -> str:
        vid, now = uuid.uuid4().hex[:12], _now()
        self.core.db.execute(
            "INSERT INTO virtuals (id, title, doc, created_at, updated_at) VALUES (?,?,?,?,?)",
            (vid, self._title(title), dumps(doc), now, now))
        return vid

    def update(self, vid: str, changes: dict[str, Any]) -> dict[str, Any]:
        row = self._row(vid)
        films = None
        if changes.get("films") is not None:  # may ask the library: before anything is locked
            using = {u["key"]: u for u in row["built"].get("films", [])}
            films = self._films(changes["films"], using, row["doc"]["films"])
            for f in films:
                if f["credits"] is not None and not f["file"] and not f.get("episode") \
                        and f["key"] in using:
                    f["file"] = using[f["key"]]["name"]
        with self.core.db.transaction():  # another save or a job may have come in between
            row = self._row(vid)
            doc = {**row["doc"], **{k: v for k, v in changes.items()
                                    if k in DEFAULTS and v is not None}}
            if films is not None:
                doc["films"] = films
            drawings.known(doc["style"])
            title = row["title"]
            if changes.get("title") is not None:
                title = self._title(changes["title"], vid)
            if changes.get("cover"):
                doc["cover"] = self._style(changes["cover"], doc)
            if doc.get("cover", "").startswith("film:") and doc["cover"] not in [
                    f"film:{f['key']}" for f in doc["films"]]:
                doc["cover"] = COVER  # that film was taken out
            self.core.db.execute(
                "UPDATE virtuals SET title = ?, doc = ?, updated_at = ? WHERE id = ?",
                (title, dumps(doc), _now(), vid))
        if _choices(title, doc) != _choices(row["title"], row["doc"]):
            self.submit(vid)
        before = {ident(f) for f in row["doc"]["films"]}
        if doc.get("series") and any(ident(f) not in before | set(row["points"])
                                     for f in doc["films"]) \
                and not self._busy(vid, POINTS):
            self.submit_points(vid)  # an episode nobody has looked at
        return self.view(vid)

    def delete(self, vid: str) -> None:
        row = self._row(vid)
        self.core.db.execute("DELETE FROM virtuals WHERE id = ?", (vid,))
        for j in self.core.jobs.list(limit=200):
            if j["kind"] in (KIND, POINTS, COPIES, SHARPER) \
                    and j["status"] in ("queued", "running") \
                    and j["payload"].get("virtual_id") == vid:
                self.core.worker.cancel(j["id"])
        with self._lock:
            self._layouts.pop(row["built"].get("signature", ""), None)
        self._renewed.pop(vid, None)
        shutil.rmtree(self._folder(vid), ignore_errors=True)  # its intermissions
        used = {f["path"] for r in self.core.db.query("SELECT built FROM virtuals")
                for f in json.loads(r["built"]).get("parts", [])}
        for r in self.core.db.query("SELECT DISTINCT path FROM mkv_facts WHERE kind != 'area'"):
            if r["path"] not in used:
                self.core.db.execute("DELETE FROM mkv_facts WHERE path = ? AND kind != 'area'",
                                     (r["path"],))
        self._sweep()

    def _sweep(self) -> None:
        """Delete the converted copies that no virtual movie has a use for."""
        films: set[str] = set()
        playing: set[str] = set()
        for r in self.core.db.query("SELECT doc, built FROM virtuals"):
            films |= {ident(f) for f in json.loads(r["doc"])["films"]}
            for p in json.loads(r["built"]).get("parts", []):
                playing |= {p["path"], *(m["path"] for m in p.get("made", []))}
        self.soundtracks.sweep(films, playing)
        for path in [*self.converted.sweep(films, playing), *self.sharper.sweep(films, playing)]:
            self.core.db.execute("DELETE FROM mkv_facts WHERE path = ?", (path,))

    @contextlib.contextmanager
    def _cleaned(self, vid: str) -> Iterator[None]:
        """For a job: when its movie was deleted meanwhile, what it made goes too."""
        try:
            yield
        finally:
            if self.core.db.one("SELECT id FROM virtuals WHERE id = ?", (vid,)) is None:
                shutil.rmtree(self._folder(vid), ignore_errors=True)
                self._sweep()

    def _folder(self, vid: str) -> Path:
        return self.core.cfg.data_dir / "virtual" / vid

    # -- what the pages show --------------------------------------------------------------
    def _job(self, vid: str, kind: str = KIND,
             jobs: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
        """The newest job of this kind for this virtual movie: preparing, by default. While
        it waits for an older one of the same movie, that one: it is what makes progress.
        `jobs`: the newest ones, for who asks about several movies."""
        newest: dict[str, Any] | None = None
        for j in self.core.jobs.list(limit=200) if jobs is None else jobs:
            if j["kind"] == kind and j["payload"].get("virtual_id") == vid:
                newest = newest or j
                if newest["status"] != "queued":
                    break
                if j["status"] == "running":
                    return dict(j)
        return newest

    def _going(self, vid: str, kind: str) -> dict[str, Any] | None:
        """A job of this kind that is not done: waiting, running, or failed."""
        job = self._job(vid, kind)
        return ({k: job[k] for k in ("id", "status", "progress", "message")}
                if job and job["status"] in ("queued", "running", "failed") else None)

    def _busy(self, vid: str, kind: str = KIND) -> bool:
        job = self._job(vid, kind)
        return bool(job and job["status"] in ("queued", "running"))

    def _signature(self, row: dict[str, Any], found: list[Any], playing: list[str]) -> str:
        """Changes when the choices, a film's path in the library or a played file change."""
        files = [*(m.file if m else None for m in found), *playing]
        paths = sorted({f for f in files if f})
        seen = dict(zip(paths, _stats(paths), strict=True))
        facts: list[Any] = [mkv.INDEX_VERSION, _choices(row["title"], row["doc"])]
        for f in files:
            now = seen.get(f or "")
            facts.append([f, None, None] if now is None or isinstance(now, OSError)
                         else [f, *now])
        return _hash(facts)

    def _files(self, doc: dict[str, Any]) -> tuple[list[Any], str]:
        """(each film's library entry, or None when it isn't there; why the library could
        not be read in full, "" = it was)."""
        library: dict[str, Any] = {}
        errors: dict[str, str] = {}
        if not all(f.get("episode") for f in doc["films"]):
            found, errors = self.core.library.list_movies(merged=False)
            library = {m.key: m for m in found}
        for key in dict.fromkeys(f["key"] for f in doc["films"] if f.get("episode")):
            try:
                library |= {ident({"key": key, "episode": k}): e
                            for k, e in self._show(key).items()}
            except AppError as exc:
                errors = {**errors, key: str(exc)}
        out = [library.get(ident(f)) for f in doc["films"]]
        return out, "; ".join(errors.values()) if None in out else ""

    def _duration(self, m: Any, busy: bool) -> float | None:
        """A film's length: the library's, or the file's when the library doesn't say."""
        if m is None or m.duration or not m.file:
            return m.duration if m else None
        if not (busy and m.file in self._lengths):
            self._lengths[m.file] = self.length(m.file)
        return self._lengths[m.file]

    def view(self, vid: str) -> dict[str, Any]:
        row = self._row(vid)
        doc, built = row["doc"], row["built"]
        found, offline = self._files(doc)
        # one from a cut file is prepared once its starts and ends are found
        job = self._job(vid, POINTS if doc.get("cut") else KIND)
        active = bool(job and job["status"] in ("queued", "running"))
        # with the library unreachable, go by what was prepared: it still plays. While a job
        # reads the films the disk is too busy to be asked about each one on every poll.
        using = {u["key"]: u for u in built.get("films", [])}
        current = not active and (
            bool(offline and built.get("parts")) or built.get("signature") ==
            self._signature(row, found, [
                *(u["path"] for u in using.values()),
                *(u["sharp"] for u in using.values() if u.get("sharp"))]))
        if active:
            state = "preparing"
        elif current:
            state = "blocked" if built["problems"] else "ready"
        else:
            state = "failed" if job and job["status"] == "failed" else "changed"
        out: dict[str, Any] = {
            "id": vid, "title": row["title"], "state": state, "updated_at": row["updated_at"],
            "series": doc.get("series", ""),
            **{k: doc[k] for k in DEFAULTS},
            "films": [{**f, "id": ident(f), "duration": using.get(ident(f), {}).get("duration")
                       or self._duration(m, active), "art": art_ref(m) if m else None,
                       "on_disk": bool(m and m.file),
                       "playing": using.get(ident(f), {}).get("name"),
                       "converted": self.converted.is_one(using.get(ident(f), {}).get("path", "")),
                       "copies": using.get(ident(f), {}).get("copies", []), "fix": None}
                      for f, m in zip(doc["films"], found, strict=True)],
            "problems": built.get("problems", []) if current else [],
            "notes": built.get("notes", []) if current else [],
            "warnings": built.get("warnings", []) if current else [],
            "job": {k: job[k] for k in ("id", "status", "progress", "message")} if job else None,
            "file": f"{self.name(row)}/{self.name(row)}.mkv", "platform": os.name,
            "cover": doc.get("cover", COVER), "cover_v": self._cover_name(row["title"], doc),
            "covers": [*([{"id": covers.OWN, "name": "Your own"}] if doc.get("own_cover") else []),
                       *({"id": k, "name": v} for k, v in covers.STYLES.items())],
            "served": bool(built.get("parts")),  # the last good version plays meanwhile
            # Add to Plex makes the copies it needs first
            "mends": bool(current and doc.get("ready") and self._fixable(built)),
        }
        for fix in built.get("fixes", []) if current else []:
            out["films"][fix["film"]]["fix"] = {k: fix[k] for k in ("size", "why")}
        out["copying"] = self._going(vid, COPIES)
        out["sharper"] = self.sharper.brief(row)
        if built.get("parts"):
            out |= {k: built[k] for k in ("size", "duration", "extra")}
        joined = {j["film"]: j for j in built.get("joins", [])}
        for i, f in enumerate(out["films"]):
            f |= {"join": f.get("join", ""), "joins": _join(doc, i) if i else "", "joined": None}
            if i in joined:  # as it plays now; `old` = it is about to be another one
                f["joined"] = {k: v for k, v in joined[i].items() if k not in ("film", "asked")} \
                    | {"old": joined[i]["asked"] != _asked(doc, i)}
        # a scene that was drawn after the movie was prepared: it can be prepared again
        plain = [p for p in built.get("parts", []) if _is_card(p) and not p.get("drawn")]
        drawn = doc["style"] != drawings.PLAIN and bool(_carded(doc))
        out["undrawn"] = self.undrawn(vid) if drawn else []
        out["restyle"] = state == "ready" and drawn and bool(plain) and not out["undrawn"]
        if doc.get("series"):
            self._show_view(row, out)
        else:  # from a cut file, and still where FansCut put it
            for i, f in enumerate(out["films"]):
                at = row["points"].get(f["id"])
                if at and at["look"] and [f.get("start"), f["credits"]] == [
                        at["start"], at["stop"]]:
                    out["notes"] = [*out["notes"], {"film": i, "text": at["look"]}]
        return out

    def _show_view(self, row: dict[str, Any], out: dict[str, Any]) -> None:
        """What a show has on top: its episodes that are not in, and the suggested points."""
        key, last = row["doc"]["series"], len(out["films"]) - 1
        for i, f in enumerate(out["films"]):
            found = row["points"].get(f["id"])
            same = found and (not f["duration"] or not found["length"]
                              or abs(found["length"] - f["duration"]) <= SAME_LENGTH)
            # the movie keeps the first opening and the last credits
            f["suggested"] = {"start": found["start"] if i else None,
                              "credits": found["stop"] if i < last else None,
                              "look": found["look"] if 0 < i < last else ""} if same else None
            f["moved"] = self._moved(f, f["duration"])
        out["looking"] = self._going(row["id"], POINTS)
        inside = {f["id"] for f in out["films"]}
        try:
            out["left_out"] = [{"key": key, "episode": e.episode, "title": e.title,
                                "season": e.season} for e in self._show(key).values()
                               if e.file and ident({"key": key, "episode": e.episode})
                               not in inside]
        except AppError:
            out["left_out"] = []

    @staticmethod
    def _moved(film: dict[str, Any], length: float | None) -> bool:
        """An episode's start and end were picked in a file of another length."""
        was = film.get("length")
        return bool(was and length and abs(was - length) > SAME_LENGTH)

    def rows(self) -> list[dict[str, Any]]:
        """Short rows for My cuts: no file is touched."""
        out = []
        jobs = self.core.jobs.list(limit=200)
        for r in self.core.db.query("SELECT * FROM virtuals ORDER BY updated_at DESC"):
            doc, built = {**DEFAULTS, **json.loads(r["doc"])}, json.loads(r["built"])
            going = any((j := self._job(r["id"], kind, jobs)) and j["status"] in (
                "queued", "running") for kind in (POINTS if doc.get("cut") else KIND, COPIES))
            out.append({"id": r["id"], "title": r["title"], "updated_at": r["updated_at"],
                        "file": self.name(r), "series": doc.get("series", ""),
                        "films": [f["title"] for f in doc["films"]],
                        "keys": [f["key"] for f in doc["films"]],
                        "tmdb": [f["tmdb"] for f in doc["films"]],
                        "tmdb_ids": [f["tmdb"] for f in doc["films"] if f["tmdb"]],
                        "cover_v": self._cover_name(r["title"], doc),
                        "duration": built.get("duration"), "served": bool(built.get("parts")),
                        "going": going,
                        # of the films as they are now, not of an earlier choice, and not
                        # while copies are made that solve them
                        "problems": len(built.get("problems", [])) if not going
                        and built.get("choices") == _choices(r["title"], doc) else 0})
        return out

    # -- preparing ------------------------------------------------------------------------
    def submit(self, vid: str, copies: bool = False) -> dict[str, Any]:
        """Prepare it, making `copies` of what doesn't fit when that was asked for."""
        row = self._row(vid)
        if row["doc"].get("cut"):  # made from a cut file: its places come first
            return self.submit_points(vid)
        if copies or self.copying(vid):  # with the renders, and after the one that is on
            return self.core.worker.submit(KIND, f"Prepare {row['title']}", {
                "virtual_id": vid, "copies": True}, lane="heavy")
        return self.core.worker.submit(KIND, f"Prepare {row['title']}", {"virtual_id": vid})

    def coming(self, vid: str) -> bool:
        """Is it still to be prepared, or on the way?"""
        return self._busy(vid) or bool(
            self._row(vid)["doc"].get("cut") and self._busy(vid, POINTS))

    def copying(self, vid: str) -> bool:
        """Is it being prepared with copies? What has to come after that waits with it."""
        job = self._job(vid)
        return bool(job and job["status"] in ("queued", "running")
                    and job["payload"].get("copies"))

    @staticmethod
    def _fixable(built: dict[str, Any]) -> bool:
        """Is all that is wrong with it films that a copy can be made of?"""
        can = {f["film"] for f in built.get("fixes", []) if f["size"]}
        return bool(can) and can == {p["film"] for p in built["problems"]}

    def mend(self, vid: str) -> bool:
        """Make the copies that a ready-made one needs, without asking: it is meant to be whole.
        False = it needs none, can't have them, or the user put it together."""
        row = self._row(vid)
        if not row["doc"].get("ready") or not self._fixable(row["built"]):
            return False
        self.submit(vid, copies=True)
        return True

    def prepare(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        vid, copies = payload["virtual_id"], bool(payload.get("copies"))
        with self._cleaned(vid):
            done = self._prepared(vid, ctx, copies)
            # in a job with the renders, so that quick ones don't wait. Once: that one has
            # `copies`, and what fails there is not tried again by itself
            if done.get("problems") and not copies and self.mend(vid):
                done["message"] = "What doesn't fit gets a copy first"
            if not done.get("problems"):
                self.sharper.carry_on(vid)
            return done

    def _prepared(self, vid: str, ctx: JobContext, copies: bool = False) -> dict[str, Any]:
        while True:
            row = self._row(vid)
            built = self._prepare(row, ctx)
            with self.core.db.transaction():
                now = self._row(vid)
                if _choices(now["title"], now["doc"]) != _choices(row["title"], row["doc"]):
                    continue  # changed on the page meanwhile: prepare what is there now
                self.core.db.execute("UPDATE virtuals SET built = ? WHERE id = ?",
                                     (dumps(built), vid))
            # here and not in a job of its own: adding it to Plex waits for this one
            if not (copies and self._fixable(built)):
                break
            fixes = built["fixes"]
            copies = False
            places = {ident(f): i for i, f in enumerate(row["doc"]["films"])}
            _, failed = self._convert(vid, [i for i, n in places.items() if any(
                f["film"] == n for f in fixes)], ctx)
            if failed:  # the page says of which film, and why
                for f in fixes:
                    why = next((w for i, w in failed.items() if places[i] == f["film"]), "")
                    f |= {"size": None, "why": why} if why else {}
                self.core.db.execute("UPDATE virtuals SET built = ? WHERE id = ?",
                                     (dumps(built), vid))
                break
        if built["problems"]:
            what = "episodes" if row["doc"].get("series") else "films"
            return {"message": f"These {what} don't fit together yet. Open it to see why.",
                    "problems": len(built["problems"])}
        self._tidy(vid, built)
        self._sweep()
        return {"message": f"{row['title']} is ready to play", "duration": built["duration"]}

    def _prepare(self, row: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        doc = row["doc"]
        steps = 1 + len(doc["films"]) + (1 if any(
            _join(doc, i) != joins.STRAIGHT for i in range(1, len(doc["films"]))) else 0)
        ctx.phase(1, steps, f"Checking the {'episodes' if doc.get('series') else 'films'}")
        found, offline = self._files(doc)
        if offline:  # keep the last good version rather than call every film missing
            raise AppError(f"the library can't be read: {offline}")
        picked = self.pick([(f["title"], m, f.get("file", "")) for f, m in zip(
            doc["films"], found, strict=True)], bool(_carded(doc)), ctx.check)
        report, films = picked.report, picked.films
        away = [_name(p) for m, p in zip(found, picked.paths, strict=True)
                if m is not None and p and not os.path.isfile(p)]
        if away and row["built"].get("parts"):  # its drive sleeps: what was made still counts
            raise AppError(f"{away[0]} can't be opened. Is its drive on?")
        using: list[dict[str, Any]] = [
            {"key": ident(f), "path": path, "name": _name(path), "duration": self.length(path),
             "copies": [{"name": _name(c), "duration": self.length(c)}
                        for c in copies] if len(copies) > 1 else []}
            for f, path, copies in zip(doc["films"], picked.paths, picked.copies, strict=True)]
        if not report.problems:
            for u, fit in zip(using, report.fits, strict=True):
                u["trim"] = fit.trim
            films, report = self._sharpest(doc, films, report, using)
        out: dict[str, Any] = {
            "signature": self._signature(row, found, [
                *picked.paths, *(u["sharp"] for u in using if u.get("sharp"))]),
            "choices": _choices(row["title"], doc), "problems": report.problems,
            "warnings": report.warnings, "notes": report.notes, "films": using}
        if report.problems:
            _, left, why = self.sift([(f["title"], m, f.get("file", "")) for f, m in zip(
                doc["films"], found, strict=True)], bool(_carded(doc)), picked, ctx.check)
            return {**out, "problems": why, "fixes": self.fixes(picked, left)}

        parts: list[dict[str, Any]] = []
        sides: list[joins.Side] = []
        picked_at: list[tuple[float | None, float]] = []  # where each one starts and ends, ms
        last = len(films) - 1
        for i, (f, film) in enumerate(zip(doc["films"], films, strict=True)):
            ctx.phase(2 + i, steps, "Reading where everything is", f["title"])
            fit = report.fits[i]
            try:
                index = self._index(film.head, lambda p, i=i: ctx.progress((1 + i + p) / steps))
                self._blocks(film.head, fit.scan, lambda p, i=i: ctx.progress(
                    (1 + i + p) / steps))
            except mkv.MkvError as exc:
                return {**out, "problems": [{"film": i, "text": str(exc)}]}
            stop, start = None, 0
            begins = 0.0
            if self._moved(f, film.head.duration / 1000):
                report.note(i, "Its file was replaced by one of another length, so it plays in "
                               "full. Check its start and end again.")
            else:
                if f["credits"] is not None and i < last:  # the last film plays to its end
                    stop = (f["credits"] + doc["credits_seconds"]) * 1000
                if f.get("start"):
                    begins = f["start"] * 1000
                    start = mkv.start_point(film.head, index, begins)
                    early = f["start"] - start / 1000
                    if early > EARLY and not (i and _join(doc, i) in joins.MADE):
                        report.note(i, f"It starts {early:.0f} s earlier than picked: the first "
                                       "place before it where a player can begin.")
            made_for: dict[int, mkv.Sound] = {}
            if fit.made:
                ctx.phase(2 + i, steps, "Making its sound like the others have", f["title"])
                try:
                    made_for = self.soundtracks.make(film, index, fit, ident(f),
                                                     ctx.part(1 + i, steps), ctx.cancel)
                except (soundtracks.SoundError, FFmpegError, OSError) as exc:
                    return {**out, "problems": [{
                        "film": i, "text": f"its sound can't be made like the others have: {exc}"}]}
            sides.append(joins.Side(film, fit, index, made_for))
            picked_at.append((stop, begins))
            parts.append({"kind": "film", "path": film.head.path, "size": film.head.size,
                          "mtime": film.head.mtime, "start": start, "stop": stop,
                          "chapter": f["title"], "trim": fit.trim,
                          "moves": sorted(fit.moves.items()),
                          "echoes": sorted(fit.echoes.items()),
                          "made": [soundtracks.note(fit.made[n], s)
                                   for n, s in sorted(made_for.items())]})
        parts, made = self._joined(row["id"], doc, sides, picked_at, parts,
                                   lambda name: ctx.phase(steps, steps, name),
                                   ctx.part(steps - 1, steps))
        layout = self._build(parts, row["title"])
        at = 0
        for n, p in enumerate(parts):
            if n and p["kind"] == "film":  # when the scenes change, in the whole movie
                begin = layout.starts[n - 1 if parts[n - 1]["kind"] != "film" else n]
                made[at]["at"] = round(begin / 1000 + made[at].get("at", 0), 3)
                at += 1
        with self._lock:
            self._remember(out["signature"], layout)
        for kind in ("poster", "backdrop"):  # so that players find them right away
            self.cover(row["id"], kind=kind)
        return {**out, "parts": parts, "joins": made, "size": layout.size,
                "duration": layout.duration / 1000,
                # what it takes on disk: the intermissions, join clips, converted and better
                # copies and sound tracks
                "extra": sum(p["size"] for p in parts if p["kind"] != "film"
                             or self.converted.is_one(p["path"]) or self.sharper.is_one(p["path"]))
                + sum(m["size"] for p in parts for m in p.get("made", []))}

    def _sharpest(self, doc: dict[str, Any], films: list[Film], report: Report,
                  using: list[dict[str, Any]]) -> tuple[list[Film], Report]:
        """The better copies of these films once there is one of each, or the films."""
        copies, why = self.sharper.instead(doc, films, report.fits)
        if copies:
            found = check(copies, bool(_carded(doc)), self._area)
            if not found.problems:
                for u, film in zip(using, copies, strict=True):
                    u["sharp"] = film.head.path
                found.notes = [*(n for n in report.notes if n not in found.notes), *found.notes]
                return copies, found
            why = found.problems[0]["text"]
        if why:
            report.warnings.append(f"Its better copies can't play, so the originals do: {why}")
        return films, report

    @staticmethod
    def _as_shown(film: Film, fit: Fit) -> Film:
        """A film as the joined file describes it, for intermissions to match."""
        video = dict(film.info.get("video") or {})
        if fit.trim and video:
            video["width"] -= fit.trim[0] + fit.trim[1]
            video["height"] -= fit.trim[2] + fit.trim[3]
        return replace(film, head=fitted(film.head, fit), info={**film.info, "video": video})

    # -- where an episode's story starts and ends -----------------------------------------
    def submit_points(self, vid: str) -> dict[str, Any]:
        row = self._row(vid)
        if not row["doc"].get("series") and not row["doc"].get("cut"):
            raise AppError("only a show's episodes have their starts and ends looked for")
        return self.core.worker.submit(POINTS, f"Find starts and ends in {row['title']}", {
            "virtual_id": vid, **({"cut": True} if row["doc"].get("cut") else {})})

    def find_points(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        """Suggest a start and an end for each episode, season by season. Openings and
        credits that are known already (or set by the user) are not listened for again.
        In a movie made from a cut file, they are the ones it says."""
        row = self._row(payload["virtual_id"])
        if payload.get("cut"):
            return self._find_cuts(row, ctx) if row["doc"].get("cut") else {
                "message": "They were found already"}
        key = row["doc"]["series"]
        show = self._show(key)
        seasons: dict[int, list[EpisodeFile]] = {}
        for f in row["doc"]["films"]:
            e = show.get(f.get("episode", ""))
            if e is not None and e.file:
                seasons.setdefault(e.season, []).append(e)
        out: dict[str, dict[str, Any]] = {}
        steps = 2 * len(seasons)
        for n, (season, episodes) in enumerate(sorted(seasons.items())):
            trims = self.core.trims(key)
            if not any(e.episode in trims for e in episodes) and len(episodes) > 1:
                ctx.phase(2 * n + 1, steps, "Listening for openings and credits",
                          f"season {season}")
                try:
                    self.core.detect_season(key, season, ctx.part(2 * n, steps))
                except AppError as exc:  # a file without sound, say: the others still get theirs
                    log.warning("could not listen to season %s of %s: %s", season, key, exc)
                trims = self.core.trims(key)
            ctx.phase(2 * n + 2, steps, "Looking at how episodes start and end",
                      f"season {season}")
            seen = {e.episode: points.read_trims(trims.get(e.episode, {}),
                                                 e.duration or self.length(e.file or ""))
                    for e in episodes}
            share, done = ctx.part(2 * n + 1, steps), 0
            with ThreadPoolExecutor(4) as ex:
                for _ in ex.map(lambda e, seen=seen: self._plain(e, seen[e.episode]), episodes):
                    done += 1
                    share(done / len(episodes))
            lengths = {e.episode: e.duration or self.length(e.file or "") for e in episodes}
            out |= {ident({"key": key, "episode": k}): {**v, "length": lengths[k]}
                    for k, v in points.suggest(seen).items()}
        self.core.db.execute("UPDATE virtuals SET points = ? WHERE id = ?",
                             (dumps(out), row["id"]))
        found = sum(1 for v in out.values() if v["start"] is not None or v["stop"] is not None)
        return {"message": f"Found where {found} of {len(out)} episodes start or end",
                "found": found, "episodes": len(out)}

    # -- cut files ------------------------------------------------------------------------
    def cut_file(self, vid: str, tick: Callable[[float], None] | None = None) -> dict[str, Any]:
        """This movie as a cut file, for someone else to make it from their own files."""
        cut, paths = self.cut_plan(vid)
        return sharing.add_marks(self.core.cfg.ffmpeg, self.core.cfg.fingerprint, cut, paths,
                                 anchors.AnchorCache(self.core.db), tick)

    def cut_plan(self, vid: str) -> tuple[dict[str, Any], list[str]]:
        """(its cut file without the fingerprints yet, the file each entry plays)."""
        row = self._row(vid)
        doc = row["doc"]
        found, _ = self._files(doc)
        using = {u["key"]: u for u in row["built"].get("films", [])}
        entries = []
        for i, (f, m) in enumerate(zip(doc["films"], found, strict=True)):
            use = using.get(ident(f), {})
            path = use.get("path") or (m.file if m else "") or ""
            length = self.length(path)
            if not length:
                raise AppError(f"{f['title']} is not in your library, so its places can't be "
                               "written down")
            stays = not self._moved(f, length)
            end = None if f["credits"] is None or not stays or i == len(found) - 1 \
                else f["credits"] + doc["credits_seconds"]
            entries.append(sharing.Entry(
                f["title"], path, length, f.get("start") if stays else None, end,
                _join(doc, i) if i else joins.STRAIGHT, f.get("episode", ""),
                f.get("tmdb") or (finder.tmdb_of(m) if isinstance(m, Movie) else None)))
        about: dict[str, Any] = {"title": row["title"]}
        if doc.get("series"):
            show = self.core.library.get_series(doc["series"])
            about = {"title": show.title} | {
                k: v for k, v in (("year", show.year), ("tvdb_id", show.tvdb_id)) if v}
        return sharing.to_cut(row["title"], about, entries), [e.path for e in entries]

    def _of_cut(self, cut: dict[str, Any], series: str = "") -> tuple[str, list[Any]]:
        """(the show a cut file is of, what this library has for each of its entries)."""
        segments, sources = cut["parts"][0]["segments"], cut["sources"]
        shows = [s["src"] for s in segments if sources[s["src"]].get("kind") != "movie"]
        library: dict[str, Any] = {}
        if shows:
            series = series or self.core._timeline_key(cut)
            library |= self._show(series)
        if len(shows) < len(segments):
            library |= {f"M{tmdb}": m for tmdb, m in finder.by_tmdb(
                self.core.library.list_movies(merged=False)[0]).items()}
        found = [library.get(f"M{about['tmdb']}" if about.get("kind") == "movie" else seg["src"])
                 for seg in segments for about in [sources[seg["src"]]]]
        return (series if len(shows) == len(segments) else "",
                [m if m is not None and m.file else None for m in found])

    def _ready_here(self) -> Iterator[tuple[str, dict[str, Any], str, list[Any]]]:
        """The ready-made cuts that this library has something for: (id, what is known of it, its
        show, the library's entry for each segment)."""
        for rid, x in self.readymade.known().items():
            try:
                series, here = self._of_cut(x["cut"])
            except AppError:  # not that show, or its app is away: other cuts may be there
                continue
            if sum(m is not None for m in here) > 1:
                yield rid, x, series, here

    def ready_films(self, movies: list[Movie]
                    ) -> Iterator[tuple[str, str, list[tuple[str, Any, str]], bool]]:
        """(id, title, the films it would be made of, with intermissions?) of each of them."""
        for rid, x, _, here in self._ready_here():
            cut = x["cut"]
            yield rid, cut["title"], [
                (m.title, m, self._version(m, movies, cut["sources"][s["src"]].get("duration")))
                for s, m in zip(cut["parts"][0]["segments"], here, strict=True)
                if m is not None], sharing.all_cards(cut)

    def ready_made(self) -> list[dict[str, Any]]:
        """The ready-made cuts that this library has something for. `copies`: what has to be
        converted for one, once that was looked at in the background."""
        movies = [(json.loads(r["doc"]), {"id": r["id"], "title": r["title"]})
                  for r in self.core.db.query(
                      "SELECT id, title, doc FROM virtuals ORDER BY updated_at DESC")]
        out = []
        for rid, x, series, here in self._ready_here():
            cut = x["cut"]
            segments = cut["parts"][0]["segments"]
            have = [(s, m) for s, m in zip(segments, here, strict=True) if m is not None]
            seen = self.core.virtual_sets.known(finder.READY + rid, [m for _, m in have])
            of = [self.core.library.get_series(series)] if series else [m for _, m in have]
            art = [art_ref(m) for m in of]
            out.append({
                "id": rid, "title": cut["title"], "about": x["about"], "count": len(segments),
                "of": [m.title for m in of],  # what the library calls them; the cut doesn't say
                "episodes": bool(series), "have": len(have), "art": [a for a in art if a],
                "duration": sum(s["end"] - s["start"] for s, _ in have[:-1])
                + cut["sources"][have[-1][0]["src"]]["duration"]  # the last plays to its end
                - have[-1][0]["start"],
                "missing": [_called(cut, s["src"])
                            for s, m in zip(segments, here, strict=True) if m is None],
                "checked": bool(seen), "copies": seen.get("copies"),
                "joined": next((v for doc, v in movies
                                if self.readymade.made(doc, rid, series)), None)})
        return out

    def create_from_cut(self, raw: Any, series: str = "", ready: str = "") -> dict[str, Any]:
        """The movie a cut file describes, of what this library has. Its starts and ends are
        looked for in the user's files first; then it is prepared. `ready`: a ready-made one, in
        place of a file."""
        if ready:
            raw = self.readymade.cut(ready)
        if len(dumps(raw)) > recipe.MAX_BYTES:
            raise AppError("this cut file is over the 2 MB limit")
        cut = sharing.read(raw)
        segments, sources = cut["parts"][0]["segments"], cut["sources"]
        series, here = self._of_cut(cut, series)
        films_here = self.core.library.list_movies(merged=False)[0] if not series else []
        films, missing = [], []
        for seg, m in zip(segments, here, strict=True):
            about = sources[seg["src"]]
            if m is None:
                missing.append(_called(cut, seg["src"]))
                continue
            films.append({"key": m.key, "join": "" if sharing.all_cards(cut)
                          else sharing.join_of(seg), "episode": getattr(m, "episode", ""),
                          "file": self._version(m, films_here, about.get("duration"))})
        if len(films) < 2:
            raise AppError(f"your library has {len(films) or 'none'} of the {len(segments)} "
                           "episodes or films in this cut file")
        chosen = self._films(films)
        doc = {**DEFAULTS, "intermission": sharing.all_cards(cut), "credits_seconds": 0,
               "films": chosen, "cut": True} | ({"ready": ready} if ready else {})
        if series:
            doc |= {"series": series, "cover": f"film:{series}"}
        elif sharing.all_cards(cut):
            doc["style"] = scene_for(f["tmdb"] for f in chosen)
        vid = self._insert(cut["title"], doc)
        self._folder(vid).mkdir(parents=True, exist_ok=True)
        (self._folder(vid) / CUT_FILE).write_text(dumps(cut), "utf-8")
        self.submit_points(vid)
        return {**self.view(vid), "missing": missing}

    def _version(self, m: Any, movies: list[Movie], length: float | None) -> str:
        """The name of the copy of a film that a cut file was made for: the extended version
        has other places than the one in cinemas. "" = there is only one file, and a copy
        that was made of it to fit."""
        own = [] if isinstance(m, EpisodeFile) else [
            p for p in self.copies(m, movies) if not self.converted.is_one(p)]
        if len(own) < 2:
            return ""
        alike = [p for p in own if length
                 and abs((self.length(p) or 0) - length) <= sharing.SAME_LENGTH]
        return _name(next((p for p in alike if p.lower().endswith(".mkv")), (alike or own)[0]))

    def _find_cuts(self, row: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        """Find a cut file's starts and ends in the user's own files, and save them."""
        vid, films = row["id"], row["doc"]["films"]
        cut = json.loads((self._folder(vid) / CUT_FILE).read_text("utf-8"))
        ctx.phase(1, 1, "Finding the same places in your files")
        found, offline = self._files(row["doc"])
        if offline:
            raise AppError(f"the library can't be read: {offline}")
        by_name = {f"M{cut['sources'][s['src']]['tmdb']}"
                   if cut["sources"][s["src"]].get("kind") == "movie" else s["src"]: s
                   for s in cut["parts"][0]["segments"]}

        movies = self.core.library.list_movies(merged=False)[0] if any(
            f.get("file") for f in films) else []

        def look(f: dict[str, Any], m: Any) -> tuple[dict[str, float], bool, float | None]:
            seg = by_name.get(f.get("episode") or f"M{f['tmdb']}")
            path = m.file if m else None
            if f.get("file"):
                path = next((p for p in self.copies(m, movies) if _name(p) == f["file"]), path)
            length = self.length(path) if path else None
            if path and not os.path.isfile(path):
                raise AppError(f"{_name(path)} can't be opened. Is its drive on?")
            if seg is None or not path or not length:
                return {}, False, length
            at, sure = sharing.find(self.core.cfg.ffmpeg, self.core.cfg.fingerprint, cut, seg,
                                    path, length)
            return at, sure, length
        places: dict[str, dict[str, Any]] = {}
        with ThreadPoolExecutor(sharing.JOBS) as ex:
            jobs = [ex.submit(look, f, m) for f, m in zip(films, found, strict=True)]
            try:
                for n, (f, job) in enumerate(zip(films, jobs, strict=True)):
                    at, sure, length = job.result()
                    places[ident(f)] = {"start": at.get("start"), "stop": at.get("end"),
                                        "look": "" if sure else sharing.LOOK, "length": length}
                    ctx.progress((n + 1) / len(films))
            except BaseException:  # cancelled: the ones not begun yet are not looked at
                ex.shutdown(cancel_futures=True)
                raise
        with self.core.db.transaction():
            doc = self._row(vid)["doc"]
            doc.pop("cut", None)
            for f in doc["films"]:  # one changed on the page meanwhile keeps that
                at_ = places.get(ident(f))
                if at_ and not f.get("start") and f["credits"] is None:
                    f["credits"] = at_["stop"]
                    if at_["start"]:
                        f["start"] = at_["start"]
                    if f.get("episode"):
                        f["length"] = at_["length"]
            self.core.db.execute("UPDATE virtuals SET doc = ?, points = ? WHERE id = ?",
                                 (dumps(doc), dumps(places), vid))
        # a ready-made one is meant to be whole
        self.submit(vid, copies=bool(doc.get("ready")))
        sure_of = sum(1 for p in places.values() if not p["look"])
        return {"message": f"Found the places of {sure_of} of {len(places)} in your files",
                "found": sure_of, "episodes": len(places)}

    def _plain(self, e: EpisodeFile, seen: points.Seen) -> None:
        """Look for plain pictures around an episode's opening and credits."""
        path = e.file or ""
        try:
            st = os.stat(path)
            for window, into in zip(points.windows(seen), (seen.head, seen.tail), strict=True):
                if window is None:
                    continue
                at, seconds = window

                def look(at: float = at, seconds: float = seconds) -> bytes:
                    return dumps(points.plain_runs(self.core.cfg.ffmpeg.binary, path, at,
                                                   seconds)).encode()

                found = self._fact(Stamp(path, st.st_size, st.st_mtime),
                                   f"plain-{at:.1f}+{seconds:.1f}", look)
                into += [(a, b) for a, b in json.loads(found)]
        except (OSError, FFmpegError) as exc:  # one bad file: the others still get theirs
            log.warning("could not look at %s: %s", _name(path), exc)

    # -- covers ---------------------------------------------------------------------------
    @staticmethod
    def _style(style: str, doc: dict[str, Any]) -> str:
        if style not in covers.STYLES and style not in [f"film:{f['key']}" for f in doc["films"]] \
                and not (style == covers.OWN and doc.get("own_cover")):
            raise AppError("there is no such cover")
        return style

    def use_cover(self, vid: str, data: bytes) -> dict[str, Any]:
        """A picture of the user's own, or one drawn in the browser, as the cover."""
        picture = covers.own(data)
        self._row(vid)
        name = hashlib.sha256(picture).hexdigest()[:20]
        folder = self._folder(vid) / "covers"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"own-{name}.jpg").write_bytes(picture)
        with self.core.db.transaction():
            doc = self._row(vid)["doc"]
            self.core.db.execute(
                "UPDATE virtuals SET doc = ?, updated_at = ? WHERE id = ?",
                (dumps({**doc, "cover": covers.OWN, "own_cover": name}), _now(), vid))
        for p in folder.glob("own-*.jpg"):
            if p.name != f"own-{name}.jpg":
                p.unlink(missing_ok=True)
        return self.view(vid)

    @staticmethod
    def _cover_name(title: str, doc: dict[str, Any], style: str = "") -> str:
        """Names a cover's file, and tells browsers when it is another one."""
        style = style or doc.get("cover", COVER)
        if style == covers.OWN:
            return str(doc["own_cover"])
        return _hash([covers.VERSION, style, title,
                      list(dict.fromkeys(f["key"] for f in doc["films"]))])

    def cover(self, vid: str, style: str = "", kind: str = "poster") -> Path | None:
        """The cover as a JPEG file, made when it is first asked for: a collage of the films'
        own posters (Plex's first), or one film's poster. `kind` "backdrop": the wide picture
        behind the movie's page, None when no film has one."""
        row = self._row(vid)
        doc = row["doc"]
        style = self._style(style, doc) if style else doc.get("cover", COVER)
        if style == covers.OWN and kind == "poster":
            own = self._folder(vid) / "covers" / f"own-{doc['own_cover']}.jpg"
            if own.is_file():
                return own
            style = COVER  # deleted by hand
        name = self._cover_name(row["title"], doc, style if kind == "poster" else "backdrop")
        # a show's episodes share its poster
        films = list({f["key"]: f for f in doc["films"] if kind == "backdrop"
                      or style in (f"film:{f['key']}", *covers.STYLES)}.values())
        found = [self.core.art.get(f["key"], kind, 800 if kind == "poster" else 1200)
                 for f in films]
        folder = self._folder(vid) / "covers"
        out = folder / f"{name}-{_hash([hashlib.sha1(d or b'').hexdigest() for d in found])}.jpg"
        with self._drawing:
            if out.is_file():
                return out
            older = sorted(folder.glob(f"{name}-*.jpg"), key=lambda p: p.stat().st_mtime)
            if older and None in found:  # Plex is away: the one made when it was there
                return older[-1]
            pictures = [covers.opened(d) if d else None for d in found]
            if kind == "backdrop":
                wide = [p for p in pictures if p]
                if not wide:
                    return None
                image = covers.backdrop(wide)
            else:
                posters = [p or covers.blank(row["title"] if doc.get("series") else f["title"])
                           for f, p in zip(films, pictures, strict=True)]
                image = posters[0] if len(posters) == 1 else covers.MAKE[style](
                    posters, row["title"], f"{len(films)} films in one")
            folder.mkdir(parents=True, exist_ok=True)
            part = out.with_suffix(".part")
            part.write_bytes(covers.jpeg(image))
            part.replace(out)
            for p in older:
                p.unlink(missing_ok=True)
        return out

    def drive_file(self, folder: str, name: str) -> Path | None:
        """The cover or backdrop next to a movie on the drive."""
        kind = {"poster.jpg": "poster", "fanart.jpg": "backdrop"}.get(name)
        row = next((r for r in self.core.db.query("SELECT * FROM virtuals")
                    if self.name(r) == folder), None)
        return self.cover(row["id"], kind=kind) if row and kind else None

    def frame(self, vid: str, n: int, t: float) -> Path:
        """A still of film `n` (0 = the first), from the copy that plays."""
        row = self._row(vid)
        films = row["doc"]["films"]
        if not 0 <= n < len(films):
            raise NotFoundError("this movie has no such film")
        using = {u["key"]: u["path"] for u in row["built"].get("films", [])}
        path = using.get(ident(films[n])) or (
            self.core._episode_file(films[n]["key"], films[n]["episode"])
            if films[n].get("episode") else self.core._movie_file(films[n]["key"]))
        still: Path = self.core._frame(path, t)
        return still

    # -- which file to play ---------------------------------------------------------------
    def copies(self, m: Any, movies: Any) -> list[str]:
        """Every file of a film: the library's, its other entries', and ones beside it."""
        if m is None or not m.file:
            return []
        if isinstance(m, EpisodeFile):  # the files beside it are other episodes
            return [m.file, *self.converted.of(m.file)]
        out = [m.file, *(x.file for x in movies if x is not m and x.file
                         and m.tmdb_id and x.tmdb_id == m.tmdb_id)]
        folder = os.path.dirname(m.file)
        try:
            beside = sorted(p for p in os.listdir(folder)
                            if Path(p).suffix.lower() in scan.VIDEO_EXT)
        except OSError:
            beside = []
        if len(beside) > 1:
            shared = not m.alone or any(
                x.file and x.file != m.file and os.path.dirname(x.file) == folder
                and (x.title, x.year) != (m.title, m.year) for x in movies)
            title = known.norm(m.title)
            out += [os.path.join(folder, p) for p in beside
                    if (not shared or known.norm(p).startswith(title))
                    and not TEMP_NAME.search(p) and not EXTRA.search(p)]
        once: dict[str, str] = {}
        for path in out:
            once.setdefault(os.path.normcase(os.path.normpath(path)), path)
        for path in [*once.values()]:
            once |= {p: p for p in self.converted.of(path)}
        first, *others = once.values()
        whole = self.length(first) if others else None
        return [first, *(p for p in others if not whole  # a clip or an extra is no copy
                         or abs((self.length(p) or 0) - whole) < whole * 0.3)]

    def length(self, path: str) -> float | None:
        try:
            return self.core.prober(path).get("duration") or None if path else None
        except (OSError, AppError, FFmpegError):
            return None

    def pick(self, wanted: list[tuple[str, Any, str]], intermission: bool,
             alive: Callable[[], None] = lambda: None, library: Any = None) -> Picked:
        """The files to join: the library's own, or another copy of a film when that one
        fits better. `wanted`: (title, library entry, file name chosen by hand or "")."""
        if library is None:
            library = [] if all(isinstance(m, EpisodeFile) for _, m, _ in wanted) \
                else self.core.library.list_movies(merged=False)[0]
        files = [self.copies(m, library) for _, m, _ in wanted]
        paths = []
        for (_, _, name), own in zip(wanted, files, strict=True):
            by_hand = next((p for p in own if name and _name(p) == name), None)
            paths.append(by_hand or (own[0] if own else ""))
        loaded: dict[str, Film | str] = {}

        def load(i: int, path: str) -> Film | str:
            if path not in loaded:
                alive()
                try:
                    if not path or not os.path.isfile(path):
                        raise mkv.MkvError("its file is not in your library")
                    if not mkv.joinable(path):
                        kind = Path(path).suffix.lstrip(".").upper()
                        raise mkv.MkvError(f"its file is {kind or 'not MKV'}: only MKV and MP4 "
                                           "films can be joined so far")
                    st = os.stat(path)
                    loaded[path] = Film(wanted[i][0], _head(path, st.st_size, st.st_mtime_ns),
                                        self.core.prober(path))
                except mkv.MkvError as exc:
                    loaded[path] = str(exc)
                except OSError as exc:
                    raise AppError(f"can't read {wanted[i][0]}: {exc.strerror}") from exc
            return loaded[path]

        def look(playing: list[str]) -> tuple[list[Film], Report]:
            got = [load(i, p) for i, p in enumerate(playing)]
            films = [f for f in got if isinstance(f, Film)]
            if len(films) == len(got):
                return films, check(films, intermission, self._area)
            return [], Report(problems=[{"film": i, "text": f} for i, f in enumerate(got)
                                        if isinstance(f, str)])

        films, report = look(paths)
        better = True
        while better:  # one film's better copy can show what is wrong with another
            better = False
            for i, own in enumerate(files):
                if wanted[i][2] or len(own) < 2 or not report.unhappy(i):
                    continue
                for path in own:
                    if path == paths[i]:
                        continue
                    tried = [*paths[:i], path, *paths[i + 1:]]
                    other = look(tried)
                    if other[1].score(i) < report.score(i):
                        (films, report), paths, better = other, tried, True
        for i, path in enumerate(paths):
            if not wanted[i][2] and files[i] and path != files[i][0]:
                report.note(i, "Plays a copy made to fit: its own file is not like the others."
                            if self.converted.is_one(path) else
                            f"Plays {_name(path)}, which fits better than "
                            f"{_name(files[i][0])}.")
        return Picked(paths, films, report, files, [t for t, _, _ in wanted])

    def _area(self, film: Film | converting.Source) -> Area | None:
        binary = self.core.cfg.ffmpeg.binary
        head: mkv.Head | Stamp
        if isinstance(film, Film):
            head = film.head
        else:
            head = Stamp(film.path, film.size, os.stat(film.path).st_mtime)
            if mkv.joinable(film.path):
                with contextlib.suppress(mkv.MkvError):
                    head = mkv.read_head(film.path)
        found = self._fact(head, "area", lambda: json.dumps(
            picture_area(binary, head) if isinstance(head, mkv.Head) else lit_area(
                binary, head.path, self.length(head.path) or 0)).encode())
        area = json.loads(found)
        return (area[0], area[1], area[2], area[3]) if area else None

    # -- copies of the films that don't fit --------------------------------------------------
    def _source(self, title: str, path: str) -> converting.Source:
        return converting.Source(title, path, os.stat(path).st_size, self.core.prober(path))

    def sift(self, wanted: list[tuple[str, Any, str]], intermission: bool, picked: Picked,
             alive: Callable[[], None] = lambda: None, library: Any = None
             ) -> tuple[Picked, list[int], list[dict[str, Any]]]:
        """Leave out what doesn't fit until the others do: (those, their places among the
        `wanted`, and what is wrong with each of the rest). A check says one thing about a
        film and stops there, so a second one can find what the first did not get to."""
        left = list(range(len(wanted)))
        why: list[dict[str, Any]] = []
        while picked.report.problems:
            why += [{**p, "film": None if p["film"] is None else left[p["film"]]}
                    for p in picked.report.problems]
            odd = {p["film"] for p in why if p["film"] is not None}
            if not odd & set(left):
                break  # it is about all of them
            left = [n for n in left if n not in odd]
            if len(left) < 2:
                break
            picked = self.pick([wanted[n] for n in left], intermission, alive, library)
        return picked, left, why

    def _alike(self, picked: Picked, left: list[int]
               ) -> tuple[dict[int, converting.Source], converting.Source | None]:
        """(the films that don't fit, by place; the film to make their copies like). `left`:
        the places of those that do."""
        odd = {i for i in range(len(picked.paths)) if i not in left}
        sources: dict[int, converting.Source] = {}
        for i, path in enumerate(picked.paths):
            try:
                found = self._source(picked.titles[i], path)
                if found.video:
                    sources[i] = found
            except (OSError, AppError):
                continue
        good = [s for i, s in sources.items() if i not in odd] or [*sources.values()]
        return ({i: s for i, s in sources.items() if i in odd},
                converting.usual(good) if good else None)

    def fixes(self, picked: Picked, left: list[int]) -> list[dict[str, Any]]:
        """For each film that is not among those `left`: how much room a copy that fits takes,
        or why there can't be one."""
        odd, like = self._alike(picked, left)
        out = []
        for i, film in odd.items():
            try:
                assert like is not None
                how = converting.plan(film, like, self._area)
                fix: dict[str, Any] = {"size": how.size, "why": ""}
            except (converting.CopyError, mkv.MkvError, OSError) as exc:
                fix = {"size": None, "why": str(exc)}
            out.append({"film": i, **fix})
        return out

    def submit_copies(self, vid: str, films: list[str]) -> dict[str, Any]:
        row = self._row(vid)
        fixes = [f for f in row["built"].get("fixes", []) if f["size"]
                 and f["film"] < len(row["doc"]["films"])]
        can = [ident(row["doc"]["films"][f["film"]]) for f in fixes]
        wanted = [f for f in can if not films or f in films]
        if not wanted:
            raise AppError("there is nothing to make a copy of here")
        return self.core.worker.submit(COPIES, f"Make copies for {row['title']}",
                                       {"virtual_id": vid, "films": wanted})

    def make_copies(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        """Make copies of the films that don't fit, then prepare the movie again."""
        with self._cleaned(payload["virtual_id"]):
            return self._copied(payload["virtual_id"], payload["films"], ctx)

    def _copied(self, vid: str, wanted: list[str], ctx: JobContext) -> dict[str, Any]:
        made, failed = self._convert(vid, wanted, ctx)
        if made:
            self.submit(vid)
        if failed:
            titles = {ident(f): f["title"] for f in self._row(vid)["doc"]["films"]}
            raise AppError("; ".join(f"{titles.get(i, i)}: {why}" for i, why in failed.items()))
        return {"message": f"Made {made} {'copy' if made == 1 else 'copies'} that fit",
                "made": made}

    def _convert(self, vid: str, wanted: list[str], ctx: JobContext
                 ) -> tuple[int, dict[str, str]]:
        """Make a copy that fits of each of these films: (how many were made, why the others
        were not)."""
        doc = self._row(vid)["doc"]
        ctx.phase(1, len(wanted) + 1, "Looking at what doesn't fit")
        found, offline = self._files(doc)
        if offline:
            raise AppError(f"the library can't be read: {offline}")
        films = [(f["title"], m, f.get("file", "")) for f, m in zip(
            doc["films"], found, strict=True)]
        picked = self.pick(films, bool(_carded(doc)), ctx.check)
        _, left, _ = self.sift(films, bool(_carded(doc)), picked, ctx.check)
        odd, like = self._alike(picked, left)
        todo = [(i, s) for i, s in odd.items() if ident(doc["films"][i]) in wanted]
        made: dict[str, str] = {}
        failed: dict[str, str] = {}
        folder = self.converted.folder
        folder.mkdir(parents=True, exist_ok=True)
        for part in folder.glob("*.part"):  # of a copy that was interrupted
            part.unlink(missing_ok=True)
        for n, (i, film) in enumerate(todo):
            ctx.phase(n + 2, len(wanted) + 1, "Making a copy that fits", film.title)
            try:
                assert like is not None
                need = converting.plan(film, like, self._area).size
                if shutil.disk_usage(folder).free < need * 1.1:
                    raise converting.CopyError("there is not enough free space for it: it needs "
                                               f"up to {need / 1e9:.1f} GB")
                out = self.converted.make(film, like, ident(doc["films"][i]), self._area,
                                          ctx.part(n, len(todo)), ctx.cancel)
                made[ident(doc["films"][i])] = out.name
            except (converting.CopyError, mkv.MkvError, OSError) as exc:
                log.warning("no copy of %s: %s", film.path, exc)
                failed[ident(doc["films"][i])] = str(exc)
        with self.core.db.transaction():  # one whose file was picked by hand: this one now
            doc = self._row(vid)["doc"]
            if any(f.get("file") and ident(f) in made for f in doc["films"]):
                self.core.db.execute("UPDATE virtuals SET doc = ? WHERE id = ?", (dumps(
                    {**doc, "films": [{**f, "file": made.get(ident(f), f["file"])}
                                      if f.get("file") else f for f in doc["films"]]}), vid))
        return len(made), failed

    def _joined(self, vid: str, doc: dict[str, Any], sides: list[joins.Side],
                picked: list[tuple[float | None, float]], parts: list[dict[str, Any]],
                phase: Callable[[str], None], tick: Callable[[float], None]
                ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """(the parts with what goes between them, how each film follows the one before it)."""
        wanted = {i: _join(doc, i) for i in range(1, len(parts))}
        clips: dict[int, tuple[Path, dict[str, Any]]] = {}
        folder = self._folder(vid) / "joins"
        todo = [i for i, kind in wanted.items() if kind in joins.MADE]

        def make(i: int) -> tuple[Path, dict[str, Any]]:
            files = [[s.film.head.path, s.film.head.size, s.film.head.mtime, s.fit.trim,
                      sorted(s.fit.moves.items()), sorted(s.fit.echoes.items()),
                      *([Path(x.path).name] for x in s.sounds.values())]
                     for s in sides[i - 1:i + 1]]
            end, start = picked[i - 1][0], picked[i][1]
            out = folder / f"{_hash([joins.VERSION, files, end, start, wanted[i]])}.mkv"
            return out, joins.make(self.core.cfg.ffmpeg, out, sides[i - 1], sides[i], end, start,
                                   wanted[i])
        if todo:
            phase("Making the joins")
            with ThreadPoolExecutor(MAKERS) as ex:
                jobs = [ex.submit(make, i) for i in todo]
                try:
                    for n, (i, job) in enumerate(zip(todo, jobs, strict=True)):
                        clips[i] = job.result()
                        tick(n / len(todo))
                except BaseException:  # cancelled: the clips not begun yet are not made
                    ex.shutdown(cancel_futures=True)
                    raise
        if joins.CARD in wanted.values():
            phase("Making the intermissions")
        shown = [self._as_shown(s.film, s.fit) for s in sides]
        out, notes = [parts[0]], []
        for i, kind in wanted.items():
            tick(1.0)
            note: dict[str, Any] = {"film": i, "mode": kind, "why": "", "asked": _asked(doc, i)}
            if kind == joins.CARD:
                path, drawn = self._card(vid, doc, shown, i)
                between: dict[str, Any] = {"kind": "card", "drawn": drawn}
            elif i in clips:
                path, made = clips[i]
                note |= {"mode": made["mode"], "why": made["why"], "clip": path.stem}
                between = {"kind": "join", "gap": 0}
                if made["mode"] != joins.STRAIGHT:
                    out[-1] = {**out[-1], "stop": made["stop"], "gap": 0}
                    # its chapter is where the scenes change, which is in the clip
                    parts[i] = {**parts[i], "start": made["start"],
                                "mark": made["at"] - made["length"]}
                    note |= {"at": made["at"] / 1000, "end": made["end"] / 1000,
                             "begin": made["begin"] / 1000, "held": made["held"]}
            if note["mode"] != joins.STRAIGHT:
                head = mkv.read_head(str(path))
                self._index(head)
                out.append({**between, "path": str(path), "size": head.size, "mtime": head.mtime,
                            "stop": None, "chapter": ""})
            out.append(parts[i])
            notes.append(note)
        return out, notes

    def _card(self, vid: str, doc: dict[str, Any], films: list[Film], i: int) -> tuple[Path, bool]:
        """(the intermission in front of film `i`, is it a drawn one?)."""
        seconds, heads, film = doc["intermission_seconds"], [f.head for f in films], films[i]
        shape = json.dumps([1, films[0].info.get("video"),
                            [t.raw.hex() for h in heads for t in h.tracks if t.kind == mkv.AUDIO]])
        scene = self.drawings.find(doc["style"], film.title)
        look = scene.name if scene else seconds
        name = hashlib.sha256(f"{shape}|{look}|{film.title}".encode()).hexdigest()[:16]
        card = self._folder(vid) / f"{name}.mkv"
        if not card.is_file():
            cards.make(self.core.cfg.ffmpeg, card, film.title, seconds, heads, films[0].info, scene)
        return card, scene is not None

    def _tidy(self, vid: str, built: dict[str, Any]) -> None:
        """Delete the intermissions, join clips and previews this movie doesn't use any more:
        once it is saved, since the version before plays until then."""
        folder = self._folder(vid)
        keep = {*(p["path"] for p in built["parts"]),
                *(str(self._preview(vid, around)) for around in self._around(built["parts"])),
                *(str(folder / "joins" / f"{j['clip']}.json") for j in built["joins"]
                  if "clip" in j)}
        for old in [*folder.glob("*.mkv"), *(folder / "joins").glob("*.*")]:
            if str(old) not in keep and old.is_file():
                try:
                    old.unlink(missing_ok=True)
                except OSError:  # being played: the next time
                    continue
                self.core.db.execute("DELETE FROM mkv_facts WHERE path = ?", (str(old),))
        for left in (folder / "joins").glob("join-*"):  # of a clip that was interrupted
            shutil.rmtree(left, ignore_errors=True)
        rows = [{**DEFAULTS, **json.loads(r["doc"])}
                for r in self.core.db.query("SELECT doc FROM virtuals")]
        self.drawings.clean({(d["style"], f["title"]) for d in rows for f in d["films"][1:]})

    # -- what a join looks like -----------------------------------------------------------
    @staticmethod
    def _around(parts: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
        """For each film but the first: the one before it, what is between them, and it."""
        films = [n for n, p in enumerate(parts) if not _is_card(p) and p.get("kind") != "join"]
        return [parts[a:b + 1] for a, b in zip(films, films[1:], strict=False)]

    def _preview(self, vid: str, around: list[dict[str, Any]]) -> Path:
        name = _hash([AROUND, *({k: p.get(k) for k in ("path", "size", "mtime", "start", "stop")}
                                for p in around)])
        return self._folder(vid) / "joins" / f"preview-{name}.mp4"

    def preview(self, vid: str, n: int) -> Path:
        """A few seconds around where film `n` follows the one before it, for browsers."""
        built = self._row(vid)["built"]
        found = self._around(built.get("parts", []))
        if not 1 <= n <= len(found):
            raise NotFoundError("this movie has no such join; prepare it first")
        around = found[n - 1]
        out = self._preview(vid, around)
        if not out.is_file():
            self._unchanged(around)
            before, after = dict(around[0]), dict(around[-1])
            head = mkv.read_head(before["path"])
            stop = before["stop"] if before["stop"] is not None else head.duration
            before["start"] = max(before.get("start", 0), mkv.start_point(
                head, self._index(head), stop - AROUND))
            until = after.get("start", 0) + AROUND
            after["stop"] = until if after["stop"] is None else min(after["stop"], until)
            layout = self._build([before, *around[1:-1], after], "")
            out.parent.mkdir(parents=True, exist_ok=True)
            part = out.with_name(f"{uuid.uuid4().hex}.part.mp4")
            try:
                ffmpeg.run_piped(
                    [self.core.cfg.ffmpeg.binary, "-v", "error", "-y", "-i", "pipe:0", "-map",
                     "0:v:0", "-map", "0:a:0?", "-vf", "scale=-2:min(480\\,ih),format=yuv420p",
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "aac",
                     "-ac", "2", "-b:a", "160k", "-movflags", "+faststart", str(part)],
                    b"".join(layout.read(0, layout.size)), timeout=120)
                part.replace(out)
            finally:
                part.unlink(missing_ok=True)
        return out

    def undrawn(self, vid: str, style: str = "") -> list[str]:
        """The films whose intermission in this style (or its own) still has to be drawn."""
        doc = self._row(vid)["doc"]
        return self.drawings.missing(style or doc["style"], _carded(doc) or [
            f["title"] for f in doc["films"][1:]])

    def _fact(self, head: mkv.Head | Stamp, kind: str, find: Callable[[], bytes]) -> bytes:
        """Something slow to find out about a file: remembered until the file changes."""
        r = self.core.db.one("SELECT * FROM mkv_facts WHERE path = ? AND kind = ?",
                             (head.path, kind))
        if r and r["mtime"] == head.mtime and r["size"] == head.size:
            return bytes(r["data"])
        data = find()
        self.core.db.execute(
            "INSERT OR REPLACE INTO mkv_facts (path, kind, mtime, size, data) VALUES (?,?,?,?,?)",
            (head.path, kind, head.mtime, head.size, data))
        return data

    def _known(self, path: str, kind: str, find: Callable[[], bytes]) -> bytes:
        """The same for a file whose head nobody has read."""
        st = os.stat(path)
        return self._fact(Stamp(path, st.st_size, st.st_mtime), kind, find)

    def _index(self, head: mkv.Head, tick: Any = None) -> mkv.Index:
        found: list[mkv.Index] = []

        def find() -> bytes:
            found.append(mkv.read_index(head, tick))
            return found[0].dump()
        blob = self._fact(head, f"index-{mkv.INDEX_VERSION}", find)
        return found[0] if found else mkv.Index.load(blob)

    def _blocks(self, head: mkv.Head, numbers: set[int], tick: Any = None
                ) -> dict[int, mkv.Blocks]:
        """Where the blocks of some tracks are: one pass over the film finds them all."""
        found: dict[int, mkv.Blocks] = {}
        out = {}
        for n in sorted(numbers):
            def find(n: int = n) -> bytes:
                if not found:
                    found.update(mkv.read_blocks(head, self._index(head), numbers, tick))
                return found[n].dump()
            out[n] = mkv.Blocks.load(self._fact(head, f"track-{n}", find))
        return out

    # -- serving ---------------------------------------------------------------------------
    def _build(self, parts: list[dict[str, Any]], title: str) -> mkv.Layout:
        out = []
        with ThreadPoolExecutor(AT_ONCE) as ex:  # a show has many
            heads = list(ex.map(mkv.read_head, [p["path"] for p in parts]))
        for p, head in zip(parts, heads, strict=True):
            made, sounds = soundtracks.read(p.get("made", []))
            fit = Fit(tuple(p["trim"]) if p.get("trim") else None, dict(p.get("moves", [])),
                      dict(p.get("echoes", [])), made)
            out.append(fit_part(head, self._index(head), fit, self._blocks(head, fit.scan),
                                p["stop"], p["chapter"], p.get("start", 0),
                                p.get("gap", mkv.GAP_MS), p.get("mark", 0), sounds))
        return mkv.Layout(alike(out), title)

    def _remember(self, signature: str, layout: mkv.Layout) -> None:
        self._layouts.pop(signature, None)
        self._layouts[signature] = layout
        while len(self._layouts) > KEPT_LAYOUTS:
            self._layouts.pop(next(iter(self._layouts)))

    def name(self, row: Any) -> str:
        return safe_name(row["title"])

    def folders(self) -> list[str]:
        """The virtual movies that can play, as folder names."""
        return [self.name(r) for r in self.core.db.query(
            "SELECT title, built FROM virtuals ORDER BY title") if '"parts"' in r["built"]]

    def open(self, folder: str) -> tuple[mkv.Layout, str, str]:
        """(layout, etag, last modified) of the movie in this folder."""
        row = next((r for r in self.core.db.query("SELECT * FROM virtuals")
                    if self.name(r) == folder), None)
        built = json.loads(row["built"]) if row else {}
        if not built.get("parts"):
            raise NotFoundError(f"no virtual movie called {folder!r}")
        signature = built["signature"]
        if time.monotonic() - self._looked.get(signature, -LOOK_AGAIN) >= LOOK_AGAIN:
            try:
                self._unchanged(built["parts"])
            except AppError as exc:
                if row is not None and self._renew(row, built["parts"]):
                    raise AppError(f"{exc}. FansCut is preparing it now; "
                                   "try again in a few minutes") from exc
                raise
            self._looked[signature] = time.monotonic()
        with self._lock:  # one build at a time: players open several requests at once
            layout = self._layouts.get(signature)
            if layout is None:
                layout = self._build(built["parts"], folder)
            self._remember(signature, layout)
        assert row is not None
        when = max(*(p["mtime"] for p in built["parts"]),
                   _dt.datetime.fromisoformat(row["updated_at"]).timestamp())
        return layout, f'"{signature}"', formatdate(when, usegmt=True)

    def _renew(self, row: Any, parts: list[dict[str, Any]]) -> bool:
        """Prepare a show again by itself when an episode was replaced: with many episodes
        that is ordinary. Once for each change, however often a player asks."""
        if not json.loads(row["doc"]).get("series"):
            return False
        now = _hash([[*s] if isinstance(s, tuple) else None
                     for s in _stats([p["path"] for p in parts])])
        if self._renewed.get(row["id"]) != now:
            self._renewed[row["id"]] = now
            self.core.library.refresh()  # the new file may have another name
            self.submit(row["id"])
            return True
        return self._busy(row["id"])

    @staticmethod
    def _unchanged(parts: list[dict[str, Any]]) -> None:
        """Raise when a file is gone or not the one that was prepared."""
        parts = [*parts, *(m for p in parts for m in p.get("made", []))]
        for p, now in zip(parts, _stats([p["path"] for p in parts]), strict=True):
            name = Path(p["path"]).name
            if isinstance(now, OSError):
                raise AppError(f"{name} can't be opened: {now.strerror}") from now
            if now != (p["size"], p["mtime"]):
                raise AppError(f"{name} has changed; open this movie in FansCut and prepare "
                               "it again")
