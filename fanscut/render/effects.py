"""Filter graph for timelines with edit operations (timeline/effects.py).

Plain segments never come here: render/plan.py keeps its stream-copy fast
path. Once any segment carries an operation, the whole part goes through one
filter_complex built from numbers only (no text from a recipe reaches the
graph except a title, which ffmpeg reads from a file we write).

Timing model. Segment k lasts d_k = (end - start) / speed + hold in the
output and starts at T_k = sum of earlier d, rounded to a whole output frame
(frame_ends). Its picture is held or cut to exactly that many frames and its
sound to the same length in samples, so a segment whose edges fall between
frames can't push picture and sound apart, however many there are:

* dissolve into k (duration x): segment k-1's video runs x past its cut,
  taken from the source when it has room (else the last frame is held), and
  xfade overlaps it: the overlap and the extension cancel out. Audio does the
  same (see join_sounds).
* J-cut on k (j): k's audio starts j early (from before its in-point) and
  k-1's audio stops j early. L-cut (l): k-1's audio runs l late, k's starts
  l late.
* music bridge: k's audio comes from audio.src at audio.start, for d_k, at
  normal speed; the picture's own audio is dropped.
* every audio piece gets 10 ms fades at hard joins so cuts don't click.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..models import Segment

FONT = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Inter-SemiBold.ttf"
DECLICK = 0.01
RATE = 48000  # output sample rate


# HDR (PQ / HLG) to SDR BT.709 per segment, for 1080p "fast" builds: linear light,
# BT.709 primaries, Hable curve. The same chain the frame grabs use.
TONEMAP = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
           "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


@dataclass
class Out:
    """What the encoder needs to know about the graph's output."""
    pix_fmt: str
    hdr: bool
    tonemap: frozenset[str] = frozenset()  # files whose HDR goes to SDR (quality "fast")


def _q(path: str | Path) -> str:
    """A path as a filter option value: forward slashes, ':' escaped, quoted."""
    p = str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    return f"'{p}'"


def atempo(speed: float) -> str:
    """atempo chain for any speed (each stage 0.5–2.0)."""
    parts, s = [], speed
    while s > 2.0:
        parts.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5")
        s /= 0.5
    if abs(s - 1.0) > 1e-6:
        parts.append(f"atempo={s:.6f}")
    return ",".join(parts)


def frame_ends(durations: list[float], fps: float) -> list[int]:
    """The output frame each segment ends on: its planned end, to the nearest frame.

    Rounding the running total, not each length, keeps every join within half a frame
    of its plan. A segment always gets at least one frame.
    """
    ends: list[int] = []
    t = 0.0
    for d in durations:
        t += d
        ends.append(max((ends[-1] if ends else 0) + 1, round(t * fps)))
    return ends


def exact_frames(n: int) -> str:
    """Filters that make a picture n frames long: extra ones go, the last one is held."""
    return f"tpad=stop_mode=clone:stop=-1,trim=end_frame={n}"


def exact_samples(n: int) -> str:
    """Filters that make a sound n samples long: cut, or filled with silence."""
    return f"apad,atrim=end_sample={n}"


def join_sounds(samples: list[int], overlap: list[int]) -> list[str]:
    """Filters that join the sounds [a0], [a1]... into [a].

    Sound k is samples[k] long, and its first overlap[k] samples fade in over the last
    ones of the sound before it. The overlap is cut out, faded and mixed on its own.
    ffmpeg's acrossfade is not used: where it puts the overlap depends on the ffmpeg
    version, and it can drop both sounds when the second one sits earlier in the file.
    """
    lines: list[str] = []
    order: list[str] = []
    for k, size in enumerate(samples):
        head = overlap[k]
        tail = overlap[k + 1] if k + 1 < len(samples) else 0
        parts = [(f"[a{k}h]", 0, head, "in"), (f"[a{k}b]", head, size - tail, ""),
                 (f"[a{k}t]", size - tail, size, "out")]
        parts = [p for p in parts if p[2] > p[1]]
        if head:
            lines.append(f"[a{k - 1}t][a{k}h]amix=inputs=2:duration=longest:normalize=0,"
                         f"{exact_samples(head)}[x{k}];")
            order.append(f"[x{k}]")
        if len(parts) == 1:
            order.append(f"[a{k}]")
            continue
        lines.append(f"[a{k}]asplit={len(parts)}"
                     + "".join(f"[a{k}s{i}]" for i in range(len(parts))) + ";")
        for i, (name, start, end, fade) in enumerate(parts):
            f = f",afade=t={fade}:ss=0:ns={end - start}:curve=tri" if fade else ""
            lines.append(f"[a{k}s{i}]atrim=start_sample={start}:end_sample={end},"
                         f"asetpts=N/SR/TB{f}{name};")
            if not fade:
                order.append(name)
    lines.append(f"{''.join(order)}concat=n={len(order)}:v=0:a=1[a]" if len(order) > 1
                 else f"{order[0]}anull[a]")
    return lines


