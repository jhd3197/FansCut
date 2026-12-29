"""A cut as FCPXML, the file video editors open: EffectCraft, DaVinci Resolve, Final Cut Pro.

It points at the user's own films and holds no video. The scenes come in order, each cut to its
times, with their speed, volume and borrowed sound, and a chapter where a part starts. What the
format has no common way to say is left out, and `left_out` names it.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from ..models import Segment

VERSION = "1.10"
_RATES = [Fraction(n * 1000, 1001) for n in (24, 30, 60, 120)] + [
    Fraction(n) for n in (24, 25, 30, 48, 50, 60, 100, 120)]
_SILENT = "-96dB"

Part = tuple[str, list[Segment]]


def rate_of(fps: float) -> Fraction:
    """23.976 -> 24000/1001. A file with no steady rate counts as 24000/1001."""
    if not fps or not math.isfinite(fps) or not 1 <= fps <= 240:
        return _RATES[0]
    near = min(_RATES, key=lambda r: abs(float(r) - fps))
    return near if abs(float(near) - fps) < 0.01 else Fraction(fps).limit_denominator(1001)


def _t(x: Fraction) -> str:
    return f"{x.numerator}s" if x.denominator == 1 else f"{x.numerator}/{x.denominator}s"


def left_out(segments: list[Segment]) -> list[str]:
    """What these scenes have that the file can't hold, in words."""
    out = set()
    for s in segments:
        fx, video, audio = s.fx, s.fx.get("video") or {}, s.fx.get("audio") or {}
        out |= {word for word, has in (
            ("colour", video.get("grade")), ("crops", video.get("crop")),
            ("mirrored pictures", video.get("mirror")), ("titles", fx.get("title")),
            ("held pictures", fx.get("hold")),
            ("fades", video.get("fade_in") or video.get("fade_out") or audio.get("fade_in")
             or audio.get("fade_out") or s.xfade_ms),
            ("transitions", fx.get("transition")),
            ("sound that starts early or ends late", fx.get("j_cut") or fx.get("l_cut")),
        ) if has}
    return sorted(out)


class _Doc:
    def __init__(self, probe: Callable[[str], dict[str, Any]]):
        self.root = ET.Element("fcpxml", version=VERSION)
        self.resources = ET.SubElement(self.root, "resources")
        self.probe = probe
        self.formats: dict[tuple[Fraction, int, int], str] = {}
        self.assets: dict[str, str] = {}

    def look(self, path: str) -> tuple[Fraction, int, int]:
        v = self.probe(path).get("video") or {}
        return rate_of(v.get("fps") or 0), v.get("width") or 1920, v.get("height") or 1080

    def format(self, rate: Fraction, w: int, h: int) -> str:
        key = (rate, w, h)
        if key not in self.formats:
            self.formats[key] = f"f{len(self.formats) + 1}"
            ET.SubElement(self.resources, "format", id=self.formats[key],
                          frameDuration=_t(1 / rate), width=str(w), height=str(h))
        return self.formats[key]

    def asset(self, path: str) -> str:
        if path in self.assets:
            return self.assets[path]
        info = self.probe(path)
        rate, w, h = self.look(path)
        frames = math.floor(Fraction(info.get("duration") or 0) * rate)
        attrs = {"id": f"a{len(self.assets) + 1}", "name": Path(path).stem, "start": "0s",
                 "duration": _t(frames / rate), "hasVideo": "1", "format": self.format(rate, w, h)}
        if audio := info.get("audio"):
            attrs |= {"hasAudio": "1", "audioSources": "1",
                      "audioChannels": str(audio.get("channels") or 2),
                      "audioRate": str(audio.get("sample_rate") or 48000)}
        self.assets[path] = attrs["id"]
        el = ET.SubElement(self.resources, "asset", attrs)
        ET.SubElement(el, "media-rep", kind="original-media", src=Path(path).as_uri())
        return attrs["id"]


def write(title: str, parts: list[Part], probe: Callable[[str], dict[str, Any]]) -> str:
    """The file's text. `probe`: what is known of a film (render.ffmpeg.probe)."""
    doc = _Doc(probe)
    # the movie is as big and as fast as the film most of it is from
    share: dict[tuple[Fraction, int, int], float] = {}
    for _name, segments in parts:
        for s in segments:
            look = doc.look(s.file)
            share[look] = share.get(look, 0.0) + s.end - s.start
    rate, w, h = max(share, key=lambda k: share[k])

    def frames(seconds: float) -> Fraction:
        """The nearest frame of the movie: editors refuse times between two."""
        return round(Fraction(seconds) * rate) / rate

    def last(path: str) -> Fraction:
        """Where a film ends. A scene or its sound may ask for more, and editors refuse that."""
        return math.floor(Fraction(probe(path).get("duration") or 86400) * rate) / rate

    event = ET.SubElement(ET.SubElement(doc.root, "library"), "event", name=title)
    project = ET.SubElement(event, "project", name=title)
    sequence = ET.SubElement(project, "sequence", format=doc.format(rate, w, h), tcStart="0s",
                             tcFormat="NDF", audioLayout="stereo", audioRate="48k")
    spine = ET.SubElement(sequence, "spine")
    at = Fraction(0)
    for name, segments in parts:
        for i, s in enumerate(segments):
            start, end = frames(s.start), min(frames(s.end), last(s.file))
            speed = Fraction(s.fx.get("speed", 1.0)).limit_denominator(1000)
            length = max(round((end - start) / speed * rate), 1) / rate
            local = start if speed == 1 else Fraction(0)
            clip = ET.SubElement(spine, "asset-clip", ref=doc.asset(s.file), name=s.reason,
                                 offset=_t(at), start=_t(local), duration=_t(length))
            own = doc.look(s.file)
            if own[0] != rate:
                ET.SubElement(clip, "conform-rate", scaleEnabled="0")
            if speed != 1:
                tmap = ET.SubElement(clip, "timeMap")
                for t, v in ((Fraction(0), start), (length, start + length * speed)):
                    ET.SubElement(tmap, "timept", time=_t(t), value=_t(v), interp="linear")
            sound = s.fx.get("audio") or {}
            heard = clip
            if s.audio_file:  # the picture's own sound makes room for the borrowed one
                clip.set("srcEnable", "video")
                since = min(frames(sound.get("start", 0)), last(s.audio_file) - 1 / rate)
                heard = ET.SubElement(clip, "asset-clip", ref=doc.asset(s.audio_file), lane="-1",
                                      name=Path(s.audio_file).stem, srcEnable="audio",
                                      offset=_t(local), start=_t(since),
                                      duration=_t(min(length, last(s.audio_file) - since)))
            volume = sound.get("volume", 1.0)
            if volume != 1:
                loud = ET.Element("adjust-volume", amount=f"{20 * math.log10(volume):.1f}dB"
                                  if volume else _SILENT)
                # the format wants it after the speed and before what hangs on the clip
                heard.insert(len(heard.findall("conform-rate")) + len(heard.findall("timeMap")),
                             loud)
            if i == 0 and len(parts) > 1:
                ET.SubElement(clip, "chapter-marker", start=_t(local), duration=_t(1 / rate),
                              value=name)
            at += length
    sequence.set("duration", _t(at))
    ET.indent(doc.root)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n'
            + ET.tostring(doc.root, encoding="unicode") + "\n")
