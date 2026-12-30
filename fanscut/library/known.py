"""Facts about well-known releases, used by the library check.

Runtimes are minutes (end credits included). `lang` is the original audio
language; `forced_subs` means the film has foreign-language dialogue that
needs forced subtitles in the viewer's language. Only metadata: no media.
"""

from __future__ import annotations

import functools
import re
from typing import Any

KNOWN_MOVIES: list[dict[str, Any]] = [
    {"tmdb": 49051, "title": "The Hobbit: An Unexpected Journey", "year": 2012,
     "set": "The Hobbit", "collection": 121938, "lang": "eng", "forced_subs": True,
     "editions": {"Theatrical": 169, "Extended": 182}},
    {"tmdb": 57158, "title": "The Hobbit: The Desolation of Smaug", "year": 2013,
     "set": "The Hobbit", "collection": 121938, "lang": "eng", "forced_subs": True,
     "editions": {"Theatrical": 161, "Extended": 186}},
    {"tmdb": 122917, "title": "The Hobbit: The Battle of the Five Armies", "year": 2014,
     "set": "The Hobbit", "collection": 121938, "lang": "eng", "forced_subs": True,
     "editions": {"Theatrical": 144, "Extended": 164}},
    {"tmdb": 120, "title": "The Lord of the Rings: The Fellowship of the Ring", "year": 2001,
     "set": "The Lord of the Rings", "collection": 119, "lang": "eng", "forced_subs": True,
     "editions": {"Theatrical": 178, "Extended": 228}},
    {"tmdb": 121, "title": "The Lord of the Rings: The Two Towers", "year": 2002,
     "set": "The Lord of the Rings", "collection": 119, "lang": "eng", "forced_subs": True,
     "editions": {"Theatrical": 179, "Extended": 235}},
    {"tmdb": 122, "title": "The Lord of the Rings: The Return of the King", "year": 2003,
     "set": "The Lord of the Rings", "collection": 119, "lang": "eng", "forced_subs": True,
     "editions": {"Theatrical": 201, "Extended": 263}},
    {"tmdb": 671, "title": "Harry Potter and the Philosopher's Stone", "year": 2001,
     "set": "Harry Potter", "collection": 1241, "lang": "eng", "forced_subs": False,
     "aka": ["Harry Potter and the Sorcerer's Stone"],
     "editions": {"Theatrical": 152, "Extended": 159}},
    {"tmdb": 672, "title": "Harry Potter and the Chamber of Secrets", "year": 2002,
     "set": "Harry Potter", "collection": 1241, "lang": "eng", "forced_subs": False,
     "editions": {"Theatrical": 161, "Extended": 174}},
    {"tmdb": 673, "title": "Harry Potter and the Prisoner of Azkaban", "year": 2004,
     "set": "Harry Potter", "collection": 1241, "lang": "eng", "forced_subs": False,
     "editions": {"Theatrical": 142}},
    {"tmdb": 674, "title": "Harry Potter and the Goblet of Fire", "year": 2005,
     "set": "Harry Potter", "collection": 1241, "lang": "eng", "forced_subs": False,
     "editions": {"Theatrical": 157}},
    {"tmdb": 675, "title": "Harry Potter and the Order of the Phoenix", "year": 2007,
     "set": "Harry Potter", "collection": 1241, "lang": "eng", "forced_subs": False,
     "editions": {"Theatrical": 138}},
    {"tmdb": 767, "title": "Harry Potter and the Half-Blood Prince", "year": 2009,
     "set": "Harry Potter", "collection": 1241, "lang": "eng", "forced_subs": False,
     "editions": {"Theatrical": 153}},
    {"tmdb": 12444, "title": "Harry Potter and the Deathly Hallows: Part 1", "year": 2010,
     "set": "Harry Potter", "collection": 1241, "lang": "eng", "forced_subs": False,
     "editions": {"Theatrical": 146}},
    {"tmdb": 12445, "title": "Harry Potter and the Deathly Hallows: Part 2", "year": 2011,
     "set": "Harry Potter", "collection": 1241, "lang": "eng", "forced_subs": False,
     "editions": {"Theatrical": 130}},
]

# `collection` is the set's TMDB collection id: collections get it as their URL id.
# seasons: TVDB aired order, episodes per season. extras: named pieces fans expect.
KNOWN_SERIES: list[dict[str, Any]] = [
    {"tvdb": 267440, "tmdb": 1429, "title": "Attack on Titan", "lang": "jpn",
     "seasons": {1: 25, 2: 12, 3: 22, 4: 30},
     "extras": [{"name": "The Final Chapters", "episodes": ["S04E29", "S04E30"]},
                {"name": "OVAs", "season": 0}]},
]


def norm(title: str) -> str:
    """Comparable title: lowercase, ':' and ' - ' treated alike, punctuation dropped."""
    t = title.lower().replace(":", " ").replace(" - ", " ")
    return " ".join("".join(c for c in t if c.isalnum() or c.isspace()).split())


@functools.lru_cache(maxsize=1)
def _movies() -> tuple[dict[int, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """The known films by TMDB id and by comparable title. Lists of films ask once per film
    in the library, so the titles are only made comparable once."""
    names: dict[str, list[dict[str, Any]]] = {}
    for k in KNOWN_MOVIES:
        for n in {norm(x) for x in (k["title"], *k.get("aka", []))}:
            names.setdefault(n, []).append(k)
    return {k["tmdb"]: k for k in KNOWN_MOVIES}, names


def movie(tmdb: int | None, title: str = "", year: int | None = None) -> dict[str, Any] | None:
    ids, names = _movies()
    if tmdb and tmdb in ids:
        return ids[tmdb]
    return next((k for k in names.get(norm(title), []) if not year or year == k["year"]), None)


def called(source: dict[str, Any], said: str) -> str:
    """The name of a film or show a cut needs. `said` is what the cut calls it: some say
    nothing or only "Film 1", to keep real names out of public files."""
    if said and not re.fullmatch(r"(film|movie|show|series) \d+", said, re.I):
        return said
    k = movie(source.get("tmdb")) or series(source.get("tvdb"))
    return str(k["title"]) if k else said


def series(tvdb: int | None, title: str = "") -> dict[str, Any] | None:
    for k in KNOWN_SERIES:
        if tvdb and k["tvdb"] == tvdb:
            return k
    n = norm(title)
    return next((k for k in KNOWN_SERIES if n and norm(k["title"]) == n), None)
