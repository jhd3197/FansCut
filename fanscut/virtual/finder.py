"""Finds the film series in a library that can be joined into one movie.

What belongs together comes from series.json (about a thousand film series with their TMDB
ids, see scripts/build-film-series.py) and from the library's own collections in Radarr and
Plex. Whether a set's files fit together is checked in the background and remembered until
one of its files changes.
"""

from __future__ import annotations

import datetime as _dt
import functools
import hashlib
import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.jobs import JobContext

from .. import browse
from ..art import art_ref
from ..library import known
from ..models import Movie
from ..schema import dumps
from . import mkv

if TYPE_CHECKING:
    from ..core import Core

KIND = "virtual_find"
CHECK_VERSION = 4  # raise when the checks change: every set is looked at again
Entry = tuple[int | None, str, int | None]  # TMDB id, title, year


@dataclass(frozen=True)
class Series:
    id: str  # "tmdb-<collection>", a Wikidata id, or a library collection's id
    name: str
    films: tuple[Entry, ...]  # in order of release


@functools.lru_cache(maxsize=1)
def known_series() -> tuple[Series, ...]:
    rows = json.loads((Path(__file__).parent / "series.json").read_text(encoding="utf-8"))
    return tuple(Series(sid, name, tuple((t, title, year) for t, title, year in films))
                 for sid, name, films in rows)


@functools.lru_cache(maxsize=1)
def _titles() -> dict[str, list[tuple[int, int]]]:
    """Comparable title -> [(year, TMDB id)], for libraries that don't know the ids."""
    out: dict[str, list[tuple[int, int]]] = {}
    for s in known_series():
        for tmdb, title, year in s.films:
            assert tmdb is not None and year is not None
            out.setdefault(known.norm(title), []).append((year, tmdb))
    return out


def tmdb_of(m: Movie) -> int | None:
    """A film's TMDB id: the library's, or the one its title and year point at."""
    if m.tmdb_id:
        return m.tmdb_id
    fact = known.movie(None, m.title, m.year)
    if fact:
        return int(fact["tmdb"])
    found = {tmdb for year, tmdb in _titles().get(known.norm(m.title), [])
             if m.year and abs(year - m.year) <= 1}
    return found.pop() if len(found) == 1 else None


@dataclass
class Set:
    series: Series
    owned: dict[int, Movie]  # place in series.films -> the library's film

    @property
    def movies(self) -> list[Movie]:
        return [self.owned[i] for i in sorted(self.owned)]


def by_tmdb(movies: list[Movie]) -> dict[int, Movie]:
    """The films on disk by their TMDB id: of two copies the one that can be joined."""
    by_id: dict[int, Movie] = {}
    here = [m for m in movies if m.file]
    for m in sorted(here, key=lambda m: (not (m.file or "").lower().endswith(".mkv"),
                                         browse._copy_rank(m))):
        tmdb = tmdb_of(m)
        if tmdb:
            by_id.setdefault(tmdb, m)
    return by_id


def find(movies: list[Movie]) -> list[Set]:
    """Every series with at least two films on disk, each group of films once."""
    by_id = by_tmdb(movies)
    found: list[Set] = []
    for s in known_series():
        owned = {i: by_id[t] for i, (t, _, _) in enumerate(s.films) if t in by_id}
        if len(owned) > 1:
            found.append(Set(s, owned))
    # the library's own collections: ones the list doesn't have, or with films it lacks
    for g in browse.collection_groups(movies):
        films = [m for m in g["movies"] if m.file]
        if len(films) > 1:
            found.append(Set(Series(g["id"], g["name"], tuple(
                (tmdb_of(m), m.title, m.year) for m in films)), dict(enumerate(films))))
    out: dict[frozenset[object], Set] = {}
    for f in found:
        group = frozenset(tmdb_of(m) or m.key for m in f.movies)
        best = out.get(group)
        # the same films twice: the list that isn't missing any, then the better known one
        if best is None or _rank(f) < _rank(best):
            out[group] = f
    ids: dict[str, Set] = {}
    for f in out.values():  # one id, two groups: Radarr knows a newer film than the list
        if f.series.id not in ids or len(f.owned) > len(ids[f.series.id].owned):
            ids[f.series.id] = f
    return sorted(ids.values(), key=lambda f: (-len(f.owned), f.series.name.lower()))


def _rank(f: Set) -> tuple[int, bool, int]:
    return (len(f.series.films) - len(f.owned), not f.series.id.startswith("tmdb-"),
            len(f.series.name))


