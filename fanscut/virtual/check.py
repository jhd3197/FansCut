"""Whether films can be joined without re-encoding, and if not, which film is in the way.

A joined file has one header, so every film must fit the same description: one picture
format, and the same kind of audio and subtitles under each track number.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .fit import Fit, Trim, fitted, hidden
from .mkv import AUDIO, AVC, HEVC, SUBTITLE, Head, MkvError, Track

TRIM_MAX = 0.02  # how much of the real picture may go to make sizes equal (800 or 804 lines)
Area = tuple[int, int, int, int]  # x, y, width and height of what is not black bars

# What an intermission's silence can be encoded as: Matroska codec -> (ffmpeg encoder, bitrate)
SILENCE = {"A_AC3": ("ac3", {1: "96k", 2: "192k", 6: "448k"}),
           "A_EAC3": ("eac3", {1: "96k", 2: "192k", 6: "448k"}),
           "A_DTS": ("dca", {1: "768k", 2: "768k", 6: "1509k"}),
           "A_AAC": ("aac", {1: "64k", 2: "96k", 6: "192k"}),
           "A_MPEG/L3": ("libmp3lame", {1: "96k", 2: "128k"})}
CODEC_NAMES = {"A_AC3": "AC3", "A_EAC3": "E-AC3", "A_AAC": "AAC", "A_DTS": "DTS",
               "A_TRUEHD": "TrueHD", "A_MPEG/L3": "MP3", "A_FLAC": "FLAC", "A_OPUS": "Opus",
               "A_VORBIS": "Vorbis", "S_TEXT/UTF8": "SRT", "S_TEXT/ASS": "ASS",
               "S_HDMV/PGS": "PGS", "S_VOBSUB": "VobSub", AVC: "H.264", HEVC: "HEVC"}
LAYOUT_NAMES = {1: "mono", 2: "stereo", 6: "5.1", 8: "7.1"}
KINDS = {AUDIO: "audio", SUBTITLE: "subtitles"}


@dataclass
class Film:
    title: str
    head: Head
    info: dict[str, Any]  # ffprobe's facts (render/ffmpeg.py probe)


@dataclass
class Report:
    # {"film": index or None for the whole set, "text": why these can't be joined}
    problems: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    notes: list[dict[str, Any]] = field(default_factory=list)  # like problems, but solved
    fits: list[Fit] = field(default_factory=list)  # one per film
    silent: list[list[bool]] = field(default_factory=list)  # per film: is it the main track?

    def unhappy(self, film: int) -> bool:
        """Would another copy of this film be worth a look?"""
        return bool(any(p["film"] == film for p in self.problems)
                    or self.silent and self.silent[film])

    def score(self, film: int) -> tuple[int, ...]:
        """How badly a film fits: lower is better."""
        if not self.fits:  # a file that can't be used at all
            return (len(self.problems) + 1000,)
        return (len(self.problems), sum(self.silent[film]), len(self.silent[film]),
                len(self.fits[film].moves), self.fits[film].trim is not None)

    def note(self, film: int, text: str) -> None:
        self.notes.append({"film": film, "text": text})

    def problem(self, film: int | None, text: str) -> None:
        self.problems.append({"film": film, "text": text})


def aac(private: bytes) -> tuple[int, int, int, bool]:
    """(object type, rate index, channels, SBR) from an AudioSpecificConfig."""
    bits = int.from_bytes(private[:5].ljust(5, b"\0"), "big")

    def at(first: int, n: int) -> int:
        return (bits >> (40 - first - n)) & ((1 << n) - 1)
    sbr = at(0, 5) == 5 or (at(16, 11) == 0x2B7 and at(27, 5) == 5 and at(32, 1) == 1)
    return at(0, 5), at(5, 4), at(9, 4), sbr


def _name(t: Track) -> str:
    codec = CODEC_NAMES.get(t.codec, t.codec)
    if t.kind == AUDIO:
        return f"{codec} {LAYOUT_NAMES.get(t.channels, f'{t.channels} channels')} audio"
    return f"{codec} {KINDS.get(t.kind, 'data')}"


def _odd_ones(films: list[Film], of: Callable[[Film], Any]) -> tuple[Any, list[int]]:
    """(what most films have, the films that have something else)."""
    values = [of(f) for f in films]
    usual = Counter(values).most_common(1)[0][0]  # a tie: the first film's
    return usual, [i for i, v in enumerate(values) if v != usual]


def _video(f: Film) -> dict[str, Any]:
    return f.info.get("video") or {}


def _size(f: Film) -> tuple[int, int]:
    return _video(f).get("width") or 0, _video(f).get("height") or 0


def _format(films: list[Film], out: Report) -> None:
    for i, f in enumerate(films):
        if f.head.video.codec not in (AVC, HEVC):
            name = (_video(f).get("codec") or f.head.video.codec).upper()
            out.problem(i, f"{name} video: only H.264 and HEVC films can be joined so far")
        elif f.head.video.encodings:
            out.problem(i, "its video is packed in a way FansCut can't join; "
                           "remux it with a current mkvmerge")
    if out.problems:
        return
    facts: list[tuple[Callable[[Film], Any], Callable[[Any], str]]] = [
        (lambda f: f.head.video.number, lambda v: f"video on track {v}"),
        (lambda f: f.head.video.codec, lambda v: f"{CODEC_NAMES[v]} video"),
        (lambda f: _video(f).get("pix_fmt"), lambda v: f"{v} colour"),
        (lambda f: _video(f).get("hdr") or "SDR", str),
        (lambda f: round(_video(f).get("fps") or 0, 2), lambda v: f"{v:g} frames a second"),
    ]
    flagged: set[int] = set()
    for of, say in facts:
        usual, odd = _odd_ones(films, of)
        for i in odd:
            if i not in flagged:  # one reason per film is enough
                flagged.add(i)
                out.problem(i, f"it has {say(of(films[i]))}; the others have {say(usual)}")


def window(size: tuple[int, int], to: tuple[int, int], area: Area) -> Trim | None:
    """What to hide of a film to leave a picture of size `to`, or None when that would cut
    into the picture itself."""
    trim: list[int] = []
    for whole, want, first, lit in zip(size, to, area[:2], area[2:], strict=True):
        spare = whole - want
        if spare < 0 or lit - want > lit * TRIM_MAX or spare % 2:
            return None
        lead = min(max(first + lit // 2 - want // 2, 0), spare) // 2 * 2
        trim += [lead, spare - lead]
    return trim[0], trim[1], trim[2], trim[3]


def _same_window(films: list[Film], trims: dict[int, Trim], area: Callable[[Film], Area | None]
                 ) -> dict[int, Trim]:
    """`trims`, or others that show the same part of the stored picture in every film.

    Stored pictures are whole blocks: 960x720 shows 946x718 once 14 columns are hidden. A
    decoder on a graphics card starts anew when they are not the same ones, and Plex's
    conversion on it ends there. So where every film is stored alike, none is centred."""
    own = [hidden(f.head.video) for f in films]
    stored: set[tuple[int, int]] = set()
    bars: list[Trim] = []
    for f, o in zip(films, own, strict=True):
        if o is None:
            return trims
        (w, h), i = _size(f), len(bars)
        stored.add((w + o[0] + o[1], h + o[2] + o[3]))
        x, y, lit_w, lit_h = (area(f) if i in trims else None) or (0, 0, w, h)
        bars.append((x, w - x - lit_w, y, h - y - lit_h))
    if len(stored) > 1:
        return trims
    most = [(max(o[k] + b[k] for o, b in zip(own, bars, strict=True) if o) + 1) // 2 * 2
            for k in range(4)]
    new: dict[int, Trim] = {}
    for i, (f, o, b) in enumerate(zip(films, own, bars, strict=True)):
        assert o is not None
        t = most[0] - o[0], most[1] - o[1], most[2] - o[2], most[3] - o[3]
        for whole, k in zip(_size(f), (0, 2), strict=True):
            lit = whole - b[k] - b[k + 1]
            if t[k] + t[k + 1] - b[k] - b[k + 1] > lit * TRIM_MAX:
                return trims
        if any(t):
            new[i] = t
    try:
        for i, t in new.items():
            fitted(films[i].head, Fit(t))
    except MkvError:
        return trims
    return new


def _picture(films: list[Film], out: Report, area: Callable[[Film], Area | None]) -> None:
    """One picture size for all: larger films lose their black bars, never their picture."""
    sizes = [_size(f) for f in films]
    if len(set(sizes)) == 1:
        return
    usual = Counter(sizes).most_common(1)[0][0]
    least = min(w for w, _ in sizes), min(h for _, h in sizes)
    best: tuple[dict[int, Trim], list[int], tuple[int, int]] | None = None
    for to in dict.fromkeys((usual, least, *sorted(set(sizes)))):
        small = sum(s[0] < to[0] or s[1] < to[1] for s in sizes)
        if best is not None and small >= len(best[1]):
            continue  # no better, whatever the bars are: spare the measuring
        trims: dict[int, Trim] = {}
        odd: list[int] = []
        for i, f in enumerate(films):
            if sizes[i] == to:
                continue
            fits = sizes[i][0] >= to[0] and sizes[i][1] >= to[1]
            lit = area(f) if fits else None
            trim = window(sizes[i], to, lit) if lit else None
            if trim is None:
                odd.append(i)
            else:
                trims[i] = trim
        if best is None or len(odd) < len(best[1]):
            best = trims, odd, to
        if not odd:
            break
    assert best is not None
    trims, odd, to = best
    if not odd:
        trims = _same_window(films, trims, area)
        to = next((sizes[i][0] - t[0] - t[1], sizes[i][1] - t[2] - t[3])
                  for i, t in trims.items())
    for i in odd:
        out.problem(i, f"it has a {sizes[i][0]}x{sizes[i][1]} picture; "
                       f"the others have a {to[0]}x{to[1]} picture")
    for i, trim in trims.items():
        lit = area(films[i]) or (0, 0, *sizes[i])
        try:
            fit = Fit(trim)
            fitted(films[i].head, fit)
        except MkvError as exc:
            out.problem(i, str(exc))
            continue
        out.fits[i].trim = trim
        lost = max(lit[2] - to[0], lit[3] - to[1])
        out.note(i, f"Its black bars are hidden, so its picture is {to[0]}x{to[1]} "
                    "like the others." if lost <= 0 else
                    f"A thin edge of its picture ({lost} pixels) is hidden to match the others "
                    f"({to[0]}x{to[1]}).")


# ISO 639: two-letter and older three-letter codes as the one mkvmerge writes, and names
CODES = {"en": "eng", "es": "spa", "fr": "fra", "fre": "fra", "de": "deu", "ger": "deu",
         "it": "ita", "pt": "por", "ja": "jpn", "zh": "zho", "chi": "zho", "ko": "kor",
         "ru": "rus", "nl": "nld", "dut": "nld", "pl": "pol", "sv": "swe", "da": "dan",
         "no": "nor", "nb": "nor", "fi": "fin", "cs": "ces", "cze": "ces", "el": "ell",
         "gre": "ell", "tr": "tur", "ar": "ara", "he": "heb", "hi": "hin", "hu": "hun",
         "ro": "ron", "rum": "ron", "th": "tha", "uk": "ukr", "vi": "vie", "id": "ind",
         "ca": "cat", "is": "isl", "ice": "isl", "sk": "slk", "slo": "slk"}
LANGUAGES = {"eng": "English", "spa": "Spanish", "fra": "French", "deu": "German",
             "ita": "Italian", "por": "Portuguese", "jpn": "Japanese", "zho": "Chinese",
             "kor": "Korean", "rus": "Russian", "nld": "Dutch", "pol": "Polish",
             "swe": "Swedish", "dan": "Danish", "nor": "Norwegian", "fin": "Finnish",
             "ces": "Czech", "ell": "Greek", "tur": "Turkish", "ara": "Arabic",
             "heb": "Hebrew", "hin": "Hindi", "hun": "Hungarian", "ron": "Romanian",
             "tha": "Thai", "ukr": "Ukrainian", "vie": "Vietnamese", "ind": "Indonesian",
             "cat": "Catalan", "isl": "Icelandic", "slk": "Slovak"}


LANGUAGE_NONE = "und"


def language_code(text: str) -> str:
    code = text.lower().split("-")[0]
    return CODES.get(code, code)


def language(t: Track) -> str:
    return language_code(t.language)


def _spoken(code: str) -> str:
    return LANGUAGES.get(code, code)


Shape = tuple[Any, ...]


def _shape(t: Track) -> Shape:
    """What a player needs a track to be, all through the joined file."""
    private: Any = b""
    if t.kind == AUDIO:
        private = aac(t.private) if t.codec == "A_AAC" else t.private
    elif t.codec == "S_VOBSUB":  # its colours
        private = t.private
    return t.kind, t.codec, t.channels, t.rate, t.encodings, private


def _tracks(films: list[Film], out: Report) -> None:
    """The same kind of audio or subtitles in the same language under each track number,
    moving tracks to where the other films have them."""
    video = films[0].head.video.number
    rest = [[t for t in f.head.tracks if t.number != video] for f in films]
    # what each number is: whatever most films have there
    slots: dict[int, tuple[Shape, str]] = {}
    for n in sorted({t.number for ts in rest for t in ts}):
        slots[n] = Counter((_shape(t), language(t)) for ts in rest for t in ts
                           if t.number == n).most_common(1)[0][0]
    first = min((n for n, s in slots.items() if s[0][0] == AUDIO), default=0)
    filled: dict[int, set[int]] = {n: set() for n in slots}  # number -> films that have it

    def fits(t: Track, n: int) -> bool:
        lang = language(t)
        return slots[n][0] == _shape(t) and (lang == slots[n][1] or n == t.number
                                             and "und" in (lang, slots[n][1]))

    for i, tracks in enumerate(rest):
        moves: dict[int, int] = {}
        taken = {t.number for t in tracks if fits(t, t.number)}
        lead = next((t for t in tracks if t.kind == AUDIO), None)
        for t in tracks:
            what = (_shape(t), language(t))
            if fits(t, t.number):
                continue
            to = next((n for n in slots if fits(t, n) and n not in taken), None)
            if to is None and t is lead and slots[t.number][0] == what[0] \
                    and t.number not in taken:
                out.warnings.append(f"{films[i].title} is in {_spoken(what[1])} where the others "
                                    f"are in {_spoken(slots[t.number][1])}.")
                to = t.number
            if to is None and t is lead:
                like = next(x for ts in rest for x in ts if x.number == t.number
                            and _shape(x) == slots[t.number][0])
                mine, theirs = _name(t), _name(like)
                same = " in a different form" if mine == theirs else ""
                out.problem(i, f"track {t.number} is {mine}{same}; in the others it is {theirs}")
                break
            if to is None:
                to = max([video, *slots]) + 1
                slots[to] = what
                filled[to] = set()
            taken.add(to)
            if to != t.number:
                moves[t.number] = to
        for n in taken:
            filled[n].add(i)
        out.fits[i].moves = moves
    if max(slots, default=0) > 126:
        out.problem(None, "Together these films have too many tracks.")
    if out.problems:
        return
    for n, (shape, lang) in slots.items():
        if shape[0] != AUDIO:
            continue
        # one film's commentary is not missing from the others
        wanted = n == first or len(filled[n]) * 2 >= len(films)
        for i, f in enumerate(films):
            if i in filled[n]:
                continue
            spare = next((t for t in rest[i] if t.kind == AUDIO and _shape(t) == shape), None)
            if spare is not None:
                out.fits[i].echoes[n] = spare.number
            if not wanted:
                continue
            out.silent[i].append(n == first)
            own = next((t for t in rest[i] if t.kind == AUDIO and language(t) == lang), None)
            track = f"track {n}" if lang == "und" else f"the {_spoken(lang)} track"
            if own is not None and lang != "und":
                out.warnings.append(f"{f.title} has its {_spoken(lang)} audio as {_name(own)}, on "
                                    "a track of its own: switch to that one when it starts.")
                continue
            lacks = "audio" if lang == "und" else f"{_spoken(lang)} audio"
            then = f"it is silent while {track} is on" if spare is None else \
                f"its {_spoken(language(spare))} audio plays on {track}"
            out.warnings.append(f"{f.title} has no {lacks}: {then}.")
    for n, (shape, lang) in slots.items():
        styles = {t.private for i, ts in enumerate(rest) for t in ts
                  if out.fits[i].moves.get(t.number, t.number) == n}
        if shape[0] == SUBTITLE and len(styles) > 1:
            out.warnings.append(f"{_spoken(lang)} subtitles use the first film's styles "
                                "throughout.")


def makeable(t: Track) -> bool:
    """Can ffmpeg make audio that carries on where this track stops?"""
    if t.codec == "A_AAC" and (aac(t.private)[0] != 2 or aac(t.private)[3]):
        return False
    return t.channels in SILENCE.get(t.codec, ("", {}))[1] and not t.encodings


def unmade(films: list[Film], fits: list[Fit], extras: bool = True) -> str:
    """What about these films new pictures and sound can't match, "" = nothing. A picture
    between two films (an intermission, a join clip) is encoded to look like theirs.
    `extras`: audio tracks after the first count too."""
    video = films[0].info.get("video") or {}
    if (video.get("hdr") or "SDR") != "SDR":
        return "HDR"
    if video.get("pix_fmt") not in ("yuv420p", "yuv420p10le"):
        return f"{video.get('pix_fmt')} colour"
    for t in audio_tracks([fitted(f.head, fit) for f, fit in zip(films, fits, strict=True)]):
        if not makeable(t):
            return f"{_name(t)} (track {t.number})"
        if not extras:
            break
    return ""


def _intermission(films: list[Film], out: Report) -> None:
    what = unmade(films, out.fits)
    if what == "HDR":
        what = "Intermissions can't be made for HDR films yet."
    elif what:
        what = f"The intermission can't match {what}."
    if what:
        out.problem(None, f"{what} Turn the intermission off to join these.")


def audio_tracks(heads: list[Head]) -> list[Track]:
    """Each audio track number any of the files uses, once."""
    found: dict[int, Track] = {}
    for h in heads:
        for t in h.tracks:
            if t.kind == AUDIO:
                found.setdefault(t.number, t)
    return [found[n] for n in sorted(found)]


def check(films: list[Film], intermission: bool,
          area: Callable[[Film], Area | None] = lambda f: None) -> Report:
    """`area` measures a film's picture inside its black bars; asked only when sizes differ."""
    out = Report(fits=[Fit() for _ in films], silent=[[] for _ in films])
    _format(films, out)
    if not out.problems:
        _picture(films, out, area)
    if not out.problems:
        _tracks(films, out)
    if intermission and not out.problems:
        _intermission(films, out)
    return out
