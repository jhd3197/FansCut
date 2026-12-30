"""Joined movies that somebody already made and checked, from the community list.

Each is a cut file next to the list. Like any cut file it holds times and fingerprints, and no
video or sound. A cut has a name of its own, and says what it plays by id: a film by its TMDB id,
a show by its TVDB id. Titles stay out of these files: the user sees the ones from their own
library."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from marcarr.common.errors import AppError, NotFoundError

from . import sharing

log = logging.getLogger("fanscut.virtual")
Listed = list[dict[str, str]]  # community.validate_joined


class ReadyMade:
    def __init__(self, listed: Callable[[], Listed], file: Callable[[str], Any]):
        """`listed`: the joined movies of the community list. `file`: reads one of its files."""
        self._listed, self._file = listed, file
        self._had: tuple[Listed, dict[str, dict[str, Any]]] | None = None

    def known(self) -> dict[str, dict[str, Any]]:
        """{id: {"about", "cut"}}, as listed. Empty when the list was never read."""
        listed = self._listed()
        had = self._had
        if had and had[0] is listed:
            return had[1]
        out = {}
        for j in listed:
            try:
                out[j["id"]] = {"about": j["about"], "cut": sharing.read(self._file(j["file"]))}
            except (AppError, OSError, ValueError) as exc:  # the others are still offered
                log.warning("%s of the community list can't be read: %s", j["file"], exc)
        self._had = (listed, out)
        return out

    def made(self, doc: dict[str, Any], rid: str, series: str = "") -> bool:
        """Was this virtual movie made from that one? `series`: the show it plays, in this
        library. A movie from before the cut got the id it has now is known by its show and
        what it plays."""
        was, known = doc.get("ready"), self.known()
        if not was or was in known:
            return bool(was == rid)
        films = {f.get("episode") or f"M{f.get('tmdb')}" for f in doc["films"]}
        return bool(doc.get("series", "") == series
                    and len(films & set(known[rid]["cut"]["sources"])) > 1)

    def cut(self, rid: str) -> dict[str, Any]:
        known = self.known()
        if rid not in known:
            raise NotFoundError(f"The community list has no joined movie {rid!r}")
        found: dict[str, Any] = known[rid]["cut"]
        return found
