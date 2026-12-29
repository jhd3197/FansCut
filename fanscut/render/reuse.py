"""Build a changed cut again without encoding the parts that stayed the same.

The picture of a long cut is made in pieces (plan.py), and each piece starts with a picture
that needs no other. What a film's pieces show is remembered, so when the cut is built over
that film again, a piece with the same scenes is copied out of it: no quality is lost, and
it takes seconds. The sound is always made whole.

A copy has to prove it is the right one: a keyframe has to sit exactly where the piece
starts, and the copy has to begin with that same picture and be as long as planned. If not,
the piece is encoded, as it is without a film to copy from.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import onelook
from ..models import Segment
from . import ffmpeg
from .effects import Scenes

Span = tuple[int, int]  # (first, last) segment, that one too
VERSION = 1  # bump when the same filters start to make another picture
INTO = 0.01  # look for a piece this far after its start: less than a frame, more than rounding
NEAR = 0.003  # a film's times are rounded to milliseconds
OFF = 1.5  # frames a copied piece may end from its plan. One that follows its old neighbour,
# or a new piece, is always within it; many in another order could add up to more.


@dataclass
class Old:
    """A piece of the film that is there."""
    scenes: list[str]  # what each group of segments shows
    lengths: list[int]  # the frames of each segment
    start: int  # the film's frame it starts on


@dataclass
class Film:
    path: str
    fps: float
    pieces: list[Old]


def _identity(path: str) -> list[Any] | None:
    try:
        st = onelook.stat(path)
    except OSError:
        return None
    return [path, st.st_mtime_ns, st.st_size]


def shown(made: Scenes, segs: list[Segment], groups: list[Span], encoder: list[str]) -> list[str]:
    """What each group shows, as a hash. `made` has to be the same wherever in the cut a
    segment comes: from inputs that start at 0:00, every segment as long as on its own."""
    out = []
    known = {f: _identity(f) for f in {s.file for s in segs}}  # one look at each film, not a scene
    for first, last in groups:
        files = [known[f] for f in dict.fromkeys(s.file for s in segs[first:last + 1])]
        if None in files:  # nothing to tell a replaced file by
            out.append("")
            continue
        text = "\n".join(made.picture(first, last))
        for k in range(first, last + 1):  # numbered from its own start
            text = re.sub(rf"\[(vj?){k}\]", rf"[\1+{k - first}]", text)
        # a title is read from a work file, whose place and name say nothing
        titles = [made.files.get(f"title{k}.txt") for k in range(first, last + 1)]
        text = re.sub(r"textfile='[^']*'", "textfile", text)
        said = json.dumps([VERSION, text, titles, files, encoder])
        out.append(hashlib.sha256(said.encode()).hexdigest()[:32])
    return out


def spans(groups: list[Span], scenes: list[str], film: Film | None,
          split: Callable[[list[Span]], list[Span]]) -> list[tuple[Span, Old | None]]:
    """The cut's pieces: the ones that are in the film, and between them what `split` makes."""
    known: dict[str, list[Old]] = {}
    for old in film.pieces if film else []:
        if old.scenes and all(old.scenes):
            known.setdefault(old.scenes[0], []).append(old)
    out: list[tuple[Span, Old | None]] = []
    new: list[Span] = []

    def flush() -> None:
        out.extend((s, None) for s in split(new))
        new.clear()

    i = 0
    while i < len(groups):
        fits = [o for o in known.get(scenes[i], []) if scenes[i:i + len(o.scenes)] == o.scenes]
        if not fits:
            new.append(groups[i])
            i += 1
            continue
        old = max(fits, key=lambda o: len(o.scenes))
        flush()
        out.append(((groups[i][0], groups[i + len(old.scenes) - 1][1]), old))
        i += len(old.scenes)
    flush()
    return out


