"""Turn a cut list into ffmpeg commands without running anything.

Fast path: stream copy through the concat demuxer (inpoint/outpoint). That starts
at keyframes (copying.py), so edges are a little loose, and it needs every file to
share codecs and shape. Otherwise one filter_complex trims and joins everything and
re-encodes (libx264, or NVENC if configured), which is frame accurate.

One command does one thing after another and leaves most of a PC idle, so the picture of
anything longer than a few minutes is made in pieces, some at a time (run.py), and the
whole sound next to them. The last command joins it all without encoding again. A piece
only reads a few files, because an open 4K film takes about a gigabyte of memory, and one
that is in the film from before is copied out of it (reuse.py).
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from itertools import accumulate
from pathlib import Path
from typing import Any, Literal

from ..config import FFmpegCfg
from ..models import Segment
from ..planner import CutPlan
from . import effects, ffmpeg, reuse
from .effects import (
    RATE,
    STEREO,
    SURROUND,
    OnCard,
    Out,
    Scenes,
    exact_frames,
    exact_samples,
    fit,
    frame_ends,
    off_card,
    to_sdr,
)

FADE = 0.5
SURROUND_BITRATE = "640k"  # the most AC-3 takes
Mode = Literal["auto", "copy", "encode"]


@dataclass
class Piece:
    """A stretch of the picture, encoded on its own; or the whole sound."""
    command: list[str]
    seconds: float
    path: str = ""
    plain: list[str] = field(default_factory=list)  # the same without the graphics card reading
    frames: int = 0
    copy: list[str] = field(default_factory=list)  # takes it from the film that is there
    copy_from: float = 0.0  # where it starts in that film
    copied: bool | None = None  # whether it did: known once the plan is run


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
    pieces: list[Piece] = field(default_factory=list)  # to encode before `command` joins them
    sound: Piece | None = None  # made next to the pieces
    on_card: bool = False  # the graphics card encodes
    tables: dict[str, tuple[str, str]] = field(default_factory=dict)
    # ^ work-dir file name -> (HDR film, its transfer): colour tables to make first
    pieces_dir: str = ""  # where they go: next to the output, they are as large as it is
    surround: bool = False  # re-encoded sound is 5.1, not stereo
    probe_binary: str = "ffprobe"
    codec: str = "h264"
    old: reuse.Film | None = None  # the film that some pieces are copied from
    fps: float = 0.0
    made: list[reuse.Old] = field(default_factory=list)  # its own pieces, for the next build
    scenes: list[Segment] = field(default_factory=list)  # to copy, see copying.settle
    titles: dict[str, str] = field(default_factory=dict)  # of the chapters
    comment: str = ""
    settled: bool = False  # `scenes` start where a copy can start

    @property
    def copied_seconds(self) -> float:
        """How much of the picture is not encoded (before it is run: how much need not be)."""
        return sum(p.seconds for p in self.pieces
                   if (p.copy if p.copied is None else p.copied))

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode, "reason": self.reason, "output": self.output,
            "command": self.command, "files": self.files,
            "total_seconds": round(self.total_seconds, 3), "chapters": self.chapters,
            "warnings": self.warnings, "cache_key": self.cache_key,
            "pieces": [p.command for p in self.pieces],
            "sound": self.sound.command if self.sound else [],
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


def unfinished(output: Path) -> Path:
    """What a film is called until it is done."""
    return output.with_name(f"{output.stem}.part{output.suffix}")


def concat_quote(path: str) -> str:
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


def _is_whole(s: Segment, info: dict[str, Any]) -> bool:
    length = info.get("duration") or 0
    return bool(s.start <= EDGE and length and s.end >= length - EDGE)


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


def chapter_file(chapters: list[dict[str, Any]], comment: str = "") -> str:
    lines = [";FFMETADATA1", *([f"comment={_meta_escape(comment)}"] if comment else [])]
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


def _picture_args(ff: FFmpegCfg, codec: str = "h264", transfer: str = "",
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
        return [*v, "-pix_fmt", pix, *color]
    if ff.nvenc:
        v = ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", str(ff.crf)]
    else:
        v = ["-c:v", "libx264", "-preset", ff.preset, "-crf", str(ff.crf)]
    return [*v, "-pix_fmt", "yuv420p"]


# Seeked inputs (.planning/seek-inputs.md): a re-encode opens a file once per run of nearby
# segments, seeked to just before the first, instead of decoding from 0:00. A run only goes
# forwards. Reading a scene before the cut gets to it means keeping it in memory until then,
# as raw pictures: a few minutes of a film that plays out of order would fill a PC.
SEEK_GAP = 120.0  # a segment this far past the previous one of its run starts a new input
SEEK_BACK = 2.0  # nor may it start more than this before the end of that one
EDGE = 0.1  # seconds: this close to it is the start or the end of a file
SEEK_MARGIN = 15.0  # seek this much early: J-cut lead audio, keyframe-accurate seeking
# What is read but not used is decoded all the same. That costs nothing for sound; a minute
# of 4K takes as long as opening the file again a few times.
PICTURE_GAP = 20.0
PICTURE_MARGIN = 2.0
MAX_INPUTS = 100  # more than this: one input per file, to bound the length of the command

At = tuple[int, float]  # (input index, the input's start time in the file)


def input_clusters(segs: list[Segment], sound: bool = True
                   ) -> tuple[list[tuple[str, float]], list[At], list[At | None]]:
    """(inputs [(file, seek offset)], each segment's input, each music bridge's input).
    The bridges have no input without `sound`: only their sound is read."""
    inputs: list[tuple[str, float]] = []
    gap, margin = (SEEK_GAP, SEEK_MARGIN) if sound else (PICTURE_GAP, PICTURE_MARGIN)

    def opened(file: str, start: float) -> At:
        inputs.append((file, max(0.0, start - margin)))
        return len(inputs) - 1, inputs[-1][1]

    at: list[At] = []
    ends: list[float] = []  # per input: where its last segment ends
    for s in segs:
        near = [n for n, (f, _) in enumerate(inputs)
                if f == s.file and -SEEK_BACK <= s.start - ends[n] <= gap]
        if near:
            n = max(near, key=lambda n: ends[n])
            at.append((n, inputs[n][1]))
            ends[n] = max(ends[n], s.end)
        else:
            at.append(opened(s.file, s.start))
            ends.append(s.end)
    if len(inputs) > MAX_INPUTS:
        inputs.clear()
        starts: dict[str, float] = {}
        for s in segs:
            starts[s.file] = min(s.start, starts.get(s.file, s.start))
        per_file = {f: opened(f, start) for f, start in starts.items()}
        at = [per_file[s.file] for s in segs]
    bridge: list[At | None] = []
    for s in segs:
        a = (s.fx or {}).get("audio") or {}
        bridge.append(opened(s.audio_file, float(a.get("start", 0.0)))
                      if sound and s.audio_file and a.get("src") else None)
    return inputs, at, bridge


# Decoding many files at once takes memory by the size of their picture. A piece opens two
# 4K films (about 2 GB) or eight files in 1080p at most, and up to three are made at once.
OPEN_PIXELS = 2 * 3840 * 2160
LEAST_PIXELS = 1920 * 1080  # a smaller picture counts as this: each file has its threads too
# Short enough that all of them end at about the same time, and that little is encoded again
# when something changed; long enough that starting ffmpeg is a small part of it.
PIECE_SECONDS = 120.0


def split(segs: list[Segment], groups: list[tuple[int, int]], pixels: Callable[[str], int],
          longest: float = math.inf) -> list[tuple[int, int]]:
    """(first, last) segment of each piece: as many groups as OPEN_PIXELS lets be open, and
    as last no longer than that. A group is never split, so one that is over it on its own
    is a piece of its own."""
    def opened(first: int, last: int) -> int:
        return sum(pixels(f) for f, _ in input_clusters(segs[first:last + 1], sound=False)[0])

    pieces: list[tuple[int, int]] = []
    for first, last in groups:
        if (pieces and sum(s.duration for s in segs[pieces[-1][0]:last + 1]) <= longest
                and opened(pieces[-1][0], last) <= OPEN_PIXELS):
            pieces[-1] = (pieces[-1][0], last)
        else:
            pieces.append((first, last))
    return pieces


# With NVENC on, the card decodes too: it reads 4K AV1 several times faster than a processor.
# ffmpeg falls back on its own when the card can't read a file, except for AV1 (see run.py)
# and for pictures that should stay on the card.
ON_CARD = ["-hwaccel", "cuda"]
STAYS = [*ON_CARD, "-hwaccel_output_format", "cuda"]
CARD_READS = {("h264", "yuv420p"): "nv12", ("hevc", "yuv420p"): "nv12",
              ("hevc", "yuv420p10le"): "p010le", ("av1", "yuv420p"): "nv12",
              ("av1", "yuv420p10le"): "p010le"}


def _input_args(inputs: list[tuple[str, float]], on_card: bool = False,
                stays: dict[str, OnCard] | None = None) -> list[str]:
    """Seeked: decoding starts near the segment, not at 0:00."""
    return [x for f, off in inputs
            for x in (*(STAYS if f in (stays or {}) else ON_CARD if on_card else []),
                      *(["-ss", f"{off:.3f}"] if off > 0 else []), "-i", f)]


def without_card(command: list[str]) -> list[str]:
    """The same command, decoding on the processor."""
    return [x for before, x in zip(["", *command], command, strict=False)
            if "-hwaccel" not in (before, x)]


def _scenes(segs: list[Segment], at: list[At], first: dict[str, Any],
            audio: bool, fade: bool, out: Out, audio_map: dict[str, int] | None = None,
            ends: list[int] | None = None) -> Scenes:
    """The filters of segments without edit operations; they end on these frames."""
    w, h = first.get("width") or 1920, first.get("height") or 1080
    fps = round(first.get("fps") or 24, 3) or 24
    pictures, sounds = [], []
    # Picture and sound of a segment get the same length, counted from the planned start
    # and end: edges between frames would otherwise move them apart a little at each cut.
    f_end = ends or frame_ends([s.duration for s in segs], fps)
    f_start = [0, *f_end[:-1]]
    # A crossfade lets the outgoing audio run d seconds past its video cut (silence once
    # the source file ends), so audio and video stay in sync.
    # A sound can't take longer to fade in than it lasts.
    lengths = [round(e / fps * RATE) - round(s / fps * RATE)
               for s, e in zip(f_start, f_end, strict=True)]
    overlap = [min(round(s.xfade_ms / 1000 * RATE), size) if k else 0
               for k, (s, size) in enumerate(zip(segs, lengths, strict=True))]
    sound = [size + x for size, x in zip(lengths, [*overlap[1:], 0], strict=True)]
    for k, s in enumerate(segs):
        n, off = at[k]  # the segment's (seeked) input: its times are file time - off
        a_idx = (audio_map or {}).get(s.file, 0)
        sdr = s.file in out.tonemap
        # after the scale: it is the slowest step by far
        tm = f"{to_sdr(s.file, out)}," if sdr else ""
        fetch = "".join(f"{x}," for x in off_card(out.card.get(s.file), w, h)[0])
        frames = f_end[k] - f_start[k]
        dur = frames / fps
        vf = (f"[{n}:v:0]trim=start={s.start - off:.3f}:end={s.end - off:.3f},"
              f"setpts=PTS-STARTPTS,{fetch}"
              f"fps={fps},{exact_frames(frames)},{fit(w, h, even=sdr)},{tm}"
              f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format={out.pix_fmt}")
        af = (f"[{n}:a:{a_idx}]atrim=start={s.start - off:.3f}:"
              f"end={s.start + sound[k] / RATE - off:.6f},"
              f"asetpts=PTS-STARTPTS,aresample={RATE},"
              f"aformat=sample_fmts=fltp:channel_layouts={out.layout},{exact_samples(sound[k])}")
        if fade:
            d = round(min(FADE, dur / 2), 3)
            opens = k > 0 and segs[k - 1].episode_id != s.episode_id
            closes = k < len(segs) - 1 and segs[k + 1].episode_id != s.episode_id
            if opens:
                vf += f",fade=t=in:st=0:d={d}"
                af += f",afade=t=in:st=0:d={d}"
            if closes:
                vf += f",fade=t=out:st={dur - d:.3f}:d={d}"
                af += f",afade=t=out:st={dur - d:.3f}:d={d}"
        pictures.append(vf)
        sounds.append(af)
    made = Scenes(fps, [*f_start, f_end[-1]], pictures, [0] * len(segs))
    if audio:
        made.sounds, made.samples, made.overlap = sounds, sound, overlap
    return made


def _stays_on_card(infos: dict[str, dict[str, Any]], out: dict[str, Any]) -> dict[str, OnCard]:
    """The files whose pictures get smaller, as far as the graphics card can read them."""
    found = {}
    for file, info in infos.items():
        v = info.get("video") or {}
        w, h = int(v.get("width") or 0), int(v.get("height") or 0)
        fetched = CARD_READS.get((str(v.get("codec")), str(v.get("pix_fmt"))))
        if fetched and (w > (out.get("width") or 1920) or h > (out.get("height") or 1080)):
            found[file] = OnCard(w, h, fetched)
    return found


def _surround(segs: list[Segment], infos: dict[str, dict[str, Any]],
              audio_map: dict[str, int]) -> bool:
    """Whether a sound the cut plays has more than two channels."""
    for file in dict.fromkeys(s.audio_file or s.file for s in segs):
        tracks = infos[file].get("audio_tracks") or [infos[file].get("audio") or {}]
        track = tracks[min(audio_map.get(file, 0), len(tracks) - 1)]
        if (track.get("channels") or 0) > 2:
            return True
    return False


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
    old: reuse.Film | None = None,
    stereo: bool = False,
    comment: str = "",
    exact: bool = False,
) -> RenderPlan:
    """`exact`: scenes have to start and end where they say, so in auto mode only whole files
    are copied."""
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
        why = why or ("the sound becomes stereo" if stereo and audio and _surround(
            segs, infos, audio_map or {}) else None)
        why = why or ("scenes start or end in the middle of a film" if exact and not all(
            _is_whole(s, infos[s.file]) for s in segs) else None)
        mode = "encode" if why else "copy"
    elif mode == "encode" and not fast:
        why = "re-encode requested"
    reason = "stream copy (files match)" if mode == "copy" else (why or "")
    chapters = chapters_for(segs, titles or {})
    total = sum(s.duration for s in segs)
    tmp = unfinished(output)
    base = [ff.binary, "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats"]
    meta = ["-f", "ffmetadata", "-i", str(workdir / "chapters.ffmeta")]
    files = {"chapters.ffmeta": chapter_file(chapters, comment)}
    tail = ["-movflags", "+faststart"] if output.suffix == ".mp4" else []
    pieces: list[Piece] = []
    pieces_dir: Path | None = None
    surround = False
    codec, fps, mine = "h264", 0.0, []
    alongside: Piece | None = None
    tables: dict[str, tuple[str, str]] = {}

    if mode == "copy":
        listing = []
        for s in segs:
            listing += [f"file {concat_quote(s.file)}", f"inpoint {s.start:.3f}",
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
        six = audio and _surround(segs, infos, audio_map or {})
        surround = six and not stereo
        layout = SURROUND if surround else STEREO
        by_filters = Out(pix, effects.WHITE.get(transfer, "white"), tonemap, layout)
        for i, f in enumerate(sorted(tonemap), 1):
            tables[f"colours{i}.cube"] = (f, str(infos[f]["video"]["color_transfer"]))
        plain = replace(by_filters, tables={f: str(workdir / name)
                                            for name, (f, _) in tables.items()})
        on_card = replace(plain, card=_stays_on_card(infos, first) if ff.nvenc else {})

        def made(at: list[At], ends: list[int] | None = None, out: Out = plain) -> Scenes:
            got = (effects.scenes(segs, at, bridge, first, audio, workdir, out, audio_map, ends)
                   if edited else _scenes(segs, at, first, audio, fade, out, audio_map, ends))
            got.ceiling = six and stereo
            return got

        whole = made(at)
        files.update(whole.files)
        fps = whole.fps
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
        def pixels(file: str) -> int:
            v = infos[file].get("video") or {}
            return max(LEAST_PIXELS, int(v.get("width") or 0) * int(v.get("height") or 0))

        picture_args = _picture_args(ff, codec, transfer, hdrp)
        if surround:
            warnings.append("keeps surround sound: 5.1 in AC-3")
        encoder = (["ac3", "-b:a", SURROUND_BITRATE] if surround
                   else ["aac", "-b:a", ff.audio_bitrate])
        sound_args = [*(["-map", "[a]"] if audio else []), "-c:a", *encoder]
        graph_from = ffmpeg.graph_option(ff)
        script = [graph_from, str(workdir / "filter.txt")]
        groups = whole.groups()
        spans: list[tuple[tuple[int, int], reuse.Old | None]] = [
            (s, None) for s in split(segs, groups, pixels, PIECE_SECONDS)]
        in_pieces = len(spans) > 1 or total > PIECE_SECONDS
        if in_pieces:
            # The table and the card make the same picture, so they don't count: a film from
            # before them, or from a PC without the card, can be copied from as well.
            alone = made([(0, 0.0)] * len(segs),
                         list(accumulate(max(1, round(s.duration * fps)) for s in segs)),
                         by_filters)
            shown = reuse.shown(alone, segs, groups, picture_args)
            if old and old.fps == fps:
                spans = reuse.spans(groups, shown, old, lambda g: split(segs, g, pixels,
                                                                         PIECE_SECONDS))
        ends = None
        if any(o for _, o in spans):  # the copied segments keep the frames they have
            lengths = [s.duration for s in segs]
            spans, fixed = reuse.fitted(spans, lengths, fps)
            ends = frame_ends(lengths, fps, fixed)
            whole = made(at, ends)
        if not in_pieces:
            graph = whole.picture(0, len(segs) - 1)
            if audio:
                graph = [*graph[:-1], graph[-1] + ";", *whole.sound()]
            read, args = _input_args(inputs, ff.nvenc), ["-map", "[v]", *picture_args, *sound_args]
            n = len(inputs)
        else:
            pieces_dir = reuse.beside(output)
            at = []
            read_by = []
            for (a, b), _old in spans:
                opened, seek, _ = input_clusters(segs[a:b + 1], sound=False)
                read_by.append(opened)
                at += seek
            apart, apart_plain = made(at, ends, on_card), made(at, ends)
            # Joining takes the clock of the first piece for all of them, so they need the same:
            # a frame is 1000 ticks (fps has three decimals).
            clock = ["-video_track_timescale", str(round(fps * 1000))]
            listing = ["ffconcat version 1.0"]
            for i, (((a, b), there), opened) in enumerate(zip(spans, read_by, strict=True), 1):
                name, path = f"piece{i}.txt", pieces_dir / f"{i:04d}.mp4"
                frames = whole.starts[b + 1] - whole.starts[a]
                seconds = frames / fps
                files[name] = "\n".join(apart.picture(a, b)) + "\n"
                ends_with = ["-map", "[v]", *picture_args, *clock, str(path)]
                piece = Piece([*base, *_input_args(opened, ff.nvenc, on_card.card),
                               graph_from, str(workdir / name), *ends_with],
                              seconds, str(path), frames=frames)
                if ff.nvenc:
                    files[f"plain{i}.txt"] = "\n".join(apart_plain.picture(a, b)) + "\n"
                    piece.plain = [*base, *_input_args(opened), graph_from,
                                   str(workdir / f"plain{i}.txt"), *ends_with]
                if old and there:
                    files[f"copy{i}.txt"] = reuse.copy_list(old, there, concat_quote)
                    piece.copy_from = there.start / fps
                    piece.copy = [*base, "-f", "concat", "-safe", "0",
                                  "-i", str(workdir / f"copy{i}.txt"), "-map", "0:v:0",
                                  "-c", "copy", "-frames:v", str(frames), *clock, str(path)]
                pieces.append(piece)
                mine.append(reuse.Old([x for x, g in zip(shown, groups, strict=True)
                                       if a <= g[0] <= b],
                                      [whole.starts[k + 1] - whole.starts[k]
                                       for k in range(a, b + 1)], whole.starts[a]))
                listing += [f"file {concat_quote(str(path))}", f"duration {seconds:.6f}"]
            files["pieces.txt"] = "\n".join(listing) + "\n"
            graph = whole.sound()
            # An encoded sound starts a few ms before 0:00, and has to keep doing so
            read = ["-copyts", "-f", "concat", "-safe", "0", "-i", str(workdir / "pieces.txt")]
            args = ["-map", "0:v:0", "-c:v", "copy",
                    *(["-tag:v", "hvc1"] if codec == "hevc" else [])]
            if audio:
                heard = pieces_dir / f"sound{output.suffix}"
                alongside = Piece([*base, *_input_args(inputs), *script, *sound_args, str(heard)],
                                  whole.starts[-1] / fps, str(heard))
                read += ["-i", str(heard)]
                args += ["-map", "1:a:0", "-c:a", "copy"]
            n = 2 if audio else 1
        if graph:
            files["filter.txt"] = "\n".join(graph) + "\n"
        cmd = [*base, *read, *meta, *(script if graph and not in_pieces else []), *args,
               "-map_metadata", f"{n}", "-map_chapters", f"{n}", *tail, str(tmp)]
    return RenderPlan(mode, reason, str(output), str(tmp), cmd, files, total, chapters, warnings,
                      pieces=pieces, pieces_dir=str(pieces_dir) if pieces_dir else "",
                      surround=surround, probe_binary=ff.probe_binary, codec=codec, old=old,
                      fps=fps, made=mine, sound=alongside, on_card=mode == "encode" and ff.nvenc,
                      tables=tables, scenes=segs if mode == "copy" else [], titles=titles or {},
                      comment=comment)
