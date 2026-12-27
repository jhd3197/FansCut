"""Add to Plex, and the drive it needs (fanscut/virtual/plex.py and drive.py)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import CoreDep

router = APIRouter(prefix="/api", tags=["virtual movies"])


class PlexBody(BaseModel):
    # with Plex on another computer: the folder it sees the drive as; "" = as last time
    folder: str = Field(default="", max_length=500)


@router.get("/virtual/plex")
def plex_status(core: CoreDep) -> dict[str, Any]:
    """What Add to Plex needs, whether the drive is on, and how far the movies are."""
    return {**core.in_plex.status(), "movies": core.in_plex.asked()}


@router.post("/virtual/plex", status_code=202)
def add_all_to_plex(core: CoreDep, body: PlexBody) -> dict[str, Any]:
    """Make every ready-made movie the library has all of, and add each to Plex."""
    return core.in_plex.submit_ready(body.folder)


@router.delete("/virtual/plex/drive")
def drive_off(core: CoreDep) -> dict[str, Any]:
    """Turn the drive off. The movies stay in Plex but don't play until it is on again."""
    core.in_plex.drive.off()
    return core.in_plex.status()


@router.get("/virtual/{vid}/plex")
def in_plex(core: CoreDep, vid: str) -> dict[str, Any]:
    """Whether this movie is in Plex, and what is still needed."""
    return core.in_plex.view(vid)


@router.post("/virtual/{vid}/plex", status_code=202)
def add_to_plex(core: CoreDep, vid: str, body: PlexBody) -> dict[str, Any]:
    """Add it to Plex, or show Plex the newest version."""
    core.in_plex.submit(vid, body.folder)
    return core.in_plex.view(vid)
