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

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import ImageFont

from ..models import Segment

FONT = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Inter-SemiBold.ttf"
END_FADE = 1.0  # how long a picture takes to go before an end title
# The white of a page (203 nits) in HDR, by transfer: full white is as bright as the TV can go
WHITE = {"smpte2084": "0x949494", "arib-std-b67": "0xBFBFBF"}
DECLICK = 0.01
RATE = 48000  # output sample rate
STEREO = "stereo"
SURROUND = "5.1(side)"  # the way ffmpeg reads AC-3, so those sources pass unmixed


# HDR (PQ / HLG) to SDR BT.709 per segment, for 1080p "fast" builds: linear light,
# BT.709 primaries, Hable curve. The same chain the frame grabs use.
TONEMAP = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
           "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
# How much smaller the graphics card makes a picture at most: it looks at a few pixels
# around each new one, so a picture that shrinks more would lose fine lines.
CARD_SHRINKS = 0.45


@dataclass
class OnCard:
    """A file whose pictures the graphics card reads and keeps, until a filter fetches them."""
    width: int
    height: int
    pix_fmt: str  # what they are when they come off it


@dataclass
class Out:
    """What the encoder needs to know about the graph's output."""
    pix_fmt: str
    white: str = "white"  # for text
    tonemap: frozenset[str] = frozenset()  # files whose HDR goes to SDR (quality "fast")
    layout: str = STEREO
    tables: dict[str, str] = field(default_factory=dict)  # of those: the file's colour table
    card: dict[str, OnCard] = field(default_factory=dict)


def _q(path: str | Path) -> str:
    """A path as a filter option value: forward slashes, ':' and "'" escaped, quoted. A "'"
    can't be inside quotes, so they stop for it (a user folder can be called O'Brien)."""
    p = str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'\\''")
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


def frame_ends(durations: list[float], fps: float,
               fixed: dict[int, int] | None = None) -> list[int]:
    """The output frame each segment ends on: its planned end, to the nearest frame.

    Rounding the running total, not each length, keeps every join within half a frame
    of its plan. A segment always gets at least one frame. `fixed` segments are made
    already and keep their number of frames; the next one makes up for the difference.
    """
    ends: list[int] = []
    t = 0.0
    for k, d in enumerate(durations):
        t += d
        last = ends[-1] if ends else 0
        ends.append(last + fixed[k] if fixed and k in fixed else max(last + 1, round(t * fps)))
    return ends


def exact_frames(n: int) -> str:
    """Filters that make a picture n frames long: extra ones go, the last one is held."""
    return f"tpad=stop_mode=clone:stop=-1,trim=end_frame={n}"


def exact_samples(n: int) -> str:
    """Filters that make a sound n samples long: cut, or filled with silence."""
    return f"apad,atrim=end_sample={n}"


def sound_shifts(segs: list[Segment], dur: list[float]) -> list[float]:
    """How much later than its picture each segment's sound starts, in seconds.

    A J-cut starts it early (below zero), an L-cut late. The sound before it stops at the
    same moment, so entry k + 1 is also where sound k ends; the last entry is the end.
    """
    out = [0.0] * (len(segs) + 1)
    for k in range(1, len(segs)):
        fx = segs[k].fx or {}
        out[k] = (min(fx.get("l_cut", 0.0), dur[k] / 2)
                  - min(fx.get("j_cut", 0.0), dur[k - 1] / 2))
    return out


def heard_from(s: Segment) -> tuple[str, float]:
    """The file a segment's sound is in, and where in it the sound is planned to start."""
    a = (s.fx or {}).get("audio") or {}
    if a.get("src") and s.audio_file:
        return s.audio_file, a.get("start", 0.0)
    return s.file, s.start


def carries_on(last: Segment, s: Segment, stopped: float, within: float) -> bool:
    """Whether the sound of `s` is the one of `last` going on: a song under many scenes, or
    one scene in two parts. `last` stopped there in its file; `s` starts that close to it."""
    (last_file, _), (file, start) = heard_from(last), heard_from(s)
    before, after = last.fx or {}, s.fx or {}
    a, b = before.get("audio") or {}, after.get("audio") or {}
    return (file == last_file and abs(start - stopped) <= within
            and a.get("volume", 1.0) == b.get("volume", 1.0)
            and not a.get("fade_out") and not b.get("fade_in")
            and (after.get("transition") or {}).get("type") not in ("dip", "fade")
            # a sound of its own is slower too, and silent while the last frame is held
            and (bool(a.get("src")) or not (before.get("speed", 1.0) != 1.0 or before.get("hold")))
            and (bool(b.get("src")) or after.get("speed", 1.0) == 1.0))


