from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, Request, Response
from marcarr.common.errors import AppError

from ..core import Core


def get_core(request: Request) -> Core:
    core: Core = request.app.state.core
    return core


CoreDep = Annotated[Core, Depends(get_core)]


MAX_COVER = 25_000_000  # bytes of a picture that is sent in


async def save_body(request: Request, path: Path, most: int) -> None:
    """Write what was sent to a file, up to `most` bytes."""
    size = 0
    with open(path, "wb") as f:
        async for chunk in request.stream():
            size += len(chunk)
            if size > most:
                raise AppError(f"that is more than {most // 1_000_000} MB")
            f.write(chunk)


async def body_of(request: Request, most: int) -> bytes:
    """What was sent, up to `most` bytes."""
    out = bytearray()
    async for chunk in request.stream():
        out += chunk
        if len(out) > most:
            raise AppError(f"that is more than {most // 1_000_000} MB")
    return bytes(out)


def deprecate(sunset: str, link: str = "") -> Any:
    """A route dependency marking it deprecated (RFC 8594): Deprecation: true,
    Sunset: <HTTP date>, and a Link to its replacement."""
    def dep(response: Response) -> None:
        response.headers["Deprecation"] = "true"
        response.headers["Sunset"] = sunset
        if link:
            response.headers["Link"] = f'<{link}>; rel="successor-version"'
    return Depends(dep)


def paginate(items: list[Any], skip: int | None, take: int | None) -> tuple[list[Any],
                                                                         dict[str, int] | None]:
    """(the page, page_info), or (all items, None) when no paging was asked for.

    Lists stay whole by default, so existing callers are unaffected; ?take= turns
    paging on and the response gains a page_info {skip, take, results, pages}."""
    if take is None:
        return items, None
    skip = max(0, skip or 0)
    take = max(1, min(take, 1000))
    return items[skip:skip + take], {"skip": skip, "take": take, "results": len(items),
                                     "pages": -(-len(items) // take)}
