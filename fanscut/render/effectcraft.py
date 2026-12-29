"""EffectCraft for effect segments: grade (and later Roto Brush) through effectcraft-cli.

Plain segments never come here, and neither do operations ffmpeg already does
well (speed, fades, crop, titles…). A segment whose grade is routed to
EffectCraft is:

  a. cut out with handles into something EffectCraft reads: HEVC Main10 MP4
     (stream copy when the source is HEVC, else a 10-bit re-encode) plus WAV.
     A small MP4 of the scene opens at once, where a film is read to its end first.
  b. turned into an EffectCraft project by engine commands (no .ecproj
     template, no raw values from a recipe: only FansCut's validated numbers),
     with Lumetri Color for the grade, in a Rec.2100 PQ / HLG output space when
     the source is HDR.
  c. rendered with `effectcraft-cli render` to HEVC Main10, then joined back:
     the rendered picture replaces the segment's video and the original file
     still supplies its audio.

Recipes never contain .ecproj or .aep; FansCut translates its own effect
list at render time.
"""

from __future__ import annotations

import json
import math
import subprocess
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

from marcarr.common.errors import FFmpegError

from ..config import FFmpegCfg
from ..models import Segment
from . import ffmpeg

HANDLE = 1.0  # seconds kept either side, so EffectCraft has context at the edges
SEEK_BACK = 3 / 23  # seconds ffmpeg steps back before it looks for a keyframe (ffmpeg_demux.c)


class EffectCraftError(FFmpegError):
    pass


def lumetri(grade: dict[str, float]) -> dict[str, float]:
    """FansCut grade → Lumetri Color parameters (paths under effects/#1)."""
    out = {}
    if "exposure" in grade:
        out["basicCorrection/tone/exposure"] = round(grade["exposure"], 4)  # stops, both
    if "contrast" in grade:
        out["basicCorrection/tone/contrast"] = round(max(-100, min(100, (grade["contrast"] - 1)
                                                                    * 100)), 2)
    if "saturation" in grade:
        out["basicCorrection/saturation"] = round(grade["saturation"] * 100, 2)
    if "temperature" in grade:
        out["basicCorrection/whiteBalance/temperature"] = round(grade["temperature"] * 2, 2)
    return out


def output_space(info: dict[str, Any]) -> str:
    t = (info.get("video") or {}).get("color_transfer")
    return {"smpte2084": "rec2100pq", "arib-std-b67": "rec2100hlg"}.get(t or "", "rec709")


def project_commands(piece: Path, info: dict[str, Any], grade: dict[str, float]
                     ) -> list[dict[str, Any]]:
    """The engine commands that build the project: settings, footage + comp, Lumetri."""
    space = output_space(info)
    steps: list[dict[str, Any]] = [
        {"command": "file.projectSettings",
         "params": {"bitDepth": 32, "workingSpace": "rec2020" if space != "rec709" else "rec709",
                    "outputSpace": space}},
        {"command": "file.import", "params": {"paths": [str(piece)], "newComp": True}},
        {"command": "effect.apply", "params": {"effect": "ec.color.lumetri"}},
    ]
    for path, value in lumetri(grade).items():
        steps.append({"command": "prop.set",
                      "params": {"path": f"effects/#1/{path}", "value": value}})
    return steps


def cut_piece(ff: FFmpegCfg, seg: Segment, info: dict[str, Any], workdir: Path, name: str,
              copies: tuple[str, ...] = ("hevc",),
              cancel: threading.Event | None = None) -> tuple[Path, float]:
    """MP4 of [start - HANDLE, end + HANDLE]; returns (file, offset of seg.start in it).
    Pictures in one of the `copies` codecs are copied, which is quick and loses nothing;
    others become HEVC."""
    a = max(seg.start - HANDLE, 0.0)
    b = seg.end + HANDLE
    out = workdir / f"{name}.mp4"
    codec = (info.get("video") or {}).get("codec")
    key = _keyframe_before(ff, seg.file, a) if codec in copies else None
    if key is None:
        at = a
        # without B-frames the first picture is at 0, in every program that reads the file
        args = ["-c:v", "libx265", "-preset", "fast", "-crf", "12", "-pix_fmt", "yuv420p10le",
                "-x265-params", "bframes=0:log-level=error", "-tag:v", "hvc1"]
    else:
        at = key + SEEK_BACK + 0.01
        args = ["-c:v", "copy", "-avoid_negative_ts", "make_zero",
                *(["-tag:v", "hvc1"] if codec == "hevc" else [])]
    length = max(b - at, 0.5)
    ffmpeg.run_with_progress(
        [ff.binary, "-v", "error", "-y", "-progress", "pipe:1", "-ss", f"{at:.4f}", "-i", seg.file,
         "-t", f"{length:.3f}", "-map", "0:v:0", *args, "-an", "-movflags", "+faststart",
         str(out)], length, lambda _p: None, cancel)
    zero = a if key is None else key - _first_pts(ff, out)  # the film's time where the piece is 0
    return out, round(seg.start - zero, 4)


