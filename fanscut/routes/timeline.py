"""Timeline recipes: import, inspect, update, delete. Sync and render live here too."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from marcarr.common.errors import AppError, NotFoundError
from pydantic import BaseModel, Field

from ..security import on_this_computer, rate_limit
from ..timeline import effectcraft, flashes
from . import CoreDep

router = APIRouter(prefix="/api", tags=["timelines"])


class PosterAIBody(BaseModel):
    stills: list[dict[str, Any]] = Field(max_length=8)  # [{src, t}] of the cut's sources
    title: bool = True  # the cut's title on the poster


@router.get("/timelines/{tid}/poster/ai")
def poster_ai_state(core: CoreDep, tid: str) -> dict[str, Any]:
    """AI poster takes, the chosen one, and the take being drawn (if any)."""
    return core.posters.state(tid)


@router.post("/timelines/{tid}/poster/ai", status_code=202)
def poster_ai_start(core: CoreDep, tid: str, body: PosterAIBody) -> dict[str, Any]:
    """Draw a new take from these stills (runs in the background, about a minute)."""
    return core.posters.start(tid, body.stills, body.title)


@router.get("/timelines/{tid}/poster/ai/{name}")
def poster_ai_take(core: CoreDep, tid: str, name: str) -> FileResponse:
    return FileResponse(core.posters.take_path(tid, name), media_type="image/png")


@router.post("/timelines/{tid}/poster/ai/{name}/keep")
def poster_ai_keep(core: CoreDep, tid: str, name: str) -> dict[str, Any]:
    """Use this take as the cut's poster (cut page, builds, Plex)."""
    return core.posters.keep(tid, name)


@router.delete("/timelines/{tid}/poster/ai/{name}")
def poster_ai_discard(core: CoreDep, tid: str, name: str) -> dict[str, Any]:
    return core.posters.discard(tid, name)


@router.get("/timelines/{tid}/poster")
def poster_file(core: CoreDep, tid: str, own: bool = False,
                w: int = Query(0, ge=0, le=2000)) -> FileResponse:
    """The poster picked for the cut, else the one it came with (`own`: only that one), else a
    scene of a trailer, song or short; 404 when it has none. `w`: a JPEG about that wide."""
    p = core.posters.own(tid) if own else core.posters.shown(tid)
    if p is None:
        raise NotFoundError("this cut has no poster")
    if w and (small := core.art.small(p, w)) != p:
        return FileResponse(small, media_type="image/jpeg",
                            headers={"Cache-Control": "no-cache"})
    kind = {".jpg": "jpeg", ".webp": "webp"}.get(p.suffix, "png")
    return FileResponse(p, media_type=f"image/{kind}", headers={"Cache-Control": "no-cache"})


class PosterImageBody(BaseModel):
    kind: Literal["frame", "title"]
    image: str = Field(max_length=16_000_000)  # base64, or a data: URL


