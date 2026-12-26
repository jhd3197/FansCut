"""Copies of films that can't be joined as they are, made to look like the others.

One episode in another size or frame rate, or in an AVI, keeps a whole show from being
joined. A copy of just that one fits: what already matches goes in as it is, the rest is
encoded again. The film's own file is never touched, and the copy counts as another file of
the film, so every virtual movie can play it."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import FFmpegError

from ..config import FFmpegCfg
from ..render import ffmpeg
from . import cards, mkv
from .check import LANGUAGE_NONE, Area, Film, check, language_code, pace, window
from .sounds import CODECS

if TYPE_CHECKING:
    from ..core import Core

VERSION = 2
VIDEO = {"h264": mkv.AVC, "hevc": mkv.HEVC}
SOUND = {"ac3": "A_AC3", "eac3": "A_EAC3", "dts": "A_DTS", "aac": "A_AAC", "mp3": "A_MPEG/L3"}
KEPT_SUBS = ("subrip", "ass", "hdmv_pgs_subtitle", "dvd_subtitle")
TEXT_SUBS = ("mov_text", "webvtt")
SAME_SHAPE = 0.035  # pictures this close in shape are stretched rather than given bars
SAME_LENGTH = 1.0  # seconds
# Room for a picture that is encoded again: more than the others take, since it was encoded
# before, but at least this many bits for each pixel.
MORE = 1.5
LEAST = {mkv.AVC: 0.08, mkv.HEVC: 0.05}


class CopyError(Exception):
    """Why a copy can't be made, or did not come out right."""


@dataclass
class Source:
    """A film's file and what ffprobe says about it."""

    title: str
    path: str
    size: int
    info: dict[str, Any]

    @property
    def video(self) -> dict[str, Any]:
        return self.info.get("video") or {}

    @property
    def shape(self) -> tuple[int, int]:
        return self.video.get("width") or 0, self.video.get("height") or 0

    @property
    def format(self) -> tuple[Any, ...]:
        """What the pictures of all films must have in common, besides their size."""
        v = self.video
        hdr = (v.get("hdr") or "SDR").removeprefix("DV+")  # plays without: check.py
        return v.get("codec"), v.get("pix_fmt"), hdr, pace(v.get("fps") or 0)


@dataclass
class Plan:
    """What a copy is made of. `size`: how much room it takes at most, in bytes."""

    picture: bool  # encoded again?
    sound: list[tuple[int, dict[str, Any] | None]]  # (its track, what to make of it)
    size: int
    rate: int = 0  # bits a second the picture may take


def usual(sources: list[Source]) -> Source:
    """The film to make copies like: one with what most of them have."""
    counts = Counter((s.format, s.shape) for s in sources)
    most = counts.most_common(1)[0][0]
    return next(s for s in sources if (s.format, s.shape) == most)


def _sound(film: Source, like: Source, again: bool) -> list[tuple[int, dict[str, Any] | None]]:
    """One of the film's audio tracks for each that `like` has: the same language, or for the
    first one whatever the film speaks."""
    left = list(enumerate(film.info.get("audio_tracks") or []))
    out: list[tuple[int, dict[str, Any] | None]] = []
    for n, want in enumerate(like.info.get("audio_tracks") or []):
        lang = language_code(want["language"] or LANGUAGE_NONE)
        mine = next((t for t in left if language_code(t[1]["language"] or LANGUAGE_NONE) == lang),
                    left[0] if left and not n else None)
        if mine is None:
            continue
        same = all(mine[1][k] == want[k] for k in ("codec", "channels", "sample_rate"))
        codec = CODECS.get(SOUND.get(want["codec"], ""))
        if same and not again:
            out.append((mine[0], None))
        elif codec and want["channels"] in codec.rates:
            out.append((mine[0], want))
        elif not n:
            raise CopyError(f"FansCut can't make {(want['codec'] or 'other').upper()} audio "
                            "like the others have")
        else:
            continue
        left.remove(mine)
    return out