def _packets(ff: FFmpegCfg, path: str, interval: str) -> tuple[list[tuple[float, bool]], float]:
    """(time, is a keyframe) of the pictures there, and the time the file starts at."""
    raw = ffmpeg.run_capture([ff.probe_binary, "-v", "error", "-select_streams", "v:0",
                              "-read_intervals", interval, "-show_entries",
                              "packet=pts_time,flags:format=start_time", "-of", "json", path],
                             timeout=300)
    doc = json.loads(raw or b"{}")
    start = float((doc.get("format") or {}).get("start_time") or 0)
    return [(float(p["pts_time"]), "K" in p.get("flags", ""))
            for p in doc.get("packets", []) if "pts_time" in p], start


def _first_pts(ff: FFmpegCfg, path: Path) -> float:
    packets, _start = _packets(ff, str(path), "%+#1")
    return packets[0][0] if packets else 0.0


def _keyframe_before(ff: FFmpegCfg, path: str, t: float) -> float | None:
    """The keyframe to copy from for a piece that has `t` in it, on the clock `-ss` goes by.
    ffmpeg looks for one a little before the time it is asked for, so one that has another
    right behind it can't be aimed at. None when there is none near."""
    head, start = _packets(ff, path, "%+#1")
    t = max(t, head[0][0] - start if head else 0)  # sound can start a little before the picture
    for back in (12, 60):
        packets, _s = _packets(ff, path, f"{max(t + start - back, 0):.3f}%{t + start + 0.2:.3f}")
        keys = sorted({p for p, is_key in packets if is_key})
        good = [k for k, after in zip(keys, [*keys[1:], math.inf], strict=True)
                if k <= t + start + 1e-3 and after - k > SEEK_BACK + 0.02]
        if good:
            return good[-1] - start
    return None


def render_segment(cli: str, ff: FFmpegCfg, seg: Segment, info: dict[str, Any],
                   workdir: Path, name: str, timeout: float = 7200) -> Segment:
    """Grade one segment through EffectCraft; returns the segment to join in its place."""
    grade = ((seg.fx or {}).get("video") or {}).get("grade") or {}
    piece, offset = cut_piece(ff, seg, info, workdir, name)
    steps = workdir / f"{name}.steps.json"
    steps.write_text(json.dumps(project_commands(piece, info, grade)), encoding="utf-8")
    project = workdir / f"{name}.ecproj"
    _run([cli, "--empty", "--json", "--save-as", str(project), "run", "--commands", str(steps)],
         timeout=600)
    rendered = workdir / f"{name}.graded.mp4"
    length = seg.end - seg.start
    _run([cli, "--project", str(project), "render", "--out", str(rendered), "--format", "hevc",
          "--profile", "main10", "--rate-control", "quality", "--video-quality", "18",
          "--start", f"{offset:.3f}", "--end", f"{offset + length:.3f}", "--audio", "off"],
         timeout=timeout)
    fx = dict(seg.fx or {})
    video = dict(fx.get("video") or {})
    video.pop("grade", None)  # applied by EffectCraft
    if video:
        fx["video"] = video
    else:
        fx.pop("video", None)
    audio = dict(fx.get("audio") or {})
    audio_file = seg.audio_file
    if not audio.get("src"):  # keep the segment's own sound, from the original file
        audio = {**audio, "src": "_source", "start": seg.start}
        audio_file = seg.file
    fx["audio"] = audio
    return replace(seg, file=str(rendered), start=0.0, end=round(length, 3), fx=fx,
                   audio_file=audio_file)


def _run(cmd: list[str], timeout: float) -> None:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                              timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise EffectCraftError(f"{cmd[0]} not found (Settings → Rendering → EffectCraft)") from exc
    except subprocess.TimeoutExpired as exc:
        raise EffectCraftError(f"EffectCraft timed out after {timeout:.0f}s") from exc
    if proc.returncode != 0:
        tail = " | ".join((proc.stderr or proc.stdout).strip().splitlines()[-4:])
        raise EffectCraftError(f"EffectCraft failed ({proc.returncode}): {tail}")
