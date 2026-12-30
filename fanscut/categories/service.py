"""Categories: FansCut's own lists of films that belong together, kept in Plex and Jellyfin.

A category is one of three kinds: a list FansCut comes with (Magic, Heists, Christmas), one
the user filled by hand, or "cuts", which holds everything FansCut itself made. Of a list,
only the films in the library count. Switched on, FansCut makes a collection of it and keeps
that up to date: new films join, films that left go.

It only ever changes collections it made. One of the same name that something else made
(Kometa, Agregarr, the user) is left alone, and the page says so. What the user takes out of
a collection by hand stays out, and what they put in stays in.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import AppError, ClientError, NotFoundError
from marcarr.common.jobs import JobContext

from ..art import art_ref
from ..browse import _copy_rank
from ..models import Movie
from ..schema import dumps
from ..virtual import covers
from ..virtual.finder import tmdb_of
from . import lists
from .shelves import MANY, JellyfinShelf, Place, PlexShelf, Shelf, tail

if TYPE_CHECKING:
    from ..core import Core

KIND = "categories_sync"
CUTS = "cuts"
FEW = 2  # films a list needs in one library before it becomes a collection there
ON_COVER = 9  # posters on a cover
SEARCHED = 40  # films looked at to find that many
AGAIN = 3600  # seconds until posters are looked for again, for a cover that lacks some
SWITCHES = ("plex", "jellyfin", "home")


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def _hash(facts: Any) -> str:
    return hashlib.sha256(json.dumps(facts).encode()).hexdigest()[:20]


@dataclass
class Category:
    id: str
    kind: str  # "list", "own" or "cuts"
    name: str
    films: tuple[int, ...] = ()  # TMDB ids, before the user's changes
    scene: str = lists.ANY_SCENE
    doc: dict[str, Any] = field(default_factory=dict)  # the user's changes and switches
    remote: dict[str, Any] = field(default_factory=dict)  # what was made, by shelf and place
    problems: dict[str, str] = field(default_factory=dict)  # by shelf

    @property
    def all(self) -> list[int]:
        """TMDB ids of its films, best known first, then the ones added by hand."""
        without = set(self.doc.get("without", []))
        return [t for t in dict.fromkeys([*self.films, *self.doc.get("with", [])])
                if t not in without]

    def on(self, switch: str) -> bool:
        return bool(self.doc.get(switch)) and not self.doc.get("gone")


class Categories:
    def __init__(self, core: Core):
        self.core = core
        self.shelves: tuple[Shelf, ...] = (PlexShelf(core), JellyfinShelf(core))
        self._drawing = threading.Semaphore(2)  # covers made side by side

    # -- what there is ------------------------------------------------------------------
    def _rows(self) -> dict[str, dict[str, Any]]:
        return {r["id"]: {**dict(r), **{k: json.loads(r[k]) for k in ("doc", "remote", "problems")}}
                for r in self.core.db.query("SELECT * FROM categories")}

    def _category(self, cid: str, row: dict[str, Any] | None) -> Category | None:
        known = lists.known().get(cid)
        saved = {k: row[k] for k in ("doc", "remote", "problems")} if row else {}
        name = (row or {}).get("name", "")
        if known:
            return Category(cid, "list", name or known.name, known.films, known.scene, **saved)
        if cid == CUTS:
            mine = self.core.cfg.render.plex_collection.strip() or "FansCut"
            return Category(cid, CUTS, name or mine, **saved)
        return Category(cid, "own", name, **saved) if row else None

    def _all(self) -> list[Category]:
        rows = self._rows()
        ids = [CUTS, *(k for k in rows if k != CUTS and k not in lists.known()), *lists.known()]
        return [c for cid in ids if (c := self._category(cid, rows.get(cid)))]

    def _get(self, cid: str) -> Category:
        c = self._category(cid, self._rows().get(cid))
        if c is None or c.doc.get("gone"):
            raise NotFoundError(f"category {cid} not found")
        return c

    def _save(self, c: Category, name: str | None = None) -> None:
        """`name`: a new one ("" = the list's own)."""
        old = self.core.db.one("SELECT name FROM categories WHERE id = ?", (c.id,))
        self.core.db.execute(
            "INSERT OR REPLACE INTO categories (id, name, doc, remote, problems, updated_at)"
            " VALUES (?,?,?,?,?,?)",
            (c.id, name if name is not None else old["name"] if old else "", dumps(c.doc),
             dumps(c.remote), dumps(c.problems), _now()))

    def in_plex(self) -> set[str]:
        """The names of the collections made there. They come back with the films when Plex
        is read, and must not be taken for film series."""
        return {p["name"] for r in self.core.db.query("SELECT remote FROM categories")
                for p in json.loads(r["remote"]).get("plex", {}).values()}

    # -- the films in the library -------------------------------------------------------
    def _here(self) -> dict[int, Movie]:
        """Every film on disk by TMDB id; of several copies, the one to show."""
        out: dict[int, Movie] = {}
        for m in sorted(self.core.library.list_movies(merged=False)[0], key=_copy_rank):
            tmdb = tmdb_of(m) if m.file else None
            if tmdb:
                out.setdefault(tmdb, m)
        return out

    def _made(self) -> list[dict[str, Any]]:
        """What FansCut made that a player can have: {title, films (TMDB ids), files}.
        `films` is empty when not all of them are known, or it has episodes."""
        out = [{"kind": "virtual", "id": v["id"], "title": v["title"],
                "films": set(v["tmdb"]) if all(v["tmdb"]) else set(),
                "files": [f"{v['file']}/{v['file']}.mkv".lower()], "cover_v": v["cover_v"]}
               for v in self.core.virtual.rows() if v["served"]]
        cuts = {r["title"]: (r["id"], list(json.loads(r["doc"]).get("sources", {}).values()))
                for r in self.core.db.query("SELECT id, title, doc FROM timelines")}
        renders: dict[str, dict[str, Any]] = {}
        for r in self.core.list_renders():
            title = r["title"].split(" · part ")[0]
            tid, sources = cuts.get(title, ("", []))
            films = {s.get("tmdb") if s.get("kind") == "movie" else None for s in sources}
            made = renders.setdefault(title, {
                "kind": "cut", "id": tid, "title": title, "files": [],
                "films": films if all(films) else set()})
            made["files"].append(tail(r["path"]))
        return [*out, *renders.values()]

    def _made_in(self, c: Category, made: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """What FansCut made that belongs in the category: all its films do."""
        if c.kind == CUTS:
            return made
        ids = set(c.all)
        return [m for m in made if m["films"] and m["films"] <= ids]

    # -- what the pages show ------------------------------------------------------------
    def _row(self, c: Category, here: dict[int, Movie], made: list[dict[str, Any]]
             ) -> dict[str, Any]:
        mine = [here[t] for t in c.all if t in here]
        extra = self._made_in(c, made)
        return {"id": c.id, "kind": c.kind, "name": c.name, "films": len(mine),
                "made": len(extra), "known": len(c.all),
                **{k: c.on(k) for k in SWITCHES}, "problems": c.problems,
                "kept": {k: sum(p.get("count", 0) for p in places.values())
                         for k, places in c.remote.items() if places},
                "cover_v": self._cover_name(c, mine, extra)}

    def view(self) -> dict[str, Any]:
        here, made = self._here(), self._made()
        job = next((j for j in self.core.jobs.list(limit=200) if j["kind"] == KIND), None)
        return {"categories": [self._row(c, here, made) for c in self._all()
                               if not c.doc.get("gone")],
                "shelves": {s.key: s.ready() for s in self.shelves},
                "job": {k: job[k] for k in ("id", "status", "progress", "message", "updated_at")}
                if job else None}

    def one(self, cid: str) -> dict[str, Any]:
        c, here, made = self._get(cid), self._here(), self._made()
        extra = self._made_in(c, made)
        added = set(c.doc.get("with", []))
        return {**self._row(c, here, made),
                "films": [{"key": m.key, "tmdb": t, "title": m.title, "year": m.year,
                           "art": art_ref(m), "added": t in added}
                          for t in c.all if (m := here.get(t))],
                "made": [{k: m.get(k) for k in ("kind", "id", "title", "cover_v")}
                         for m in extra],
                "without": [{"key": m.key, "tmdb": t, "title": m.title, "year": m.year,
                             "art": art_ref(m)}
                            for t in c.doc.get("without", []) if (m := here.get(t))],
                "own_cover": bool(c.doc.get("cover")), "own_name": c.name != (
                    lists.known()[cid].name if c.kind == "list" else c.name),
                "places": {k: [p["place"] for p in places.values()]
                           for k, places in c.remote.items() if places},
                "shelves": {s.key: s.ready() for s in self.shelves}}

    # -- changes ------------------------------------------------------------------------
    def _named(self, name: str, cid: str) -> str:
        name = " ".join(name.split())
        if not name:
            raise AppError("give it a name")
        if any(c.name.casefold() == name.casefold() for c in self._all() if c.id != cid):
            raise AppError(f"there is a category called {name} already")
        return name

    def _tmdb(self, keys: list[str]) -> list[int]:
        movies = {m.key: m for m in self.core.library.list_movies(merged=False)[0]}
        out = []
        for k in keys:
            if k not in movies:
                raise NotFoundError(f"movie {k} not found")
            tmdb = tmdb_of(movies[k])
            if not tmdb:
                raise AppError(f"{movies[k].title} has no TMDB id, so it can't be found in Plex")
            out.append(tmdb)
        return out

    def create(self, name: str, movies: list[str]) -> dict[str, Any]:
        cid = uuid.uuid4().hex[:12]
        c = Category(cid, "own", self._named(name, cid), doc={"with": self._tmdb(movies)})
        self._save(c, c.name)
        return self.one(cid)

    def change(self, cid: str, changes: dict[str, Any]) -> dict[str, Any]:
        c = self._get(cid)
        name = changes.get("name")
        if name is not None and c.kind == CUTS:
            raise AppError("this one is named in Settings: Add to Plex, collection")
        if name is not None:  # a list gets its own name back with ""
            name = "" if c.kind != "own" and not name.strip() else self._named(name, cid)
        c.doc |= {k: bool(changes[k]) for k in SWITCHES if changes.get(k) is not None}
        for add, drop, films in (("with", "without", changes.get("add")),
                                 ("without", "with", changes.get("drop"))):
            if films and c.kind == CUTS:
                raise AppError("this one holds what FansCut made, and nothing else")
            ids = self._tmdb(films or [])
            c.doc[drop] = [t for t in c.doc.get(drop, []) if t not in ids]
            # only what the list itself doesn't say already
            c.doc[add] = [*c.doc.get(add, []), *(
                t for t in ids if t not in c.doc.get(add, []) and (t in c.films) == (
                    add == "without"))]
        self._save(c, name)
        if any(c.on(s.key) or c.remote.get(s.key) for s in self.shelves):
            self.submit(cid)
        return self.one(cid)

    def delete(self, cid: str) -> None:
        c = self._get(cid)
        if c.kind != "own":
            raise AppError("only a category you made can be deleted. Switch this one off")
        c.doc["gone"] = True
        self._save(c)
        if any(c.remote.values()):
            self.submit(cid)  # its collections go first
        else:
            self._forget(c)

    def _forget(self, c: Category) -> None:
        self.core.db.execute("DELETE FROM categories WHERE id = ?", (c.id,))
        shutil.rmtree(self._folder(c.id), ignore_errors=True)

    # -- covers -------------------------------------------------------------------------
    def _folder(self, cid: str) -> Path:
        return self.core.cfg.data_dir / "categories" / cid

    def _cover_name(self, c: Category, films: list[Movie], made: list[dict[str, Any]]) -> str:
        if c.doc.get("cover"):
            return str(c.doc["cover"])
        return _hash([covers.VERSION, c.name, [m.key for m in films[:ON_COVER]],
                      [m["cover_v"] for m in made[:ON_COVER] if m.get("cover_v")]])

    def use_cover(self, cid: str, data: bytes) -> dict[str, Any]:
        c, picture = self._get(cid), covers.own(data)
        c.doc["cover"] = hashlib.sha256(picture).hexdigest()[:20]
        self._keep_cover(cid, c.doc["cover"], picture)
        return self._recovered(c)

    def drop_cover(self, cid: str) -> dict[str, Any]:
        """Back to the one made from its films' posters."""
        c = self._get(cid)
        c.doc.pop("cover", None)
        return self._recovered(c)

    def _recovered(self, c: Category) -> dict[str, Any]:
        self._save(c)
        if any(c.on(s.key) for s in self.shelves):
            self.submit(c.id)
        return self.one(c.id)

    def _keep_cover(self, cid: str, name: str, picture: bytes) -> Path:
        out = self._folder(cid) / f"{name}.jpg"
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_suffix(f".{uuid.uuid4().hex[:8]}.part")
        part.write_bytes(picture)
        part.replace(out)
        for p in out.parent.glob("*.jpg"):
            if p != out:
                p.unlink(missing_ok=True)
        return out

    def _kept_cover(self, cid: str, name: str) -> tuple[bool, Path | None]:
        """Whether that cover was made before, and where it is (nowhere = no posters)."""
        whole, few, none = (self._folder(cid) / f"{name}{end}.jpg" for end in ("", "-few", "-none"))
        if whole.is_file():
            return True, whole
        for path in (few, none):
            try:
                if time.time() - path.stat().st_mtime < AGAIN:
                    return True, path if path is few else None
            except OSError:
                continue
        return False, None

    def cover(self, cid: str, v: str = "") -> Path | None:
        """The user's own, or a collage of its films' posters; None while there are none.
        `v`: the cover_v a page was given, which is answered without reading the library."""
        c = self._get(cid)
        if v.isalnum():
            known, path = self._kept_cover(c.id, v)
            if known:
                return path
        here = self._here()
        return self._cover(c, [here[t] for t in c.all if t in here],
                           self._made_in(c, self._made()))

    def draw(self, stop: threading.Event) -> int:
        """Make the covers that are not there yet, so the page has them at once."""
        drawn = 0
        for c in self.view()["categories"]:
            if stop.is_set():
                break
            if not self._kept_cover(c["id"], c["cover_v"])[0]:
                drawn += self.cover(c["id"], c["cover_v"]) is not None
        return drawn

    def _cover(self, c: Category, films: list[Movie], made: list[dict[str, Any]]) -> Path | None:
        name = self._cover_name(c, films, made)
        with self._drawing:
            known, path = self._kept_cover(c.id, name)
            if known:
                return path
            if c.kind == CUTS:
                mine = [m["id"] for m in made if m["kind"] == "virtual"]
                pictures = (p.read_bytes() for v in mine if (p := self.core.virtual.cover(v)))
            else:
                mine = [art_ref(m) for m in films[:SEARCHED]]
                pictures = (d for a in mine if (d := self.core.art.get(a, "poster", 500)))
            posters: list[Any] = []
            for data in pictures:
                if poster := covers.opened(data):
                    posters.append(poster)
                if len(posters) == ON_COVER:
                    break
            if not posters:
                self._keep_cover(c.id, f"{name}-none", b"")
                return None
            # a wall needs a few to look like one
            image = (covers.wall if len(posters) > 4 else covers.slices)(posters, c.name, "")
            whole = len(posters) >= min(ON_COVER, len(mine))
            return self._keep_cover(c.id, name if whole else f"{name}-few", covers.jpeg(image))

    # -- keeping them in Plex and Jellyfin ----------------------------------------------
    def submit(self, cid: str = "") -> dict[str, Any]:
        job: dict[str, Any] = self.core.worker.submit(
            KIND, "Update your categories", {"category": cid})
        return job

    def nightly(self) -> dict[str, Any]:
        """The scheduled update: nothing to do while every category is off."""
        if not any(c.on(s.key) or c.remote.get(s.key) for c in self._all()
                   for s in self.shelves):
            return {"skipped": "no category is kept in Plex or Jellyfin"}
        return {"job": self.submit()["id"]}

    def sync(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        only, kept, wrong = payload.get("category"), 0, 0
        for n, shelf in enumerate(self.shelves):
            todo = [c.id for c in self._all() if c.on(shelf.key) or c.remote.get(shelf.key)]
            if only:
                todo = [cid for cid in todo if cid == only]
            if not todo or not shelf.ready():
                continue
            ctx.phase(n + 1, len(self.shelves), f"Reading {shelf.name}")
            try:
                places = shelf.places()
            except ClientError as exc:
                for cid in todo:
                    self._note(cid, shelf, str(exc))
                wrong += len(todo)
                continue
            here, made = self._here(), self._made()
            for i, cid in enumerate(todo):
                ctx.check()
                c = self._category(cid, self._rows().get(cid))
                if c is None:
                    continue
                ctx.progress(i / len(todo), f"{shelf.name}: {c.name}")
                try:
                    problem = self._keep(shelf, places, c, here, made)
                except ClientError as exc:
                    problem = str(exc)
                self._note(cid, shelf, problem)
                kept, wrong = kept + (not problem), wrong + bool(problem)
        for c in self._all():
            if c.doc.get("gone") and not any(c.remote.values()):
                self._forget(c)
        text = f"{kept} up to date" + (f", {wrong} need a look" if wrong else "")
        return {"message": text, "kept": kept, "problems": wrong}

    def _note(self, cid: str, shelf: Shelf, problem: str) -> None:
        c = self._category(cid, self._rows().get(cid))
        if c is not None and c.problems.get(shelf.key, "") != problem:
            c.problems = {k: v for k, v in {**c.problems, shelf.key: problem}.items() if v}
            self.core.db.execute("UPDATE categories SET problems = ? WHERE id = ?",
                                 (dumps(c.problems), cid))

    def _remember(self, c: Category, shelf: Shelf, saved: dict[str, Any]) -> None:
        """After every step: a collection FansCut made must never be forgotten."""
        c.remote = {**c.remote, shelf.key: saved}
        self.core.db.execute("UPDATE categories SET remote = ? WHERE id = ?",
                             (dumps(c.remote), c.id))

    def _keep(self, shelf: Shelf, places: list[Place], c: Category, here: dict[int, Movie],
              made: list[dict[str, Any]]) -> str:
        """Make its collections in every place what they should be. Returns what is wrong."""
        ids = c.all if c.on(shelf.key) else []
        extra = self._made_in(c, made) if c.on(shelf.key) else []
        there = {p.id for p in places}
        saved = {k: v for k, v in c.remote.get(shelf.key, {}).items() if k in there}
        problem, found = "", False
        others = {p["box"] for o in self._all() if o.id != c.id
                  for p in o.remote.get(shelf.key, {}).values()}
        for place in places:
            wanted = list(dict.fromkeys([
                *(i for m in extra for f in m["files"] if (i := place.files.get(f))),
                *(i for t in ids for i in place.films.get(t, []))]))
            mine = saved.get(place.id)
            if mine and mine["box"] not in place.boxes:
                mine = None  # deleted there
                saved.pop(place.id)
            if not wanted:
                if mine:
                    self._clear(shelf, mine)
                    saved.pop(place.id)
                    self._remember(c, shelf, saved)
                continue
            if mine is None:
                if c.kind == "list" and len(wanted) < FEW:
                    continue
                taken = place.named(c.name)
                ours = taken is not None and shelf.ours(taken)
                if taken in others:  # one that was renamed here, but not there yet
                    found, problem = True, f"{place.name} still has another {c.name}. Update again."
                    continue
                # the FansCut collection may be there already: rendered cuts are added to it
                if taken and c.kind != CUTS and not ours:
                    found = True
                    problem = (f"{place.name} already has a collection called {c.name} that "
                               "FansCut didn’t make. Give this one another name.")
                    continue
                mine = {"box": taken, "items": []} if taken else {
                    "box": shelf.create(place, c.name, wanted[:MANY]), "items": wanted[:MANY]}
                mine |= {"name": c.name, "place": place.name, "marked": bool(taken)}
                if taken and not ours:
                    mine["before"] = shelf.items(taken)  # these stay when it is switched off
                place.boxes[mine["box"]] = c.name
                saved[place.id] = mine
                self._remember(c, shelf, saved)
            found = True
            if not mine["marked"]:
                shelf.mark(place, mine["box"])
                mine["marked"] = True
            now, had = shelf.items(mine["box"]), set(mine["items"])
            add = [i for i in wanted if i not in now and i not in had]
            drop = [i for i in now if i in had and i not in wanted]
            if add:
                shelf.add(mine["box"], add)
            if drop:
                shelf.remove(mine["box"], drop)
            mine |= {"items": wanted, "count": len(now) + len(add) - len(drop)}
            self._remember(c, shelf, saved)
            if mine["name"] != c.name:
                if place.named(c.name) not in (None, mine["box"]):
                    problem = f"{place.name} already has a collection called {c.name}."
                else:
                    shelf.rename(place, mine["box"], c.name)
                    mine["name"] = place.boxes[mine["box"]] = c.name
                    self._remember(c, shelf, saved)
            films = [here[t] for t in ids if t in here]
            # one that was there before keeps its poster, unless the user picked another here
            theirs = "before" in mine and not c.doc.get("cover")
            picture = None if theirs else self._cover(c, films, extra)
            if picture and mine.get("cover") != picture.stem:
                shelf.cover(place, mine["box"], picture.read_bytes())
                mine["cover"] = picture.stem
                self._remember(c, shelf, saved)
            if c.on("home") != bool(mine.get("home")):
                shelf.home(place, mine["box"], c.on("home"), "home" not in mine)
                mine["home"] = c.on("home")
                self._remember(c, shelf, saved)
        self._remember(c, shelf, saved)
        if not found and c.on(shelf.key):
            problem = (f"{shelf.name} has " + (
                "nothing FansCut made yet. Scan its library after making something."
                if c.kind == CUTS else "too few of these films for a collection yet."))
        return problem

    def _clear(self, shelf: Shelf, mine: dict[str, Any]) -> None:
        """Take the collection away, or only what FansCut put in when there is more."""
        now, had = shelf.items(mine["box"]), set(mine["items"]) - set(mine.get("before", []))
        if "before" in mine or [i for i in now if i not in had]:
            shelf.remove(mine["box"], [i for i in now if i in had])
        else:
            shelf.delete(mine["box"])
