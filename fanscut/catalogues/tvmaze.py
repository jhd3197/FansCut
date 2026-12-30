"""TVmaze: what a show is called, from its number at TheTVDB. Free, and it needs no key.

A cut file may leave the name of its show out, and a plain folder of shows has only names. Only
the number is sent."""

from __future__ import annotations

from typing import Any

from .http import CachedHttp

URL = "https://api.tvmaze.com/lookup/shows"
KEEP = 180 * 86400  # seconds: a show keeps its name


def _slim(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    first = str(data.get("premiered") or "")[:4]
    return {"title": str(data.get("name") or "")[:200],
            "year": int(first) if first.isdigit() else None}


def show(http: CachedHttp, tvdb: int) -> dict[str, Any]:
    """{title, year}; ClientError when TVmaze doesn't know it or doesn't answer."""
    said: dict[str, Any] = http.request("GET", URL, params={"thetvdb": tvdb}, ttl=KEEP,
                                        transform=_slim)
    return said