@router.put("/timelines/{tid}/poster")
def poster_use_image(core: CoreDep, tid: str, body: PosterImageBody) -> dict[str, Any]:
    """Use a poster drawn on the cut page (a frame with the title, or the title only)."""
    import base64
    import binascii

    try:
        data = base64.b64decode(body.image.split(",", 1)[-1], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise AppError("the image is not base64") from exc
    return core.posters.use_image(tid, data, body.kind)


@router.post("/timelines/{tid}/poster/scene", dependencies=[Depends(rate_limit("scene", 30, 60))])
def poster_other_scene(core: CoreDep, tid: str) -> dict[str, Any]:
    """Another scene of the cut as its poster, picked by chance."""
    return core.posters.another(tid)


@router.delete("/timelines/{tid}/poster")
def poster_clear(core: CoreDep, tid: str) -> dict[str, Any]:
    """Stop using the picked poster (takes are kept). A cut with its own goes back to that."""
    return core.posters.clear(tid)


@router.get("/series/{key}/timelines")
def list_timelines(core: CoreDep, key: str) -> dict[str, Any]:
    return {"timelines": core.list_timelines(key)}


@router.post("/series/{key}/timelines", status_code=201)
def create_timeline(core: CoreDep, key: str, body: dict[str, Any]) -> dict[str, Any]:
    return core.create_timeline(key, body)


@router.get("/timelines/{tid}")
def get_timeline(core: CoreDep, tid: str) -> dict[str, Any]:
    return core.get_timeline(tid)


@router.put("/timelines/{tid}")
def update_timeline(core: CoreDep, tid: str, body: dict[str, Any]) -> dict[str, Any]:
    return core.update_timeline(tid, body)


@router.delete("/timelines/{tid}")
def delete_timeline(core: CoreDep, tid: str) -> dict[str, bool]:
    core.delete_timeline(tid)
    return {"ok": True}


@router.get("/timelines/{tid}/export")
def export_timeline(core: CoreDep, tid: str,
                    anchors: str = Query("both", pattern="^(both|audio|video|none)$")
                    ) -> dict[str, Any]:
    """The recipe with cut-point anchors computed from the author's files."""
    kinds = {"both": ("a", "v"), "audio": ("a",), "video": ("v",), "none": ()}[anchors]
    if not kinds:
        return core.get_timeline(tid)["doc"]
    return core.export_timeline(tid, kinds)


@router.get("/timelines/{tid}/editor")
def timeline_for_editor(core: CoreDep, tid: str) -> dict[str, Any]:
    """The cut as FCPXML, for EffectCraft, DaVinci Resolve or Final Cut Pro. It names the
    user's own files, so it is not for sharing. `left_out`: what of the cut the file can't hold."""
    return core.timeline_for_editor(tid)


class ScenesBody(BaseModel):
    first: int = Field(1, ge=1)  # counted from 1, over all parts
    last: int = Field(ge=1)


def _at_home(request: Request) -> None:
    """EffectCraft opens on the screen of the computer FansCut runs on."""
    if not on_this_computer(request):
        raise AppError("EffectCraft opens on the computer FansCut runs on. Open FansCut there, "
                       "at localhost")


@router.get("/effectcraft")
def effectcraft_there(core: CoreDep, request: Request) -> dict[str, bool]:
    """Whether a cut can open in EffectCraft: it is installed, and this is that computer."""
    return {"ready": on_this_computer(request) and effectcraft.found(core.cfg) is not None}


@router.get("/timelines/{tid}/effectcraft")
def effectcraft_view(core: CoreDep, tid: str) -> dict[str, Any]:
    """The cut's scenes with their size, and the projects made of them."""
    return core.in_effectcraft.view(tid)


@router.post("/timelines/{tid}/effectcraft", status_code=202,
             dependencies=[Depends(_at_home), Depends(rate_limit("effectcraft", 10, 60))])
def effectcraft_make(core: CoreDep, tid: str, body: ScenesBody) -> dict[str, Any]:
    """A job: cuts the scenes out, makes a project of them and opens it."""
    return core.in_effectcraft.submit(tid, body.first, body.last)


@router.post("/timelines/{tid}/effectcraft/{n}/open",
             dependencies=[Depends(_at_home), Depends(rate_limit("effectcraft", 10, 60))])
def effectcraft_open(core: CoreDep, tid: str, n: int) -> dict[str, bool]:
    core.in_effectcraft.open(tid, n)
    return {"ok": True}


@router.delete("/timelines/{tid}/effectcraft/{n}")
def effectcraft_delete(core: CoreDep, tid: str, n: int) -> dict[str, bool]:
    """Deletes the project with its scenes, and what was done to it."""
    core.in_effectcraft.delete(tid, n)
    return {"ok": True}


@router.post("/timelines/{tid}/sync", status_code=202)
def sync_timeline(core: CoreDep, tid: str) -> dict[str, Any]:
    return core.submit_timeline_sync(tid)


@router.get("/timelines/{tid}/sync")
def sync_report(core: CoreDep, tid: str) -> dict[str, Any]:
    report = core.timeline_sync_report(tid)
    if report is None:
        return {"synced": False}
    return {"synced": True, **report}


class TimelineRenderBody(BaseModel):
    dry_run: bool = False
    mode: Literal["auto", "copy", "encode"] = "auto"
    keep: bool | None = None
    refresh: bool = False
    variant: str | None = Field(default=None, max_length=40)
    toggles: dict[str, bool] | None = None
    collection: bool = True  # add the result to Plex's "FansCut" collection
    quality: Literal["best", "fast"] = "best"  # fast: 1080p SDR H.264, always re-encoded
    to_plex: bool = False  # Add to Plex by itself once it is built (a cut in one part)


@router.post("/timelines/{tid}/render")
def render_timeline(core: CoreDep, tid: str, body: TimelineRenderBody | None = None
                    ) -> dict[str, Any]:
    """dry_run=true returns the per-part plans; otherwise queues a render job."""
    body = body or TimelineRenderBody()
    if body.dry_run:
        return core.timeline_dry_run(tid, body.mode, body.variant, body.toggles, body.quality)
    return core.submit_timeline_render(tid, body.mode, body.keep, body.refresh,
                                       variant=body.variant, toggles=body.toggles,
                                       collection=body.collection, quality=body.quality,
                                       to_plex=body.to_plex)


class CutPointBody(BaseModel):
    part: int = Field(ge=1)
    segment: int = Field(ge=1)
    side: Literal["start", "end"]
    t: float | None = Field(default=None, ge=0, le=86_400)  # None = what sync found


@router.put("/timelines/{tid}/cut-points")
def set_cut_point(core: CoreDep, tid: str, body: CutPointBody) -> dict[str, Any]:
    """Nudge one cut point in the user's copy; the report comes back with it applied."""
    return core.set_cut_point(tid, body.part, body.segment, body.side, body.t)


@router.get("/timelines/{tid}/broken-lines")
def broken_lines(core: CoreDep, tid: str) -> dict[str, Any]:
    """The scenes that start or stop in the middle of a line, each with the nearest quiet moment."""
    from ..timeline.joins import broken_lines as find

    return find(core, tid)


@router.post("/timelines/{tid}/flashes")
def look_for_flashes(core: CoreDep, tid: str) -> dict[str, Any]:
    """Queues a look at every scene edge for a blink of something else, such as the start of the
    end credits after the picture went black. The job's `result` has them, each with `better`,
    the time to put that edge instead."""
    title = core.get_timeline(tid)["title"]
    return core.worker.submit(flashes.KIND, f"Look for flashes in {title}", {"timeline_id": tid})


@router.get("/timelines/{tid}/estimate")
def timeline_estimate(core: CoreDep, tid: str, variant: str | None = None) -> dict[str, Any]:
    """About how long a build takes on this machine, and why."""
    return core.timeline_estimate(tid, variant or None)


class OptionsBody(BaseModel):
    auto_rebuild: bool


@router.put("/timelines/{tid}/options")
def timeline_options(core: CoreDep, tid: str, body: OptionsBody) -> dict[str, Any]:
    """auto_rebuild: when an update changes the recipe, sync and rebuild (unchanged parts
    are reused from the cache)."""
    return core.set_timeline_options(tid, body.auto_rebuild)


@router.get("/timelines/{tid}/variants")
def timeline_variants(core: CoreDep, tid: str) -> dict[str, Any]:
    """Toggles (disabled ones name the film they need) and each variant's runtime."""
    return core.timeline_variants(tid)
