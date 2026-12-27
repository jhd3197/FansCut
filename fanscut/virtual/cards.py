"""Intermissions: a short card between two films, encoded to match the films around it."""

from __future__ import annotations

import tempfile
from fractions import Fraction
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from ..config import FFmpegCfg
from ..render import ffmpeg
from . import drawings, mkv
from .check import SILENCE, audio_tracks, makeable

FONT = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Inter-SemiBold.ttf"
INK, TITLE, NEXT, COUNT = "#0B0E14", "#FFFFFF", "#B8C0CC", "#8A94A3"
FADE = 0.6
WHITE = 203  # nits, in HDR: as bright as a white page usually is there
LAYOUTS = {1: "mono", 2: "stereo", 6: "5.1"}


def _fitted(text: str, px: int, room: int) -> tuple[str, Any]:
    """The text and a font it fits the room in: smaller first, then shortened with "…"."""
    font = ImageFont.truetype(str(FONT), px)
    wide = font.getlength(text)
    if wide > room:
        font = ImageFont.truetype(str(FONT), max(10, px * 6 // 10, int(px * room / wide)))
        while len(text) > 1 and font.getlength(text) > room:
            text = text[:-2].rstrip() + "…"
    return text, font


def draw(width: int, height: int, title: str, left: int) -> Image.Image:
    """The card with `left` seconds to go."""
    img = Image.new("RGB", (width, height), INK)
    d = ImageDraw.Draw(img)
    unit = min(height, width * 9 // 16)
    lines = (("Intermission", 0.112, 0.40, TITLE), (f"Next: {title}", 0.049, 0.55, NEXT),
             (f"starts in {left}", 0.042, 0.64, COUNT))
    for text, px, y, colour in lines:
        shown, font = _fitted(text, max(10, int(unit * px)), int(width * 0.86))
        d.text((width / 2, height / 2 + (y - 0.5) * unit), shown, font=font, fill=colour,
               anchor="mm")
    return img


def rate(fps: float) -> str:
    """ffprobe's 23.976 as the exact 24000/1001."""
    for whole in (24, 30, 60, 120):
        if abs(fps - whole * 1000 / 1001) < 0.005:
            return f"{whole * 1000}/1001"
    return str(Fraction(fps).limit_denominator(1001))


def _fitting(w: int, h: int) -> str:
    """Filters that put a drawn scene into a w x h picture: whole, with bars around it, or
    filling it when the shapes are nearly the same (scope films differ by a few lines)."""
    if abs(w / h / (drawings.WIDTH / drawings.HEIGHT) - 1) < 0.035:
        return f"scale={w}:{h}:flags=lanczos,setsar=1,"
    return (f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2"
            f":flags=lanczos,setsar=1,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,")


def colours(v: dict[str, Any]) -> tuple[str, str, str]:
    """A film's (primaries, transfer, matrix); what players assume when it doesn't say."""
    primaries = v.get("color_primaries") or ("bt709" if (v["height"] or 0) >= 720
                                             else "smpte170m")
    return primaries, v.get("color_transfer") or primaries, v.get("color_space") or primaries


def picture(v: dict[str, Any], codec: str) -> list[str]:
    """ffmpeg's options for video in a film's format. `codec`: AVC or HEVC."""
    ten_bit = "10" in v["pix_fmt"]
    primaries, transfer, matrix = colours(v)
    return ["-c:v", *(["libx265", "-x265-params", "log-level=error:open-gop=0", "-profile:v",
                       "main10" if ten_bit else "main"] if codec == mkv.HEVC
                      else ["libx264", "-profile:v", "high10" if ten_bit else "high"]),
            "-g", "48", "-color_primaries", primaries, "-color_trc", transfer,
            "-colorspace", matrix]


def _coloured(v: dict[str, Any]) -> str:
    """Filters that write the card's colours down the way the films do."""
    if (v.get("hdr") or "SDR") != "SDR":
        return (f"format=gbrp,zscale=tin=bt709:pin=bt709:min=gbr:rin=pc:npl={WHITE}"
                ":t=smpte2084:p=bt2020:m=bt2020nc:r=tv")
    return ("scale=out_color_matrix=" + ("bt709" if colours(v)[2] == "bt709" else "bt601")
            + ":out_range=tv")


def make(cfg: FFmpegCfg, out: Path, title: str, seconds: float, heads: list[mkv.Head],
         info: dict[str, Any], scene: Path | None = None) -> None:
    """Write the card as an MKV with the films' picture format, tracks and track numbers.
    `scene`: the drawn one to use (drawings.py), instead of the plain card."""
    v = info["video"]
    w, h, fps = v["width"], v["height"], rate(v.get("fps") or 24)
    audio = [t for t in audio_tracks(heads) if makeable(t)]
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f"{out.stem}.part.mkv")
    with tempfile.TemporaryDirectory(prefix="card-", dir=out.parent) as work:
        if scene is None:
            for i in range(int(seconds) + 1):  # one extra: older ffmpegs drop the last second
                draw(w, h, title, max(1, int(seconds) - i)).save(Path(work) / f"{i:03d}.png")
            pictures = ["-framerate", "1", "-i", str(Path(work) / "%03d.png")]
            look = f"fade=t=in:d={FADE},fade=t=out:st={seconds - FADE}:d={FADE},"
        else:  # it fades by itself
            seconds, pictures = drawings.SECONDS, ["-i", str(scene)]
            look = _fitting(w, h)
        cmd = [cfg.binary, "-nostdin", "-v", "error", "-y", *pictures]
        for t in audio:
            cmd += ["-f", "lavfi", "-i",
                    f"anullsrc=r={int(t.rate)}:cl={LAYOUTS[t.channels]}"]
        cmd += ["-filter_complex",
                f"[0:v]fps={fps},{look}{_coloured(v)},format={v['pix_fmt']}[v]", "-map", "[v]"]
        for i in range(len(audio)):
            cmd += ["-map", f"{i + 1}:a"]
        cmd += [*picture(v, heads[0].video.codec), "-preset", "veryfast", "-crf", "20"]
        for i, t in enumerate(audio):
            encoder, rates = SILENCE[t.codec]
            cmd += [f"-c:a:{i}", encoder, f"-b:a:{i}", rates[t.channels]]
        ffmpeg.run_capture([*cmd, "-strict", "-2", "-t", str(seconds), "-f", "matroska",
                            str(tmp)])
    numbers = {1: heads[0].video.number, **{i + 2: t.number for i, t in enumerate(audio)}}
    if any(a != b for a, b in numbers.items()):
        mkv.renumber(str(tmp), numbers)
    tmp.replace(out)
