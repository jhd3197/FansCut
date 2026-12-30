"""Cuts that come with FansCut, already made and checked.

Each file in `ready/` is a cut file with a line about it. Like any cut file it holds times and
fingerprints, and no video or sound. A cut has a name of its own, and says what it plays by
id: a film by its TMDB id, a show by its TVDB id. Titles stay out of these files: the
user sees the ones from their own library, or from series.json for a film they don't have."""

from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Any

from marcarr.common.errors import NotFoundError

from . import sharing

FOLDER = Path(__file__).parent / "ready"
# The shows those cuts play, by TVDB id: (title, year), for a library that has no ids.
SHOWS = {74852: ("Avatar: The Last Airbender", 2005)}


@functools.lru_cache(maxsize=1)
def known() -> dict[str, dict[str, Any]]:
    """{id: {"about", "cut"}}, by name."""
    out = {}
    for p in sorted(FOLDER.glob("*.json")):
        doc = json.loads(p.read_text("utf-8"))
        out[p.stem] = {"about": doc["about"], "cut": sharing.read(doc["cut"])}
    return out


def show(about: dict[str, Any]) -> dict[str, Any]:
    """The show a cut file is of, as a plain folder would call it. The cuts that come with
    FansCut only say its TVDB id, which a folder doesn't have."""
    title, year = SHOWS.get(about.get("tvdb_id") or 0, (about.get("title"), about.get("year")))
    return {**about, "title": title, "year": year}


def made(doc: dict[str, Any], rid: str, series: str = "") -> bool:
    """Was this virtual movie made from that one? `series`: the show it plays, in this library.
    A movie from before the cut got the id it has now is known by its show and what it plays."""
    was = doc.get("ready")
    if not was or was in known():
        return bool(was == rid)
    films = {f.get("episode") or f"M{f.get('tmdb')}" for f in doc["films"]}
    return bool(doc.get("series", "") == series
                and len(films & set(known()[rid]["cut"]["sources"])) > 1)


def cut(rid: str) -> dict[str, Any]:
    if rid not in known():
        raise NotFoundError(f"FansCut has no ready-made cut {rid!r}")
    found: dict[str, Any] = known()[rid]["cut"]
    return found
