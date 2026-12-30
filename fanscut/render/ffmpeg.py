"""ffmpeg/ffprobe wrappers: probe (cached), decode audio, run with progress and cancel."""

from __future__ import annotations

import functools
import json
import re
import subprocess
import threading
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np
from marcarr.common.db import Database, dumps
from marcarr.common.errors import FFmpegError, JobCancelled

from .. import onelook, procs
from ..config import FFmpegCfg

STDERR_TAIL = 6
# PQ / HLG to SDR for stills (zimg): linear light, BT.709 primaries, Hable curve
HDR_TO_SDR = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
              "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
NEW_OPTIONS = 59  # libavutil's number in FFmpeg 7.0


def _tail(text: str) -> str:
    return " | ".join(text.strip().splitlines()[-STDERR_TAIL:]) or "(no stderr)"


def run_capture(cmd: list[str], timeout: float | None = 300) -> bytes:
    return run_piped(cmd, None, timeout)


def run_piped(cmd: list[str], data: bytes | None, timeout: float | None = 300) -> bytes:
    """What it writes, when it is given `data` to read (None = our own input, untouched)."""
    try:
        proc = procs.run(cmd, timeout, data)
    except FileNotFoundError as exc:
        raise FFmpegError(f"{cmd[0]} not found") from exc
    except subprocess.TimeoutExpired as exc:
        raise FFmpegError(f"{cmd[0]} timed out after {timeout}s") from exc
    if proc.returncode != 0:
        raise FFmpegError(
            f"{cmd[0]} exited {proc.returncode}: {_tail(proc.stderr.decode('utf-8', 'replace'))}"
        )
    return proc.stdout


def version(cfg: FFmpegCfg, timeout: float = 15) -> str | None:
    try:
        out = run_capture([cfg.binary, "-version"], timeout=timeout).decode("utf-8", "replace")
    except FFmpegError:
        return None
    return out.splitlines()[0] if out else None


@functools.lru_cache(maxsize=8)
def _card_works(binary: str, hevc: bool) -> bool:
    how = ["hevc_nvenc", "-profile:v", "main10", "-pix_fmt", "p010le"] if hevc \
        else ["h264_nvenc", "-pix_fmt", "yuv420p"]
    try:
        run_capture([binary, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                     "color=black:s=256x256:r=24", "-frames:v", "5", "-c:v", *how,
                     "-f", "null", "-"], timeout=20)
    except FFmpegError:
        return False
    return True


@functools.lru_cache(maxsize=8)
def _libavutil(binary: str) -> int:
    said = run_capture([binary, "-version"], timeout=120).decode("utf-8", "replace")
    found = re.search(r"^libavutil\s+(\d+)", said, re.MULTILINE)
    return int(found[1]) if found else NEW_OPTIONS


def graph_option(cfg: FFmpegCfg) -> str:
    """The option that reads a filter graph from a file: FFmpeg 7 got a new one, FFmpeg 9 lost
    the old one. Goes by libavutil's number, because builds from git don't say their own."""
    try:
        new = _libavutil(cfg.binary) >= NEW_OPTIONS
    except FFmpegError:
        new = True
    return "-/filter_complex" if new else "-filter_complex_script"


def forget() -> None:
    """Another FFmpeg is there now: find out again what it can do."""
    _card_works.cache_clear()
    _libavutil.cache_clear()


def card_works(cfg: FFmpegCfg, hevc: bool = False) -> bool:
    """Whether NVENC makes a picture here. Most ffmpeg builds list it, with or without an
    NVIDIA card, so this makes five frames and sees; asked once, it takes about a second."""
    return _card_works(cfg.binary, hevc)


def _fps(rate: str) -> float:
    try:
        f = Fraction(rate)
    except (ValueError, ZeroDivisionError):
        return 0.0
    return float(f)


PROBE_VERSION = 2  # bump when probe() learns new fields; cached entries re-probe

_HDR_TRANSFER = {"smpte2084": "HDR10", "arib-std-b67": "HLG"}


def _forced(s: dict[str, Any]) -> bool:
    title = ((s.get("tags") or {}).get("title") or "").lower()
    return bool((s.get("disposition") or {}).get("forced")) or any(
        w in title for w in ("forced", "forzad", "foreign"))


