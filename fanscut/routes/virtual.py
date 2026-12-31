"""Virtual movies: several films as one, played from their own files.

`/virtual/drive/` is a plain folder listing with the movies in it, so `rclone mount` can
show it as a drive for Plex, and players that open links can use a movie's address."""

from __future__ import annotations

import html
import json
import re
import uuid
from collections.abc import Callable, Iterator
from email.utils import formatdate
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from marcarr.common.errors import AppError, NotFoundError
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..virtual import drawings
from ..virtual.chapter_shows import active
from ..virtual.chapters import chapter
from ..virtual.service import MAX_FILMS
from . import MAX_COVER, CoreDep, body_of, save_body
from .library import FRAME_LIMIT

router = APIRouter(prefix="/api", tags=["virtual movies"])
RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")


class NewBody(BaseModel):
    title: str = Field(default="", max_length=200)  # empty: the collection's name
    movies: list[str] = Field(default_factory=list, max_length=MAX_FILMS)  # in playing order
    collection: str = Field(default="", max_length=300)  # or a whole collection, by id
    series: str = Field(default="", max_length=300)  # or a show's episodes, by its key
    seasons: list[int] | None = Field(default=None, max_length=200)  # null = all but specials
    intermission: bool | None = None  # null = between films yes, between episodes no
    copies: bool = False  # make copies that fit of the films that don't, before it is ready


class CutBody(BaseModel):
    cut: dict[str, Any] = Field(default_factory=dict)  # a cut file's content
    ready: str = Field(default="", max_length=80)  # or a ready-made one, by id
    series: str = Field(default="", max_length=300)  # the show it is of; "" = found by its name


class FilmBody(BaseModel):
    key: str = Field(max_length=300)  # an episode's is its show's
    episode: str = Field(default="", pattern=r"^(S\d{2,4}E\d{2,5})?$")  # "S01E02"; "" = a film
    # where it starts, in seconds, from the last point before that a player can start at
    start: float | None = Field(default=None, ge=0, le=86_400)
    # where its end credits start, in seconds; null = the film plays to its end
    credits: float | None = Field(default=None, gt=0, le=86_400)
    # another copy of it to play, by file name; "" = the one that fits best
    file: str = Field(default="", max_length=500)
    # how it follows the one before it; "" = an intermission where the movie has them, the
    # best join after an episode whose end is saved, or else straight on
    join: Literal["", "best", "blend", "cut", "straight", "intermission"] = ""


class CopiesBody(BaseModel):
    films: list[str] = Field(default_factory=list, max_length=MAX_FILMS)  # by id; empty = all


class SharperBody(BaseModel):
    on: bool | None = None  # make the copies that are missing, and play them once all are made
    # what is done to the picture, by id; None = as it was, or what FansCut suggests
    ways: list[str] | None = Field(default=None, max_length=8)
    detail: int = Field(default=0, ge=0, le=4320)  # lines of real detail; 0 = as it was, or found


