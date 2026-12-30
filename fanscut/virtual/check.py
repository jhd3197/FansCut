"""Whether films can be joined without re-encoding, and if not, which film is in the way.

A joined file has one header, so every film must fit the same description: one picture
format, and the same kind of audio and subtitles under each track number.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .fit import Fit, Made, Trim, described, fitted, hidden
from .mkv import AUDIO, AVC, HEVC, SUBTITLE, Head, MkvError, Track, commentary, dolby

TRIM_MAX = 0.02  # how much of the real picture may go to make sizes equal (800 or 804 lines)
Area = tuple[int, int, int, int]  # x, y, width and height of what is not black bars

# What an intermission's silence can be encoded as: Matroska codec -> (ffmpeg encoder, bitrate)
SILENCE = {"A_AC3": ("ac3", {1: "96k", 2: "192k", 6: "448k"}),
           "A_EAC3": ("eac3", {1: "96k", 2: "192k", 6: "448k"}),
           "A_DTS": ("dca", {1: "768k", 2: "768k", 6: "1509k"}),
           "A_AAC": ("aac", {1: "64k", 2: "96k", 6: "192k"}),
           "A_MPEG/L3": ("libmp3lame", {1: "96k", 2: "128k"})}
# What a film's main sound can be made in when the others have it, at 48 kHz: (ffmpeg encoder,
# bitrate). All packets have one size, but for AAC's.
MIXES = {"A_AC3": ("ac3", {1: "128k", 2: "256k", 6: "640k"}),
         "A_EAC3": ("eac3", {1: "128k", 2: "256k", 6: "640k"}),
         "A_DTS": ("dca", {2: "768k", 6: "1509k"}),
         "A_AAC": ("aac", {1: "128k", 2: "192k", 6: "448k"})}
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
    made: bool = False  # FansCut drew its picture (sharpen.py)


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
                    or self.silent and self.silent[film] or self.fits and self.fits[film].made)

    def score(self, film: int) -> tuple[int, ...]:
        """How badly a film fits: lower is better."""
        if not self.fits:  # a file that can't be used at all
            return (len(self.problems) + 1000,)
        return (len(self.problems), sum(self.silent[film]), len(self.silent[film]),
                len(self.fits[film].made), len(self.fits[film].moves),
                self.fits[film].trim is not None)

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


def pace(fps: float) -> float:
    """Frames a second, with 23.98 the same as 24 and 29.97 as 30. Each frame says itself when
    it is shown, so such films follow each other as they are: nobody sees a thousandth."""
    whole = round(fps)
    return whole if abs(fps - whole) <= whole * 0.0015 else round(fps, 2)


def _size(f: Film) -> tuple[int, int]:
    return _video(f).get("width") or 0, _video(f).get("height") or 0


def _hdr(films: list[Film]) -> dict[int, str]:
    """How each film is to be shown, by `id`. Dolby Vision is something extra on top of a
    picture that plays without it: when the films don't all have the same, none is said to."""
    kinds = [dolby(f.head.video) for f in films]
    out = {}
    for f, kind in zip(films, kinds, strict=True):
        name = str(_video(f).get("hdr") or "SDR")
        if len(set(kinds)) > 1:
            # profile 5 has no such picture: without its data the colours are wrong
            name = name.removeprefix("DV+") if kind is None or kind[1] else "only Dolby Vision"
        out[id(f)] = name
    return out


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
    shown = _hdr(films)
    # (what has to be the same, how to say what a film has)
    facts: list[tuple[Callable[[Film], Any], Callable[[Film], str]]] = [
        (lambda f: f.head.video.number, lambda f: f"video on track {f.head.video.number}"),
        (lambda f: f.head.video.codec, lambda f: f"{CODEC_NAMES[f.head.video.codec]} video"),
        (lambda f: _video(f).get("pix_fmt"), lambda f: f"{_video(f).get('pix_fmt')} colour"),
        (lambda f: shown[id(f)], lambda f: shown[id(f)]),
        (lambda f: pace(_video(f).get("fps") or 0),
         lambda f: f"{round(_video(f).get('fps') or 0, 2):g} frames a second"),
    ]
    flagged: set[int] = set()
    for of, say in facts:
        usual, odd = _odd_ones(films, of)
        like = next(f for f in films if of(f) == usual)
        for i in odd:
            if i not in flagged:  # one reason per film is enough
                flagged.add(i)
                out.problem(i, f"it has {say(films[i])}; the others have {say(like)}")
    if not out.problems:
        for i, f in enumerate(films):
            if shown[id(f)] != (_video(f).get("hdr") or "SDR"):
                out.note(i, "Its Dolby Vision is left out, because not every film has the same. "
                            f"It plays in {shown[id(f)]}, like the others.")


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


@dataclass
class _Main:
    """One format for the main sound of all films, when their first tracks differ."""

    number: int
    track: Track  # what it is, as a film that has it describes it
    lang: str
    own: dict[int, Track]  # film -> its own track in that format
    source: dict[int, Track]  # film -> what its main sound is