def probe(cfg: FFmpegCfg, path: str) -> dict[str, Any]:
    raw = run_capture(
        [cfg.probe_binary, "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
         path],
        timeout=120,
    )
    data = json.loads(raw or b"{}")
    info: dict[str, Any] = {"v": PROBE_VERSION,
                            "duration": float(data.get("format", {}).get("duration") or 0)}
    audio_tracks, subs = [], []
    for s in data.get("streams", []):
        disp = s.get("disposition") or {}
        tags = s.get("tags") or {}
        if (s.get("codec_type") == "video" and "video" not in info
                and not disp.get("attached_pic")):
            side = [d.get("side_data_type", "") for d in s.get("side_data_list") or []]
            transfer = s.get("color_transfer") or ""
            hdr = _HDR_TRANSFER.get(transfer, "SDR")
            if any("DOVI" in x or "Dolby Vision" in x for x in side):
                hdr = "DV" if hdr == "SDR" else f"DV+{hdr}"
            info["video"] = {
                "codec": s.get("codec_name"), "width": s.get("width"), "height": s.get("height"),
                "pix_fmt": s.get("pix_fmt"), "fps": _fps(s.get("avg_frame_rate", "0")),
                "color_transfer": transfer, "color_primaries": s.get("color_primaries") or "",
                "color_space": s.get("color_space") or "", "hdr": hdr,
                "mastering": any("Mastering display" in x for x in side),
            }
        elif s.get("codec_type") == "audio":
            track = {"codec": s.get("codec_name"), "sample_rate": int(s.get("sample_rate") or 0),
                     "channels": s.get("channels"),
                     "language": tags.get("language", ""), "title": tags.get("title", "")}
            audio_tracks.append(track)
            if "audio" not in info:
                info["audio"] = {k: track[k] for k in ("codec", "sample_rate", "channels")}
        elif s.get("codec_type") == "subtitle":
            subs.append({"index": s.get("index"), "codec": s.get("codec_name"),
                         "language": tags.get("language", ""), "title": tags.get("title", ""),
                         "forced": _forced(s), "default": bool(disp.get("default"))})
    if audio_tracks:
        info["audio_tracks"] = audio_tracks
    info["subtitle_tracks"] = subs
    return info


def comment_and_chapters(cfg: FFmpegCfg, path: str) -> tuple[str, list[float]]:
    """A film's comment, and where each of its chapters ends."""
    data = json.loads(run_capture(
        [cfg.probe_binary, "-v", "error", "-print_format", "json", "-show_chapters",
         "-show_entries", "format_tags", path], timeout=120) or b"{}")
    tags = {k.lower(): v for k, v in ((data.get("format") or {}).get("tags") or {}).items()}
    return str(tags.get("comment") or ""), [float(c["end_time"])
                                            for c in data.get("chapters") or []]


def _ratio(v: Any) -> float:
    try:
        return float(Fraction(str(v)))
    except (ValueError, ZeroDivisionError):
        return 0.0


def hdr10_params(cfg: FFmpegCfg, path: str) -> str:
    """x265 master-display/max-cll from the first frame's side data ('' if none)."""
    try:
        raw = run_capture([cfg.probe_binary, "-v", "error", "-select_streams", "v:0",
                           "-read_intervals", "%+#1", "-show_frames", "-show_entries",
                           "frame=side_data_list", "-of", "json", path], timeout=120)
    except FFmpegError:
        return ""
    side = [d for f in json.loads(raw or b"{}").get("frames", [])
            for d in f.get("side_data_list") or []]
    out = []
    md = next((d for d in side if "Mastering display" in d.get("side_data_type", "")), None)
    if md and md.get("red_x"):
        def xy(k: str) -> int:
            return round(_ratio(md[k]) * 50000)
        out.append(f"master-display=G({xy('green_x')},{xy('green_y')})"
                   f"B({xy('blue_x')},{xy('blue_y')})R({xy('red_x')},{xy('red_y')})"
                   f"WP({xy('white_point_x')},{xy('white_point_y')})"
                   f"L({round(_ratio(md['max_luminance']) * 10000)},"
                   f"{round(_ratio(md['min_luminance']) * 10000)})")
    cl = next((d for d in side if "Content light level" in d.get("side_data_type", "")), None)
    if cl and cl.get("max_content"):
        out.append(f"max-cll={int(cl['max_content'])},{int(cl.get('max_average') or 0)}")
    return ":".join(out)


