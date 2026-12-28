"""Where a cut starts or stops a scene in the middle of a line. Arrange shows this while you
edit (ui/src/lib/joins.js); here it is for those who make a cut through the API."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..scenes.text import speech

if TYPE_CHECKING:
    from ..core import Core

CLIPPED = 0.05  # seconds of a line that may be lost without anyone hearing it
AIR = 0.7  # quiet left after a line
LEAD = 0.35  # and before one
GAP = 0.1  # the shortest pause between two lines that a scene can start or stop in
REACH = 20.0  # how far away that pause may be
SHORTEST = 0.5  # what must be left of the scene


def quiet_near(lines: list[dict[str, Any]], t: float, lo: float, hi: float) -> float | None:
    """The moment between *lo* and *hi* closest to *t* when nobody talks. A long pause leaves
    some air after the line before it, a short one is split between the two lines."""
    best, talked = None, float("-inf")
    for start, end in [*sorted((x["start"], x["end"]) for x in lines), (float("inf"),) * 2]:
        wide = start - talked
        if wide >= GAP:
            first = max(lo, talked + min(AIR, wide * 2 / 3))
            last = min(hi, start - min(LEAD, wide / 3))
            at = min(max(t, first), last)
            if first <= last and abs(at - t) <= REACH and (
                    best is None or abs(at - t) < abs(best - t)):
                best = at
        talked = max(talked, end)
    return None if best is None else round(best, 3)


def broken_lines(core: Core, tid: str) -> dict[str, Any]:
    """Every scene edge that cuts a line off, with that line and where to put the edge
    instead (``quiet``): the nearest moment nobody talks."""
    cut = core.get_timeline(tid)
    doc = cut["doc"]
    films = {m.file: m for m in core.library.list_movies()[0] if m.file}
    lines: dict[str, list[dict[str, Any]]] = {}
    for src, (file, _) in core._source_files(cut["series_key"], doc).items():
        index = core.scenes._doc(films[file].key) if file in films else None
        if index and index.get("lines"):
            lines[src] = [x for x in index["lines"] if speech(x["text"])]
    edges = []
    for p, part in enumerate(doc["parts"], 1):
        segs = part["segments"]
        for n, seg in enumerate(segs, 1):
            said = lines.get(seg["src"])
            sound = seg.get("audio") or {}
            if said is None or sound.get("src") or sound.get("volume") == 0:
                continue  # not read, or its own sound isn't heard
            before, after = segs[n - 2] if n > 1 else None, segs[n] if n < len(segs) else None
            for side, near in (("start", before), ("end", after)):
                edge, other = seg.get(side), "end" if side == "start" else "start"
                if edge is None:  # the film's own start or end
                    continue
                if near and near["src"] == seg["src"] and near.get(other) == edge:
                    continue  # it goes on in the next scene
                # the scene that comes in says where the sound changes: later or earlier than
                # the picture, or with the old sound fading out under it
                into = seg if side == "start" else after or {}
                shift = (into.get("l_cut") or 0) - (into.get("j_cut") or 0)
                if side == "end":
                    shift += (into.get("xfade_ms") or 0) / 1000
                t = edge + shift
                hit = next((x for x in said
                            if x["start"] < t - CLIPPED and x["end"] > t + CLIPPED), None)
                if hit:
                    lo, hi = 0.0, float("inf")
                    if side == "end":
                        lo = (seg.get("start") or 0) + SHORTEST
                    elif seg.get("end") is not None:
                        hi = seg["end"] - SHORTEST
                    quiet = quiet_near(said, t, lo + shift, hi + shift)
                    edges.append({"part": p, "segment": n, "side": side, "t": edge,
                                  "line": {k: hit[k] for k in ("start", "end", "text")},
                                  "quiet": None if quiet is None else round(quiet - shift, 3)})
    return {"broken": edges, "not_read": [s for s in doc["sources"] if s not in lines]}
