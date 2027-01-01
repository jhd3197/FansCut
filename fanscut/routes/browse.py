"""Read models for the UI: movies, collections, details, my cuts."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import browse, tvcollection
from ..oneclick import OneClick
from ..security import rate_limit
from ..timeline.recipe import EXTRA_RE
from . import CoreDep, paginate

router = APIRouter(prefix="/api", tags=["browse"])


def get_one_click(request: Request) -> OneClick:
    one: OneClick = request.app.state.one_click
    return one


OneClickDep = Annotated[OneClick, Depends(get_one_click)]


@router.get("/library/movies")
def list_movies(core: CoreDep, skip: int | None = None,
                take: int | None = None) -> dict[str, Any]:
    out = browse.movies(core)
    if take is not None and isinstance(out.get("movies"), list):
        out["movies"], info = paginate(out["movies"], skip, take)
        out["page_info"] = info
    return out


@router.get("/library/movies/{key:path}")
def get_movie(core: CoreDep, key: str) -> dict[str, Any]:
    """Probe details, health findings, cuts using it, collection siblings."""
    return browse.movie(core, key)


@router.get("/library/collections")
def list_collections(core: CoreDep) -> dict[str, Any]:
    return browse.collections(core)


@router.get("/library/collections/{name}")
def get_collection(core: CoreDep, name: str) -> dict[str, Any]:
    return browse.collection(core, name)


@router.get("/library/check/last")
def last_check(core: CoreDep) -> dict[str, Any]:
    """The last whole-library check, without running a new one."""
    return core.last_check() or {"summary": None, "findings": [], "renames": [], "files": []}


@router.get("/series/{key}/episodes/{episode_id}/info")
def episode_info(core: CoreDep, key: str, episode_id: str) -> dict[str, Any]:
    return browse.episode(core, key, episode_id)


_SELECTOR = rf"^$|{EXTRA_RE.pattern}|{tvcollection.PATH_RE.pattern}"


class InstallBody(BaseModel):
    url: str = Field(max_length=300)
    ref: str | None = Field(default=None, max_length=100, pattern=r"^[A-Za-z0-9._/-]+$")
    extra: str = Field(default="", pattern=_SELECTOR)


@router.get("/catalogue")
def catalogue(core: CoreDep) -> dict[str, Any]:
    """The community index, each cut rated ready / partly / missing for this library."""
    return core.catalogue()


@router.post("/cuts/install", dependencies=[Depends(rate_limit("install", 10, 60))])
def install_cut(core: CoreDep, body: InstallBody) -> dict[str, Any]:
    """Install (or update) a cut from its GitHub repo; records the commit SHA."""
    return core.install_cut(body.url, body.ref, body.extra)


class MakeBody(BaseModel):
    url: str | None = Field(default=None, max_length=300)
    # A listed TV film or a regular extra instead of the root cut.
    extra: str = Field(default="", pattern=_SELECTOR)
    id: str | None = Field(default=None, max_length=100)
    to_plex: bool = False
    quality: Literal["best", "fast"] = "best"  # fast: 1080p, smaller


@router.get("/cuts/look", dependencies=[Depends(rate_limit("look", 30, 60))])
def look_at_cut(one: OneClickDep, url: Annotated[str, Query(max_length=300)],
                extra: Annotated[str, Query(pattern=_SELECTOR)] = ""
                ) -> dict[str, Any]:
    """A TV collection to choose from, or the source files and estimate for one cut."""
    return one.look(url, extra)


@router.get("/cuts/extras", dependencies=[Depends(rate_limit("look", 30, 60))])
def cut_extras(one: OneClickDep, url: Annotated[str, Query(max_length=300)]) -> dict[str, Any]:
    """The trailer, songs and other cuts in the repo of a cut. Adds nothing."""
    return {"extras": one.extras(url)}


@router.post("/cuts/make", status_code=202, dependencies=[Depends(rate_limit("install", 10, 60))])
def make_cut(one: OneClickDep, body: MakeBody) -> dict[str, Any]:
    """One button: add the cut when it isn't there yet, then make the movie."""
    return one.make(body.url, body.id, body.to_plex, body.quality, body.extra)


CutId = Annotated[str, Query(max_length=100)]
CutUrl = Annotated[str, Query(max_length=300)]
CutExtra = Annotated[str, Query(pattern=_SELECTOR)]


@router.get("/cuts/preview", dependencies=[Depends(rate_limit("look", 30, 60))])
def cut_preview(one: OneClickDep, id: CutId = "", url: CutUrl = "",
                extra: CutExtra = "") -> dict[str, Any]:
    """What to play to watch a cut: one in My cuts, or one on GitHub that isn't added yet."""
    return one.previews.pieces(id, url, extra)


