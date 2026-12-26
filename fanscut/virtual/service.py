"""Virtual movies as the app sees them: saved choices, preparing, and the served files.

"Prepare" is a job: it checks that the films fit together, reads where everything is in
each file (once per file) and makes the intermissions. Its result names the exact files
and cut times, so playing one later needs no library, only the films themselves.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from email.utils import formatdate
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import AppError, NotFoundError
from marcarr.common.jobs import JobContext

from ..art import art_ref
from ..categories.lists import scene_for
from ..library import known, scan
from ..library.check import TEMP_NAME
from ..render.plan import safe_name
from ..schema import dumps
from . import cards, covers, drawings, mkv
from .check import Area, Film, Report, check
from .fit import Fit, fitted, picture_area
from .fit import part as fit_part

if TYPE_CHECKING:
    from ..core import Core

KIND = "virtual_prepare"
MAX_FILMS = 50
KEPT_LAYOUTS = 4  # joined files held in memory; each is a few MB
DEFAULTS: dict[str, Any] = {"credits_seconds": 15, "intermission": True, "style": drawings.PLAIN,
                            "intermission_seconds": 12}
COVER = "slices"
LOOK_AGAIN = 20  # seconds a played movie's files are taken to be the same; players ask often
EXTRA = re.compile(r"\b(sample|trailer|featurette|behind the scenes|deleted)\b", re.IGNORECASE)


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def _hash(facts: Any) -> str:
    return hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()[:20]


def _stats(paths: list[str]) -> list[tuple[int, float] | OSError]:
    """(size, modified) of each file, or why not. Side by side: a busy network drive takes
    half a second for each."""
    def look(path: str) -> tuple[int, float] | OSError:
        try:
            st = os.stat(path)
            return st.st_size, st.st_mtime
        except OSError as exc:
            return exc
    with ThreadPoolExecutor(8) as ex:
        return list(ex.map(look, paths))


def _choices(title: str, doc: dict[str, Any]) -> str:
    """Changes with everything that means preparing again: all but the cover."""
    return _hash([title, {k: v for k, v in doc.items() if k not in ("cover", "own_cover")}])


def _name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]


@dataclass
class Picked:
    """The file to play for each film, and whether they fit together."""

    paths: list[str]
    films: list[Film]  # empty when a file can't be used at all
    report: Report
    copies: list[list[str]]  # per film: every file it could play


class VirtualService:
    def __init__(self, core: Core):
        self.core = core
        self._layouts: dict[str, mkv.Layout] = {}  # signature -> layout, oldest first
        self._looked: dict[str, float] = {}  # signature -> when its files were last compared
        self._lengths: dict[str, float | None] = {}  # film -> its length, for busy moments
        self._lock = threading.Lock()
        self._drawing = threading.Lock()
        self.drawings = drawings.Drawings(core)

    # -- saved choices ----------------------------------------------------------------
    def _row(self, vid: str) -> dict[str, Any]:
        r = self.core.db.one("SELECT * FROM virtuals WHERE id = ?", (vid,))
        if r is None:
            raise NotFoundError(f"virtual movie {vid} not found")
        return {**dict(r), "doc": {**DEFAULTS, **json.loads(r["doc"])},
                "built": json.loads(r["built"])}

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

    def _films(self, films: list[dict[str, Any]], using: dict[str, Any] | None = None
               ) -> list[dict[str, Any]]:
        """The films as saved. `using`: what is played for each key now, so that a credits
        point stays with the file it was picked in."""
        lengths = {k: u["duration"] for k, u in (using or {}).items()}
        if not 2 <= len(films) <= MAX_FILMS:
            raise AppError(f"pick between 2 and {MAX_FILMS} films")
        movies = {m.key: m for m in self.core.library.list_movies(merged=False)[0]}
        out = []
        for f in films:
            m = movies.get(f["key"])
            if m is None:
                raise NotFoundError(f"movie {f['key']} not found")
            at = f.get("credits")
            if at is not None and at >= (lengths.get(m.key) or self._duration(m, False) or at + 1):
                raise AppError(f"{m.title} ends before {at:.0f} s")
            name = f.get("file") or ""
            if name and name not in [_name(p) for p in self.copies(m, movies.values())]:
                raise NotFoundError(f"{m.title} has no file called {name!r}")
            out.append({"key": m.key, "title": m.title, "year": m.year, "tmdb": m.tmdb_id,
                        "credits": None if at is None else round(float(at), 3), "file": name})
        if len({f["key"] for f in out}) < len(out):
            raise AppError("a film is in the list twice")
        return out

    def create(self, title: str, movies: list[str], collection: str = "",
               intermission: bool = True) -> dict[str, Any]:
        if collection:
            name, found = self.core._collection_movies(collection)
            title, movies = title or name, movies or [m.key for m in found if m.file]
        doc = {**DEFAULTS, "intermission": intermission,
               "films": self._films([{"key": k} for k in movies])}
        doc["style"] = scene_for(f["tmdb"] for f in doc["films"])
        vid, now = uuid.uuid4().hex[:12], _now()
        self.core.db.execute(
            "INSERT INTO virtuals (id, title, doc, created_at, updated_at) VALUES (?,?,?,?,?)",
            (vid, self._title(title), dumps(doc), now, now))
        self.submit(vid)
        return self.view(vid)

    def update(self, vid: str, changes: dict[str, Any]) -> dict[str, Any]:
        row = self._row(vid)
        doc = {**row["doc"], **{k: v for k, v in changes.items()
                                if k in DEFAULTS and v is not None}}
        if changes.get("films") is not None:
            using = {u["key"]: u for u in row["built"].get("films", [])}
            doc["films"] = self._films(changes["films"], using)
            for f in doc["films"]:
                if f["credits"] is not None and not f["file"] and f["key"] in using:
                    f["file"] = using[f["key"]]["name"]
        drawings.known(doc["style"])
        title = row["title"]
        if changes.get("title") is not None:
            title = self._title(changes["title"], vid)
        if changes.get("cover"):
            doc["cover"] = self._style(changes["cover"], doc)
        if doc.get("cover", "").startswith("film:") and doc["cover"] not in [
                f"film:{f['key']}" for f in doc["films"]]:
            doc["cover"] = COVER  # that film was taken out
        self.core.db.execute("UPDATE virtuals SET title = ?, doc = ?, updated_at = ? WHERE id = ?",
                             (title, dumps(doc), _now(), vid))
        if _choices(title, doc) != _choices(row["title"], row["doc"]):
            self.submit(vid)
        return self.view(vid)

    def delete(self, vid: str) -> None:
        row = self._row(vid)
        self.core.db.execute("DELETE FROM virtuals WHERE id = ?", (vid,))
        with self._lock:
            self._layouts.pop(row["built"].get("signature", ""), None)
        shutil.rmtree(self._folder(vid), ignore_errors=True)  # its intermissions
        used = {f["path"] for r in self.core.db.query("SELECT built FROM virtuals")
                for f in json.loads(r["built"]).get("parts", [])}
        for r in self.core.db.query("SELECT DISTINCT path FROM mkv_facts WHERE kind != 'area'"):
            if r["path"] not in used:
                self.core.db.execute("DELETE FROM mkv_facts WHERE path = ? AND kind != 'area'",
                                     (r["path"],))

    def _folder(self, vid: str) -> Path:
        return self.core.cfg.data_dir / "virtual" / vid

    # -- what the pages show --------------------------------------------------------------
    def _job(self, vid: str) -> dict[str, Any] | None:
        """The newest prepare job of this virtual movie."""
        for j in self.core.jobs.list(limit=200):
            if j["kind"] == KIND and j["payload"].get("virtual_id") == vid:
                job: dict[str, Any] = j
                return job
        return None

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
        found, errors = self.core.library.list_movies(merged=False)
        movies = {m.key: m for m in found}
        out = [movies.get(f["key"]) for f in doc["films"]]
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
        job = self._job(vid)
        active = bool(job and job["status"] in ("queued", "running"))
        # with the library unreachable, go by what was prepared: it still plays. While a job
        # reads the films the disk is too busy to be asked about each one on every poll.
        using = {u["key"]: u for u in built.get("films", [])}
        current = not active and (
            bool(offline and built.get("parts")) or built.get("signature") ==
            self._signature(row, found, [u["path"] for u in using.values()]))
        if active:
            state = "preparing"
        elif current:
            state = "blocked" if built["problems"] else "ready"
        else:
            state = "failed" if job and job["status"] == "failed" else "changed"
        out: dict[str, Any] = {
            "id": vid, "title": row["title"], "state": state, "updated_at": row["updated_at"],
            **{k: doc[k] for k in DEFAULTS},
            "films": [{**f, "duration": using.get(f["key"], {}).get("duration")
                       or self._duration(m, active), "art": art_ref(m) if m else None,
                       "on_disk": bool(m and m.file),
                       "playing": using.get(f["key"], {}).get("name"),
                       "copies": using.get(f["key"], {}).get("copies", [])}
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
        }
        if built.get("parts"):
            out |= {k: built[k] for k in ("size", "duration", "extra")}
        # a scene that was drawn after the movie was prepared: it can be prepared again
        plain = [p for p in built.get("parts", []) if not p["chapter"] and not p.get("drawn")]
        drawn = doc["intermission"] and doc["style"] != drawings.PLAIN
        out["undrawn"] = self.undrawn(vid) if drawn else []
        out["restyle"] = state == "ready" and drawn and bool(plain) and not out["undrawn"]
        return out

    def rows(self) -> list[dict[str, Any]]:
        """Short rows for My cuts: no file is touched."""
        out = []
        for r in self.core.db.query("SELECT * FROM virtuals ORDER BY updated_at DESC"):
            doc, built = {**DEFAULTS, **json.loads(r["doc"])}, json.loads(r["built"])
            out.append({"id": r["id"], "title": r["title"], "updated_at": r["updated_at"],
                        "file": self.name(r),
                        "films": [f["title"] for f in doc["films"]],
                        "keys": [f["key"] for f in doc["films"]],
                        "tmdb": [f["tmdb"] for f in doc["films"]],
                        "tmdb_ids": [f["tmdb"] for f in doc["films"] if f["tmdb"]],
                        "cover_v": self._cover_name(r["title"], doc),
                        "duration": built.get("duration"), "served": bool(built.get("parts")),
                        # of the films as they are now, not of an earlier choice
                        "problems": len(built.get("problems", []))
                        if built.get("choices") == _choices(r["title"], doc) else 0})
        return out

    # -- preparing ------------------------------------------------------------------------
    def submit(self, vid: str) -> dict[str, Any]:
        row = self._row(vid)
        return self.core.worker.submit(KIND, f"Prepare {row['title']}", {"virtual_id": vid})

    def prepare(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        vid = payload["virtual_id"]
        while True:
            row = self._row(vid)
            built = self._prepare(row, ctx)
            with self.core.db.transaction():
                now = self._row(vid)
                if _choices(now["title"], now["doc"]) != _choices(row["title"], row["doc"]):
                    continue  # changed on the page meanwhile: prepare what is there now
                self.core.db.execute("UPDATE virtuals SET built = ? WHERE id = ?",
                                     (dumps(built), vid))
            break
        if built["problems"]:
            return {"message": "These films don't fit together yet. Open it to see why.",
                    "problems": len(built["problems"])}
        return {"message": f"{row['title']} is ready to play", "duration": built["duration"]}

    def _prepare(self, row: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        doc = row["doc"]
        steps = 1 + len(doc["films"]) + (1 if doc["intermission"] else 0)
        ctx.phase(1, steps, "Checking the films")
        found, offline = self._files(doc)
        if offline:  # keep the last good version rather than call every film missing
            raise AppError(f"the library can't be read: {offline}")
        picked = self.pick([(f["title"], m, f.get("file", "")) for f, m in zip(
            doc["films"], found, strict=True)], doc["intermission"], ctx.check)
        report, films = picked.report, picked.films
        out: dict[str, Any] = {
            "signature": self._signature(row, found, picked.paths),
            "choices": _choices(row["title"], doc), "problems": report.problems,
            "warnings": report.warnings, "notes": report.notes,
            "films": [{"key": f["key"], "path": path, "name": _name(path),
                       "duration": self.length(path),
                       "copies": [{"name": _name(c), "duration": self.length(c)}
                                  for c in copies] if len(copies) > 1 else []}
                      for f, path, copies in zip(doc["films"], picked.paths, picked.copies,
                                                 strict=True)]}
        if report.problems:
            return out

        parts: list[dict[str, Any]] = []
        last = len(films) - 1
        for i, (f, film) in enumerate(zip(doc["films"], films, strict=True)):
            ctx.phase(2 + i, steps, "Reading where everything is", f["title"])
            fit = report.fits[i]
            try:
                self._index(film.head, lambda p, i=i: ctx.progress((1 + i + p) / steps))
                self._blocks(film.head, fit.scan, lambda p, i=i: ctx.progress(
                    (1 + i + p) / steps))
            except mkv.MkvError as exc:
                return {**out, "problems": [{"film": i, "text": str(exc)}]}
            stop = None
            if f["credits"] is not None and i < last:  # the last film plays to its end
                stop = (f["credits"] + doc["credits_seconds"]) * 1000
            parts.append({"path": film.head.path, "size": film.head.size,
                          "mtime": film.head.mtime, "stop": stop, "chapter": f["title"],
                          "trim": fit.trim, "moves": sorted(fit.moves.items()),
                          "echoes": sorted(fit.echoes.items())})
        if doc["intermission"]:
            ctx.phase(steps, steps, "Making the intermissions")
            parts = self._with_cards(row["id"], doc, [self._as_shown(f, fit) for f, fit in zip(
                films, report.fits, strict=True)], parts, ctx)
        layout = self._build(parts, row["title"])
        with self._lock:
            self._remember(out["signature"], layout)
        for kind in ("poster", "backdrop"):  # so that players find them right away
            self.cover(row["id"], kind=kind)
        return {**out, "parts": parts, "size": layout.size,
                "duration": layout.duration / 1000,
                # what it takes on disk: the intermissions
                "extra": sum(p["size"] for p in parts if not p["chapter"])}

    @staticmethod
    def _as_shown(film: Film, fit: Fit) -> Film:
        """A film as the joined file describes it, for intermissions to match."""
        video = dict(film.info.get("video") or {})
        if fit.trim and video:
            video["width"] -= fit.trim[0] + fit.trim[1]
            video["height"] -= fit.trim[2] + fit.trim[3]
        return replace(film, head=fitted(film.head, fit), info={**film.info, "video": video})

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
        row = self._row(vid)
        name = hashlib.sha256(picture).hexdigest()[:20]
        folder = self._folder(vid) / "covers"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"own-{name}.jpg").write_bytes(picture)
        self.core.db.execute(
            "UPDATE virtuals SET doc = ?, updated_at = ? WHERE id = ?",
            (dumps({**row["doc"], "cover": covers.OWN, "own_cover": name}), _now(), vid))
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
        return _hash([covers.VERSION, style, title, [f["key"] for f in doc["films"]]])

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
        films = [f for f in doc["films"] if style in (f"film:{f['key']}", *covers.STYLES)
                 or kind == "backdrop"]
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
                posters = [p or covers.blank(f["title"])
                           for f, p in zip(films, pictures, strict=True)]
                image = posters[0] if style.startswith("film:") else covers.MAKE[style](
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
        path = using.get(films[n]["key"]) or self.core._movie_file(films[n]["key"])
        still: Path = self.core._frame(path, t)
        return still

    # -- which file to play ---------------------------------------------------------------
    def copies(self, m: Any, movies: Any) -> list[str]:
        """Every file of a film: the library's, its other entries', and ones beside it."""
        if m is None or not m.file:
            return []
        out = [m.file, *(x.file for x in movies if x is not m and x.file
                         and m.tmdb_id and x.tmdb_id == m.tmdb_id)]
        folder = os.path.dirname(m.file)
        try:
            beside = sorted(p for p in os.listdir(folder)
                            if Path(p).suffix.lower() in scan.VIDEO_EXT)
        except OSError:
            beside = []
        if len(beside) > 1:
            shared = any(x.file and x.file != m.file and os.path.dirname(x.file) == folder
                         and (x.title, x.year) != (m.title, m.year) for x in movies)
            title = known.norm(m.title)
            out += [os.path.join(folder, p) for p in beside
                    if (not shared or known.norm(p).startswith(title))
                    and not TEMP_NAME.search(p) and not EXTRA.search(p)]
        once: dict[str, str] = {}
        for path in out:
            once.setdefault(os.path.normcase(os.path.normpath(path)), path)
        first, *others = once.values()
        whole = self.length(first) if others else None
        return [first, *(p for p in others if not whole  # a clip or an extra is no copy
                         or abs((self.length(p) or 0) - whole) < whole * 0.3)]

    def length(self, path: str) -> float | None:
        try:
            return self.core.prober(path).get("duration") or None if path else None
        except (OSError, AppError):
            return None

    def pick(self, wanted: list[tuple[str, Any, str]], intermission: bool,
             alive: Callable[[], None] = lambda: None, library: Any = None) -> Picked:
        """The files to join: the library's own, or another copy of a film when that one
        fits better. `wanted`: (title, library entry, file name chosen by hand or "")."""
        if library is None:
            library = self.core.library.list_movies(merged=False)[0]
        copies = [self.copies(m, library) for _, m, _ in wanted]
        paths = []
        for (_, _, name), files in zip(wanted, copies, strict=True):
            by_hand = next((p for p in files if name and _name(p) == name), None)
            paths.append(by_hand or (files[0] if files else ""))
        loaded: dict[str, Film | str] = {}

        def load(i: int, path: str) -> Film | str:
            if path not in loaded:
                alive()
                try:
                    if not path or not os.path.isfile(path):
                        raise mkv.MkvError("its file is not in your library")
                    if not mkv.is_mkv(path):
                        kind = Path(path).suffix.lstrip(".").upper()
                        raise mkv.MkvError(f"its file is {kind or 'not MKV'}: only MKV films can "
                                           "be joined so far")
                    loaded[path] = Film(wanted[i][0], mkv.read_head(path), self.core.prober(path))
                except mkv.MkvError as exc:
                    loaded[path] = str(exc)
                except OSError as exc:
                    raise AppError(f"can't read {wanted[i][0]}: {exc.strerror}") from exc
            return loaded[path]

        def look(files: list[str]) -> tuple[list[Film], Report]:
            got = [load(i, p) for i, p in enumerate(files)]
            films = [f for f in got if isinstance(f, Film)]
            if len(films) == len(got):
                return films, check(films, intermission, self._area)
            return [], Report(problems=[{"film": i, "text": f} for i, f in enumerate(got)
                                        if isinstance(f, str)])

        films, report = look(paths)
        better = True
        while better:  # one film's better copy can show what is wrong with another
            better = False
            for i, files in enumerate(copies):
                if wanted[i][2] or len(files) < 2 or not report.unhappy(i):
                    continue
                for path in files:
                    if path == paths[i]:
                        continue
                    tried = [*paths[:i], path, *paths[i + 1:]]
                    other = look(tried)
                    if other[1].score(i) < report.score(i):
                        (films, report), paths, better = other, tried, True
        for i, path in enumerate(paths):
            if not wanted[i][2] and copies[i] and path != copies[i][0]:
                report.note(i, f"Plays {_name(path)}, which fits better than "
                               f"{_name(copies[i][0])}.")
        return Picked(paths, films, report, copies)

    def _area(self, film: Film) -> Area | None:
        found = self._fact(film.head, "area", lambda: json.dumps(picture_area(
            self.core.cfg.ffmpeg.binary, film.head)).encode())
        area = json.loads(found)
        return (area[0], area[1], area[2], area[3]) if area else None

    def _with_cards(self, vid: str, doc: dict[str, Any], films: list[Film],
                    parts: list[dict[str, Any]], ctx: JobContext) -> list[dict[str, Any]]:
        """The parts with an intermission in front of every film but the first."""
        seconds, heads = doc["intermission_seconds"], [f.head for f in films]
        shape = json.dumps([1, films[0].info.get("video"),
                            [t.raw.hex() for h in heads for t in h.tracks if t.kind == mkv.AUDIO]])
        out, made = [parts[0]], set()
        for film, part in zip(films[1:], parts[1:], strict=True):
            ctx.check()
            scene = self.drawings.find(doc["style"], film.title)
            look = scene.name if scene else seconds
            name = hashlib.sha256(f"{shape}|{look}|{film.title}".encode()).hexdigest()[:16]
            card = self._folder(vid) / f"{name}.mkv"
            made.add(card.name)
            if not card.is_file():
                cards.make(self.core.cfg.ffmpeg, card, film.title, seconds, heads,
                           films[0].info, scene)
            head = mkv.read_head(str(card))
            self._index(head)
            out += [{"path": str(card), "size": head.size, "mtime": head.mtime, "stop": None,
                     "chapter": "", "drawn": scene is not None}, part]
        for old in self._folder(vid).glob("*.mkv"):
            if old.name not in made:
                old.unlink(missing_ok=True)
                self.core.db.execute("DELETE FROM mkv_facts WHERE path = ?", (str(old),))
        rows = [{**DEFAULTS, **json.loads(r["doc"])}
                for r in self.core.db.query("SELECT doc FROM virtuals")]
        self.drawings.clean({(d["style"], f["title"]) for d in rows for f in d["films"][1:]})
        return out

    def undrawn(self, vid: str, style: str = "") -> list[str]:
        """The films whose intermission in this style (or its own) still has to be drawn."""
        doc = self._row(vid)["doc"]
        return self.drawings.missing(style or doc["style"], [f["title"] for f in doc["films"][1:]])

    def _fact(self, head: mkv.Head, kind: str, find: Callable[[], bytes]) -> bytes:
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
        for p in parts:
            head = mkv.read_head(p["path"])
            fit = Fit(tuple(p["trim"]) if p.get("trim") else None, dict(p.get("moves", [])),
                      dict(p.get("echoes", [])))
            out.append(fit_part(head, self._index(head), fit, self._blocks(head, fit.scan),
                                p["stop"], p["chapter"]))
        return mkv.Layout(out, title)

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
            self._unchanged(built["parts"])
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

    @staticmethod
    def _unchanged(parts: list[dict[str, Any]]) -> None:
        """Raise when a file is gone or not the one that was prepared."""
        for p, now in zip(parts, _stats([p["path"] for p in parts]), strict=True):
            name = Path(p["path"]).name
            if isinstance(now, OSError):
                raise AppError(f"{name} can't be opened: {now.strerror}") from now
            if now != (p["size"], p["mtime"]):
                raise AppError(f"{name} has changed; open this movie in FansCut and prepare "
                               "it again")