def _grade(g: dict[str, float]) -> list[str]:
    out = []
    if "exposure" in g or "contrast" in g or "saturation" in g:
        # exposure in stops: scale brightness-ish via gamma; contrast/saturation direct
        gamma = 2 ** (-g.get("exposure", 0.0) / 2.2)
        out.append(f"eq=contrast={g.get('contrast', 1.0):.4f}:saturation="
                   f"{g.get('saturation', 1.0):.4f}:gamma={1 / gamma:.4f}")
    if g.get("temperature"):
        t = g["temperature"] / 100  # -0.5..0.5: warm (+) shifts red up, blue down
        out.append(f"colorbalance=rm={t:.4f}:bm={-t:.4f}:rh={t / 2:.4f}:bh={-t / 2:.4f}")
    return out


def filter_script(segs: list[Segment], at: list[tuple[int, float]],
                  bridge: list[tuple[int, float] | None], first: dict[str, Any],
                  audio: bool, workdir: Path,
                  out: Out, audio_map: dict[str, int] | None = None
                  ) -> tuple[str, dict[str, str]]:
    """(filter_complex script, extra work files) for an edited part."""
    w, h = first.get("width") or 1920, first.get("height") or 1080
    fps = round(first.get("fps") or 24, 3) or 24
    n = len(segs)
    fx = [s.fx or {} for s in segs]
    ends = frame_ends([s.duration for s in segs], fps)
    starts = [0, *ends[:-1]]
    frames = [e - s for s, e in zip(starts, ends, strict=True)]
    dur = [c / fps for c in frames]
    files: dict[str, str] = {}

    # transitions into k: dissolve overlaps, dip/fade are fades at the join
    xd = [0] * (n + 1)  # dissolve into k, in frames; k-1's picture runs that much longer
    for k in range(1, n):
        t = fx[k].get("transition") or {}
        if t.get("type") == "dissolve":
            xd[k] = min(max(1, round(t["duration"] * fps)), frames[k - 1] // 2, frames[k] // 2)

    lines: list[str] = []
    for k, s in enumerate(segs):
        f = fx[k]
        sp = f.get("speed", 1.0)
        v = f.get("video") or {}
        # a dissolve shows the source past the cut, unless the last frame is already held
        src_end = s.end + (0.0 if f.get("hold") else xd[k + 1] / fps * sp)
        n_in, off = at[k]  # the segment's (seeked) input: its times are file time - off
        chain = [f"trim=start={s.start - off:.3f}:end={src_end - off:.3f}",
                 "setpts=PTS-STARTPTS"]
        if s.file in out.tonemap:
            chain.append(TONEMAP)
        if sp != 1.0:
            chain.append(f"setpts=PTS/{sp:.6f}")
        # hold, a dissolve past the end of the file and edges between frames all land here
        chain += [f"fps={fps}", exact_frames(frames[k] + xd[k + 1])]
        if v.get("crop"):
            x, y, cw, ch = v["crop"]
            chain.append(f"crop=iw*{cw:.5f}:ih*{ch:.5f}:iw*{x:.5f}:ih*{y:.5f}")
        if v.get("mirror"):
            chain.append("hflip")
        chain += [f"scale={w}:{h}:force_original_aspect_ratio=decrease",
                  f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2", "setsar=1"]
        chain += _grade(v.get("grade") or {})
        chain.append(f"format={out.pix_fmt}")
        fin = v.get("fade_in", 0.0)
        fout = v.get("fade_out", 0.0)
        t_in = f.get("transition") or {}
        if t_in.get("type") in ("dip", "fade"):
            fin = max(fin, t_in["duration"] / 2)
        if k + 1 < n:
            t_next = fx[k + 1].get("transition") or {}
            if t_next.get("type") in ("dip", "fade"):
                fout = max(fout, t_next["duration"] / 2)
        if fin:
            chain.append(f"fade=t=in:st=0:d={min(fin, dur[k]):.3f}")
        if fout:
            d = min(fout, dur[k])
            chain.append(f"fade=t=out:st={dur[k] - d:.3f}:d={d:.3f}")
        if f.get("title"):
            tf = workdir / f"title{k}.txt"
            files[tf.name] = f["title"]["text"]
            td = min(f["title"]["duration"], dur[k])
            ramp = min(0.5, td / 4)
            alpha = (f"if(lt(t\\,{ramp:.3f})\\,t/{ramp:.3f}\\,if(lt(t\\,{td - ramp:.3f})\\,1\\,"
                     f"max(0\\,({td:.3f}-t)/{ramp:.3f})))")
            chain.append(f"drawtext=fontfile={_q(FONT)}:textfile={_q(tf)}:fontcolor=white:"
                         f"fontsize=h*0.045:x=w*0.06:y=h*0.84:alpha='{alpha}':"
                         f"enable='lt(t\\,{td:.3f})':shadowcolor=black@0.6:shadowx=2:shadowy=2")
        chain.append("settb=AVTB")  # what concat puts out: xfade needs both sides alike
        lines.append(f"[{n_in}:v:0]{','.join(chain)}[v{k}];")

    # join video: xfade where a dissolve asks, else concat
    cur = "[v0]"
    for k in range(1, n):
        nxt = f"[vj{k}]"
        if xd[k]:
            # half a frame early, so rounding can't start the overlap one frame late
            lines.append(f"{cur}[v{k}]xfade=transition=fade:duration={xd[k] / fps:.6f}:"
                         f"offset={(starts[k] - 0.5) / fps:.6f}{nxt};")
        else:
            lines.append(f"{cur}[v{k}]concat=n=2:v=1:a=0{nxt};")
        cur = nxt
    lines.append(f"{cur}null[v];" if audio else f"{cur}null[v]")
    if not audio:
        return "\n".join(lines) + "\n", files

    # audio pieces
    lead = [0.0] * n     # extra audio before the in-point (J-cut on k)
    tail = [0.0] * n     # extra audio after the out-point (L-cut on k+1)
    cut_head = [0.0] * n
    cut_tail = [0.0] * n
    axf = [0.0] * n      # crossfade into k
    for k in range(1, n):
        j, ll = fx[k].get("j_cut", 0.0), fx[k].get("l_cut", 0.0)
        j = min(j, dur[k - 1] / 2)
        ll = min(ll, dur[k] / 2)
        lead[k] += j
        cut_tail[k - 1] += j
        tail[k - 1] += ll
        cut_head[k] += ll
        axf[k] = max(segs[k].xfade_ms / 1000, xd[k] / fps)
    samples = [round((ends[k] / fps + tail[k] - cut_tail[k]) * RATE)
               - round((starts[k] / fps + cut_head[k] - lead[k]) * RATE) for k in range(n)]
    # a sound can't take longer to fade in than it lasts
    overlap = [min(round(x * RATE), size) for x, size in zip(axf, samples, strict=True)]
    # the overlap is real sound from after the out-point
    samples = [size + x for size, x in zip(samples, [*overlap[1:], 0], strict=True)]
    for k, s in enumerate(segs):
        f = fx[k]
        a = f.get("audio") or {}
        sp = f.get("speed", 1.0)
        length = samples[k] / RATE
        if a.get("src") and s.audio_file and bridge[k] is not None:
            b_in, b_off = bridge[k]  # type: ignore[misc]
            a0 = a.get("start", 0.0) - lead[k] + cut_head[k]
            src = f"[{b_in}:a:{(audio_map or {}).get(s.audio_file, 0)}]"
            chain = [f"atrim=start={max(a0, 0) - b_off:.3f}:end={max(a0, 0) + length - b_off:.6f}",
                     "asetpts=PTS-STARTPTS"]
        else:
            a0 = s.start + (cut_head[k] - lead[k]) * sp
            a1 = a0 + (length - f.get("hold", 0.0)) * sp  # a held frame is silent
            n_in, off = at[k]
            src = f"[{n_in}:a:{(audio_map or {}).get(s.file, 0)}]"
            chain = [f"atrim=start={max(a0, 0) - off:.3f}:end={a1 - off:.6f}",
                     "asetpts=PTS-STARTPTS"]
            if sp != 1.0:
                chain.append(atempo(sp))
        chain += [f"aresample={RATE}", "aformat=sample_fmts=fltp:channel_layouts=stereo",
                  exact_samples(samples[k])]
        if a.get("volume") is not None:
            chain.append(f"volume={a['volume']:.4f}")
        fi = max(a.get("fade_in", 0.0), DECLICK if not axf[k] else 0.0)
        fo = max(a.get("fade_out", 0.0), DECLICK if (k + 1 >= n or not axf[k + 1]) else 0.0)
        t_in = f.get("transition") or {}
        if t_in.get("type") in ("dip", "fade"):
            fi = max(fi, t_in["duration"] / 2)
        if k + 1 < n and (fx[k + 1].get("transition") or {}).get("type") in ("dip", "fade"):
            fo = max(fo, fx[k + 1]["transition"]["duration"] / 2)
        if fi:
            chain.append(f"afade=t=in:st=0:d={min(fi, length):.3f}")
        if fo:
            chain.append(f"afade=t=out:st={max(length - fo, 0):.3f}:d={min(fo, length):.3f}")
        lines.append(f"{src}{','.join(chain)}[a{k}];")
    lines += join_sounds(samples, overlap)
    return "\n".join(lines) + "\n", files