def sound_starts(segs: list[Segment], starts: list[int], fps: float
                 ) -> tuple[list[float], list[bool]]:
    """Where in its file each segment's sound starts, and whether it is the one before it
    that carries on.

    Scenes end on frames, so a sound can be a little shorter or longer than planned. One
    that carries on goes on from where it stopped, not from its planned start: nothing is
    skipped or heard twice. It is never more than a frame from its plan.
    """
    at: list[float] = []
    on: list[bool] = []
    for k, s in enumerate(segs):
        stopped = at[k - 1] + (starts[k] - starts[k - 1]) / fps if k else 0.0
        on.append(k > 0 and carries_on(segs[k - 1], s, stopped, 1 / fps))
        at.append(stopped if on[k] else heard_from(s)[1])
    return at, on


def join_sounds(samples: list[int], overlap: list[int]) -> list[str]:
    """Filters that join the sounds [a0], [a1]... into [a].

    Sound k is samples[k] long, and its first overlap[k] samples fade in over the last
    ones of the sound before it. The overlap is cut out, faded and mixed on its own.
    ffmpeg's acrossfade is not used: it can drop both sounds when the second one sits
    earlier in the file, and a fade longer than its scene changes the cut's length.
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


@dataclass
class Scenes:
    """What ffmpeg does with each segment, before they are joined: a cut's picture can be
    made in one go, or a piece at a time."""
    fps: float
    starts: list[int]  # the output frame each segment starts on, and where the last one ends
    pictures: list[str]  # from an input up to, not with, the label [v0], [v1]...
    dissolve: list[int]  # frames of the picture before it that each one covers
    sounds: list[str] = field(default_factory=list)  # up to [a0], [a1]...; none = no sound
    samples: list[int] = field(default_factory=list)  # how long each sound is
    overlap: list[int] = field(default_factory=list)  # how much of it is the one before it too
    files: dict[str, str] = field(default_factory=dict)  # work files the filters read
    ceiling: bool = False  # six channels become two: together they can be louder than full

    def picture(self, first: int, last: int) -> list[str]:
        """The pictures from `first` up to `last`, that one too, joined into [v]."""
        lines = [f"{self.pictures[k]}[v{k}];" for k in range(first, last + 1)]
        if not any(self.dissolve[first + 1:last + 1]):
            labels = "".join(f"[v{k}]" for k in range(first, last + 1))
            return [*lines, f"{labels}concat=n={last - first + 1}:v=1:a=0[v]"]
        cur = f"[v{first}]"
        for k in range(first + 1, last + 1):
            nxt = f"[vj{k}]" if k < last else "[v]"
            end = ";" if k < last else ""
            if self.dissolve[k]:
                # half a frame early, so rounding can't start the overlap one frame late
                at = (self.starts[k] - self.starts[first] - 0.5) / self.fps
                lines.append(f"{cur}[v{k}]xfade=transition=fade:duration="
                             f"{self.dissolve[k] / self.fps:.6f}:offset={at:.6f}{nxt}{end}")
            else:
                lines.append(f"{cur}[v{k}]concat=n=2:v=1:a=0{nxt}{end}")
            cur = nxt
        return lines

    def sound(self) -> list[str]:
        """All the sounds joined into [a]; nothing for a cut without sound."""
        if not self.sounds:
            return []
        *lines, last = join_sounds(self.samples, self.overlap)
        if self.ceiling:
            last = f"{last.removesuffix('[a]')},alimiter=limit=0.89:level=0[a]"
        return [*(f"{a}[a{k}];" for k, a in enumerate(self.sounds)), *lines, last]

    def groups(self) -> list[tuple[int, int]]:
        """(first, last) of the segments that can only be made together: a dissolve shows
        both of its sides."""
        n = len(self.pictures)
        starts = [k for k in range(n) if not self.dissolve[k]]
        return [(a, b - 1) for a, b in zip(starts, [*starts[1:], n], strict=True)]


def fit(w: int, h: int, even: bool = False) -> str:
    """Filter that makes a picture as large as fits in w x h. The colours of an HDR picture
    can only be converted when both sides are `even`."""
    return (f"scale={w}:{h}:force_original_aspect_ratio=decrease"
            + (":force_divisible_by=2" if even else ""))


def crop_filter(crop: list[float]) -> str:
    x, y, cw, ch = crop
    return f"crop=iw*{cw:.5f}:ih*{ch:.5f}:iw*{x:.5f}:ih*{y:.5f}"


def off_card(card: OnCard | None, w: int, h: int, crop: list[float] | None = None
             ) -> tuple[list[str], str]:
    """(filters that fetch a picture from the graphics card, the filter that crops it).

    A picture that gets smaller does so on the card: a 4K one takes four times as long to
    fetch as what is left of it in 1080p. It comes off as large as `fit` would make it."""
    cropped = crop_filter(crop) if crop else ""
    if not card:
        return [], cropped
    fetch = ["hwdownload", f"format={card.pix_fmt}"]
    x, y, cw, ch = crop or (0.0, 0.0, 1.0, 1.0)
    f = min(w / (card.width * cw), h / (card.height * ch))
    if not CARD_SHRINKS <= f < 1:
        return fetch, cropped
    all_w, all_h = int(card.width * f + 0.001) // 2 * 2, int(card.height * f + 0.001) // 2 * 2
    if crop:  # the card can't crop, so all of it gets smaller and the rest is cut off here
        to_w, to_h = min(w, round(all_w * cw / 2) * 2), min(h, round(all_h * ch / 2) * 2)
        left = min(round(all_w * x / 2) * 2, all_w - to_w)
        top = min(round(all_h * y / 2) * 2, all_h - to_h)
        cropped = f"crop={to_w}:{to_h}:{left}:{top}"
    return [f"scale_cuda={all_w}:{all_h}:interp_algo=bicubic", *fetch], cropped


def to_sdr(file: str, out: Out) -> str:
    """Filters that make an HDR picture SDR, by the file's colour table if there is one."""
    if file not in out.tables:
        return TONEMAP
    return (f"zscale=m=gbr:r=pc,format=gbrpf32le,lut3d=file={_q(out.tables[file])},"
            "setparams=color_primaries=bt709:color_trc=bt709,"
            "sidedata=mode=delete:type=MASTERING_DISPLAY_METADATA,"
            "sidedata=mode=delete:type=CONTENT_LIGHT_LEVEL,"
            "zscale=m=bt709:r=tv,format=yuv420p")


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


