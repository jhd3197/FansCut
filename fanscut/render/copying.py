"""Scenes that are copied out of a film as they are, without encoding them again.

A copy has to start at a keyframe. Told to start anywhere else, ffmpeg starts at the one
before, and lays the seconds in between over the end of the previous scene, with the pictures
out of order. So a scene starts at a keyframe here, a moment late or a few seconds early. It
also stops a few pictures early, because a film doesn't store its pictures in the order it
shows them, and the last ones would land in the next scene.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from fractions import Fraction

from ..models import Segment
from . import ffmpeg
from .plan import EDGE, RenderPlan, chapter_file, chapters_for, concat_quote
from .reuse import INTO

LATE = 0.5  # how late a scene may start: `cut.pad` leaves this much around what is taken out
AT_ONCE = 8  # films looked at together


@dataclass
class Landing:
    """What a film says about copying from it."""

    keys: list[float]  # the keyframe to start at, for each time that was asked
    behind: float  # seconds a picture can come late in the file
    duration: float


def look(probe: str, file: str, times: list[float]) -> Landing:
    """The keyframe that copying from each of these times starts at."""
    out = json.loads(ffmpeg.run_capture([
        probe, "-v", "error", "-select_streams", "v:0",
        "-read_intervals", ",".join(f"{t:.3f}%+#1" for t in times), "-show_entries",
        "packet=pts_time,flags:stream=has_b_frames,avg_frame_rate:format=duration",
        "-of", "json", file]))
    keys = [float(p["pts_time"]) for p in out["packets"]]
    if len(keys) != len(times) or any("K" not in p["flags"] for p in out["packets"]):
        raise ValueError(f"{file} doesn't say where its keyframes are")
    video = out["streams"][0]
    fps = Fraction(video["avg_frame_rate"])
    return Landing(keys, float((video["has_b_frames"] + 0.5) / fps),
                   float(out["format"]["duration"]))


def settle(plan: RenderPlan) -> None:
    """Move the scenes of a plan that copies to where they can start. Films that don't say
    where that is are copied from the times as they are."""
    if plan.settled or not plan.scenes:
        return
    plan.settled = True
    asked: dict[str, list[float]] = {}
    for s in plan.scenes:
        times = asked.setdefault(s.file, [])
        if s.start > 0:
            times.append(_latest(s))

    def landing(file: str) -> Landing | None:
        try:
            return look(plan.probe_binary, file, sorted(asked[file]))
        except (ffmpeg.FFmpegError, ArithmeticError, KeyError, IndexError, TypeError, ValueError):
            return None

    with ThreadPoolExecutor(AT_ONCE) as pool:
        found = dict(zip(asked, pool.map(landing, asked), strict=True))
    starts = {(f, t): k for f, there in found.items() if there
              for t, k in zip(sorted(asked[f]), there.keys, strict=True)}

    scenes: list[Segment] = []
    end = 0.0  # where the scene before was meant to end
    for s in plan.scenes:
        start = starts.get((s.file, _latest(s)), s.start) if s.start > 0 else s.start
        before = scenes[-1] if scenes else None
        if before and before.file == s.file and start <= end <= s.start:
            scenes[-1] = replace(before, end=s.end)  # too little is taken out to do without it
        else:
            scenes.append(replace(s, start=start))
        end = s.end
    plan.scenes = scenes
    plan.chapters = chapters_for(scenes, plan.titles)
    plan.total_seconds = sum(s.duration for s in scenes)
    plan.files["chapters.ffmeta"] = chapter_file(plan.chapters, plan.comment)
    plan.files["concat.txt"] = "".join(_entry(s, found[s.file]) for s in scenes)


def _latest(s: Segment) -> float:
    """The keyframe before this one is where the scene starts."""
    return s.start + min(LATE, s.duration / 2)


def _entry(s: Segment, film: Landing | None) -> str:
    lines = [f"file {concat_quote(s.file)}"]
    if film is None:
        lines += [f"inpoint {s.start:.3f}", f"outpoint {s.end:.3f}"]
    else:
        whole = s.end >= film.duration - EDGE
        end = min(s.end, film.duration) if whole else s.end
        lines += [f"inpoint {s.start + INTO if s.start > 0 else 0:.6f}",
                  f"outpoint {end if whole else end - film.behind:.6f}",
                  f"duration {end - s.start:.6f}"]
    return "\n".join(lines) + "\n"