@router.get("/cuts/preview/clip", dependencies=[Depends(rate_limit("cut-clip", 120, 60))])
def cut_preview_clip(one: OneClickDep, id: CutId = "", url: CutUrl = "", extra: CutExtra = "",
                     src: Annotated[str, Query(max_length=100)] = "",
                     start: float = Query(ge=0), end: float = Query(gt=0)) -> FileResponse:
    """One piece of /cuts/preview as an MP4, a minute at most."""
    return FileResponse(one.previews.clip(id, url, src, start, end, extra), media_type="video/mp4")


@router.get("/cuts/preview/still", dependencies=[Depends(rate_limit("look", 30, 60))])
def cut_preview_still(one: OneClickDep, id: CutId = "", url: CutUrl = "",
                      extra: CutExtra = "") -> FileResponse:
    """A good picture of the cut, for the player before it plays."""
    return FileResponse(one.previews.still(id, url, extra), media_type="image/jpeg",
                        headers={"Cache-Control": "no-cache"})


class MakeExtrasBody(BaseModel):
    url: str = Field(max_length=300)
    to_plex: bool = False


@router.post("/cuts/extras", status_code=202, dependencies=[Depends(rate_limit("install", 10, 60))])
def make_extras(one: OneClickDep, body: MakeExtrasBody) -> dict[str, Any]:
    """Make all the other cuts in the repo of a cut that aren't made yet, but no long movie."""
    return one.make_extras(body.url, body.to_plex)


@router.get("/cuts/{tid}/films")
def cut_films(one: OneClickDep, tid: str) -> dict[str, Any]:
    """What a cut in My cuts takes from each film."""
    return one.of(tid)


@router.get("/cuts/updates")
def cut_updates(core: CoreDep) -> dict[str, Any]:
    return core.cut_updates()


@router.post("/cuts/{tid}/update")
def update_cut(core: CoreDep, tid: str) -> dict[str, Any]:
    return core.update_cut(tid)


class TemplateBody(BaseModel):
    title: str = Field(default="", max_length=200)
    author: str = Field(default="", max_length=100)
    movies: list[str] = Field(default_factory=list, max_length=50)
    series_key: str = Field(default="", max_length=300)
    push: dict[str, Any] | None = None  # {"name": "took", "private": true}


@router.get("/templates")
def list_templates() -> dict[str, Any]:
    from ..templates import TEMPLATES

    return {"templates": TEMPLATES}


@router.post("/templates/{tid}/preview")
def preview_template(core: CoreDep, tid: str, body: TemplateBody) -> dict[str, Any]:
    """README.md, fanscut.json and outline.md, without saving anything."""
    return core.template_preview(tid, body.model_dump())


@router.post("/templates/{tid}/create")
def create_from_template(core: CoreDep, tid: str, body: TemplateBody) -> dict[str, Any]:
    """Save the files, add the timeline, and push a private repo when asked."""
    return core.template_create(tid, body.model_dump())


@router.get("/movies/{key:path}/plex")
def movie_plex(core: CoreDep, key: str) -> dict[str, str]:
    """Movie → Play: the film's page in Plex Web on the user's server."""
    return {"url": core.movie_plex_url(key)}


@router.get("/cuts/{tid}/plex")
def cut_plex(core: CoreDep, tid: str) -> dict[str, str]:
    """My cuts → Open in Plex: the built cut, once Plex has scanned it."""
    return {"url": core.cut_plex_url(tid)}


@router.get("/cuts/{tid}/in-plex")
def cut_in_plex(core: CoreDep, tid: str) -> dict[str, Any]:
    """Where a built cut stands with Plex: in it, on its way, or what is in the way."""
    return core.built_in_plex.view(tid)


class ReplayDecision(BaseModel):
    review: str = Field(pattern="^[a-f0-9]{64}$")


@router.post("/jobs/{jid}/reviewed-plex", status_code=202)
def resume_plex(core: CoreDep, jid: str, body: ReplayDecision) -> dict[str, Any]:
    """Refresh Plex for a reviewed series render or multi-part cut."""
    core.jobs.get(jid)
    return core.worker.submit("reviewed_plex", "Refresh Plex after review",
                              {"job": jid, "review": body.review})


@router.post("/cuts/{tid}/plex", status_code=202)
def add_cut_to_plex(core: CoreDep, tid: str, body: ReplayDecision | None = None) -> dict[str, Any]:
    """Add to Plex, for a built film: into FansCut's library, whatever folder it is in."""
    core.built_in_plex.submit(tid, body.review if body else "")
    return core.built_in_plex.view(tid)


@router.get("/playlists/{pid}/plex")
def playlist_plex(core: CoreDep, pid: str) -> dict[str, str]:
    return {"url": core.playlist_plex_url(pid)}


@router.get("/cuts")
def my_cuts(core: CoreDep) -> dict[str, Any]:
    """Every timeline and every rendered file."""
    return browse.all_cuts(core)


@router.get("/cuts/made")
def made_cuts(core: CoreDep) -> dict[str, list[str]]:
    """The cuts that have a finished film, also one that was built for another cut in My cuts.
    Asked apart from the list: the first time it opens every film in the output folder."""
    return {"ids": browse.made(core)}