def _title(file: Path, title: dict[str, Any], start: float, seconds: float,
           w: int, h: int, white: str) -> str:
    """Filter that writes a title on a scene: small in the corner, an end title in the middle,
    or a caption low in the middle. The last two are as large as fits."""
    place = title.get("place")
    # a caption is read at once, so it doesn't spend a short scene on coming and going
    ramp, stop = min(0.1 if place == "caption" else 0.5, seconds / 4), start + seconds
    alpha = (f"if(lt(t\\,{start + ramp:.3f})\\,max(0\\,(t-{start:.3f})/{ramp:.3f})\\,"
             f"if(lt(t\\,{stop - ramp:.3f})\\,1\\,max(0\\,({stop:.3f}-t)/{ramp:.3f})))")
    if place in ("end", "caption"):
        px = h * (0.085 if place == "end" else 0.095)
        wide = ImageFont.truetype(str(FONT), 100).getlength(title["text"]) * px / 100
        px *= min(1.0, w * 0.86 / wide)
        look = f"fontsize={px:.1f}:x=(w-text_w)/2:y=" + (
            "(h-text_h)/2" if place == "end" else
            f"h*0.8-text_h/2:borderw={max(1, round(px * 0.08))}:bordercolor=black@0.85")
    else:
        look = "fontsize=h*0.045:x=w*0.06:y=h*0.84:shadowcolor=black@0.6:shadowx=2:shadowy=2"
    return (f"drawtext=fontfile={_q(FONT)}:textfile={_q(file)}:expansion=none:"
            f"fontcolor={white}:{look}:alpha='{alpha}':"
            f"enable='gte(t\\,{start:.3f})*lt(t\\,{stop:.3f})'")


