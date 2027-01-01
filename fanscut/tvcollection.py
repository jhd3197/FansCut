"""A Community repo's TV edition. Read one small listing, then only the chosen timeline."""

from __future__ import annotations

import json
import re
from typing import Any

from .community_types import MAX_RECIPE, CommunityError, Repo
from .timeline import recipe

MANIFEST = recipe.TV_COLLECTION
MAX_EPISODES = 2_000
_ID = r"[A-Za-z0-9_-]{1,60}"
PATH_RE = re.compile(rf"^tv/(?:cuts|songs)/{_ID}\.cut\.json$")
_ART = re.compile(r"art/[A-Za-z0-9_-]{1,100}\.(?:jpe?g|png|webp)")


def _title(row: dict[str, Any]) -> str:
    title = row.get("title")
    if (not isinstance(title, str) or not title.strip() or len(title) > recipe.MAX_TITLE
            or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in title)):
        raise CommunityError(f"{MANIFEST}: expected a short title")
    return title.strip()


def _art(row: dict[str, Any], repo: Repo, key: str = "poster") -> str:
    if key not in row:
        return ""
    path = row[key]
    if not isinstance(path, str) or not _ART.fullmatch(path):
        raise CommunityError(f"{MANIFEST}: want {key} like art/poster.jpg")
    return f"https://raw.githubusercontent.com/{repo.slug}/HEAD/tv/{path}"


def _integer(n: Any, low: int, high: int) -> int:
    if isinstance(n, bool) or not isinstance(n, int) or not low <= n <= high:
        raise CommunityError(f"{MANIFEST}: expected a number between {low} and {high}")
    return n


def _duration(n: Any) -> float:
    if isinstance(n, bool) or not isinstance(n, int | float) or not 0 < n <= 86_400:
        raise CommunityError(f"{MANIFEST}: invalid running time")
    return float(n)


def _rows(doc: dict[str, Any], key: str, limit: int) -> list[dict[str, Any]]:
    rows = doc.get(key)
    if (not isinstance(rows, list) or not 1 <= len(rows) <= limit
            or not all(isinstance(row, dict) for row in rows)):
        raise CommunityError(f"{MANIFEST}: expected 1 to {limit} {key}")
    return rows


def read(raw: bytes, repo: Repo) -> dict[str, Any]:
    """Validate repository-relative paths before turning them into selectors or artwork URLs."""
    if len(raw) > MAX_RECIPE:
        raise CommunityError(f"{MANIFEST} is too large")
    try:
        doc = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise CommunityError(f"{MANIFEST} is not valid JSON") from exc
    if not isinstance(doc, dict) or type(doc.get("schema")) is not int or doc["schema"] != 1:
        raise CommunityError(f"{MANIFEST}: expected a schema 1 collection")
    songs_default = doc.get("songs_default", False)
    if not isinstance(songs_default, bool):
        raise CommunityError(f"{MANIFEST}: songs_default must be true or false")

    seasons: dict[int, dict[str, Any]] = {}
    for season in _rows(doc, "seasons", 100):
        n = _integer(season.get("number"), 0, 99)
        if n in seasons:
            raise CommunityError(f"{MANIFEST}: duplicate season {n}")
        seasons[n] = {"number": n, "title": _title(season), "poster": _art(season, repo)}

    episodes = []
    ids, slots = set(), set()
    for row in _rows(doc, "episodes", MAX_EPISODES):
        sid = row.get("id")
        if not isinstance(sid, str) or not re.fullmatch(_ID, sid):
            raise CommunityError(f"{MANIFEST}: invalid episode id")
        sn = _integer(row.get("season"), 0, 99)
        en = _integer(row.get("number"), 1, 999)
        code = f"S{sn:02d}E{en:02d}"
        if sn not in seasons or row.get("code", code) != code:
            raise CommunityError(f"{MANIFEST}: invalid TV slot for {sid}")
        if sid.lower() in ids or code in slots:
            raise CommunityError(f"{MANIFEST}: duplicate episode id or slot for {sid}")
        ids.add(sid.lower())
        slots.add(code)
        if row.get("recipe") != f"cuts/{sid}.cut.json":
            raise CommunityError(f"{MANIFEST}: invalid recipe path for {sid}")
        episode = {"id": sid, "season": sn, "number": en, "code": code,
                   "title": _title(row), "poster": _art(row, repo),
                   "main": _integer(row.get("main", 0), 0, MAX_EPISODES),
                   "full": _integer(row.get("full", 0), 0, MAX_EPISODES),
                   "tvdb_id": _integer(row.get("tvdb_id"), 1, 2_147_483_647),
                   "seconds": _duration(row.get("seconds")), "recipe": "tv/" + row["recipe"]}
        if "songs" in row or "song_seconds" in row:
            if row.get("songs") != f"songs/{sid}.cut.json":
                raise CommunityError(f"{MANIFEST}: invalid songs path for {sid}")
            episode.update(songs="tv/" + row["songs"],
                           song_seconds=_duration(row.get("song_seconds")))
        episodes.append(episode)
    return {"schema": 1, "title": _title(doc), "poster": _art(doc, repo),
            "background": _art(doc, repo, "background"), "songs_default": songs_default,
            "seasons": list(seasons.values()), "episodes": episodes}


def entry(collection: dict[str, Any] | None, path: str) -> dict[str, Any]:
    """An episode is selectable only if the repository lists that exact edition."""
    if collection and PATH_RE.fullmatch(path):
        for row in collection["episodes"]:
            if path in (row["recipe"], row.get("songs")):
                return row
    raise CommunityError(f"episode not listed in {MANIFEST}")
