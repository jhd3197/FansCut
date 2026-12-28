"""The community: cuts people shared, and sharing one's own (fanscut/shares.py)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..security import rate_limit
from . import CoreDep

router = APIRouter(prefix="/api/community", tags=["community"])
Kind = Literal["virtual", "timeline"]


class ShareBody(BaseModel):
    name: str = Field(max_length=200)
    by: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=2000)
    teaser: bool | None = None  # None: as the cut says, or as it was shared before


@router.get("")
def community(core: CoreDep) -> dict[str, Any]:
    """Every shared cut with what this library has for it, and which of the user's own cuts
    to ask about."""
    return core.shares.view_all()


@router.get("/mine/{kind}/{xid}")
def share_view(core: CoreDep, kind: Kind, xid: str) -> dict[str, Any]:
    """What sharing this cut would send, and whether it is shared."""
    return core.shares.view(kind, xid)


@router.post("/mine/{kind}/{xid}", status_code=202,
             dependencies=[Depends(rate_limit("share", 10, 60))])
def share(core: CoreDep, kind: Kind, xid: str, body: ShareBody) -> dict[str, Any]:
    """Share it, or send its changes. A job reads its fingerprints first."""
    core.shares.submit(kind, xid, body.name, body.by, body.note, body.teaser)
    return core.shares.view(kind, xid)


@router.post("/mine/{kind}/{xid}/later")
def not_now(core: CoreDep, kind: Kind, xid: str) -> dict[str, bool]:
    """Don't ask about this cut again."""
    core.shares.later(kind, xid)
    return {"ok": True}


@router.get("/{cid}")
def shared_cut(core: CoreDep, cid: str) -> dict[str, Any]:
    """One shared cut, also when it is newer than the list."""
    return core.shares.view_one(cid)


@router.post("/{cid}/add", status_code=201, dependencies=[Depends(rate_limit("install", 10, 60))])
def add_shared(core: CoreDep, cid: str) -> dict[str, Any]:
    """Make a shared cut from this library's files."""
    return core.shares.add(cid)


@router.delete("/{cid}")
def take_down(core: CoreDep, cid: str) -> dict[str, bool]:
    """Take one's own cut out of the community."""
    core.shares.take_down(cid)
    return {"ok": True}
