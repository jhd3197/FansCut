"""Episodes in a virtual movie: a show played as one, next to films.

A saved entry of a film has a library `key`; an episode's has its show's key and which
episode it is. `EpisodeFile` looks to the rest of the code like a film of the library."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from ..models import Episode


@dataclass(frozen=True)
class EpisodeFile:
    """A file with one episode, or several that come one after the other."""

    key: str  # the show's
    episode: str  # "S01E02"; the first one's when the file has several
    season: int
    title: str  # "S01E02 · The Long Pier"
    file: str | None = None
    duration: float | None = None
    year: int | None = None
    tmdb_id: int | None = None


def ident(film: dict[str, Any]) -> str:
    """What names an entry of a virtual movie: a film's key, or a show's and the episode."""
    return f"{film['key']}#{film['episode']}" if film.get("episode") else str(film["key"])


def files_of(key: str, episodes: Iterable[Episode]) -> list[EpisodeFile]:
    """A show's episodes in order, one per file: two in one file can only play together."""
    groups: dict[str, list[Episode]] = {}
    for e in episodes:
        groups.setdefault(e.file or e.id, []).append(e)
    out = []
    for eps in groups.values():
        first, last = eps[0], eps[-1]
        name = first.id if first is last else f"{first.id}–E{last.number:02d}"
        about = " / ".join(dict.fromkeys(e.title for e in eps if e.title))
        out.append(EpisodeFile(key, first.id, first.season, f"{name} · {about}" if about else name,
                               first.file, first.duration))
    return out
