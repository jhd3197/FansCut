"""Sound tracks made for films whose main sound is in another format than the others have.

A joined file has one format for each track number. Where one film has E-AC3 on it and the
others AC3, only that film's sound is encoded again, into a file of its own that plays next to
the untouched film: a gigabyte at most, where a copy of a 4K film takes fifty."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import threading
from array import array
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..render import ffmpeg
from . import mkv, sounds
from .check import MIXES, Film
from .copies import Copies
from .fit import Fit, Made

VERSION = 1  # bump when tracks come out differently: older ones are made again
START = {"A_AC3": b"\x0b\x77", "A_EAC3": b"\x0b\x77", "A_DTS": b"\x7f\xfe\x80\x01",
         "A_AAC": b"\xff\xf1"}
ADTS = 7  # bytes in front of each AAC packet, which say how long it is; an MKV has none
LEVELLED = ("ac3", "eac3")
WHOLE = 0.9  # of the film: a track that ends before that did not come out right


class SoundError(Exception):
    """Why a track can't be made, or did not come out right."""


def note(made: Made, sound: mkv.Sound) -> dict[str, Any]:
    """What a prepared movie keeps of it."""
    st = Path(sound.path).stat()
    return {"source": made.source, "track": made.track.raw.hex(), "path": sound.path,
            "size": st.st_size, "mtime": st.st_mtime}


def read(notes: list[dict[str, Any]]) -> tuple[dict[int, Made], dict[int, mkv.Sound]]:
    made, out = {}, {}
    for x in notes:
        track = mkv.read_track(bytes.fromhex(x["track"]))
        made[track.number] = Made(x["source"], track)
        out[track.number] = _sound(track, x["path"], x["size"], _packet(track))
    return made, out


def _sound(track: mkv.Track, path: str, size: int, packet: int) -> mkv.Sound:
    codec, per = sounds.CODECS[track.codec], track.rate / 1000
    if track.codec == "A_AAC":  # behind the packets: where each begins, and how many
        with open(path, "rb") as f:
            f.seek(size - 8)
            n = int.from_bytes(f.read(8), "little")
            f.seek(size - 8 - 8 * (n + 1))
            places = array("Q", f.read(8 * (n + 1)))
        return mkv.Sound(path, 0, n, codec.packet / per, codec.delay / per, places, ADTS)
    return mkv.Sound(path, packet, size // packet, codec.packet / per, codec.delay / per)


def _listed(path: Path) -> None:
    """Write behind a file of AAC packets where each begins."""
    places = array("Q", (0,))
    with path.open("r+b") as f:
        while len(head := f.read(ADTS)) == ADTS:
            n = (head[3] & 3) << 11 | head[4] << 3 | head[5] >> 5
            if head[:2] != START["A_AAC"] or n <= ADTS:
                raise SoundError("its packets can't be told apart")
            f.seek(n - ADTS, 1)
            places.append(places[-1] + n)
        if f.seek(0, 2) != places[-1]:
            raise SoundError("it ends in the middle of a packet")
        f.write(places.tobytes() + (len(places) - 1).to_bytes(8, "little"))


def _packet(t: mkv.Track) -> int:
    """How many bytes the encoder puts in each packet of a track like this one."""
    bits = int(MIXES[t.codec][1][t.channels][:-1]) * 1000 * sounds.CODECS[t.codec].packet / t.rate
    return math.ceil(bits / 32) * 4


def _prove(film: Film, t: mkv.Track, path: Path, packet: int) -> None:
    start, size = START[t.codec], path.stat().st_size
    sound = _sound(t, str(path), size, packet)
    with path.open("rb") as f:
        for n in range(0, sound.count, max(1, sound.count // 500)):
            f.seek(sound.place(n))
            if sound.packet and size % packet or f.read(len(start)) != start:
                raise SoundError("its packets have different sizes")
    if sound.at(sound.count) < film.head.duration * WHOLE:
        raise SoundError(f"it is only {sound.at(sound.count) / 1000:.0f} s long, and the film "
                         f"{film.head.duration / 1000:.0f} s")


class Soundtracks(Copies):
    NAME, SUFFIX = "sounds", ".sound"

    def make(self, film: Film, index: mkv.Index, fit: Fit, ident: str,  # type: ignore[override]
             tick: Callable[[float], None], cancel: threading.Event | None = None
             ) -> dict[int, mkv.Sound]:
        """The tracks in `fit.made`, each made once for as long as the film's file stays."""
        out = {}
        for n, made in fit.made.items():
            t = made.track
            facts = [VERSION, film.head.path, film.head.size, film.head.mtime, made.source,
                     t.codec, t.channels, t.rate]
            mark = hashlib.sha256(json.dumps(facts).encode()).hexdigest()[:10]
            stem = Path(film.head.path).stem[:120].strip()
            path = self.folder / f"{stem} ({mark}){self.SUFFIX}"
            about = path.with_suffix(".json")
            packet = _packet(t)
            if not (about.is_file() and path.is_file()):
                self.folder.mkdir(parents=True, exist_ok=True)
                for left in self.folder.glob("*.part"):  # of one that was interrupted
                    left.unlink(missing_ok=True)
                need = film.head.duration * t.rate / 1000 / sounds.CODECS[t.codec].packet * packet
                if shutil.disk_usage(self.folder).free < need * 1.1:
                    raise SoundError(f"there is no room for it: it takes {need / 1e9:.1f} GB")
                part = path.with_suffix(".part")
                try:
                    self._encode(film, index, made, part, tick, cancel)
                    if t.codec == "A_AAC":
                        _listed(part)
                    _prove(film, t, part, packet)
                    part.replace(path)
                finally:
                    part.unlink(missing_ok=True)
                about.write_text(json.dumps({
                    "path": film.head.path, "size": film.head.size, "mtime": film.head.mtime,
                    "film": ident}), "utf-8")
            out[n] = _sound(t, str(path), path.stat().st_size, packet)
        return out

    def _encode(self, film: Film, index: mkv.Index, made: Made, out: Path,
                tick: Callable[[float], None], cancel: threading.Event | None) -> None:
        cfg, t = self.core.cfg.ffmpeg, made.track
        audio = [x for x in film.head.tracks if x.kind == mkv.AUDIO]
        k, own = next((k, x) for k, x in enumerate(audio) if x.number == made.source)
        encoder, rates = MIXES[t.codec]
        before, after = [], []
        kind = sounds.CODECS[own.codec].raw if own.codec in sounds.CODECS else ""
        if kind in LEVELLED:  # as it was mixed, and as loud as it says it is
            before = ["-drc_scale", "0"]
            some = next((f.data for f in mkv.read_frames(
                film.head, index, 0, 10_000, {x.number for x in film.head.tracks} - {own.number}
            )[own.number]), b"")
            said = sounds.level(own.codec, some)
            if said and sounds.CODECS[t.codec].raw in LEVELLED:
                after = ["-dialnorm", str(said)]
        ffmpeg.run_with_progress(
            [cfg.binary, "-nostdin", "-v", "error", "-y", "-progress", "pipe:1", "-copyts",
             *before, "-i", film.head.path, "-map", f"0:a:{k}",
             # by the film's clock: silence where it has no sound, from its very beginning
             "-af", "aresample=async=1:min_hard_comp=0.03:first_pts=0", "-ac", str(t.channels),
             "-ar", str(int(t.rate)), "-c:a", encoder, "-b:a", rates[t.channels], *after,
             "-strict", "-2", "-f", "adts" if t.codec == "A_AAC" else sounds.CODECS[t.codec].raw,
             str(out)],
            film.head.duration / 1000, tick, cancel)
