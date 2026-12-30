"""The categories FansCut knows (lists.json, made by scripts/build-categories.py)."""

from __future__ import annotations

import functools
import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

ANY_SCENE = "house"


@dataclass(frozen=True)
class Listed:
    id: str
    name: str
    scene: str  # the intermission that suits its films
    films: tuple[int, ...]  # TMDB ids, best known first


@functools.lru_cache(maxsize=1)
def known() -> dict[str, Listed]:
    rows = json.loads((Path(__file__).parent / "lists.json").read_text(encoding="utf-8"))
    return {r["id"]: Listed(r["id"], r["name"], r["style"], tuple(r["films"])) for r in rows}


def scene_for(films: Iterable[int | None]) -> str:
    """The intermission for films played together: of the category most of them are in, and
    of the smallest such category, which says the most about them."""
    ids = {f for f in films if f}
    best = max(known().values(), key=lambda c: (len(ids & set(c.films)), -len(c.films)))
    return best.scene if len(ids & set(best.films)) * 2 > len(ids) else ANY_SCENE
