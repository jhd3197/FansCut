"""First-run suggestions: what this library is one click away from.

Three sources of ideas:
  a. community timeline recipes (JSON files in <data_dir>/recipes), matched by
     TMDB/TVDB id and edition;
  b. Plex collection tags: own two or more films of a collection and FansCut
     offers a merge (one render), and a playlist in story order (no render) when
     the story doesn't run in the order the films came out;
  c. shows with known filler episodes get a "canon cut" suggestion.

Everything is a plain dict so the API and UI stay thin. `name` is what the
tile shows (the collection or show, without ", as one movie"); `art` lists the
library keys whose posters the tile uses (/api/art/poster/<key>). Status:
  ready    every source resolves
  partly   some sources resolve, some are missing (named in `missing`)
  missing  nothing resolves
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from .art import art_ref

# resolve(src, source_entry) -> (file, duration, error_reason | None)
Resolver = Callable[[str, dict[str, Any]], tuple[str | None, float | None, str | None]]

NO_AUDIO = "no preferred audio language, or unreadable"


def _status(n_sources: int, missing: list[dict[str, str]]) -> str:
    """A missing audio language leaves the source usable; a missing file does not."""
    if not missing:
        return "ready"
    fatal = [m for m in missing if "audio track" not in m["reason"]]
    if len(fatal) >= n_sources:
        return "missing"
    return "partly"


def from_recipe(name: str, doc: dict[str, Any], resolve: Resolver,
                art: list[str] | None = None, keys: list[str] | None = None) -> dict[str, Any]:
    """A community recipe against the library; `art` = art refs of its sources.

    Every suggestion carries `keys`: the library keys of the movies and shows it
    uses, so a movie or show page can list the suggestions that include it."""
    missing = []
    for src, entry in doc.get("sources", {}).items():
        _file, _dur, err = resolve(src, entry)
        if err:
            missing.append({"src": src, "reason": err})
    n_seg = sum(len(p["segments"]) for p in doc.get("parts", []))
    return {"id": f"recipe:{name}", "kind": "recipe", "title": doc.get("title", name),
            "name": doc.get("title", name), "art": list(dict.fromkeys(art or [])),
            "keys": list(dict.fromkeys(keys or [])),
            "category": doc.get("category") or "Community cuts",
            "tagline": doc.get("tagline", ""),
            "status": _status(len(doc.get("sources", {})), missing), "missing": missing,
            "detail": {"parts": len(doc.get("parts", [])), "segments": n_seg,
                       "credits": doc.get("credits", {})}}


# Series told in another order than they came out in: the TMDB ids as the story runs.
# Only ones without doubt; a series whose films jump back and forth has no one order.
STORY_ORDERS: tuple[tuple[int, ...], ...] = (
    (1893, 1894, 1895, 348350, 330459, 11, 1891, 1892, 140607, 181808, 181812),
    (87, 85, 89, 217, 335977),
    (9799, 584, 13804, 51497, 82992, 9615, 168259, 337339, 384018, 385128, 385687),
    (695721, 70160, 101299, 131631, 131634),
    (12437, 277, 834, 52520, 346672),
    (280092, 406563, 49018, 91586, 614479),
    (442249, 158015, 238636, 316727, 602223),
    (396422, 250546, 521029),
    (348, 945961, 679, 8077, 8078),
    (762441, 447332, 520763),
    (476669, 207703, 343668),
    (62211, 585),
)


def in_story_order(movies: list[Any]) -> list[Any] | None:
    """These films as their story runs, or None when that is the order they are in already,
    or when FansCut doesn't know it for every one of them."""
    for told in STORY_ORDERS:
        if movies and all(m.tmdb_id in told for m in movies):
            out = sorted(movies, key=lambda m: told.index(m.tmdb_id))
            return out if out != movies else None
    return None