def plan(film: Source, like: Source, area: Callable[[Source], Area | None],
         again: bool = False) -> Plan:
    """How to make a copy of `film` that fits `like`. `area` measures its picture inside its
    black bars. `again`: encode everything, since copying what seemed the same did not do."""
    codec = VIDEO.get(like.video.get("codec") or "")
    if codec is None:
        raise CopyError("the others can't be joined either")
    picture = again or film.format != like.format
    if not picture and film.shape != like.shape:
        lit = area(film)
        picture = lit is None or window(film.shape, like.shape, lit) is None
    sound = _sound(film, like, again)
    if not picture:
        return Plan(False, sound, film.size)
    if (like.format[2], film.format[2]) != ("SDR", "SDR"):
        raise CopyError("FansCut can't make copies of HDR pictures yet")
    if like.video["pix_fmt"] not in ("yuv420p", "yuv420p10le"):
        raise CopyError(f"FansCut can't make {like.video['pix_fmt']} pictures")
    w, h = like.shape
    rate = max(MORE * like.size * 8 / max(1.0, like.info.get("duration") or 0),
               LEAST[codec] * w * h * (like.video.get("fps") or 24))
    seconds = film.info.get("duration") or 0
    return Plan(True, sound, round((rate + 256_000 * len(sound)) * seconds / 8), round(rate))


def _aspect(cfg: FFmpegCfg, path: str) -> Fraction:
    """How wide a pixel is for its height: 1 but for DVDs."""
    raw = ffmpeg.run_capture([cfg.probe_binary, "-v", "error", "-select_streams", "v:0",
                              "-show_entries", "stream=sample_aspect_ratio", "-of", "json", path],
                             timeout=120)
    text = (json.loads(raw or b"{}").get("streams") or [{}])[0].get("sample_aspect_ratio") or ""
    try:
        return Fraction(text.replace(":", "/")) or Fraction(1)
    except (ValueError, ZeroDivisionError):
        return Fraction(1)


def _filters(film: Source, like: Source, lit: Area | None, pixels: tuple[Fraction, Fraction]
             ) -> str:
    """Cut its black bars off and put the picture into a frame like the others have."""
    (w, h), (own_w, own_h) = like.shape, film.shape
    x, y, lit_w, lit_h = lit or (0, 0, own_w, own_h)
    x, y, lit_w, lit_h = x // 2 * 2, y // 2 * 2, lit_w // 2 * 2, lit_h // 2 * 2
    wide = lit_w * pixels[0] / lit_h  # its shape, as it is seen
    frame = w * pixels[1] / h
    to_w, to_h = w, h
    if abs(wide / frame - 1) > SAME_SHAPE:
        if wide > frame:
            to_h = min(h, round(w * pixels[1] / wide / 2) * 2)
        else:
            to_w = min(w, round(h * wide / pixels[1] / 2) * 2)
    primaries, transfer, matrix = cards.colours(like.video)
    own = cards.colours(film.video)[2]

    def named(m: str) -> str:
        return "bt709" if m == "bt709" else "bt601"
    out = ["bwdif=mode=send_frame:deint=interlaced"]
    if (lit_w, lit_h) != (own_w, own_h):
        out.append(f"crop={lit_w}:{lit_h}:{x}:{y}")
    out += [f"scale={to_w}:{to_h}:flags=lanczos:in_color_matrix={named(own)}"
            f":out_color_matrix={named(matrix)}:out_range=tv", f"format={like.video['pix_fmt']}"]
    if (to_w, to_h) != (w, h):
        out.append(f"pad={w}:{h}:{(w - to_w) // 4 * 2}:{(h - to_h) // 4 * 2}:black")
    out += [f"setsar={pixels[1].numerator}/{pixels[1].denominator}",
            f"fps={cards.rate(like.video.get('fps') or 24)}",
            f"setparams=range=tv:color_primaries={primaries}:color_trc={transfer}"
            f":colorspace={matrix}"]
    return ",".join(out)


