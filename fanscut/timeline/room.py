"""Whether the disk has room for a cut, or for a show, while it is built.

The movie is there twice for a moment when it is made in pieces: they lie next to it until it
is joined out of them (render/plan.py). Pieces that are copied from the film before lie there
too, and that film goes only when the new one takes its place.
"""

from __future__ import annotations

import math
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..render import plan, reuse

FULL = "There is not enough free space. "  # what a build that is refused says first


def missing(parts: list[dict[str, Any]], folder: Path) -> str:
    """Why these parts of a dry run don't fit in the output folder. Empty when they do, and
    when nobody can tell how much is free."""
    need, free = needed(parts), free_in(folder)
    if free is None or need <= free:
        return ""
    return (f"It needs up to {_size(need, math.ceil)} on {disk_of(folder)} while it is made,"
            f" and {_size(free, math.floor)} is free.")


def needed(parts: list[dict[str, Any]]) -> int:
    """The most bytes there will be on top of what is there now. The parts are made one after
    the other, each over the file of its last build."""
    most = more = 0.0
    for p in parts:
        if p["reused"]:
            continue
        out = Path(p["output"])
        more -= _left_over(p)
        most = max(most, more + p["bytes"] * (2 if p["in_pieces"] else 1))
        more += p["bytes"] - _bytes(out)
    return round(most)


def _left_over(p: dict[str, Any]) -> int:
    """What a build that was killed left behind: the next one starts by deleting it. The pieces
    of a show aren't called like its file, so its part says where they are (`pieces_dir`)."""
    out = Path(p["output"])
    left = _bytes(plan.unfinished(out))
    if p["in_pieces"]:
        pieces = Path(p.get("pieces_dir") or reuse.beside(out))
        left += sum(_bytes(f) for f in pieces.glob("*"))
    return left


def _bytes(file: Path) -> int:
    try:
        return file.stat().st_size
    except OSError:
        return 0


def _there(folder: Path) -> Path:
    """The folder, or the nearest one above it that is there already."""
    at = folder.absolute()
    while not at.exists() and at != at.parent:
        at = at.parent
    return at


def free_in(folder: Path) -> int | None:
    """Free bytes on the folder's disk; None when it doesn't say. Some network drives say
    that they have no size at all, which is no answer either."""
    try:
        disk = shutil.disk_usage(_there(folder))
    except OSError:
        return None
    return disk.free if disk.total else None


def disk_of(folder: Path) -> str:
    """What people call the folder's disk: its letter, or where it is mounted."""
    try:
        at = _there(folder).resolve()
    except OSError:
        at = folder.absolute()
    if at.drive:
        return at.drive
    while not os.path.ismount(at) and at != at.parent:
        at = at.parent
    return str(at) if at != at.parent else f"the disk of {folder}"


def _size(n: float, whole: Callable[[float], int]) -> str:
    """"88 GB". What is needed is rounded up and what is free down, so that a build that
    doesn't fit never seems to."""
    per, unit = (1e9, "GB") if n >= 1e9 else (1e6, "MB")
    v = n / per
    return f"{whole(v) if v >= 10 else whole(round(v * 10, 3)) / 10:g} {unit}"
