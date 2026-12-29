"""Cut plan, render (dry run or job), and recipes."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import CoreDep

router = APIRouter(prefix="/api", tags=["cut"])


class CutBody(BaseModel):
    seasons: list[int] | None = None
    options: dict[str, Any] | None = Field(default=None, description="cut settings for this run")


class RenderBody(CutBody):
    dry_run: bool = False
    mode: Literal["auto", "copy", "encode"] = "auto"
    keep: bool | None = Field(default=None,
                              description="keep forever (default: render.keep config); "
                                          "false = auto-delete after render.ephemeral_days")
    refresh: bool = Field(default=False, description="re-render even if the cache has this cut")


@router.post("/series/{key}/cut")
def make_cut(core: CoreDep, key: str, body: CutBody | None = None) -> dict[str, Any]:
    body = body or CutBody()
    cut, _ = core.build_cut(key, body.seasons, body.options)
    return cut.to_dict()


@router.post("/series/{key}/render")
def render(core: CoreDep, key: str, body: RenderBody | None = None) -> dict[str, Any]:
    """dry_run=true returns the cut, the ffmpeg plan and whether it fits on the disk (`no_room`
    says why it doesn't); otherwise queues a render job."""
    body = body or RenderBody()
    if body.dry_run:
        return core.dry_run(key, body.seasons, body.options, body.mode, body.refresh)
    return core.submit_render(key, body.seasons, body.options, body.mode, body.keep, body.refresh)


@router.get("/series/{key}/recipe")
def export_recipe(core: CoreDep, key: str) -> dict[str, Any]:
    return core.export_recipe(key)


@router.post("/series/{key}/recipe")
def import_recipe(core: CoreDep, key: str, body: dict[str, Any]) -> dict[str, Any]:
    return core.import_recipe(key, body)


class AIRecipeBody(BaseModel):
    notes: str = Field(min_length=1)
    apply: bool = False


@router.post("/series/{key}/recipe/ai")
def ai_recipe(core: CoreDep, key: str, body: AIRecipeBody) -> dict[str, Any]:
    """Community cut notes -> recipe via the configured LLM; apply=true imports it."""
    return core.ai_recipe(key, body.notes, body.apply)


@router.post("/series/{key}/timeline/outline")
def ai_outline(core: CoreDep, key: str, body: AIRecipeBody) -> dict[str, Any]:
    """Chronology notes -> scene outline for the timeline editor (never applied)."""
    return core.ai_outline(key, body.notes)