def from_collection(name: str, movies: list[Any], lang_missing: list[str],
                    gid: str = "") -> list[dict[str, Any]]:
    """A collection of 2+ owned movies as one film. A playlist too, but only in story order:
    in the order they came out it would be the same thing twice.

    `gid` is the collection's id ("tmdb-119" when TMDB's is known, else its name)."""
    gid = gid or name
    years = sorted(m.year or 0 for m in movies)
    out = []
    missing = [{"src": t, "reason": NO_AUDIO} for t in lang_missing]
    out.append({
        "id": f"merge:{gid}", "kind": "collection_merge", "category": "Joined films",
        "name": name, "art": [art_ref(m) for m in movies],
        "keys": [m.key for m in movies], "tmdb_ids": [m.tmdb_id for m in movies],
        "tagline": f"{name}, as one film",
        "title": joined_title(name),
        "status": "ready" if not missing else "partly", "missing": missing,
        "detail": {"movies": [m.title for m in movies], "years": years,
                   "template": "one film from every entry, in release order"},
    })
    if story := in_story_order(movies):
        out.append({
            "id": f"order:{gid}", "kind": "watch_order", "category": "Watch in story order",
            "name": name, "art": [art_ref(m) for m in story],
            "keys": [m.key for m in story], "tmdb_ids": [m.tmdb_id for m in story],
            "tagline": "in story order",
            "title": f"{name} — watch order playlist",
            "status": "ready", "missing": [],
            "detail": {"movies": [m.title for m in story],
                       "template": "Plex playlist in story order; nothing is rendered"},
        })
    return out


def joined_title(name: str) -> str:
    """What the cut made from a joined series is called. The idea's page finds it by this."""
    return f"{name}, as one movie"


def canon_cut(series_title: str, key: str, n_filler: int, n_episodes: int,
              files_missing: list[str], lang_missing: list[str],
              art: str | None = None) -> dict[str, Any] | None:
    """A 'canon cut' suggestion for a matched show with known filler."""
    if n_filler <= 0:
        return None
    missing = [{"src": e, "reason": "no file"} for e in files_missing]
    missing += [{"src": e, "reason": NO_AUDIO} for e in lang_missing]
    n = max(n_episodes, 1)
    return {"id": f"canon:{key}", "kind": "canon_cut", "category": "Anime",
            "name": series_title, "art": [art or key], "keys": [key],
            "tagline": "no filler",
            "title": f"{series_title} — canon cut",
            "status": _status(n, missing) if missing else "ready",
            "missing": missing,
            "detail": {"series_key": key, "filler_episodes": n_filler,
                       "episodes": n_episodes}}


# -- Discover shelves: genres and seasons ---------------------------------------------------

SEASONS = ("christmas", "halloween")
_SEASON_WORDS = {
    "christmas": re.compile(r"\b(christmas|xmas|santa|grinch|holiday|nutcracker|noel)\b", re.I),
    "halloween": re.compile(r"\b(halloween|hocus pocus|trick r treat)\b", re.I),
}


def rank_genres(lists: list[list[str]], top: int = 2) -> list[str]:
    """The genres most of the films share, main genre first on a tie."""
    score: dict[str, tuple[int, int]] = {}
    for genres in lists:
        for i, g in enumerate(genres):
            n, best = score.get(g, (0, 99))
            score[g] = (n + 1, min(best, i))
    return [g for g, _ in sorted(score.items(), key=lambda kv: (-kv[1][0], kv[1][1], kv[0]))][:top]


def season_of(texts: list[str], explicit: str | None = None) -> str | None:
    """"christmas" / "halloween" when a cut belongs to that time of year: said outright
    (a community entry's `season`), or plain in its name or its films' titles."""
    if explicit in SEASONS:
        return explicit
    blob = " ".join(t for t in texts if t)
    return next((name for name, rx in _SEASON_WORDS.items() if rx.search(blob)), None)


def season_for(name: str, titles: list[str], explicit: str | None = None) -> str | None:
    """A cut's season: said outright, in its own name, or shared by at least half its
    films (one Christmas sequel doesn't make its series a Christmas cut)."""
    own = season_of([name], explicit)
    if own or not titles:
        return own
    found = [season_of([t]) for t in titles]
    for season in SEASONS:
        if found.count(season) * 2 >= len(titles):
            return season
    return None