def _picture(cfg: FFmpegCfg, like: Source, rate: int) -> list[str]:
    codec, ten_bit = VIDEO[like.video["codec"]], "10" in like.video["pix_fmt"]
    if cfg.nvenc and not (codec == mkv.AVC and ten_bit):
        out = ["-c:v", "h264_nvenc" if codec == mkv.AVC else "hevc_nvenc", "-preset", "p5",
               "-rc", "vbr", "-cq", str(cfg.crf), "-g", "48",
               "-profile:v", "high" if codec == mkv.AVC else "main10" if ten_bit else "main",
               "-pix_fmt", "p010le" if ten_bit else "yuv420p"]
        for name, value in zip(("primaries", "trc"), cards.colours(like.video), strict=False):
            out += [f"-color_{name}", value]
        out += ["-colorspace", cards.colours(like.video)[2]]
    else:
        out = [*cards.picture(like.video, codec), "-preset", cfg.preset, "-crf", str(cfg.crf)]
    return [*out, "-maxrate", str(rate), "-bufsize", str(2 * rate)]


def make(cfg: FFmpegCfg, out: Path, film: Source, like: Source, how: Plan, lit: Area | None,
         tick: Callable[[float], None], cancel: threading.Event | None = None) -> None:
    """Write the copy and prove that it fits, or raise CopyError."""
    try:
        head = mkv.read_head(like.path) if mkv.joinable(like.path) else None
    except mkv.MkvError:  # they will all be made like it
        head = None
    tracks = [["-map", f"0:a:{n}"] for n, _ in how.sound]
    settings: list[str] = []
    for k, (_, want) in enumerate(how.sound):
        if want is None:
            settings += [f"-c:a:{k}", "copy"]
        else:
            codec = CODECS[SOUND[want["codec"]]]
            settings += [f"-c:a:{k}", codec.encoder, f"-b:a:{k}", codec.rates[want["channels"]],
                         f"-ac:a:{k}", str(want["channels"]), f"-ar:a:{k}",
                         str(want["sample_rate"]), *codec.extra, f"-filter:a:{k}",
                         # it comes out this much late, and a joined file can't say so
                         f"aresample={want['sample_rate']},atrim=start_sample={codec.delay},"
                         f"asetpts=PTS-{codec.delay}/SR/TB"]
    subs = [s for s in film.info.get("subtitle_tracks") or []
            if s["codec"] in KEPT_SUBS + TEXT_SUBS]
    for k, s in enumerate(subs):
        tracks.append(["-map", f"0:{s['index']}"])
        settings += [f"-c:s:{k}", "copy" if s["codec"] in KEPT_SUBS else "srt"]
    # the picture where the others have it: tracks are numbered in this order
    tracks.insert(min(head.video.number - 1 if head else 0, len(tracks)), ["-map", "0:v:0"])
    if how.picture:
        pixels = _aspect(cfg, film.path), _aspect(cfg, like.path)
        settings += ["-vf", _filters(film, like, lit, pixels), *_picture(cfg, like, how.rate)]
    else:
        settings += ["-c:v", "copy"]
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_suffix(".part")
    try:
        ffmpeg.run_with_progress(
            [cfg.binary, "-nostdin", "-v", "error", "-y", "-progress", "pipe:1", "-i", film.path,
             *(x for t in tracks for x in t), *settings, "-map_chapters", "-1", "-strict", "-2",
             "-f", "matroska", "-write_crc32", "0", str(part)],
            film.info.get("duration") or 0, tick, cancel)
        mkv.no_delay(str(part))
        _prove(cfg, part, film, Film(like.title, head, like.info) if head else None)
        part.replace(out)
    except FFmpegError as exc:
        raise CopyError(str(exc)) from exc
    finally:
        part.unlink(missing_ok=True)