def fitted(pieces: list[tuple[Span, Old | None]], durations: list[float],
           fps: float) -> tuple[list[tuple[Span, Old | None]], dict[int, int]]:
    """The pieces again, without the copies that would end too far from the plan, and the
    frames of the segments that are copied. A new piece starts late or early by what the
    copies before it are off, and ends as planned."""
    out: list[tuple[Span, Old | None]] = []
    fixed: dict[int, int] = {}
    end, planned = 0, 0.0
    for (a, b), old in pieces:
        planned += sum(durations[a:b + 1]) * fps
        if old and abs(end + sum(old.lengths) - planned) <= OFF:
            fixed.update(enumerate(old.lengths, a))
            end += sum(old.lengths)
            out.append(((a, b), old))
        else:
            end = max(end + b + 1 - a, round(planned))
            out.append(((a, b), None))
    return out, fixed


def remember(path: str, fps: float, pieces: list[Old], by: str) -> str:
    """What to keep about a film that was just made, to copy from it later."""
    film = _identity(path)
    if not pieces or film is None:
        return ""
    return json.dumps({"by": by, "film": film[1:], "fps": fps,
                       "pieces": [[p.scenes, p.lengths, p.start] for p in pieces]})


def recall(path: str, kept: str, by: str) -> Film | None:
    """The film, if it is still the one that was made, by the same ffmpeg (`by`)."""
    film = _identity(path)
    if not kept or not by or film is None:
        return None
    d = json.loads(kept)
    if d["by"] != by or d["film"] != film[1:]:
        return None
    return Film(path, d["fps"], [Old(*p) for p in d["pieces"]])


# -- proof that a copy is the right one ------------------------------------------------
def _packets(probe: str, path: str, intervals: str) -> dict[str, Any]:
    out = ffmpeg.run_capture([probe, "-v", "error", "-select_streams", "v:0",
                              "-read_intervals", intervals, "-show_data_hash", "md5",
                              "-show_entries", "packet=pts_time,flags,data_hash:stream=nb_frames",
                              "-of", "json", path])
    found: dict[str, Any] = json.loads(out)
    return found


def starts(probe: str, path: str, times: list[float]) -> dict[float, str]:
    """The hash of the picture at each of these times, where a keyframe sits right there."""
    found: dict[float, str] = {}
    try:
        packets = _packets(probe, path, ",".join(f"{t + INTO:.6f}%+#1" for t in times))
        for p in packets["packets"]:
            for t in times:
                if abs(float(p.get("pts_time", "nan")) - t) <= NEAR and "K" in p["flags"]:
                    found[t] = p["data_hash"]
    except (ffmpeg.FFmpegError, KeyError, ValueError):
        return {}
    return found


def proven(probe: str, piece: str, first: str, frames: int) -> bool:
    """Whether the copied piece starts with that picture and has that many."""
    try:
        d = _packets(probe, piece, "%+#1")
        return (d["packets"][0]["data_hash"] == first
                and int(d["streams"][0]["nb_frames"]) == frames)
    except (ffmpeg.FFmpegError, KeyError, IndexError, ValueError):
        return False


def headers(binary: str, piece: str, codec: str) -> frozenset[bytes]:
    """What a player has to know before it can show the piece. Pieces that differ in it
    can't be joined: a film has one set for all of it."""
    raw = ffmpeg.run_capture([binary, "-v", "error", "-nostdin", "-i", piece, "-map", "0:v:0",
                              "-c", "copy", "-frames:v", "1", "-f", codec, "-"])
    units = [u.rstrip(b"\0") for u in raw.split(b"\0\0\1")[1:]]
    if codec == "h264":
        return frozenset(u for u in units if u and u[0] & 31 in (7, 8))
    return frozenset(u for u in units if u and u[0] >> 1 & 63 in (32, 33, 34))


def copy_list(film: Film, old: Old, quote: Callable[[str], str]) -> str:
    """The concat list that opens the film right where the piece starts. A plain -ss lands
    too early in an MKV: it steps back in case pictures come out of order."""
    return (f"ffconcat version 1.0\nfile {quote(film.path)}\n"
            f"inpoint {old.start / film.fps + INTO:.6f}\n")


def beside(output: Path) -> Path:
    """Where a film's pieces are made: next to it, they are as large as it is."""
    return output.with_name(f".{output.stem}.pieces")
