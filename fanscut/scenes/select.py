"""Pick tagged moments and merge them into timeline segments.

Used by ``POST /api/scenes/to-timeline`` and themed templates such as
winter-edition. Each Marcarr tag is its own row, so overlapping christmas
and snow on the same film become one segment whose tags are the union.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from . import store as st


def _norm_tags(values: Iterable[str] | str | None) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    out: list[str] = []
    seen: set[str] = set()
    for v in values:
        if not str(v or "").strip():
            continue
        t = st.norm_tag(str(v))
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _norm_found(values: Iterable[str] | str | None) -> list[str] | None:
    """None means no filter; a list is the allowed ``found_by`` values."""
    if values is None:
        return None
    if isinstance(values, str):
        values = [values]
    out: list[str] = []
    seen: set[str] = set()
    for v in values:
        t = str(v or "").strip()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def tag_filter(
    tag: str | None,
    tags_any: Iterable[str] | None,
    tags_all: Iterable[str] | None,
) -> tuple[list[str], list[str]]:
    """Resolve the legacy single ``tag`` against ``tags_any`` / ``tags_all``."""
    any_ = _norm_tags(tags_any)
    all_ = _norm_tags(tags_all)
    t = (tag or "").strip()
    if t:
        t = st.norm_tag(t)
        if not any_ and not all_:
            any_ = [t]
        elif t not in any_ and t not in all_:
            any_.append(t)
    return any_, all_


def describe_tags(tags_any: Sequence[str], tags_all: Sequence[str]) -> str:
    if tags_all and tags_any:
        return f"{' and '.join(tags_all)} and any of {', '.join(tags_any)}"
    if tags_all:
        return " and ".join(tags_all)
    if tags_any:
        return " or ".join(tags_any)
    return "tagged"


def _overlap_or_touch(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return a["end"] >= b["start"] and b["end"] >= a["start"]


def cluster_rows(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group overlapping or touching moments of the same film."""
    by: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by.setdefault(str(r.get("film_key") or ""), []).append(r)
    clusters: list[list[dict[str, Any]]] = []
    for group in by.values():
        pending = sorted(group, key=lambda r: (r["start"], r["end"]))
        while pending:
            cluster = [pending.pop(0)]
            changed = True
            while changed:
                changed = False
                rest: list[dict[str, Any]] = []
                for r in pending:
                    if any(_overlap_or_touch(c, r) for c in cluster):
                        cluster.append(r)
                        changed = True
                    else:
                        rest.append(r)
                pending = rest
            clusters.append(sorted(cluster, key=lambda r: (r["start"], r["end"])))
    return clusters


def cluster_to_segment(cluster: list[dict[str, Any]]) -> dict[str, Any]:
    tags: list[str] = []
    seen: set[str] = set()
    for r in cluster:
        for t in r.get("tags") or []:
            if t and t not in seen:
                seen.add(t)
                tags.append(t)
    found: list[str] = []
    fseen: set[str] = set()
    for r in cluster:
        fb = r.get("found_by") or ""
        if fb and fb not in fseen:
            fseen.add(fb)
            found.append(fb)
    summaries = [str(r.get("summary") or "").strip() for r in cluster]
    summaries = [s for s in summaries if s]
    return {
        "film_key": cluster[0].get("film_key") or "",
        "tmdb_id": cluster[0].get("tmdb_id"),
        "start": min(r["start"] for r in cluster),
        "end": max(r["end"] for r in cluster),
        "tags": tags,
        "found_by": found,
        "summary": summaries[0] if summaries else "",
        "ids": [r["id"] for r in cluster if r.get("id")],
        "status": cluster[0].get("status") or "",
    }


def select_moments(
    rows: list[dict[str, Any]],
    *,
    tags_any: Sequence[str] | None = None,
    tags_all: Sequence[str] | None = None,
    found_by: Sequence[str] | str | None = None,
    min_segment: float | None = None,
    max_segment: float | None = None,
    status: str | None = "accepted",
) -> list[dict[str, Any]]:
    """Filter tagged moments and merge overlaps on the same film.

    ``status`` of ``"accepted"`` (the default) keeps only accepted rows;
    ``"all"`` or ``None`` keeps every status. ``found_by`` of ``None`` applies
    no provenance filter. Length limits run after the merge.
    """
    any_ = list(tags_any or [])
    all_ = list(tags_all or [])
    found = _norm_found(found_by)
    allowed = set(found) if found is not None else None
    st_filter = None if not status or status == "all" else status

    def keep_row(r: dict[str, Any]) -> bool:
        if st_filter and (r.get("status") or "") != st_filter:
            return False
        if allowed is None:
            return True
        return (r.get("found_by") or "") in allowed

    segments = []
    for cluster in cluster_rows([r for r in rows if keep_row(r)]):
        seg = cluster_to_segment(cluster)
        tags = set(seg["tags"])
        if any_ and not any(t in tags for t in any_):
            continue
        if all_ and not all(t in tags for t in all_):
            continue
        dur = seg["end"] - seg["start"]
        if min_segment is not None and dur < min_segment:
            continue
        if max_segment is not None and dur > max_segment:
            continue
        segments.append(seg)
    return segments


def order_segments(
    segments: list[dict[str, Any]], film_order: Sequence[str]
) -> list[dict[str, Any]]:
    """Order by the given film list, then start time in the source."""
    rank = {k: i for i, k in enumerate(film_order)}
    return sorted(
        segments, key=lambda s: (rank.get(s["film_key"], 10**6), s["start"], s["end"])
    )