class ChangeBody(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    films: list[FilmBody] | None = Field(default=None, max_length=MAX_FILMS)
    credits_seconds: int | None = Field(default=None, ge=0, le=600)
    intermission: bool | None = None
    style: str | None = Field(default=None, max_length=40)  # which one: "plain" or a scene
    intermission_seconds: int | None = Field(default=None, ge=3, le=120)  # of the plain one
    cover: str | None = Field(default=None, max_length=300)  # a style, "film:<key>" or "own"


@router.get("/virtual")
def list_virtual(core: CoreDep) -> dict[str, Any]:
    return {"virtual": core.virtual.rows()}


@router.post("/virtual", status_code=201)
def create_virtual(core: CoreDep, body: NewBody) -> dict[str, Any]:
    """Join films, a whole collection or a show's episodes into one movie; prepares it in
    the background."""
    return core.virtual.create(body.title, body.movies, body.collection, body.intermission,
                               body.series, body.seasons, body.copies)


@router.post("/virtual/from-cut", status_code=201)
def create_from_cut(core: CoreDep, body: CutBody) -> dict[str, Any]:
    """Make the virtual movie a cut file describes, from the files in this library. `missing`:
    what it has that this library doesn't. Where each one starts and ends is found in the
    background."""
    return core.virtual.create_from_cut(body.cut, body.series, body.ready)


@router.get("/virtual/ready")
def list_ready_made(core: CoreDep) -> dict[str, Any]:
    """The ready-made cuts that this library has films or episodes for."""
    return {"ready": core.virtual.ready_made()}


@router.get("/virtual/sets")
def list_sets(core: CoreDep) -> dict[str, Any]:
    """The film series in the library, and which can be joined."""
    return core.virtual_sets.view()


@router.post("/virtual/sets/look", status_code=202)
def look_for_sets(core: CoreDep) -> dict[str, Any]:
    """Check the sets' files in the background; only new and changed ones take time."""
    return core.virtual_sets.submit()


@router.get("/virtual/intermissions")
def list_intermissions() -> dict[str, Any]:
    """The scenes that can play between two films. They are drawn in the browser, once for
    each film that comes next."""
    return {"styles": drawings.styles(), "seconds": round(drawings.SECONDS),
            "frames": drawings.FRAMES, "fps": 24000 / 1001,
            "width": drawings.WIDTH, "height": drawings.HEIGHT}


@router.put("/virtual/intermissions/{style}")
async def keep_intermission(core: CoreDep, request: Request, style: str,
                            title: str = Query(min_length=1, max_length=300)) -> dict[str, bool]:
    """Keep a drawn scene: the body is its pictures as JPEGs, one after the other."""
    drawings.known(style)
    folder = core.virtual.drawings.folder
    folder.mkdir(parents=True, exist_ok=True)
    frames = folder / f"{uuid.uuid4().hex}.frames"
    try:
        await save_body(request, frames, drawings.MOST)
        await run_in_threadpool(core.virtual.drawings.keep, style, title, frames)
    finally:
        frames.unlink(missing_ok=True)
    return {"ok": True}


def _listing(names: list[str]) -> HTMLResponse:
    links = "".join(f'<a href="{quote(n)}">{html.escape(n)}</a><br>\n' for n in names)
    return HTMLResponse(f"<!doctype html><title>FansCut</title>\n{links}",
                        headers={"Cache-Control": "no-cache"})


def _span(header: str, size: int) -> tuple[int, int] | None:
    """[first, last] byte asked for; None = the whole file. Raises ValueError when it is
    outside the file."""
    m = RANGE.match(header.strip())
    if not m or not (m[1] or m[2]):
        return None  # no range, or one we don't do (several at once): send everything
    first = int(m[1]) if m[1] else max(0, size - int(m[2]))
    last = min(int(m[2]), size - 1) if m[1] and m[2] else size - 1
    if first > last:
        raise ValueError("range")
    return first, last


@router.get("/chapter-shows")
def chapter_shows(core: CoreDep) -> dict[str, Any]:
    """What can play as episodes and what can only play as a full volume."""
    return core.in_plex.chapter_drive.overview()


@router.post("/chapter-shows/{name}/publish")
def publish_chapters(core: CoreDep, name: str) -> dict[str, str]:
    """Publish a show registered locally by the owner."""
    from ..virtual.chapter_publish import publish

    return {"message": publish(core, name)}


@router.head("/chapter-files/{path:path}", response_model=None, include_in_schema=False)
@router.get("/chapter-files/{path:path}", response_model=None)
def chapter_file(core: CoreDep, request: Request, path: str) -> Response:
    """List only published files and serve seekable chapter ranges to the drive."""
    if not path:
        return _listing([n + "/" for n in core.in_plex.chapter_drive.available()])
    name, _, remaining = path.partition("/")
    manifest = active(core.cfg, name)
    if not manifest.is_file():
        raise NotFoundError("Unknown chapter show")
    folders = json.loads(manifest.read_bytes())
    if not remaining:
        return _listing([n + "/" for n in folders])
    season, _, filename = remaining.partition("/")
    if season not in folders:
        raise NotFoundError("Unknown season")
    if not filename:
        return _listing(list(folders[season]))
    item = folders[season].get(filename)
    if not item:
        raise NotFoundError("Unknown episode")
    stamp = manifest.stat().st_mtime
    headers = {"Last-Modified": formatdate(stamp, usegmt=True),
               "ETag": '"' + sha256(json.dumps(item).encode()).hexdigest() + '"'}
    if "file" in item:
        source = Path(item["file"])
        if not source.is_file():
            raise NotFoundError("This volume is offline")
        st = source.stat()
        if (st.st_size, st.st_mtime_ns) != (item["size"], item["modified"]):
            raise AppError("This volume changed. Check it and publish the show again.")
        clip = chapter(source, item["start"], item["end"])
        return _send(request, clip.size, clip.read, "video/x-matroska", headers)
    if "image" in item:
        if not Path(item["image"]).is_file():
            raise NotFoundError("This picture is offline")
        return FileResponse(item["image"], media_type="image/jpeg")
    data = item["xml"].encode()
    return _send(request, len(data), lambda at, n: iter([data[at:at + n]]),
                 "application/xml", headers)


@router.head("/virtual/drive/{path:path}", response_model=None, include_in_schema=False)
@router.get("/virtual/drive/{path:path}", response_model=None)
def drive(core: CoreDep, request: Request, path: str) -> Response:
    """The folder listing, a movie's folder, or the movie itself (with byte ranges)."""
    folder, _, name = path.partition("/")
    if not folder:
        return _listing([f"{n}/" for n in core.virtual.folders()])
    if not name:
        known = next((n for n in core.virtual.folders() if n == folder), None)
        if known is None:
            raise NotFoundError(f"no virtual movie called {folder!r}")
        return _listing([f"{known}.mkv", *(n for n in ("poster.jpg", "fanart.jpg")
                                           if core.virtual.drive_file(known, n))])
    if name == f"{folder}.mkv":
        try:
            layout, etag, modified = core.virtual.open(folder)
        except NotFoundError:
            raise
        except AppError as exc:
            if core.in_plex.drive.renewer.asked(folder):
                raise AppError("The file of a film in it has changed. FansCut is preparing it "
                               "again; try again in a few minutes") from exc
            raise
        return _send(request, layout.size, layout.read, "video/x-matroska",
                     {"ETag": etag, "Last-Modified": modified})
    picture = core.virtual.drive_file(folder, name)
    if picture is None:
        raise NotFoundError(f"no file called {name!r}")
    data = picture.read_bytes()
    return _send(request, len(data), lambda at, n: iter([data[at:at + n]]), "image/jpeg", {
        "ETag": f'"{picture.stem}"',
        "Last-Modified": formatdate(picture.stat().st_mtime, usegmt=True)})


def _send(request: Request, size: int, read: Callable[[int, int], Iterator[bytes]], kind: str,
          about: dict[str, str]) -> Response:
    """A file, or the part of it that was asked for."""
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-cache", **about}
    try:
        span = _span(request.headers.get("range", ""), size)
    except ValueError:
        return Response(status_code=416, headers=headers | {"Content-Range": f"bytes */{size}"})
    first, last = span or (0, size - 1)
    headers["Content-Length"] = str(last - first + 1)
    if span:
        headers["Content-Range"] = f"bytes {first}-{last}/{size}"
    status = 206 if span else 200
    if request.method == "HEAD":
        return Response(status_code=status, headers=headers, media_type=kind)
    return StreamingResponse(read(first, last - first + 1), status_code=status, headers=headers,
                             media_type=kind)


@router.get("/virtual/{vid}")
def get_virtual(core: CoreDep, vid: str) -> dict[str, Any]:
    """Its films and settings, whether it can play, and why not if it can't."""
    return core.virtual.view(vid)


@router.get("/virtual/{vid}/cut", dependencies=FRAME_LIMIT)
def virtual_cut(core: CoreDep, vid: str) -> dict[str, Any]:
    """Its cut file: what plays, from where to where and how it is joined, with fingerprints
    to find the same places in other releases. No video or sound."""
    return core.virtual.cut_file(vid)


@router.get("/virtual/{vid}/cover")
def virtual_cover(core: CoreDep, vid: str, style: str = Query(default="", max_length=300)
                  ) -> FileResponse:
    """Its cover, or what it would look like in another style."""
    path = core.virtual.cover(vid, style)
    assert path is not None  # posters always have a stand-in
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


@router.put("/virtual/{vid}/cover")
async def use_virtual_cover(core: CoreDep, request: Request, vid: str) -> dict[str, Any]:
    """Use a picture as its cover: the body is a JPEG, PNG or WebP."""
    return await run_in_threadpool(core.virtual.use_cover, vid, await body_of(request, MAX_COVER))


@router.get("/virtual/{vid}/undrawn")
def undrawn_intermissions(core: CoreDep, vid: str,
                          style: str = Query(default="", max_length=40)) -> dict[str, Any]:
    """The films whose intermission in this style has not been drawn yet."""
    return {"titles": core.virtual.undrawn(vid, style)}


@router.get("/virtual/{vid}/films/{n}/frame", dependencies=FRAME_LIMIT)
def virtual_frame(core: CoreDep, vid: str, n: int, t: float = Query(ge=0)) -> FileResponse:
    """A still of its film `n` (0 = the first), from the copy that plays."""
    return FileResponse(core.virtual.frame(vid, n, t), media_type="image/jpeg")


@router.get("/virtual/{vid}/joins/{n}/preview", dependencies=FRAME_LIMIT)
def virtual_join(core: CoreDep, vid: str, n: int) -> FileResponse:
    """The seconds around where its film `n` follows the one before it, as a short MP4."""
    return FileResponse(core.virtual.preview(vid, n), media_type="video/mp4")


@router.put("/virtual/{vid}")
def change_virtual(core: CoreDep, vid: str, body: ChangeBody) -> dict[str, Any]:
    """Change what is sent; it is prepared again in the background."""
    return core.virtual.update(vid, body.model_dump(exclude_unset=True))


@router.post("/virtual/{vid}/prepare", status_code=202)
def prepare_virtual(core: CoreDep, vid: str) -> dict[str, Any]:
    """Look at the films again (one was replaced, or the last try failed)."""
    return core.virtual.submit(vid)


@router.post("/virtual/{vid}/points", status_code=202)
def find_virtual_points(core: CoreDep, vid: str) -> dict[str, Any]:
    """Look (again) for where each episode's story starts and ends, in the background. The
    result is only suggested, with each film of the movie, until it is saved there."""
    return core.virtual.submit_points(vid)


@router.post("/virtual/{vid}/copies", status_code=202)
def make_virtual_copies(core: CoreDep, vid: str, body: CopiesBody) -> dict[str, Any]:
    """Make copies of the films that don't fit the others, in the background: each film's
    `fix` says how much room one takes. Then the movie is prepared again with them."""
    return core.virtual.submit_copies(vid, body.films)


# "" among them = nothing is picked, where none at all is what is saved
Ways = Annotated[list[str] | None, Query(max_length=8)]


@router.get("/virtual/{vid}/sharper")
def get_sharper(core: CoreDep, vid: str, way: Ways = None,
                detail: int = Query(default=0, ge=0, le=4320)) -> dict[str, Any]:
    """Its better copies: how many are made, the steps there are with the ways to do each, and
    how large the copies get with the saved choice or with these ways (`way`, several times)
    and `detail`."""
    return core.virtual.sharper.view(vid, None if way is None else [*filter(None, way)], detail)


@router.put("/virtual/{vid}/sharper")
def change_sharper(core: CoreDep, vid: str, body: SharperBody) -> dict[str, Any]:
    """Make better copies of its films in the background and play them once every film has
    one, or stop that and play the films' own files. Copies that were made stay."""
    return core.virtual.sharper.change(vid, body.on, body.ways, body.detail)


@router.get("/virtual/{vid}/sharper/look", dependencies=FRAME_LIMIT)
def look_at_sharper(core: CoreDep, vid: str, way: Ways = None, film: int = Query(default=0, ge=0),
                    t: float = Query(default=0, ge=0), stage: int = Query(default=0, ge=0, le=8),
                    detail: int = Query(default=0, ge=0, le=4320)) -> FileResponse:
    """A picture of its film `film` (0 = the first) at `t` seconds: as it is with `stage` 0,
    and as it is after so many of the steps. In HDR it is a PNG."""
    path = core.virtual.sharper.look(vid, film, t, [*filter(None, way or [])], detail, stage)
    return FileResponse(path, media_type=f"image/{'png' if path.suffix == '.png' else 'jpeg'}",
                        headers={"Cache-Control": "no-cache"})


@router.post("/picture-tools/{name}")
def get_picture_tool(core: CoreDep, name: str) -> dict[str, Any]:
    """Download a tool that makes pictures better from where its makers keep it. Only the very
    file FansCut was tested with is used."""
    return core.virtual.sharper.get_tool(name)


@router.delete("/virtual/{vid}/sharper")
def delete_sharper(core: CoreDep, vid: str) -> dict[str, Any]:
    """Delete the better copies of its films that no virtual movie uses."""
    return core.virtual.sharper.tidy(vid)


@router.delete("/virtual/{vid}")
def delete_virtual(core: CoreDep, vid: str) -> dict[str, bool]:
    """Forget the virtual movie. The films are not touched."""
    core.virtual.delete(vid)
    core.in_plex.forget(vid)
    return {"ok": True}
