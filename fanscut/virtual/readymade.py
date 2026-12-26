"""Cuts that come with FansCut: well-known films and shows, already cut and checked.

Each file in `ready/` is a cut file with a line about it. Like any cut file it holds times,
names and fingerprints, and no video or sound."""

from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Any

from marcarr.common.errors import NotFoundError

from . import sharing

FOLDER = Path(__file__).parent / "ready"


@functools.lru_cache(maxsize=1)
def known() -> dict[str, dict[str, Any]]:
    """{id: {"about", "cut"}}, by name."""
    out = {}
    for p in sorted(FOLDER.glob("*.json")):
        doc = json.loads(p.read_text("utf-8"))
        out[p.stem] = {"about": doc["about"], "cut": sharing.read(doc["cut"])}
    return out


def cut(rid: str) -> dict[str, Any]:
    if rid not in known():
        raise NotFoundError(f"FansCut has no ready-made cut {rid!r}")
    found: dict[str, Any] = known()[rid]["cut"]
    return found
