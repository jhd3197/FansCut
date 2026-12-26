"""Where an episode's story starts and ends, for a show played as one movie.

The detected opening and credits (fingerprint/detect.py) are a good first guess, but a
recap and a title card can follow the opening, and a story is often over a few seconds
before its credits: most shows fade to one plain colour at both places. So each episode's
picture is looked at there. A plain picture can also be a scene's own fade, and starting
after that one would skip story: it only counts when other episodes of the season have one
at about the same place.

What comes out is a suggestion. Nothing is left out until the user says so."""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..render import ffmpeg

Range = tuple[float, float]

FPS, WIDTH, HEIGHT = 10, 64, 48  # enough to tell a plain picture
EDGE = 4  # of those pixels, all around: black bars and torn borders
FLAT = 3.0  # how much a plain picture's brightness may vary (0-255)
SHORTEST = 0.2  # seconds
AFTER, BEFORE = 75.0, 20.0  # how far from the opening's end and the credits' start to look
SLACK = 2.0  # the detected times can be a little off, both ways
ALIKE_START, ALIKE_STOP = 6.0, 2.0  # "about the same place"
SHARE = 0.25  # of the season's episodes that must agree, two at least
SCENE = 30.0  # longer than this before the opening, or after the credits, is story
FAR = 15.0  # a start this far from the season's usual one deserves a look


def plain_runs(binary: str, path: str, at: float, seconds: float) -> list[Range]:
    """When the picture is one plain colour within [at, at + seconds]."""
    at = max(at, 0.0)
    raw = ffmpeg.run_capture(
        [binary, "-nostdin", "-v", "error", "-ss", f"{at:.2f}", "-t", f"{seconds:.2f}", "-i", path,
         "-map", "0:v:0", "-vf", f"fps={FPS},scale={WIDTH}:{HEIGHT}:flags=area,format=gray",
         "-f", "rawvideo", "-"])
    n = len(raw) // (WIDTH * HEIGHT)
    pictures = np.frombuffer(raw, np.uint8, n * WIDTH * HEIGHT).reshape(n, HEIGHT, WIDTH)
    inside = pictures[:, EDGE:-EDGE, EDGE:-EDGE].astype(np.float32)
    out: list[Range] = []
    begun: int | None = None
    for i, plain in enumerate([*(inside.std((1, 2)) < FLAT).tolist(), False]):
        if plain and begun is None:
            begun = i
        elif not plain and begun is not None:
            if (i - begun) / FPS >= SHORTEST:
                out.append((round(at + begun / FPS, 1), round(at + i / FPS, 1)))
            begun = None
    return out


@dataclass
class Seen:
    """What is known about one episode."""

    opening: float | None = None  # where what comes before the story ends
    credits: float | None = None  # where what comes after it begins
    duration: float = math.inf
    # set by the user on the season's page: taken as they are
    opening_set: bool = False
    credits_set: bool = False
    late: bool = False  # the opening comes after a first scene
    head: list[Range] = field(default_factory=list)  # plain pictures after the opening
    tail: list[Range] = field(default_factory=list)  # and before the credits


def read_trims(trims: dict[str, dict[str, Any]], duration: float | None) -> Seen:
    """The ends of an episode, from its detected or corrected parts (core.trims)."""
    out = Seen(duration=duration or math.inf)

    def ranges(*kinds: str) -> list[tuple[float, float, bool]]:
        return [(t["start"], t["end"], t["source"] == "user") for k in kinds
                if (t := trims.get(k)) and t["start"] is not None and t["end"] is not None]

    at = 0.0
    for start, end, by_hand in sorted(ranges("recap", "intro")):
        if start - at > SCENE:  # a scene comes first: it must not be lost
            out.late = out.opening is None
            break
        at = max(at, end)
        out.opening, out.opening_set = at, out.opening_set or by_hand
    if duration:
        at = duration
        for start, end, by_hand in sorted(ranges("outro", "preview"), key=lambda r: -r[1]):
            if at - end > SCENE:
                break
            at = min(at, start)
            out.credits, out.credits_set = at, out.credits_set or by_hand
    return out


def windows(seen: Seen) -> tuple[Range | None, Range | None]:
    """(where to look for the story's start, for its end) as (at, seconds): each in its own
    half of the episode, or a short one's end would be taken for its start."""
    middle = seen.duration / 2

    def window(start: float, end: float) -> Range | None:
        return (start, round(end - start, 2)) if end > start else None

    head = None if seen.opening is None or seen.opening_set else window(
        max(seen.opening - SLACK, 0.0), min(seen.opening - SLACK + AFTER, middle))
    tail = None if seen.credits is None or seen.credits_set else window(
        max(seen.credits - BEFORE, 0.0 if math.isinf(middle) else middle),
        seen.credits + SLACK / 2)
    return head, tail


def _agreed(found: dict[str, list[float]], alike: float) -> dict[str, list[float]]:
    """The times that enough of the season's episodes share."""
    need = max(2, math.ceil(len(found) * SHARE))
    return {k: [t for t in times if sum(any(abs(t - o) <= alike for o in others)
                                        for others in found.values()) >= need]
            for k, times in found.items()}


def suggest(season: dict[str, Seen]) -> dict[str, dict[str, Any]]:
    """{episode: {start, stop, look}} in seconds, None = nothing to leave out there. `look`
    says why the user should check this one first ("" = no reason)."""
    starts = _agreed({k: [end for _, end in s.head] for k, s in season.items()
                      if s.opening is not None and not s.opening_set}, ALIKE_START)
    stops = _agreed({k: [start - s.credits for start, _ in s.tail] for k, s in season.items()
                     if s.credits is not None and not s.credits_set}, ALIKE_STOP)
    out: dict[str, dict[str, Any]] = {}
    for k, s in season.items():
        start = starts[k][-1] if starts.get(k) else s.opening
        stop = s.credits + stops[k][0] if s.credits is not None and stops.get(k) else s.credits
        out[k] = {"start": None if start is None else round(start, 2),
                  "stop": None if stop is None else round(stop, 2), "look": ""}
    known = [v["start"] for k, v in out.items() if v["start"] is not None
             and not season[k].opening_set]
    usual = statistics.median(known) if known else 0.0
    for k, v in out.items():
        s = season[k]
        if s.late:
            v["look"] = "A scene comes before its opening, so its start is left alone."
        elif v["start"] is None:
            v["look"] = "No opening found."
        elif v["stop"] is None:
            v["look"] = "No credits found."
        elif not s.opening_set and abs(v["start"] - usual) > FAR:
            v["look"] = "It starts at another point than the rest of the season."
    return out