def _main(films: list[Film]) -> _Main | None:
    """The format of main sound that the fewest films have to get made for them. None = there
    is none that can be made."""
    audio = {i: [t for t in f.head.tracks if t.kind == AUDIO] for i, f in enumerate(films)}
    audio = {i: ts for i, ts in audio.items() if ts}
    if len(audio) < 2:
        return None
    lang = Counter(language(ts[0]) for ts in audio.values()).most_common(1)[0][0]
    source: dict[int, Track] = {}
    fine: dict[int, list[Track]] = {}  # film -> its tracks that will do as its main sound
    for i, ts in audio.items():
        said = [t for t in ts if t is ts[0] or not commentary(t)]
        source[i] = next((t for t in said if language(t) == lang), ts[0])
        # stereo next to it is as likely someone talking about the film
        fine[i] = [t for t in said if t is source[i] or t.channels >= 6
                   and language(t) == language(source[i])]
    best: tuple[int, int, bool, bool] | None = None
    out = None
    for t in [t for ts in fine.values() for t in ts]:
        if any(t.channels < min(6, s.channels) for s in source.values()):
            continue  # surround sound stays surround sound
        own = {i: x for i, ts in fine.items() for x in reversed(ts) if _shape(x) == _shape(t)}
        own |= {i: s for i, s in source.items() if _shape(s) == _shape(t)}
        lack = len(audio) - len(own)
        if lack and not mixable(t):
            continue
        # receivers play AC3 and DTS as they are, but often get AAC as stereo
        rank = (lack, sum(own.get(i) is not s for i, s in source.items()), language(t) != lang,
                t.codec == "A_AAC")
        if best is None or rank < best:
            number = Counter(ts[0].number for ts in audio.values()).most_common(1)[0][0]
            best, out = rank, _Main(number, t, lang, own, source)
    return out


def mixable(t: Track) -> bool:
    """Can a film's sound be made into a track like this one?"""
    if t.codec == "A_AAC" and aac(t.private)[::3] != (2, False):  # one of its newer forms
        return False
    return t.rate == 48000 and not t.encodings and t.channels in MIXES.get(t.codec, ("", {}))[1]


def _tracks(films: list[Film], out: Report) -> None:
    """One arrangement of tracks for all films; with sound made for some if it takes that."""
    _arrange(films, out, None)
    main = _main(films) if out.problems else None
    if main is None:
        return
    for i, f in enumerate(out.fits):
        f.moves, f.echoes, out.silent[i] = {}, {}, []
    out.problems, out.warnings = [], []
    _arrange(films, out, main)
    if out.problems:
        return
    wanted = _name(main.track).removesuffix(" audio")
    for i, mine in main.source.items():
        if language(mine) != main.lang:
            out.warnings.append(f"{films[i].title} is in {_spoken(language(mine))} where the "
                                f"others are in {_spoken(main.lang)}.")
        if i not in main.own:
            own = _name(mine).removesuffix(" audio")
            what = "another form of it" if own == wanted else own
            out.note(i, f"FansCut makes {'an' if wanted[0] in 'AE' else 'a'} {wanted} track from "
                        f"its sound, like the others have. Its own is {what}, and still there "
                        "to pick.")
        elif main.own[i] is not mine:
            out.note(i, f"Its {wanted} track plays, like the others have. Its "
                        f"{_name(mine).removesuffix(' audio')} track is still there to pick.")


def _arrange(films: list[Film], out: Report, main: _Main | None) -> None:
    """The same kind of audio or subtitles in the same language under each track number,
    moving tracks to where the other films have them. `main`: what the first audio track is;
    without it, whatever most films have there."""
    video = films[0].head.video.number
    rest = [[t for t in f.head.tracks if t.number != video] for f in films]
    playing = main.own if main else {}
    # what each number is: whatever most films have there
    slots: dict[int, tuple[Shape, str]] = {}
    for n in sorted({t.number for i, ts in enumerate(rest) for t in ts
                     if t is not playing.get(i)}):
        slots[n] = Counter((_shape(t), language(t)) for i, ts in enumerate(rest) for t in ts
                           if t.number == n and t is not playing.get(i)).most_common(1)[0][0]
    if main:
        slots[main.number] = _shape(main.track), main.lang
    first = main.number if main else min(
        (n for n, s in slots.items() if s[0][0] == AUDIO), default=0)
    filled: dict[int, set[int]] = {n: set() for n in slots}  # number -> films that have it

    def fits(t: Track, n: int) -> bool:
        lang = language(t)
        return slots[n][0] == _shape(t) and (lang == slots[n][1] or n == t.number
                                             and "und" in (lang, slots[n][1]))

    for i, tracks in enumerate(rest):
        moves: dict[int, int] = {}
        lead = None if main else next((t for t in tracks if t.kind == AUDIO), None)
        if main and i in main.own:
            if main.own[i].number != first:
                moves[main.own[i].number] = first
        elif main and i in main.source:
            out.fits[i].made = {first: Made(main.source[i].number,
                                            described(main.track, first, main.lang))}
        others = [t for t in tracks if t is not playing.get(i)]
        stay = {t.number for t in others if fits(t, t.number)
                and not (main and t.number == first)}
        taken = stay | ({first} if main and i in main.source else set())
        for t in others:
            what = (_shape(t), language(t))
            if t.number in stay:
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
        # one film's commentary is not missing from the others, nor is what the main sound
        # was in before one format was picked for all
        wanted = n == first or len(filled[n]) * 2 >= len(films) and not (
            main and lang == main.lang)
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
    `extras`: audio tracks after the first count too, if every film has them."""
    video = films[0].info.get("video") or {}
    if (video.get("hdr") or "SDR") != "SDR" and not all(f.made for f in films):
        return "HDR"  # it can say more about its light than FansCut can write
    if video.get("pix_fmt") not in ("yuv420p", "yuv420p10le"):
        return f"{video.get('pix_fmt')} colour"
    heads = [fitted(f.head, fit) for f, fit in zip(films, fits, strict=True)]
    for k, t in enumerate(audio_tracks(heads)):
        # what is silent through a whole film anyway can be silent between two of them
        needed = not k or extras and all(t.number in {x.number for x in h.tracks} for h in heads)
        if needed and not makeable(t):
            return f"{_name(t)} (track {t.number})"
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
