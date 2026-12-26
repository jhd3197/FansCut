"""Turn a cut list into ffmpeg commands without running anything.

Fast path: stream copy through the concat demuxer (inpoint/outpoint). That cuts
on keyframes, so edges can be a little loose, and it needs every file to share
codecs and shape. Otherwise one filter_complex trims and joins everything and
re-encodes (libx264, or NVENC if configured), which is frame accurate.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from ..config import FFmpegCfg
from ..models import Segment
from ..planner import CutPlan
from .effects import CROSSFADE_PAD, RATE, TONEMAP, exact_frames, exact_samples, frame_ends

FADE = 0.5
Mode = Literal["auto", "copy", "encode"]


@dataclass
class RenderPlan:
    mode: Literal["copy", "encode"]
    reason: str
    output: str  # final path
    output_tmp: str  # what ffmpeg writes before the rename
    command: list[str]
    files: dict[str, str]  # work-dir file name -> contents
    total_seconds: float
    chapters: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cache_key: str = ""  # content and destination; set by Core once the path is known

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode, "reason": self.reason, "output": self.output,
            "command": self.command, "files": self.files,
            "total_seconds": round(self.total_seconds, 3), "chapters": self.chapters,
            "warnings": self.warnings, "cache_key": self.cache_key,
        }


def safe_name(title: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f\s]+', " ", title)
    return cleaned.strip(" .") or "fan cut"


def unique_path(directory: Path, stem: str, ext: str) -> Path:
    p = directory / f"{stem}.{ext}"
    n = 2
    while p.exists():
        p = directory / f"{stem} ({n}).{ext}"
        n += 1
    return p


def _concat_quote(path: str) -> str:
    # the demuxer resolves relative entries against the list file, not the cwd
    return "'" + os.path.abspath(path).replace("'", "'\\''") + "'"


def _meta_escape(text: str) -> str:
    return re.sub(r"([=;#\\\n])", r"\\\1", text)


def _join_adjacent(segs: list[Segment]) -> list[Segment]:
    out: list[Segment] = []
    for s in segs:
        if (out and out[-1].file == s.file and abs(out[-1].end - s.start) < 0.001
                and s.xfade_ms == 0 and not s.fx and not out[-1].fx):
            out[-1] = Segment(out[-1].episode_id, s.file, out[-1].start, s.end, out[-1].reason)
        else:
            out.append(s)
    return out


def chapters_for(segs: list[Segment], titles: dict[str, str]) -> list[dict[str, Any]]:
    chapters: list[dict[str, Any]] = []
    t = 0.0
    for s in segs:
        if not chapters or chapters[-1]["episode_id"] != s.episode_id:
            chapters.append({"episode_id": s.episode_id,
                             "title": titles.get(s.episode_id, s.episode_id),
                             "start": t, "end": t})
        t += s.duration
        chapters[-1]["end"] = t
    return chapters


def _ffmetadata(chapters: list[dict[str, Any]]) -> str:
    lines = [";FFMETADATA1"]
    for c in chapters:
        lines += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={round(c['start'] * 1000)}",
                  f"END={round(c['end'] * 1000)}", f"title={_meta_escape(c['title'])}"]
    return "\n".join(lines) + "\n"


def compatible(infos: list[dict[str, Any]]) -> str | None:
    """None if every file can be stream-copied together, else why not."""
    def shape(i: dict[str, Any]) -> tuple[Any, ...]:
        v, a = i.get("video") or {}, i.get("audio") or {}
        return (v.get("codec"), v.get("width"), v.get("height"), v.get("pix_fmt"),
                round(v.get("fps") or 0, 2), a.get("codec"), a.get("sample_rate"),
                a.get("channels"))
    if any("video" not in i for i in infos):
        return "a file has no video stream"
    if len({shape(i) for i in infos}) > 1:
        return "files differ in codec, size, frame rate or audio format"
    return None


Quality = Literal["best", "fast"]
FAST_MAX = (1920, 1080)
HDR_TRANSFERS = ("smpte2084", "arib-std-b67")


def fast_size(width: int, height: int) -> tuple[int, int]:
    """The 1080p "fast" frame: fits 1920x1080, keeps the aspect, never upscales, even."""
    f = min(1.0, FAST_MAX[0] / max(width, 1), FAST_MAX[1] / max(height, 1))
    return max(2, int(width * f) // 2 * 2), max(2, int(height * f) // 2 * 2)


def is_hdr(info: dict[str, Any]) -> bool:
    return (info.get("video") or {}).get("color_transfer") in HDR_TRANSFERS


def fast_differs(infos: list[dict[str, Any]]) -> bool:
    """Whether "fast" makes something other than "best": a source above 1080p, or HDR."""
    for i in infos:
        v = i.get("video") or {}
        if (v.get("width") or 0) > FAST_MAX[0] or (v.get("height") or 0) > FAST_MAX[1] or is_hdr(i):
            return True
    return False


def output_format(ff: FFmpegCfg, infos: list[dict[str, Any]]) -> tuple[str, str]:
    """(codec, transfer): hevc when asked or when a source is HDR; transfer '' = SDR."""
    hdr = [(i.get("video") or {}).get("color_transfer") for i in infos
           if (i.get("video") or {}).get("color_transfer") in ("smpte2084", "arib-std-b67")]
    transfer = str(hdr[0]) if hdr else ""
    codec = ff.video_codec if ff.video_codec != "auto" else ("hevc" if transfer else "h264")
    return codec, transfer if codec == "hevc" else ""


def _encoder_args(ff: FFmpegCfg, codec: str = "h264", transfer: str = "",
                  hdr_params: str = "") -> list[str]:
    color = []
    if transfer:  # keep HDR: BT.2020 primaries/matrix, PQ or HLG transfer
        color = ["-color_primaries", "bt2020", "-color_trc", transfer,
                 "-colorspace", "bt2020nc"]
    if codec == "hevc":
        pix = "p010le" if ff.nvenc else "yuv420p10le"
        if ff.nvenc:
            v = ["-c:v", "hevc_nvenc", "-preset", "p5", "-profile:v", "main10", "-rc", "vbr",
                 "-cq", str(ff.crf)]
        else:
            params = ["repeat-headers=1"]
            if transfer:
                params += ["hdr10=1" if transfer == "smpte2084" else "hdr10=0",
                           "colorprim=bt2020", f"transfer={transfer}", "colormatrix=bt2020nc"]
                if hdr_params and transfer == "smpte2084":
                    params.append(hdr_params)
            v = ["-c:v", "libx265", "-preset", ff.preset, "-crf", str(ff.crf),
                 "-x265-params", ":".join(params), "-tag:v", "hvc1"]
        return [*v, "-pix_fmt", pix, *color, "-c:a", "aac", "-b:a", ff.audio_bitrate]
    if ff.nvenc:
        v = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", str(ff.crf)]
    else:
        v = ["-c:v", "libx264", "-preset", ff.preset, "-crf", str(ff.crf)]
    return [*v, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", ff.audio_bitrate]


# Seeked inputs (.planning/seek-inputs.md): a re-encode opens a file once per cluster of
# nearby segments, seeked to just before the first, instead of decoding from 0:00.
SEEK_GAP = 120.0  # a segment this far past the previous one of its file starts a new input
SEEK_MARGIN = 15.0  # seek this much early: J-cut lead audio, keyframe-accurate seeking
MAX_INPUTS = 48  # more clusters than this: one input per file, to bound open decoders

At = tuple[int, float]  # (input index, the input's start time in the file)


def input_clusters(segs: list[Segment]) -> tuple[list[tuple[str, float]], list[At],
                                                 list[At | None]]:
    """(inputs [(file, seek offset)], each segment's input, each music bridge's input)."""
    def clusters(per_file: bool) -> tuple[list[tuple[str, float]], list[At], list[At | None]]:
        inputs: list[tuple[str, float]] = []
        last_end: dict[str, tuple[int, float]] = {}  # file -> (input index, latest end)
        at: list[At] = [(0, 0.0)] * len(segs)
        order = sorted(range(len(segs)), key=lambda k: (segs[k].file, segs[k].start))
        for k in order:
            s = segs[k]
            cur = last_end.get(s.file)
            if cur is None or (not per_file and s.start - cur[1] > SEEK_GAP):
                inputs.append((s.file, max(0.0, s.start - SEEK_MARGIN)))
                cur = (len(inputs) - 1, s.end)
            last_end[s.file] = (cur[0], max(cur[1], s.end))
            at[k] = (cur[0], inputs[cur[0]][1])
        bridge: list[At | None] = []
        for s in segs:
            a = (s.fx or {}).get("audio") or {}
            if s.audio_file and a.get("src"):
                inputs.append((s.audio_file, max(0.0, float(a.get("start", 0.0)) - SEEK_MARGIN)))
                bridge.append((len(inputs) - 1, inputs[-1][1]))
            else:
                bridge.append(None)
        return inputs, at, bridge

    found = clusters(per_file=False)
    return found if len(found[0]) <= MAX_INPUTS else clusters(per_file=True)


def _filter_script(segs: list[Segment], at: list[At], first: dict[str, Any],
                   audio: bool, fade: bool, audio_map: dict[str, int] | None = None,
                   pix_fmt: str = "yuv420p",
                   tonemap: frozenset[str] = frozenset()) -> str:
    w, h = first.get("width") or 1920, first.get("height") or 1080
    fps = round(first.get("fps") or 24, 3) or 24
    lines, vlabels, alabels = [], [], []
    # Picture and sound of a segment get the same length, counted from the planned start
    # and end: edges between frames would otherwise move them apart a little at each cut.
    f_end = frame_ends([s.duration for s in segs], fps)
    f_start = [0, *f_end[:-1]]
    # A crossfade lets the outgoing audio run d seconds past its video cut (silence once
    # the source file ends), so audio and video stay in sync.
    ext = [s.xfade_ms / 1000 for s in segs[1:]] + [0.0]
    a_end = [round((e / fps + x) * RATE) for e, x in zip(f_end, ext, strict=True)]
    for k, s in enumerate(segs):
        n, off = at[k]  # the segment's (seeked) input: its times are file time - off
        a_idx = (audio_map or {}).get(s.file, 0)
        tm = f"{TONEMAP}," if s.file in tonemap else ""
        frames = f_end[k] - f_start[k]
        dur = frames / fps
        samples = a_end[k] - round(f_start[k] / fps * RATE)
        vf = (f"[{n}:v:0]trim=start={s.start - off:.3f}:end={s.end - off:.3f},"
              f"setpts=PTS-STARTPTS,{tm}"
              f"fps={fps},{exact_frames(frames)},"
              f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
              f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format={pix_fmt}")
        af = (f"[{n}:a:{a_idx}]atrim=start={s.start - off:.3f}:"
              f"end={s.start + samples / RATE - off:.6f},"
              f"asetpts=PTS-STARTPTS,aresample={RATE},"
              f"aformat=sample_fmts=fltp:channel_layouts=stereo,{exact_samples(samples)}")
        if fade:
            d = round(min(FADE, dur / 2), 3)
            starts = k > 0 and segs[k - 1].episode_id != s.episode_id
            ends = k < len(segs) - 1 and segs[k + 1].episode_id != s.episode_id
            if starts:
                vf += f",fade=t=in:st=0:d={d}"
                af += f",afade=t=in:st=0:d={d}"
            if ends:
                vf += f",fade=t=out:st={dur - d:.3f}:d={d}"
                af += f",afade=t=out:st={dur - d:.3f}:d={d}"
        if s.xfade_ms > 0 and k:
            af += f",{CROSSFADE_PAD}"
        lines.append(f"{vf}[v{k}];")
        vlabels.append(f"[v{k}]")
        if audio:
            lines.append(f"{af}[a{k}];")
            alabels.append((f"[a{k}]", s.xfade_ms))
    lines.append(f"{''.join(vlabels)}concat=n={len(segs)}:v=1:a=0[v];")
    if not audio:
        return "\n".join(lines)[:-1] + "\n"
    # audio chain: pairwise concat for hard cuts, acrossfade where asked
    cur = alabels[0][0]
    for k, (label, xfade) in enumerate(alabels[1:], start=1):
        nxt = f"[ac{k}]"
        if xfade > 0:
            lines.append(f"{cur}{label}acrossfade=d={xfade / 1000:.6f},"
                         f"atrim=end_sample={a_end[k]}{nxt};")
        else:
            lines.append(f"{cur}{label}concat=n=2:v=0:a=1{nxt};")
        cur = nxt
    if len(alabels) == 1:
        lines.append(f"{alabels[0][0]}anull[a]")
    else:
        lines.append(f"{cur}anull[a]")
    return "\n".join(lines) + "\n"


def build_plan(
    cut: CutPlan,
    ff: FFmpegCfg,
    output: Path,
    workdir: Path,
    probe: Callable[[str], dict[str, Any]],
    titles: dict[str, str] | None = None,
    mode: Mode = "auto",
    audio_map: dict[str, int] | None = None,
    hdr_params: Callable[[str], str] | None = None,
    quality: Quality = "best",
) -> RenderPlan:
    segs = _join_adjacent(cut.segments)
    if not segs:
        raise ValueError("the cut is empty: nothing to render")
    infos = {f: probe(f) for f in dict.fromkeys(s.file for s in segs)}
    for s in segs:  # music bridges read audio from more files
        if s.audio_file and s.audio_file not in infos:
            infos[s.audio_file] = probe(s.audio_file)
    edited = any(s.fx for s in segs)
    first = infos[segs[0].file].get("video") or {}
    audio = all("audio" in i for i in infos.values())
    warnings = [] if audio else ["a file has no audio stream, so the output has no audio"]
    fade = cut.options.transition == "fade"
    # the concat demuxer cannot pick a different audio track per file
    track_pick = any(i > 0 for i in (audio_map or {}).values())
    xfade = any(s.xfade_ms > 0 for s in segs)  # audio crossfades need the filter graph

    why = compatible(list(infos.values()))
    fast = quality == "fast" and fast_differs(list(infos.values()))
    if fast:  # 1080p SDR H.264: always a re-encode
        why = why or "fast quality: 1080p"
        if mode == "copy":
            raise ValueError("cannot stream copy: fast quality re-encodes to 1080p")
        mode = "encode"
    if mode == "copy" and (why or fade or track_pick or xfade or edited):
        blockers = [why, "fade needs re-encoding" if fade else None,
                    "audio track selection needs re-encoding" if track_pick else None,
                    "audio crossfades need re-encoding" if xfade else None,
                    "edit operations need re-encoding" if edited else None]
        raise ValueError(f"cannot stream copy: {next(b for b in blockers if b)}")
    if mode == "auto":
        why = why or ("fade transitions need re-encoding" if fade else None)
        why = why or ("audio track selection needs re-encoding" if track_pick else None)
        why = why or ("audio crossfades need re-encoding" if xfade else None)
        why = why or ("edit operations need re-encoding" if edited else None)
        mode = "encode" if why else "copy"
    elif mode == "encode" and not fast:
        why = "re-encode requested"
    reason = "stream copy (files match)" if mode == "copy" else (why or "")
    chapters = chapters_for(segs, titles or {})
    total = sum(s.duration for s in segs)
    tmp = output.with_name(f"{output.stem}.part{output.suffix}")
    base = [ff.binary, "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats"]
    meta = ["-f", "ffmetadata", "-i", str(workdir / "chapters.ffmeta")]
    files = {"chapters.ffmeta": _ffmetadata(chapters)}
    tail = ["-movflags", "+faststart"] if output.suffix == ".mp4" else []

    if mode == "copy":
        listing = []
        for s in segs:
            listing += [f"file {_concat_quote(s.file)}", f"inpoint {s.start:.3f}",
                        f"outpoint {s.end:.3f}"]
        files["concat.txt"] = "\n".join(listing) + "\n"
        cmd = [*base, "-f", "concat", "-safe", "0", "-i", str(workdir / "concat.txt"), *meta,
               "-map", "0:v:0", *(["-map", "0:a:0"] if audio else []),
               "-map_metadata", "1", "-map_chapters", "1", "-c", "copy", *tail, str(tmp)]
    else:
        inputs, at, bridge = input_clusters(segs)
        codec, transfer = output_format(ff, list(infos.values()))
        tonemap: frozenset[str] = frozenset()
        if fast:
            w, h = fast_size(first.get("width") or 1920, first.get("height") or 1080)
            first = {**first, "width": w, "height": h}
            codec, transfer = "h264", ""
            tonemap = frozenset(f for f, i in infos.items() if is_hdr(i))
        pix = "yuv420p10le" if codec == "hevc" else "yuv420p"
        if edited:
            from .effects import Out, filter_script

            script, extra = filter_script(segs, at, bridge, first, audio, workdir,
                                          Out(pix, bool(transfer), tonemap), audio_map)
            files["filter.txt"] = script
            files.update(extra)
        else:
            files["filter.txt"] = _filter_script(segs, at, first, audio, fade, audio_map,
                                                 pix, tonemap)
        if fast:
            warnings.append(f"fast quality: {first['width']}x{first['height']} H.264"
                            + (", HDR tone-mapped to SDR" if tonemap else ""))
        hdrp = ""
        if transfer == "smpte2084" and hdr_params:
            src = next((f for f, i in infos.items()
                        if (i.get("video") or {}).get("color_transfer") == transfer), "")
            hdrp = hdr_params(src) if src else ""
        if transfer:
            warnings.append(f"keeps HDR ({'PQ' if transfer == 'smpte2084' else 'HLG'}, "
                            "BT.2020) with HEVC 10-bit"
                            + ("" if hdrp or transfer != "smpte2084"
                               else "; no mastering metadata found in the source"))
        cmd = [*base]
        for f, off in inputs:  # seeked: decoding starts near the segment, not at 0:00
            cmd += [*(["-ss", f"{off:.3f}"] if off > 0 else []), "-i", f]
        cmd += [*meta, "-filter_complex_script", str(workdir / "filter.txt"), "-map", "[v]",
                *(["-map", "[a]"] if audio else []),
                "-map_metadata", f"{len(inputs)}", "-map_chapters", f"{len(inputs)}",
                *_encoder_args(ff, codec, transfer, hdrp), *tail, str(tmp)]
    return RenderPlan(mode, reason, str(output), str(tmp), cmd, files, total, chapters, warnings)