def signal_peak(cfg: FFmpegCfg, path: str, transfer: str) -> float:
    """The brightest an HDR film gets, in hundreds of nits, the way ffmpeg's tonemap filter
    reads it: from the first picture, or else what its kind of HDR can go up to."""
    raw = run_capture([cfg.probe_binary, "-v", "error", "-select_streams", "v:0",
                       "-read_intervals", "%+#1", "-show_frames", "-show_entries",
                       "frame=side_data_list", "-of", "json", path], timeout=120)
    side = [d for f in json.loads(raw or b"{}").get("frames", [])
            for d in f.get("side_data_list") or []]
    for key in ("max_content", "max_luminance"):
        for d in side:
            if peak := _ratio(d.get(key)):
                return peak / 100
    return 100.0 if transfer == "smpte2084" else 12.0


TABLE = 65  # points a side: with 33, dark strong colours were up to 9 levels of 255 off


def sdr_table(cfg: FFmpegCfg, path: str, transfer: str) -> str:
    """What the HDR-to-SDR filters (effects.TONEMAP) make of every colour of this film, as a
    .cube file. Looking a colour up is several times faster than working it out.

    The film's peak is given to `tonemap`: in ffmpeg 8 `zscale` drops it from the pictures,
    and `tonemap` then takes every film for one of 1000 nits."""
    side = np.linspace(0, 1, TABLE, dtype="<f4")
    b, g, r = np.meshgrid(side, side, side, indexing="ij")  # a .cube counts red up first
    graph = (f"setparams=color_primaries=bt2020:color_trc={transfer}:colorspace=gbr:range=pc,"
             "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
             f"tonemap=hable:desat=0:peak={signal_peak(cfg, path, transfer):.4f},"
             "zscale=t=bt709:r=pc,format=gbrpf32le")
    raw = run_piped([cfg.binary, "-v", "error", "-f", "rawvideo", "-pix_fmt", "gbrpf32le",
                     "-s", f"{TABLE * TABLE}x{TABLE}", "-i", "-", "-vf", graph,
                     "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gbrpf32le", "-"],
                    b"".join(x.tobytes() for x in (g, b, r)), timeout=120)
    g, b, r = np.clip(np.frombuffer(raw, dtype="<f4"), 0, 1).reshape(3, -1)
    return "\n".join([f"LUT_3D_SIZE {TABLE}",
                      *(f"{x:.6f} {y:.6f} {z:.6f}" for x, y, z in zip(r, g, b, strict=True))]
                     ) + "\n"


class Prober:
    """probe() with results kept in SQLite, keyed by path and invalidated by mtime/size."""

    def __init__(self, cfg: FFmpegCfg, db: Database):
        self.cfg = cfg
        self.db = db

    def cached(self, paths: list[str]) -> dict[str, dict[str, Any]]:
        """What earlier probes found for these paths, without touching the files.

        For listings: no stat and no ffprobe, so a slow share stays fast. A file
        changed since its probe shows its old facts until a detail page re-probes."""
        out: dict[str, dict[str, Any]] = {}
        wanted = list(dict.fromkeys(p for p in paths if p))
        for i in range(0, len(wanted), 500):  # SQLite's parameter limit
            chunk = wanted[i:i + 500]
            marks = ",".join("?" * len(chunk))
            for row in self.db.query(
                    f"SELECT path, info FROM probe_cache WHERE path IN ({marks})", tuple(chunk)):
                info = json.loads(row["info"])
                if info.get("v", 1) >= PROBE_VERSION:
                    out[row["path"]] = info
        return out

    def __call__(self, path: str) -> dict[str, Any]:
        st = onelook.stat(path)
        row = self.db.one("SELECT mtime, size, info FROM probe_cache WHERE path = ?", (path,))
        if row and row["mtime"] == st.st_mtime and row["size"] == st.st_size:
            cached: dict[str, Any] = json.loads(row["info"])
            if cached.get("v", 1) >= PROBE_VERSION:
                return cached
        info = probe(self.cfg, path)
        self.db.execute(
            "INSERT OR REPLACE INTO probe_cache (path, mtime, size, info) VALUES (?,?,?,?)",
            (path, st.st_mtime, st.st_size, dumps(info)),
        )
        return info


