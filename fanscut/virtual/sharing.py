"""A virtual movie as a cut file, and back.

A cut file (timeline/recipe.py) names episodes and films, and where each one starts and ends,
with a fingerprint of the sound and picture around every cut. Someone else's FansCut finds the
same moments in their own files, whatever release they have. It holds no video."""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from marcarr.common.errors import AppError, FFmpegError

from ..config import FFmpegCfg, FingerprintCfg
from ..timeline import anchors, recipe
from ..timeline.effects import FX_KEYS
from .joins import CARD, STRAIGHT

log = logging.getLogger("fanscut.virtual")

WHOLE = 0.5  # seconds: an end this close to the file's own is no cut
SAME_LENGTH = 1.0
LOOK = "FansCut is not sure where this one starts or ends in your file."
JOBS = 4


@dataclass
class Entry:
    """A film or an episode of a virtual movie, to be written into a cut file."""

    title: str
    path: str
    length: float
    start: float | None
    end: float | None  # None = to its end
    join: str
    episode: str = ""
    tmdb: int | None = None

    @property
    def src(self) -> str:
        if not self.episode and not self.tmdb:
            raise AppError(f"{self.title} has no TMDB id, so a cut file can't name it")
        return self.episode or f"M{self.tmdb}"


def to_cut(title: str, series: dict[str, Any], entries: list[Entry]) -> dict[str, Any]:
    """The cut file, without fingerprints yet."""
    sources: dict[str, Any] = {}
    segments = []
    for i, e in enumerate(entries):
        sources[e.src] = {"duration": round(e.length, 3), "note": e.title[:recipe.MAX_NOTE]} | (
            {} if e.episode else {"kind": "movie", "tmdb": e.tmdb})
        seg: dict[str, Any] = {"src": e.src, "start": round(e.start or 0, 3),
                               "end": round(min(e.end or e.length, e.length), 3)}
        if i and e.join != STRAIGHT:
            seg["transition"] = {"type": "join", "style": e.join}
        segments.append(seg)
    return recipe.validate({"schema": recipe.SCHEMA, "kind": recipe.KIND, "title": title,
                            "series": series, "sources": sources,
                            "parts": [{"title": title, "segments": segments}]})


def cuts(cut: dict[str, Any], seg: dict[str, Any], length: float | None = None
         ) -> dict[str, float]:
    """Where this one is cut: its start, unless it plays from the beginning, and its end."""
    out: dict[str, float] = {}
    if seg["start"] > 0:
        out["start"] = seg["start"]
    whole = cut["sources"][seg["src"]].get("duration") or length
    if whole is None or seg["end"] < whole - WHOLE:
        out["end"] = seg["end"]
    return out


def add_marks(cfg: FFmpegCfg, fp: FingerprintCfg, cut: dict[str, Any], paths: list[str],
              cache: anchors.AnchorCache, tick: Callable[[float], None] | None = None
              ) -> dict[str, Any]:
    """The cut file with a fingerprint at every cut. `paths`: of its segments, in order.
    `tick`: told how far it is, from 0 to 1."""
    segments = cut["parts"][0]["segments"]
    todo = [(seg, side, t, path) for seg, path in zip(segments, paths, strict=True)
            for side, t in cuts(cut, seg).items()]

    def make(t: float, path: str) -> dict[str, str]:
        try:
            return anchors.make_anchors(cfg, path, t, fp, cache=cache)
        except FFmpegError:  # no sound: its picture alone
            return anchors.make_anchors(cfg, path, t, fp, ("v",), cache)
    with ThreadPoolExecutor(JOBS) as ex:
        made = []
        for marks in ex.map(lambda x: make(x[2], x[3]), todo):
            made.append(marks)
            if tick:
                tick(len(made) / len(todo))
    for (seg, side, _, _), marks in zip(todo, made, strict=True):
        seg.setdefault("anchors", {})[side] = marks
    return cut


def read(doc: Any) -> dict[str, Any]:
    """A cut file someone made, checked, with everything a virtual movie can't do refused."""
    cut = recipe.validate(doc)
    segments = [seg for part in cut["parts"] for seg in part["segments"]]
    if len({seg["src"] for seg in segments}) < len(segments):
        raise AppError("this cut plays an episode in pieces, which a virtual movie can't do. "
                       "Add it as a cut instead")
    for seg in segments:
        extra = [k for k in (*FX_KEYS, "when") if k in seg
                 and not (k == "transition" and seg[k]["type"] == "join")]
        if extra:
            raise AppError("this cut changes the picture or sound inside episodes, which a "
                           "virtual movie can't do. Add it as a cut instead")
    return {**cut, "parts": [{"title": cut["title"], "segments": segments}]}


def join_of(seg: dict[str, Any]) -> str:
    return str((seg.get("transition") or {}).get("style") or STRAIGHT)


def all_cards(cut: dict[str, Any]) -> bool:
    """An intermission between all of them: the movie's own setting, not one for each."""
    return all(join_of(seg) == CARD for seg in cut["parts"][0]["segments"][1:])


def find(cfg: FFmpegCfg, fp: FingerprintCfg, cut: dict[str, Any], seg: dict[str, Any],
         path: str, length: float) -> tuple[dict[str, float], bool]:
    """(where this one's cuts are in the user's file, is that sure?)."""
    wanted = cuts(cut, seg, length)
    if not wanted:
        return {}, True
    marks = seg.get("anchors") or {}

    def look(side: str, t: float) -> dict[str, Any]:
        if marks.get(side):
            try:
                return {"t": t, **anchors.find_in_file(cfg, fp, path, t, marks[side])}
            except (AppError, ValueError, OSError) as exc:  # no sound in it, or a damaged mark
                log.warning("could not look for the %s of %s: %s", side, seg["src"], exc)
        return {"t": t, "offset": None, "confidence": 0.0}
    found = [look(side, t) for side, t in wanted.items()]
    theirs = cut["sources"][seg["src"]].get("duration")
    alike = theirs is None or abs(length - theirs) <= SAME_LENGTH
    sure = all(b["offset"] is not None for b in found) or (alike and not marks)
    # A match is a tenth of a second coarse: enough to begin on the end of the shot before. So
    # each place is looked at again, for the frame. On its own, as the film can be longer or
    # shorter in between; but one that was not found moves with the other.
    sides = list(wanted)
    lost = any(b["offset"] is None for b in found)
    at: dict[str, float] = {}
    for n in [slice(None)] if lost else [slice(i, i + 1) for i in range(len(sides))]:
        rec, _ = anchors.settle(cfg, fp, path, anchors.reconcile(found[n]),
                                [marks.get(side) for side in sides[n]])
        at |= {side: b["corrected"] for side, b in zip(sides[n], rec["boundaries"], strict=True)}
    good = {side: t for side, t in at.items() if 0 < t < length}  # inside the file at all
    if good.get("start", 0) >= good.get("end", length):
        del good["end"]
    return good, sure and len(good) == len(at)


__all__ = ["LOOK", "Entry", "add_marks", "all_cards", "cuts", "find", "join_of", "read", "to_cut"]
