"""Subtitles that follow the cut: the user's own text tracks, re-timed.

Each source's text subtitle tracks are read with ffmpeg (never stored in a
recipe), every cue is mapped through the cut list (segment start, speed) and
the results go next to the output as Plex sidecars. They follow the sound, not the
picture: a line borrowed from another scene brings its subtitle, and one that starts
before its picture (a J-cut) is there in time:

    <Title>.eng.srt, <Title>.eng.forced.srt, <Title>.eng.sdh.srt

Tracks are matched across sources by (language, forced, SDH), so
forced lines in an invented language stay a forced track. A text file next to a film
(Film.en.srt) stands in for a track the film doesn't have. Image subtitles (PGS,
VobSub) can't be re-timed as text; they are reported, not dropped silently.
"""

from __future__ import annotations

import re
import shutil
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
from ..virtual.check import CODES, LANGUAGE_NONE, LANGUAGES, language_code
from .effects import sound_shifts
from .ffmpeg import run_capture

TEXT_CODECS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}
SIDE_FILES = (".srt", ".ass", ".ssa", ".vtt")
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
    return (language_code(t.get("language") or LANGUAGE_NONE), bool(t.get("forced")),
            "sdh" in title or "hearing" in title)


def beside(path: str) -> dict[tuple[str, bool, bool], Path]:
    """The subtitle files next to a film, named the way Plex, Jellyfin and Bazarr do:
    Film.en.srt, Film.en.forced.srt, Film.en.hi.srt (hearing impaired; Film.hi.srt is Hindi)."""
    film = Path(path)
    out: dict[tuple[str, bool, bool], Path] = {}
    try:
        names = sorted(p.name for p in film.parent.iterdir() if p.suffix.lower() in SIDE_FILES)
    except OSError:
        return {}
    for name in names:
        if not name.startswith(f"{film.stem}."):
            continue
        words = Path(name).stem[len(film.stem) + 1:].lower().split(".")
        lang = next((w for w in words if w.split("-")[0] in (*CODES, *LANGUAGES)), None)
        rest = set(words) - {lang, ""}
        if rest - {"forced", "foreign", "sdh", "hi", "cc", "default"}:
            continue  # it belongs to another film, or doesn't say what it is
        out.setdefault((language_code(lang or LANGUAGE_NONE), bool(rest & {"forced", "foreign"}),
                        bool(rest & {"sdh", "hi", "cc"})), film.with_name(name))
    return out


