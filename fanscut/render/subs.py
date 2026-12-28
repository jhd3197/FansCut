"""Subtitles that follow the cut: the user's own text tracks, re-timed.

Each source's text subtitle tracks are read with ffmpeg (never stored in a
recipe), every cue is mapped through the cut list (segment start, speed) and
the results go next to the output as Plex sidecars. They follow the sound, not the
picture: a line borrowed from another scene brings its subtitle, and one that starts
before its picture (a J-cut) is there in time:

    <Title>.eng.srt, <Title>.eng.forced.srt, <Title>.eng.sdh.srt

Tracks are matched across sources by (language, forced, SDH), so
forced lines in an invented language stay a forced track. Image subtitles (PGS,
VobSub) can't be re-timed as text; they are reported, not dropped silently.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from marcarr.common.errors import AppError

from .. import procs
from ..config import FFmpegCfg
from ..models import Segment
from ..virtual import mkv
from .effects import sound_shifts

TEXT_CODECS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}
FLASH = 0.4  # seconds: a piece of a cue has to stay longer than this to be read
LINGER = 1.0  # seconds a cue often stays after its words: that much of its end says nothing
SLOW_DISK = 5_000_000  # bytes a second a film is read at, at worst
_TIME = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{3})")


@dataclass
class Cue:
    start: float
    end: float
    text: str


def _t(s: str) -> float:
    m = _TIME.match(s.strip())
    if not m:
        raise ValueError(s)
    h, mi, se, ms = (int(x) for x in m.groups())
    return h * 3600 + mi * 60 + se + ms / 1000


def _fmt(t: float) -> str:
    ms = max(round(t * 1000), 0)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def parse_srt(text: str) -> list[Cue]:
    cues = []
    for block in re.split(r"\r?\n\s*\r?\n", text.strip()):
        lines = block.strip().splitlines()
        i = next((n for n, line in enumerate(lines) if "-->" in line), None)
        if i is None:
            continue
        try:
            a, b = (x.strip().split(" ")[0] for x in lines[i].split("-->"))
            cues.append(Cue(_t(a), _t(b), "\n".join(lines[i + 1:]).strip()))
        except ValueError:
            continue
    return cues


def write_srt(cues: list[Cue]) -> str:
    return "\n".join(f"{n}\n{_fmt(c.start)} --> {_fmt(c.end)}\n{c.text}\n"
                     for n, c in enumerate(cues, start=1))


def retime(segments: list[tuple[float, float, float, float, list[Cue]]]) -> list[Cue]:
    """segments: (out_start, src_start, src_end, speed, cues of that source) in order.

    A cue whose sound runs on under a change of picture stays one cue. What a cut leaves
    of a line it takes out is dropped when it would only flash up, and so is the end of a
    line whose words are gone.
    """
    out: list[tuple[Cue, float, float]] = []  # how long the whole cue is, and has to be left
    made: dict[int, Cue] = {}  # a source's cue: what became of it last
    for t0, a, b, speed, cues in segments:
        for c in cues:
            s, e = max(c.start, a), min(c.end, b)
            if e - s < 0.05:
                continue
            new = Cue(t0 + (s - a) / speed, t0 + (e - a) / speed, c.text)
            before = made.get(id(c))
            if before and s > c.start and abs(new.start - before.end) < 0.05:
                before.end = new.end
                continue
            made[id(c)] = new
            out.append((new, (c.end - c.start) / speed, LINGER if s > c.start + 0.1 else FLASH))
    return [c for c, whole, least in out
            if (left := c.end - c.start) >= least or left >= whole / 2]


def heard(segs: list[Segment]) -> list[tuple[str, float, float, float, float]]:
    """What a cut sounds like: (file, out_start, src_start, src_end, speed) per segment.

    The same times effects.py gives the sound. Silent ones (volume 0) are left out.
    """
    dur = [s.duration for s in segs]
    shift = sound_shifts(segs, dur)
    out, t0 = [], 0.0
    for k, s in enumerate(segs):
        fx = s.fx or {}
        audio = fx.get("audio") or {}
        file, start, speed, still = s.file, s.start, fx.get("speed", 1.0), fx.get("hold", 0.0)
        if audio.get("src") and s.audio_file:
            file, start, speed, still = s.audio_file, audio.get("start", 0.0), 1.0, 0.0
        first = max(start + shift[k] * speed, 0.0)
        length = dur[k] + shift[k + 1] - shift[k] - still  # a held frame is silent
        if audio.get("volume") != 0:
            out.append((file, t0 + shift[k], first, first + length * speed, speed))
        t0 += dur[k]
    return out


def track_key(t: dict[str, Any]) -> tuple[str, bool, bool]:
    title = (t.get("title") or "").lower()
    return ((t.get("language") or "und").lower(), bool(t.get("forced")),
            "sdh" in title or "hearing" in title)


def sidecar_name(stem: str, key: tuple[str, bool, bool]) -> str:
    lang, forced, sdh = key
    return f"{stem}.{lang}{'.sdh' if sdh else ''}{'.forced' if forced else ''}.srt"


def _picked(ff: FFmpegCfg, path: str, indexes: list[int], small: Path) -> float | None:
    """Put only these text tracks of a film in the file `small`, and say when the film starts
    (some start a little after 0:00). None when its seek index doesn't list every line."""
    try:
        head = mkv.read_head(path)
        # ffmpeg counts the tracks it can use
        tracks = [t for t in head.tracks if t.kind in (mkv.VIDEO, mkv.AUDIO, mkv.SUBTITLE)]
        wanted = [tracks[i] for i in indexes]
        if any(t.kind != mkv.SUBTITLE or t.number > 126 for t in wanted):
            return None
        lines = mkv.read_lines(head, {t.number for t in wanted})
        if lines is None:
            return None
        proc = procs.run([ff.probe_binary, "-v", "error", "-show_entries", "format=start_time",
                          "-of", "csv=p=0", path], timeout=120)
        starts = float(proc.stdout.decode().strip())
        mkv.write(str(small), [t.raw for t in wanted], 0,
                  sorted(((n, f) for n, own in lines.items() for f in own),
                         key=lambda x: x[1].ms), head.duration)
    except (AppError, OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None
    return starts


def extract(ff: FFmpegCfg, path: str, indexes: list[int]) -> dict[int, list[Cue]] | None:
    """The cues of a film's text tracks; None if they can't be read.

    Their lines are spread over the whole file, and reading all of a 4K film takes minutes.
    Most films say where each line is; the others are read once for all their tracks.
    """
    with tempfile.TemporaryDirectory(prefix="fanscut-subs-") as tmp:
        small = Path(tmp) / "lines.mkv"
        starts = _picked(ff, path, indexes, small)
        if starts is not None:
            found = _convert(ff, str(small), list(range(len(indexes))), Path(tmp), ["-copyts"])
            if found is not None:
                return {i: [Cue(c.start - starts, c.end - starts, c.text) for c in found[k]]
                        for k, i in enumerate(indexes)}
        return _convert(ff, path, indexes, Path(tmp), [])


def _convert(ff: FFmpegCfg, path: str, indexes: list[int], tmp: Path, how: list[str]
             ) -> dict[int, list[Cue]] | None:
    files = {i: tmp / f"{i}.srt" for i in indexes}
    outputs = [x for i, f in files.items() for x in ("-map", f"0:{i}", "-f", "srt", str(f))]
    try:
        limit = max(600.0, Path(path).stat().st_size / SLOW_DISK)
        proc = procs.run([ff.binary, "-v", "error", "-nostdin", "-y", *how, "-i", path, *outputs],
                         timeout=limit)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return {i: parse_srt(f.read_text(encoding="utf-8", errors="replace"))
            for i, f in files.items()}


def write_sidecars(ff: FFmpegCfg, segs: list[Segment], output: Path,
                   probe: Any) -> tuple[list[str], list[str]]:
    """Re-time every text track through the cut. Returns (files written, warnings)."""
    tracks: dict[str, dict[tuple[str, bool, bool], int]] = {}
    image: set[str] = set()
    sounds = heard(segs)
    for f in dict.fromkeys(file for file, *_ in sounds):
        try:
            info = probe(f)
        except Exception:  # noqa: BLE001 - subtitles are a nicety
            continue
        for t in info.get("subtitle_tracks") or []:
            if t.get("codec") in TEXT_CODECS and t.get("index") is not None:
                tracks.setdefault(f, {}).setdefault(track_key(t), int(t["index"]))
            else:
                image.add(Path(f).name)
    keys = {k for per in tracks.values() for k in per}
    lines: dict[str, dict[int, list[Cue]]] = {}
    warnings = []
    for f, per in tracks.items():
        found = extract(ff, f, sorted(per.values()))
        if found is None:
            warnings.append(f"the subtitles of {Path(f).name} could not be read; "
                            "its scenes have none")
        lines[f] = found or {}
    written = []
    for key in sorted(keys):
        pieces = []
        for f, start, first, last, speed in sounds:
            idx = tracks.get(f, {}).get(key)
            if idx is None:
                continue
            pieces.append((start, first, last, speed, lines[f].get(idx, [])))
        cues = retime(pieces)
        if not cues:
            continue
        dst = output.with_name(sidecar_name(output.stem, key))
        dst.write_text(write_srt(cues), encoding="utf-8")
        written.append(str(dst))
    if image:
        warnings.append(f"image subtitles (PGS/VobSub) in {', '.join(sorted(image))} can't be "
                        "re-timed as text; they are not carried over")
    return written, warnings
