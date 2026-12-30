"""Categories: lists of films that belong together, kept in Plex and Jellyfin
(fanscut/categories)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse
from marcarr.common.errors import NotFoundError
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import MAX_COVER, CoreDep, body_of

router = APIRouter(prefix="/api", tags=["categories"])


class CategoryBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    movies: list[str] = Field(default_factory=list, max_length=2000)  # library keys


class CategoryChange(BaseModel):
    name: str | None = Field(default=None, max_length=120)  # "" = a list's own name again
    plex: bool | None = None
    jellyfin: bool | None = None
    home: bool | None = None  # show its row on the Plex home page
    add: list[str] | None = Field(default=None, max_length=2000)  # library keys
    drop: list[str] | None = Field(default=None, max_length=2000)


@router.get("/categories")
def list_categories(core: CoreDep) -> dict[str, Any]:
    """Every category, how many of its films are in the library and where it is kept."""
    return core.categories.view()


@router.post("/categories", status_code=201)
def create_category(core: CoreDep, body: CategoryBody) -> dict[str, Any]:
    """Make one of your own, from films in the library."""
    return core.categories.create(body.name, body.movies)


@router.post("/categories/sync", status_code=202)
def sync_categories(core: CoreDep) -> dict[str, Any]:
    """Bring the collections in Plex and Jellyfin up to date now (also done every night)."""
    return core.categories.submit()


@router.get("/categories/{cid}")
def get_category(core: CoreDep, cid: str) -> dict[str, Any]:
    """Its films in the library, and where it is kept."""
    return core.categories.one(cid)


@router.put("/categories/{cid}")
def change_category(core: CoreDep, cid: str, body: CategoryChange) -> dict[str, Any]:
    """Rename it, switch it on or off, add films or take them out."""
    return core.categories.change(cid, body.model_dump(exclude_unset=True))


@router.delete("/categories/{cid}")
def delete_category(core: CoreDep, cid: str) -> dict[str, bool]:
    """Delete one you made, with its collections in Plex and Jellyfin. The films stay."""
    core.categories.delete(cid)
    return {"ok": True}


@router.get("/categories/{cid}/cover")
def category_cover(core: CoreDep, cid: str, v: str = Query(default="", max_length=40)
                   ) -> FileResponse:
    """Its poster: yours, or a collage of its films' posters. `v` is its `cover_v`."""
    path = core.categories.cover(cid, v)
    if path is None:
        raise NotFoundError("it has no films to make a poster from")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.put("/categories/{cid}/cover")
async def use_category_cover(core: CoreDep, request: Request, cid: str) -> dict[str, Any]:
    """Use a picture as its poster: the body is a JPEG, PNG or WebP."""
    return await run_in_threadpool(core.categories.use_cover, cid,
                                   await body_of(request, MAX_COVER))


@router.delete("/categories/{cid}/cover")
def drop_category_cover(core: CoreDep, cid: str) -> dict[str, Any]:
    """Go back to the collage."""
    return core.categories.drop_cover(cid)
