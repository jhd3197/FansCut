"""Remote->local path prefix mapping (the container sees different paths than Sonarr/Plex)."""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..config import PathMapping


def _norm(p: str) -> str:
    return p.replace("\\", "/")


def map_path(path: str, mappings: Iterable[PathMapping]) -> str:
    """Swap the longest matching remote prefix for its local one; no match = unchanged."""
    norm = _norm(path)
    best: PathMapping | None = None
    for m in mappings:
        remote = _norm(m.remote).rstrip("/")
        if (norm == remote or norm.startswith(remote + "/")) and (
            best is None or len(remote) > len(_norm(best.remote).rstrip("/"))
        ):
            best = m
    if best is None:
        return path
    rest = norm[len(_norm(best.remote).rstrip("/")) :]
    return best.local.rstrip("/\\") + rest


def remote_path(path: str, mappings: Iterable[PathMapping]) -> str:
    """The other way round: a local path as Sonarr or Plex has it; no match = unchanged."""
    norm = _norm(path)
    best: PathMapping | None = None
    for m in mappings:
        local = _norm(m.local).rstrip("/")
        if local and (norm == local or norm.startswith(local + "/")) and (
                best is None or len(local) > len(_norm(best.local).rstrip("/"))):
            best = m
    if best is None:
        return path
    rest = norm[len(_norm(best.local).rstrip("/")):]
    windows = "\\" in best.remote or best.remote[1:2] == ":"
    return best.remote.rstrip("/\\") + (rest.replace("/", "\\") if windows else rest)


def tail(path: str) -> str:
    """A file by its folder and name: what stays the same between two computers."""
    return "/".join(re.split(r"[\\/]+", path)[-2:]).lower()