def scenes(segs: list[Segment], at: list[tuple[int, float]],
           bridge: list[tuple[int, float] | None], first: dict[str, Any],
           audio: bool, workdir: Path,
           out: Out, audio_map: dict[str, int] | None = None,
           ends: list[int] | None = None) -> Scenes:
    """The filters of an edited part's segments; they end on these frames."""
    w, h = first.get("width") or 1920, first.get("height") or 1080
    fps = round(first.get("fps") or 24, 3) or 24
    n = len(segs)
    fx = [s.fx or {} for s in segs]
    ends = ends or frame_ends([s.duration for s in segs], fps)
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

    pictures: list[str] = []
    for k, s in enumerate(segs):
        f = fx[k]
        sp = f.get("speed", 1.0)
        v = f.get("video") or {}
        # a dissolve shows the source past the cut, unless the last frame is already held
        src_end = s.end + (0.0 if f.get("hold") else xd[k + 1] / fps * sp)
        n_in, off = at[k]  # the segment's (seeked) input: its times are file time - off
        fetch, cropped = off_card(out.card.get(s.file), w, h, v.get("crop"))
        chain = [f"trim=start={s.start - off:.3f}:end={src_end - off:.3f}",
                 "setpts=PTS-STARTPTS", *fetch]
        if sp != 1.0:
            chain.append(f"setpts=PTS/{sp:.6f}")
        # hold, a dissolve past the end of the file and edges between frames all land here
        # slower means pictures are missing: mix the two around each one, repeating them stutters
        mixed = f"framerate=fps={fps}:interp_start=0:interp_end=255:scene=100"
        rate = mixed if sp < 1 else f"fps={fps}"
        chain += [rate, exact_frames(frames[k] + xd[k + 1])]
        if cropped:
            chain.append(cropped)
        if v.get("mirror"):
            chain.append("hflip")
        sdr = s.file in out.tonemap
        # smaller first: converting the colours is the slowest step by far
        chain += [fit(w, h, even=sdr), *([to_sdr(s.file, out)] if sdr else []),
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
        title = f.get("title") or {}
        at_end = title.get("place") == "end"
        if fout or at_end:  # an end title needs the picture gone before it comes
            d = min(fout or END_FADE, dur[k] / 2 if at_end else dur[k])
            td = min(title["duration"], dur[k] - d) if at_end else 0.0
            chain.append(f"fade=t=out:st={dur[k] - td - d:.3f}:d={d:.3f}")
        if title:
            tf = workdir / f"title{k}.txt"
            files[tf.name] = title["text"]
            start, seconds = (dur[k] - td, td) if at_end else (0.0, min(title["duration"], dur[k]))
            chain.append(_title(tf, title, start, seconds, w, h, out.white))
        chain.append("settb=AVTB")  # what concat puts out: xfade needs both sides alike
        pictures.append(f"[{n_in}:v:0]{','.join(chain)}")
    made = Scenes(fps, [*starts, ends[-1]], pictures, xd[:n], files=files)
    if not audio:
        return made

    # audio pieces
    shift = sound_shifts(segs, dur)
    sound_at, on = sound_starts(segs, starts, fps)
    # into k; a sound that carries on is blended with itself, so its level stays the same
    axf = [0.0] + [max(segs[k].xfade_ms / 1000, xd[k] / fps, DECLICK if on[k] else 0.0)
                   for k in range(1, n)]
    samples = [round((ends[k] / fps + shift[k + 1]) * RATE)
               - round((starts[k] / fps + shift[k]) * RATE) for k in range(n)]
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
            a0 = sound_at[k] + shift[k]
            src = f"[{b_in}:a:{(audio_map or {}).get(s.audio_file, 0)}]"
            chain = [f"atrim=start={max(a0, 0) - b_off:.6f}:end={max(a0, 0) + length - b_off:.6f}",
                     "asetpts=PTS-STARTPTS"]
        else:
            a0 = sound_at[k] + shift[k] * sp
            a1 = a0 + (length - f.get("hold", 0.0)) * sp  # a held frame is silent
            n_in, off = at[k]
            src = f"[{n_in}:a:{(audio_map or {}).get(s.file, 0)}]"
            chain = [f"atrim=start={max(a0, 0) - off:.6f}:end={a1 - off:.6f}",
                     "asetpts=PTS-STARTPTS"]
            if sp != 1.0:
                chain.append(atempo(sp))
        chain += [f"aresample={RATE}", f"aformat=sample_fmts=fltp:channel_layouts={out.layout}",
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
        made.sounds.append(f"{src}{','.join(chain)}")
    made.samples, made.overlap = samples, overlap
    return made