class SetFinder:
    def __init__(self, core: Core):
        self.core = core

    def _movies(self) -> list[Movie]:
        found: list[Movie] = self.core.library.list_movies(merged=False)[0]
        return found

    def _job(self) -> dict[str, Any] | None:
        for j in self.core.jobs.list(limit=200):
            if j["kind"] == KIND:
                job: dict[str, Any] = j
                return job
        return None

    def view(self) -> dict[str, Any]:
        """The sets and what is known about them; touches no film."""
        movies = self._movies()
        checked = {r["id"]: r for r in self.core.db.query("SELECT * FROM virtual_sets")}
        joined = self.core.virtual.rows()
        sets = []
        for f in find(movies):
            mine = f.movies
            r = checked.get(f.series.id)
            result: dict[str, Any] = {}
            if r is not None and json.loads(r["films"]) == [[m.key, m.file] for m in mine]:
                result = json.loads(r["result"])
            keys = {m.key for m in mine} | {t for m in mine if (t := tmdb_of(m))}
            films: list[dict[str, Any]] = []
            for i, (tmdb, title, year) in enumerate(f.series.films):
                m = f.owned.get(i)
                films.append({"title": title, "year": year, "tmdb": tmdb, "key": None}
                             if m is None else
                             {"title": m.title, "year": m.year, "tmdb": tmdb_of(m), "key": m.key,
                              "art": art_ref(m), "duration": m.duration})
            sets.append({
                "id": f.series.id, "name": f.series.name, "films": films,
                "state": result.get("state", "unchecked"),
                **{k: result.get(k, []) for k in ("problems", "warnings", "notes", "fits")},
                "copies": result.get("copies"),
                "duration": result.get("duration"),
                "intermission": result.get("intermission", True),
                "joined": next(({"id": v["id"], "title": v["title"],
                                "films": len(v["keys"])} for v in sorted(
                    joined, key=lambda v: -len(v["keys"]))
                    if all(k in keys or t in keys for k, t in zip(
                        v["keys"], v["tmdb"], strict=True))), None),
            })
        job = self._job()
        return {"sets": sets, "known": len(known_series()), "films": len(movies),
                "job": {k: job[k] for k in ("id", "status", "progress", "message", "updated_at")}
                if job else None}

    def submit(self) -> dict[str, Any]:
        job: dict[str, Any] = self.core.worker.submit(KIND, "Look for films to join", {})
        return job

    def look(self, _payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        movies = self._movies()
        # the likely ones first, so there is something to join within seconds
        sets = sorted(find(movies), key=lambda f: sum(
            not str(m.file).lower().endswith((".mkv", ".mp4", ".m4v"))
            for m in f.movies) / len(f.movies))
        known_sets = {r["id"]: r for r in self.core.db.query("SELECT * FROM virtual_sets")}
        ready = 0
        for i, f in enumerate(sets):
            def step(at: float = i / len(sets), name: str = f.series.name) -> None:
                self._make_way(ctx, at)
                ctx.progress(at, f"Checking {name}")
                ctx.check()

            step()
            films = [[m.key, m.file] for m in f.movies]
            sig = self._signature(f.movies, movies)
            r = known_sets.get(f.series.id)
            if r is not None and r["sig"] == sig and json.loads(r["films"]) == films:
                result = json.loads(r["result"])
            else:
                result = self._check(f.movies, movies, step)
                self.core.db.execute(
                    "INSERT OR REPLACE INTO virtual_sets (id, films, sig, result, checked_at)"
                    " VALUES (?,?,?,?,?)", (f.series.id, dumps(films), sig, dumps(result),
                                            _dt.datetime.now().isoformat(timespec="seconds")))
            ready += result["state"] == "ready"
        gone = set(known_sets) - {f.series.id for f in sets}
        for sid in gone:
            self.core.db.execute("DELETE FROM virtual_sets WHERE id = ?", (sid,))
        return {"message": f"{ready} of {len(sets)} sets can be joined", "sets": len(sets),
                "ready": ready}

    def _make_way(self, ctx: JobContext, at: float) -> None:
        """Wait while a movie is being joined: both read whole films, often from one disk.
        Not for one that needs copies: that takes long, and most of it is not reading."""
        while any(j["kind"] == "virtual_prepare" and j["status"] == "running"
                  and not j["payload"].get("copies") for j in self.core.jobs.list(limit=50)):
            ctx.progress(at, "Paused while a movie is getting ready")
            ctx.check()
            time.sleep(1)

    def _signature(self, movies: list[Movie], library: list[Movie]) -> str:
        facts: list[Any] = [CHECK_VERSION, mkv.INDEX_VERSION]
        for m in movies:
            for path in self.core.virtual.copies(m, library):
                try:
                    st = os.stat(path)
                    facts.append([path, st.st_size, st.st_mtime])
                except OSError:
                    facts.append([path, None, None])
        return hashlib.sha256(json.dumps(facts).encode()).hexdigest()[:20]

    def _check(self, movies: list[Movie], library: list[Movie],
               alive: Callable[[], None]) -> dict[str, Any]:
        """Do they fit, and if not: which ones would without the odd ones out, and how much
        room do copies take that make all of them fit?"""
        virtual = self.core.virtual
        films = [(m.title, m, "") for m in movies]
        card, picked = True, virtual.pick(films, True, alive, library)
        rest, left, why = virtual.sift(films, card, picked, alive, library)
        if any(p["film"] is None for p in why):  # the intermission is in the way too
            plain = virtual.pick(films, False, alive, library)
            found = virtual.sift(films, False, plain, alive, library)
            if len(found[1]) >= len(left):
                card, picked, (rest, left, why) = False, plain, found
        out = {"problems": why, "warnings": picked.report.warnings,
               "notes": picked.report.notes, "intermission": card, "fits": [], "copies": None}
        if not why:
            return {**out, "state": "ready", "duration": self._long(picked.paths)}
        fixes = [] if any(p["film"] is None for p in why) else virtual.fixes(picked, left)
        if len(fixes) == len(movies) - len(left) and all(f["size"] for f in fixes):
            out["copies"] = {"films": [movies[f["film"]].key for f in fixes],
                             "size": sum(f["size"] for f in fixes),
                             "duration": self._long(picked.paths)}
        if rest.report.problems:
            return {**out, "state": "blocked"}
        return {**out, "state": "some", "fits": [movies[n].key for n in left],
                "duration": self._long(rest.paths)}

    def _long(self, paths: list[str]) -> float:
        return sum(self.core.virtual.length(p) or 0 for p in paths)