def decode_audio(
    cfg: FFmpegCfg, path: str, start: float, duration: float, sample_rate: int
) -> np.ndarray:
    """Mono float32 PCM of [start, start+duration) at `sample_rate`.

    Holes in the sound are filled with silence, so a sample's place is its time in the file.
    """
    raw = run_capture(
        [cfg.binary, "-v", "error", "-ss", f"{max(start, 0):.3f}", "-t", f"{duration:.3f}",
         "-i", path, "-vn", "-af", "aresample=async=1",
         "-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "-"],
        timeout=300,
    )
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


def detect_crop(cfg: FFmpegCfg, path: str, start: float, duration: float) -> str | None:
    """cropdetect over a window: the crop filter string, or None when nothing to crop.

    The black limit is relative (24/255) so 10-bit HDR, whose black sits at
    64/1023, is judged like 8-bit video.
    """
    proc = procs.run(
        [cfg.binary, "-v", "info", "-ss", f"{max(start, 0):.3f}", "-t", f"{duration:.3f}",
         "-i", path, "-vf", "cropdetect=limit=0.094:round=16:reset=0", "-f", "null", "-"],
        timeout=300, text=True, errors="replace")
    crop = None
    for m in re.finditer(r"crop=(\d+:\d+:\d+:\d+)", proc.stderr):
        crop = m.group(1)
    return crop


def decode_video(cfg: FFmpegCfg, path: str, start: float, duration: float,
                 fps: int = 4, crop: str | None = None) -> np.ndarray:
    """(n, 8, 9) uint8 grayscale frames at `fps` — for video anchors, not viewing."""
    vf = (f"crop={crop}," if crop else "") + f"fps={fps},scale=9:8,format=gray"
    raw = run_capture(
        [cfg.binary, "-v", "error", "-ss", f"{max(start, 0):.3f}", "-t", f"{duration:.3f}",
         "-i", path, "-an", "-vf", vf, "-f", "rawvideo", "-"],
        timeout=300,
    )
    frames = np.frombuffer(raw, dtype=np.uint8)
    return frames.reshape(-1, 8, 9)


def run_with_progress(
    cmd: list[str],
    total_seconds: float,
    on_progress: Callable[[float], None],
    cancel: threading.Event | None = None,
) -> None:
    """Run ffmpeg (cmd must already hold `-progress pipe:1`), reporting 0..1."""
    try:
        running = procs.start(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace"
        )
    except FileNotFoundError as exc:
        raise FFmpegError(f"{cmd[0]} not found") from exc
    proc = running.proc
    assert proc.stdout is not None and proc.stderr is not None
    err_lines: list[str] = []
    drain = threading.Thread(target=lambda: err_lines.extend(proc.stderr or []), daemon=True)
    drain.start()

    with running:
        try:
            for line in proc.stdout:
                if cancel is not None and cancel.is_set():
                    raise JobCancelled("render cancelled")
                key, _, val = line.strip().partition("=")
                numeric = val.lstrip("-").isdigit()
                if key in ("out_time_us", "out_time_ms") and numeric and total_seconds:
                    on_progress(min(max(int(val) / 1_000_000 / total_seconds, 0.0), 1.0))
        except BaseException:  # cancelled, or on_progress raised: never leave ffmpeg running
            running.stop()
            raise
        proc.wait()
    drain.join(timeout=2)
    if cancel is not None and cancel.is_set():
        raise JobCancelled("render cancelled")
    if proc.returncode != 0:
        raise FFmpegError(f"ffmpeg exited {proc.returncode}: {_tail(''.join(err_lines))}")
    on_progress(1.0)


def ensure_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p