def _prove(cfg: FFmpegCfg, path: Path, film: Source, like: Film | None) -> None:
    info = ffmpeg.probe(cfg, str(path))
    if abs(info["duration"] - (film.info.get("duration") or 0)) > SAME_LENGTH:
        raise CopyError(f"it came out {info['duration']:.1f} s long instead of "
                        f"{film.info.get('duration') or 0:.1f} s")
    try:
        copy = Film(film.title, mkv.read_head(str(path)), info)
    except mkv.MkvError as exc:
        raise CopyError(str(exc)) from exc
    if like is not None:  # a different picture size is for all films together to settle
        found = check([like, copy], False, lambda _: (0, 0, *Source("", "", 0, info).shape))
        wrong = [p["text"] for p in found.problems if "picture" not in p["text"]]
        if any(f.made for f in found.fits):
            wrong.append("its sound came out in another form")
        if wrong:
            raise CopyError(wrong[0])


class Copies:
    """The copies that were made: one folder, each with a note of what it was made from."""

    NAME, SUFFIX = "copies", ".mkv"

    def __init__(self, core: Core):
        self.core = core

    @property
    def folder(self) -> Path:
        return self.core.cfg.data_dir / "virtual" / self.NAME

    def all(self) -> list[tuple[Path, dict[str, Any]]]:
        out = []
        for note in sorted(self.folder.glob("*.json")) if self.folder.is_dir() else []:
            try:
                out.append((note.with_suffix(self.SUFFIX), json.loads(note.read_text("utf-8"))))
            except (OSError, ValueError):  # being written, or damaged
                continue
        return out

    def of(self, path: str) -> list[str]:
        """The copies of this very file: not of one that had its name before."""
        try:
            return [str(p) for p, about in self.all() if about["path"] == path and p.is_file()
                    and self._fresh(about)]
        except (KeyError, TypeError):
            return []

    @staticmethod
    def _fresh(about: dict[str, Any]) -> bool:
        try:
            st = Path(about["path"]).stat()
        except OSError:
            return True  # its drive is away: nothing says that it changed
        return [st.st_size, st.st_mtime] == [about["size"], about["mtime"]]

    def is_one(self, path: str) -> bool:
        return Path(path).parent == self.folder

    def make(self, film: Source, like: Source, ident: str, area: Callable[[Source], Area | None],
             tick: Callable[[float], None], cancel: threading.Event | None = None) -> Path:
        st = Path(film.path).stat()
        w, h = like.shape
        facts = [VERSION, film.path, st.st_size, st.st_mtime, like.format, like.shape,
                 [[t[k] for k in ("codec", "channels", "sample_rate", "language")]
                  for t in like.info.get("audio_tracks") or []]]
        mark = hashlib.sha256(json.dumps(facts).encode()).hexdigest()[:6]
        # the stem is cut short: Windows has a limit for the whole path
        out = self.folder / f"{Path(film.path).stem[:120].strip()} (copy {w}x{h} {mark}).mkv"
        for again in (False, True):
            how = plan(film, like, area, again)
            try:
                make(self.core.cfg.ffmpeg, out, film, like, how,
                     area(film) if how.picture else None, tick, cancel)
                break
            except CopyError:
                if again or how.picture and all(want for _, want in how.sound):
                    raise  # there is nothing more to encode
        out.with_suffix(".json").write_text(json.dumps(
            {"path": film.path, "size": st.st_size, "mtime": st.st_mtime, "film": ident}), "utf-8")
        return out

    def sweep(self, films: set[str], playing: set[str]) -> list[str]:
        """Delete the copies of films in no virtual movie, and of files that were replaced."""
        gone = []
        for path, about in self.all():
            if str(path) in playing or about.get("film") in films and self._fresh(about):
                continue
            try:
                path.unlink(missing_ok=True)
            except OSError:  # being played: the next time
                continue
            path.with_suffix(".json").unlink(missing_ok=True)
            gone.append(str(path))
        return gone