def read_file(ff: FFmpegCfg, path: Path) -> list[Cue] | None:
    """The cues of a subtitle file; None if it can't be read."""
    try:
        if path.suffix.lower() == ".srt":
            raw = path.read_bytes()
            text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
            return parse_srt(text)
    except (OSError, UnicodeDecodeError):
        return None
    with tempfile.TemporaryDirectory(prefix="fanscut-subs-") as tmp:
        found = _convert(ff, str(path), [0], Path(tmp), ["-copyts"])
    return found[0] if found else None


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
    # per film: its tracks, by their number, and the files next to it
    tracks: dict[str, dict[tuple[str, bool, bool], int | Path]] = {}
    tags: dict[str, str] = {}  # how the films themselves write a language: "fre" or "fra"
    image: set[str] = set()
    sounds = heard(segs)
    films = list(dict.fromkeys(file for file, *_ in sounds))
    for f in films:
        try:
            info = probe(f)
        except Exception:  # noqa: BLE001 - subtitles are a nicety
            continue
        for t in info.get("subtitle_tracks") or []:
            if t.get("codec") in TEXT_CODECS and t.get("index") is not None:
                key = track_key(t)
                tracks.setdefault(f, {}).setdefault(key, int(t["index"]))
                tags.setdefault(key[0], (t.get("language") or LANGUAGE_NONE).lower())
            else:
                image.add(f)
    warnings = []
    lines: dict[str, dict[int | Path, list[Cue]]] = {}
    for f in films:
        own = tracks.setdefault(f, {})
        found: dict[int | Path, list[Cue]] = lines.setdefault(f, {})
        if inside := sorted(n for n in own.values() if isinstance(n, int)):
            read = extract(ff, f, inside)
            if read is None:
                warnings.append(f"the subtitles of {Path(f).name} could not be read; "
                                "its scenes have none")
            for n, cues in (read or {}).items():
                found[n] = cues
        # one that doesn't say its language comes last, and only counts when there is nothing else
        for key, file in sorted(beside(f).items(), key=lambda x: x[0][0] == LANGUAGE_NONE):
            if key in own or key[0] == LANGUAGE_NONE and own:
                continue
            text = read_file(ff, file)
            if text is None:
                warnings.append(f"the subtitle file {file.name} could not be read; "
                                "save it as UTF-8 text")
            else:
                own[key], found[file] = file, text
    written = []
    for key in sorted({k for per in tracks.values() for k in per}):
        pieces = []
        for f, start, first, last, speed in sounds:
            which = tracks[f].get(key)
            if which is not None:
                pieces.append((start, first, last, speed, lines[f].get(which, [])))
        cues = retime(pieces)
        if not cues:
            continue
        dst = output.with_name(sidecar_name(output.stem, (tags.get(key[0], key[0]), *key[1:])))
        dst.write_text(write_srt(cues), encoding="utf-8")
        written.append(str(dst))
    if none := sorted(Path(f).name for f in image if not tracks[f]):
        warnings.append(f"{', '.join(none)} only has picture subtitles (PGS/VobSub), which can't "
                        "follow the cut, so its scenes have none; a text file next to the film, "
                        "such as Film.en.srt, is used when there is one")
    if some := sorted(Path(f).name for f in image if tracks[f]):
        warnings.append(f"image subtitles (PGS/VobSub) in {', '.join(some)} can't be "
                        "re-timed as text; they are not carried over")
    return written, warnings


def written_for(film: Path) -> list[tuple[Path, str, bool, bool]]:
    """The files write_sidecars left next to a movie: (file, language, forced, SDH)."""
    out = []
    for f in sorted(film.parent.iterdir()):
        said = f.name[len(film.stem) + 1:].lower().split(".")
        if (f.suffix.lower() == ".srt" and f.name.startswith(f"{film.stem}.")
                and len(said) in (2, 3) and f.stat().st_size):
            out.append((f, said[0], "forced" in said[1:], "sdh" in said[1:]))
    return sorted(out, key=lambda x: (x[1], x[2], x[3]))  # the plain ones first


def copy_with(ff: FFmpegCfg, film: Path, out: Path) -> int:
    """A copy of a movie with the subtitles next to it inside. How many there are."""
    found = written_for(film)
    if not found:
        shutil.copyfile(film, out)
        return 0
    mp4 = film.suffix.lower() in (".mp4", ".m4v")
    cmd = [ff.binary, "-v", "error", "-y", "-i", str(film)]
    for f, *_ in found:
        cmd += ["-f", "srt", "-i", str(f)]
    cmd += ["-map", "0", "-map_metadata", "0", "-map_chapters", "0", "-c", "copy"]
    for n, (_f, language, forced, sdh) in enumerate(found):
        said = "+".join(w for w, on in (("forced", forced), ("hearing_impaired", sdh)) if on)
        cmd += ["-map", f"{n + 1}:0", f"-metadata:s:s:{n}", f"language={language}",
                f"-disposition:s:{n}", said or "0"]
        if sdh:
            cmd += [f"-metadata:s:s:{n}", "title=SDH"]
    cmd += ["-c:s", "mov_text" if mp4 else "srt", "-f", "mp4" if mp4 else "matroska", str(out)]
    run_capture(cmd, timeout=120 + film.stat().st_size / SLOW_DISK)
    return len(found)
