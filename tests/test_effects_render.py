"""Edit operations rendered for real: one fixture per operation.

Each test checks the output duration, that audio has no clicks at the cuts
(sample-to-sample jumps stay small on sine sources), and, for subtitles, cue
timing within ±0.1 s.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from fanscut.config import FFmpegCfg
from fanscut.models import Segment
from fanscut.planner import CutOptions, CutPlan
from fanscut.render import effects as graph
from fanscut.render import ffmpeg, plan, run, subs
from fanscut.timeline import effects
from tests.conftest import needs_ffmpeg

pytestmark = needs_ffmpeg
needs_zscale = pytest.mark.skipif(
    not shutil.which("ffmpeg") or b" zscale " not in subprocess.run(
        ["ffmpeg", "-hide_banner", "-filters"], capture_output=True).stdout,
    reason="this ffmpeg can't convert HDR")
FF = FFmpegCfg(preset="ultrafast", crf=30)


def src(path: Path, seconds: float = 8, freq: int = 440, srt: str | None = None,
        size: str = "160x120") -> str:
    """testsrc video + sine audio (+ an optional English subtitle track)."""
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
           f"testsrc=duration={seconds}:size={size}:rate=24", "-f", "lavfi", "-i",
           f"sine=frequency={freq}:duration={seconds}:sample_rate=48000"]
    maps = ["-map", "0:v", "-map", "1:a"]
    if srt:
        s = path.with_suffix(".srt")
        s.write_text(srt, encoding="utf-8")
        cmd += ["-i", str(s)]
        maps += ["-map", "2:s", "-metadata:s:s:0", "language=eng"]
    subprocess.run([*cmd, *maps, "-c:v", "libx264", "-g", "24", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-c:s", "srt", "-shortest", str(path)],
                   check=True)
    return str(path)


def render(tmp: Path, segs: list[Segment], name: str = "out.mkv") -> Path:
    cut = CutPlan(segs, [], [], 0, sum(s.duration for s in segs), CutOptions())
    out = tmp / name
    work = tmp / f"work-{name}"
    work.mkdir()
    rp = plan.build_plan(cut, FF, out, work, lambda f: ffmpeg.probe(FF, f))
    run.execute(rp, work, lambda _p: None)
    return out


def seg(file: str, a: float, b: float, **fx) -> Segment:
    return Segment("S", file, a, b, fx=fx, audio_file=fx.pop("_audio_file", None))


def duration(p: Path) -> float:
    return float(ffmpeg.probe(FF, str(p))["duration"])


def pcm(p: Path) -> np.ndarray:
    return ffmpeg.decode_audio(FF, str(p), 0, 60, 48000)


def max_jump(a: np.ndarray) -> float:
    return float(np.max(np.abs(np.diff(a)))) if len(a) > 1 else 0.0


def peak_freq(a: np.ndarray, sr: int = 48000) -> float:
    spec = np.abs(np.fft.rfft(a * np.hanning(len(a))))
    return float(np.fft.rfftfreq(len(a), 1 / sr)[np.argmax(spec)])


@pytest.fixture
def media(tmp_path):
    return {"a": src(tmp_path / "a.mkv"), "b": src(tmp_path / "b.mkv", freq=660)}


def test_plain_segments_keep_the_fast_path(tmp_path, media):
    cut = CutPlan([Segment("S", media["a"], 1, 3), Segment("S", media["a"], 4, 6)],
                  [], [], 0, 4, CutOptions())
    rp = plan.build_plan(cut, FF, tmp_path / "o.mkv", tmp_path, lambda f: ffmpeg.probe(FF, f))
    assert rp.mode == "copy"


@pytest.mark.parametrize("speed", [0.5, 2.0])
def test_speed_keeps_pitch(tmp_path, media, speed):
    out = render(tmp_path, [seg(media["a"], 1, 5, speed=speed)])
    assert duration(out) == pytest.approx(4 / speed, abs=0.1)
    assert peak_freq(pcm(out)) == pytest.approx(440, abs=15)  # atempo: same pitch


def test_slow_scenes_move_in_every_picture(tmp_path, media):
    out = render(tmp_path, [seg(media["a"], 1, 3, speed=0.6)])
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "0.5", "-t", "2", "-i", str(out), "-an",
                          "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    v = np.frombuffer(raw, np.uint8).reshape(-1, 120 * 160).astype(float)
    change = np.abs(np.diff(v, axis=0)).mean(1)
    assert np.percentile(change, 5) > np.median(change) * 0.3  # a repeated picture has no change


def test_hold_freezes_the_last_frame(tmp_path, media):
    out = render(tmp_path, [seg(media["a"], 1, 3, hold=1.5)])
    assert duration(out) == pytest.approx(3.5, abs=0.1)


def test_dissolve_keeps_total_length_and_no_clicks(tmp_path, media):
    segs = [seg(media["a"], 1, 4), seg(media["b"], 2, 5, transition={"type": "dissolve",
                                                                     "duration": 0.5})]
    out = render(tmp_path, segs)
    assert duration(out) == pytest.approx(6.0, abs=0.1)
    assert max_jump(pcm(out)) < 0.12


def test_dip_to_black_fades_the_join(tmp_path, media):
    segs = [seg(media["a"], 1, 4), seg(media["b"], 2, 5, transition={"type": "dip",
                                                                     "duration": 1.0})]
    out = render(tmp_path, segs)
    assert duration(out) == pytest.approx(6.0, abs=0.1)
    frame = ffmpeg.decode_video(FF, str(out), 2.98, 0.1, fps=24)
    assert frame.mean() < 25  # black at the join


def test_hard_cut_between_phases_does_not_click(tmp_path, media):
    # 440 Hz and 660 Hz cut at arbitrary points: a raw join would jump
    segs = [seg(media["a"], 1.013, 3.0, video={"mirror": True}),
            seg(media["b"], 2.371, 4.0, video={"mirror": True})]
    out = render(tmp_path, segs)
    assert duration(out) == pytest.approx(3.616, abs=0.1)
    assert max_jump(pcm(out)) < 0.12


@pytest.mark.parametrize("kind", ["j_cut", "l_cut"])
def test_j_and_l_cuts_keep_sync_length(tmp_path, media, kind):
    segs = [seg(media["a"], 1, 4), seg(media["b"], 2, 5, **{kind: 0.6})]
    out = render(tmp_path, segs)
    assert duration(out) == pytest.approx(6.0, abs=0.1)
    a = pcm(out)
    # J: the 660 Hz audio is already there 0.6 s before the picture cut at 3.0 s
    # L: the 440 Hz audio still plays 0.6 s after it
    window = a[int(2.55 * 48000):int(2.85 * 48000)] if kind == "j_cut" \
        else a[int(3.15 * 48000):int(3.45 * 48000)]
    assert peak_freq(window) == pytest.approx(660 if kind == "j_cut" else 440, abs=15)
    assert max_jump(a) < 0.12


def test_music_bridge_replaces_the_audio(tmp_path, media):
    s = seg(media["a"], 1, 4, audio={"src": "B", "start": 2.0, "fade_in": 0.3, "volume": 0.8},
            _audio_file=media["b"])
    out = render(tmp_path, [s])
    assert duration(out) == pytest.approx(3.0, abs=0.1)
    assert peak_freq(pcm(out)[48000:96000]) == pytest.approx(660, abs=15)


def test_crop_and_grade(tmp_path, media):
    out = render(tmp_path, [seg(media["a"], 1, 3, video={
        "crop": [0.25, 0.25, 0.5, 0.5], "grade": {"saturation": 0.0, "exposure": 0.3}})])
    assert duration(out) == pytest.approx(2.0, abs=0.1)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-i", str(out), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "yuv444p", "-"],
                         capture_output=True, check=True).stdout
    u = np.frombuffer(raw, np.uint8)[160 * 120:2 * 160 * 120]
    assert abs(float(u.mean()) - 128) < 4  # saturation 0: no colour left


def test_title_card(tmp_path):
    big = src(tmp_path / "big.mkv", size="640x360")
    plain = render(tmp_path, [seg(big, 1, 4)], "plain.mkv")
    titled = render(tmp_path, [seg(big, 1, 4, title={"text": "Sixty years later",
                                                            "duration": 2})], "titled.mkv")
    assert duration(titled) == pytest.approx(3.0, abs=0.1)
    band = (slice(295, 335), slice(20, 400))  # where the caption sits
    shown = np.abs(gray(titled, 1.0)[band] - gray(plain, 1.0)[band])
    gone = np.abs(gray(titled, 2.6)[band] - gray(plain, 2.6)[band])
    assert (shown > 60).sum() > 20  # white glyphs over the picture
    assert (gone > 60).sum() < 5  # after its 2 s the card is gone


def gray(p: Path, t: float, w: int = 640, h: int = 360, fmt: str = "gray") -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(p), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", fmt, "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, "<u2" if "10" in fmt else np.uint8)[:w * h].reshape(h, w).astype(int)


def test_end_title_stands_on_black_while_the_sound_goes_on(tmp_path):
    big = src(tmp_path / "big.mkv", size="640x360")
    end = {"text": "Harbor Lights, 100%", "duration": 2, "place": "end"}
    plain = render(tmp_path, [seg(big, 1, 4, hold=2)], "plain.mkv")
    out = render(tmp_path, [seg(big, 1, 4, hold=2, title=end, _audio_file=big,
                                audio={"src": "S", "start": 2.0})], "end.mkv")
    assert duration(out) == pytest.approx(5.0, abs=0.1)  # no longer than without
    assert np.abs(gray(out, 1.5) - gray(plain, 1.5)).mean() < 2  # the scene is untouched
    card = gray(out, 4.0)
    rows, cols = np.nonzero(card > 150)
    assert len(rows) > 200
    assert abs(cols.min() + cols.max() - 640) < 12 and abs(rows.min() + rows.max() - 360) < 30
    card[rows.min() - 4:rows.max() + 5, cols.min() - 4:cols.max() + 5] = 0
    assert card.max() < 24  # the picture is gone
    assert gray(out, 3.02).max() < 60  # and was before the title came
    assert np.abs(pcm(out)[int(3.5 * 48000):int(4.8 * 48000)]).max() > 0.05


def test_caption_is_large_low_and_there_at_once(tmp_path):
    big = src(tmp_path / "big.mkv", size="640x360")
    words = {"text": "Harbor Lights", "duration": 1}
    plain, corner, out = (render(tmp_path, [seg(big, 1, 3, **fx)], name) for name, fx in (
        ("plain.mkv", {}), ("corner.mkv", {"title": words}),
        ("caption.mkv", {"title": {**words, "place": "caption"}})))
    new, small = (np.abs(gray(f, 0.2) - gray(plain, 0.2)) > 40 for f in (out, corner))
    rows, cols = np.nonzero(new)
    assert new.sum() > 2 * small.sum()
    assert abs(cols.min() + cols.max() - 640) < 16 and rows.min() > 240 and rows.max() < 335
    assert np.abs(gray(out, 1.5) - gray(plain, 1.5)).mean() < 2  # gone, and the picture stays


@pytest.mark.parametrize(("text", "end"), [("W" * 80, 3), ("Tide Pool", 1.6)])
def test_end_title_fits_the_picture_and_a_short_scene(tmp_path, text, end):
    big = src(tmp_path / "big.mkv", seconds=4, size="640x360")
    out = render(tmp_path, [seg(big, 1, end, title={"text": text, "duration": 10,
                                                    "place": "end"})])
    assert duration(out) == pytest.approx(end - 1, abs=0.1)
    cols = np.nonzero(gray(out, (end - 1) * 0.75) > 60)[1]  # it has the second half
    # room at both sides, less than planned: letters this small are rounded to whole pixels
    assert len(cols) and cols.min() > 16 and cols.max() < 624


def test_subtitles_follow_the_cut(tmp_path):
    srt = ("1\n00:00:01,000 --> 00:00:02,000\nfirst\n\n"
           "2\n00:00:05,000 --> 00:00:06,000\nsecond\n\n"
           "3\n00:00:07,000 --> 00:00:07,500\ngone\n")
    a = src(tmp_path / "s.mkv", srt=srt)
    segs = [seg(a, 4.0, 6.5, speed=0.5), seg(a, 0.5, 2.5)]
    out = tmp_path / "out.mkv"
    out.write_bytes(b"")
    written, warns = subs.write_sidecars(FF, segs, out, lambda f: ffmpeg.probe(FF, f))
    assert [Path(w).name for w in written] == ["out.eng.srt"] and not warns
    cues = subs.parse_srt(Path(written[0]).read_text(encoding="utf-8"))
    # seg 1 (4.0–6.5 at half speed → 5 s): "second" 5–6 → 2.0–4.0
    # seg 2 starts at 5.0: "first" 1–2 → 5.5–6.5; "gone" (7.0) is cut out
    assert [c.text for c in cues] == ["second", "first"]
    for c, (s, e) in zip(cues, [(2.0, 4.0), (5.5, 6.5)], strict=True):
        assert c.start == pytest.approx(s, abs=0.1) and c.end == pytest.approx(e, abs=0.1)


def lines(tmp_path: Path, *segs: Segment) -> list[tuple[str, float, float]]:
    """The subtitles a cut gets, to a tenth of a second (AAC shifts a file by 0.02)."""
    written, warns = subs.write_sidecars(FF, list(segs), tmp_path / "out.mkv",
                                         lambda f: ffmpeg.probe(FF, f))
    assert not warns
    cues = subs.parse_srt(Path(written[0]).read_text(encoding="utf-8")) if written else []
    return [(c.text, round(c.start, 1), round(c.end, 1)) for c in cues]


def test_subtitles_come_with_a_borrowed_line(tmp_path):
    a = src(tmp_path / "a.mkv", srt="1\n00:00:01,000 --> 00:00:02,000\nnot heard\n")
    b = src(tmp_path / "b.mkv", srt="1\n00:00:05,000 --> 00:00:06,000\nborrowed\n")
    # 3 s of a's picture with b's sound from 4.0; a's own line under it is not heard
    over = seg(a, 0.0, 3.0, audio={"src": "B", "start": 4.0}, _audio_file=b)
    assert lines(tmp_path, over, seg(a, 0.5, 2.5)) == [
        ("borrowed", 1.0, 2.0), ("not heard", 3.5, 4.5)]
    muted = seg(a, 0.0, 3.0, audio={"volume": 0})
    assert lines(tmp_path, muted, seg(b, 4.0, 7.0)) == [("borrowed", 4.0, 5.0)]


def test_subtitles_start_with_an_early_or_late_sound(tmp_path):
    a = src(tmp_path / "a.mkv", srt="1\n00:00:02,600 --> 00:00:04,000\nout\n")
    b = src(tmp_path / "b.mkv", srt="1\n00:00:03,500 --> 00:00:05,800\nin\n")
    # b's sound starts 0.5 s before its picture, and a's stops there
    assert lines(tmp_path, seg(a, 0.0, 3.0), seg(b, 4.0, 6.0, j_cut=0.5)) == [
        ("in", 2.5, 4.8)]
    # a's sound goes on for 0.5 s under b's picture
    assert lines(tmp_path, seg(a, 0.0, 3.0), seg(b, 4.0, 6.0, l_cut=0.5)) == [
        ("out", 2.6, 3.5), ("in", 3.5, 4.8)]


def test_a_line_that_runs_on_under_a_new_picture_stays_one_subtitle(tmp_path):
    a = src(tmp_path / "a.mkv", srt="1\n00:00:01,000 --> 00:00:03,000\none line\n")
    b = src(tmp_path / "b.mkv")
    goes_on = seg(b, 0.0, 2.0, audio={"src": "A", "start": 2.0}, _audio_file=a)
    assert lines(tmp_path, seg(a, 0.0, 2.0), goes_on) == [("one line", 1.0, 3.0)]
    # the 0.2 s a cut leaves of it would only flash up
    assert lines(tmp_path, seg(a, 0.0, 1.2), seg(a, 0.0, 4.0)) == [("one line", 2.2, 4.2)]
    # played twice, it is there twice
    assert lines(tmp_path, seg(a, 0.0, 4.0), seg(a, 0.0, 4.0)) == [
        ("one line", 1.0, 3.0), ("one line", 5.0, 7.0)]


def test_the_end_of_a_line_whose_words_are_gone_is_left_out(tmp_path):
    a = src(tmp_path / "a.mkv", srt="1\n00:00:01,000 --> 00:00:04,000\na long line\n\n"
                                    "2\n00:00:05,000 --> 00:00:06,200\nshort\n")
    # 0.8 s of the first line's 3 are left: it only stayed up after its words
    assert lines(tmp_path, seg(a, 3.2, 4.8)) == []
    # with more of it left some words can still be heard, as in the 0.8 s it starts with
    assert lines(tmp_path, seg(a, 2.7, 4.8)) == [("a long line", 0.0, 1.3)]
    assert lines(tmp_path, seg(a, 0.0, 1.8)) == [("a long line", 1.0, 1.8)]
    # most of a short line is left
    assert lines(tmp_path, seg(a, 5.4, 6.8)) == [("short", 0.0, 0.8)]


def test_a_film_is_read_once_for_all_its_subtitles(tmp_path, monkeypatch):
    cue = "1\n00:00:01,000 --> 00:00:02,000\n{}\n"
    a = src(tmp_path / "a.mkv", srt=cue.format("hello"))
    (tmp_path / "es.srt").write_text(cue.format("hola"), encoding="utf-8")
    two = str(tmp_path / "two.mkv")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", a, "-i", str(tmp_path / "es.srt"),
                    "-map", "0", "-map", "1", "-c", "copy", "-metadata:s:s:1", "language=spa",
                    two], check=True)
    reads = []
    real = subs.procs.run

    def run_(cmd, *a, **k):
        reads.extend([cmd] if "srt" in cmd else [])  # the rest looks at what the file has
        return real(cmd, *a, **k)
    monkeypatch.setattr(subs.procs, "run", run_)
    out = tmp_path / "out.mkv"
    written, warns = subs.write_sidecars(FF, [seg(two, 0.5, 3.0), seg(two, 0.0, 3.0)], out,
                                         lambda f: ffmpeg.probe(FF, f))
    assert len(reads) == 1 and not warns
    text = {Path(w).name: [c.text for c in subs.parse_srt(Path(w).read_text(encoding="utf-8"))]
            for w in written}
    assert text == {"out.eng.srt": ["hello"] * 2, "out.spa.srt": ["hola"] * 2}


TALK = ("1\n00:00:00,500 --> 00:00:01,250\n{0} <i>one</i>\nsecond row\n\n"
        "2\n00:00:02,000 --> 00:00:03,000\n{0} two, " + "long " * 900 + "\n\n"
        "3\n00:00:02,000 --> 00:00:03,000\n{0} at the same time\n\n"
        "4\n00:00:07,040 --> 00:00:08,960\n{0} four\n")


def two_languages(tmp_path: Path, late: float = 0.0, codec: str = "srt") -> str:
    for lang in ("eng", "spa"):
        (tmp_path / f"{lang}.srt").write_text(TALK.format(lang), encoding="utf-8")
    out = str(tmp_path / "film.mkv")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src(tmp_path / "plain.mkv", seconds=10),
                    "-i", str(tmp_path / "eng.srt"), "-i", str(tmp_path / "spa.srt"),
                    "-map", "0:v", "-map", "0:a", "-map", "1", "-map", "2", "-c:v", "copy",
                    "-c:a", "copy", "-c:s", codec, "-output_ts_offset", str(late), out],
                   check=True)
    return out


def _all(cues):
    return {i: [(round(c.start, 3), round(c.end, 3), c.text) for c in own]
            for i, own in cues.items()}


@pytest.mark.parametrize(("late", "codec"), [(0.0, "srt"), (1.5, "srt"), (0.0, "ass")])
def test_subtitle_lines_are_read_where_the_index_says(tmp_path, monkeypatch, late, codec):
    """The same lines as from reading the whole film, also when that starts later than 0:00."""
    film = two_languages(tmp_path, late, codec)
    whole = subs._convert(FF, film, [2, 3], tmp_path, [])
    assert [len(x) for x in whole.values()] == [4, 4]
    commands = []
    real = subs.procs.run
    monkeypatch.setattr(subs.procs, "run", lambda c, *a, **k: commands.append(c) or real(c, *a, **k))
    assert _all(subs.extract(FF, film, [2, 3])) == _all(whole)
    assert not any(film in c for c in commands if "srt" in c)


def test_two_lines_of_one_moment_can_share_an_entry(tmp_path):
    """Older versions of ffmpeg list only the first."""
    head = subs.mkv.read_head(two_languages(tmp_path))
    once = {(ms, n): (ms, n, at, rel) for ms, n, at, rel in reversed(head.cues)}
    assert len([c for c in once.values() if c[1] == 3]) == 3
    head.cues = list(once.values())
    assert [[f.ms for f in x] for x in subs.mkv.read_lines(head, {3, 4}).values()] == [
        [500, 2000, 2000, 7040]] * 2


@pytest.mark.parametrize("why", ["another program", "a track without entries", "no places",
                                 "wrong places"])
def test_an_index_without_all_lines_is_not_trusted(tmp_path, monkeypatch, why):
    film = two_languages(tmp_path)
    read_head = subs.mkv.read_head

    def told(path):
        head = read_head(path)
        if why == "another program":
            head.made_by = "Some Recorder 1.0"
        elif why == "a track without entries":
            head.cues = [c for c in head.cues if c[1] != 4]
        else:
            head.cues = [(ms, n, at, None if why == "no places" else (rel or 0) + 3)
                         for ms, n, at, rel in head.cues]
        return head
    monkeypatch.setattr(subs.mkv, "read_head", told)
    assert subs._picked(FF, film, [2, 3], tmp_path / "small.mkv") is None
    assert [len(x) for x in subs.extract(FF, film, [2, 3]).values()] == [4, 4]


def test_a_file_next_to_the_film_stands_in_for_a_track_it_does_not_have(tmp_path):
    cue = "1\n00:00:01,000 --> 00:00:02,000\n{}\n"
    a = src(tmp_path / "Tide Pool.mkv", srt=cue.format("inside"))
    b = src(tmp_path / "Harbor Lights.mkv")
    for name, text in {"Tide Pool.en.srt": "never used", "Harbor Lights.en.srt": "outside",
                       "Harbor Lights.fr.forced.srt": "forc\u00e9", "Harbor Lights.en.hi.srt": "[wind]",
                       "Harbor Lights.Other Cut.en.srt": "of another film"}.items():
        (tmp_path / name).write_text(cue.format(text), encoding="utf-8")
    (tmp_path / "Harbor Lights.es.srt").write_bytes(cue.format("a\u00f1o").encode("cp1252"))
    (tmp_path / "Harbor Lights.de.vtt").write_text(
        "WEBVTT\n\n00:01.000 --> 00:02.000\ndraussen\n", encoding="utf-8")
    out = tmp_path / "Both.mkv"
    written, warns = subs.write_sidecars(FF, [seg(a, 0.0, 3.0), seg(b, 0.0, 3.0)], out,
                                         lambda f: ffmpeg.probe(FF, f))
    text = {Path(w).name: [(c.text, round(c.start)) for c in
                           subs.parse_srt(Path(w).read_text(encoding="utf-8"))] for w in written}
    assert text == {"Both.eng.srt": [("inside", 1), ("outside", 4)],
                    "Both.eng.sdh.srt": [("[wind]", 4)], "Both.fra.forced.srt": [("forc\u00e9", 4)],
                    "Both.deu.srt": [("draussen", 4)]}
    assert len(warns) == 1 and "Harbor Lights.es.srt" in warns[0]


def test_subtitle_files_are_known_by_their_names(tmp_path):
    for name in ("en", "pt-BR", "hi", "eng.sdh", "en.cc.forced", "2.en", "commentary"):
        (tmp_path / f"Tide Pool.{name}.srt").write_text("", encoding="utf-8")
    (tmp_path / "Tide Pool.srt").write_text("", encoding="utf-8")
    assert {k: p.name for k, p in subs.beside(str(tmp_path / "Tide Pool.mkv")).items()} == {
        ("eng", False, False): "Tide Pool.en.srt", ("por", False, False): "Tide Pool.pt-BR.srt",
        ("hin", False, False): "Tide Pool.hi.srt", ("eng", False, True): "Tide Pool.eng.sdh.srt",
        ("eng", True, True): "Tide Pool.en.cc.forced.srt",
        ("und", False, False): "Tide Pool.srt"}
    assert subs.beside(str(tmp_path / "gone" / "x.mkv")) == {}


def test_one_language_written_two_ways_is_one_track(tmp_path):
    clips = [src(tmp_path / f"{n}.mkv", srt=f"1\n00:00:01,000 --> 00:00:02,000\n{n}\n")
             for n in ("first", "second")]
    said = {clips[0]: "fre", clips[1]: "fra"}

    def probe(f):
        info = ffmpeg.probe(FF, f)
        info["subtitle_tracks"][0]["language"] = said[f]
        return info
    written, _ = subs.write_sidecars(FF, [seg(c, 0.0, 3.0) for c in clips],
                                     tmp_path / "out.mkv", probe)
    assert [Path(w).name for w in written] == ["out.fre.srt"]
    assert len(subs.parse_srt(Path(written[0]).read_text(encoding="utf-8"))) == 2


def test_a_film_with_only_picture_subtitles_says_so(tmp_path):
    a = src(tmp_path / "Tide Pool.mkv")
    info = {"subtitle_tracks": [{"index": 2, "codec": "hdmv_pgs_subtitle", "language": "eng"}]}
    _, warns = subs.write_sidecars(FF, [seg(a, 0.0, 3.0)], tmp_path / "out.mkv", lambda _f: info)
    assert len(warns) == 1 and "Tide Pool.mkv only has picture subtitles" in warns[0]
    (tmp_path / "Tide Pool.en.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nhi\n",
                                               encoding="utf-8")
    written, warns = subs.write_sidecars(FF, [seg(a, 0.0, 3.0)], tmp_path / "out.mkv",
                                         lambda _f: info)
    assert [Path(w).name for w in written] == ["out.eng.srt"] and "only has" not in warns[0]


def test_a_film_too_slow_to_read_does_not_fail_the_build(tmp_path, monkeypatch):
    slow = src(tmp_path / "slow.mkv", srt="1\n00:00:01,000 --> 00:00:02,000\nlate\n")
    good = src(tmp_path / "good.mkv", srt="1\n00:00:01,000 --> 00:00:02,000\non time\n")
    real = subs.procs.run

    def run_(cmd, *a, **k):
        if slow in cmd and "srt" in cmd:
            raise subprocess.TimeoutExpired(cmd, 600)
        return real(cmd, *a, **k)
    monkeypatch.setattr(subs.procs, "run", run_)
    monkeypatch.setattr(subs.mkv, "read_lines", lambda *_: None)  # its index doesn't have them
    written, warns = subs.write_sidecars(FF, [seg(slow, 0.0, 3.0), seg(good, 0.0, 3.0)],
                                         tmp_path / "out.mkv", lambda f: ffmpeg.probe(FF, f))
    cues = subs.parse_srt(Path(written[0]).read_text(encoding="utf-8"))
    assert [(c.text, round(c.start)) for c in cues] == [("on time", 4)]
    assert len(warns) == 1 and "slow.mkv" in warns[0]


def test_forced_tracks_stay_forced():
    assert subs.sidecar_name("Took", ("eng", True, False)) == "Took.eng.forced.srt"
    assert subs.track_key({"language": "eng", "title": "SDH", "forced": False}) == \
        ("eng", False, True)


def hdr10_clip(hdr: Path, brightest: int = 1000, colour: float = 1.0) -> None:
    """Its test picture goes up to 10000 nits, whatever it says. At full `colour` it has the
    strongest there are in BT.2020, which no film uses."""
    md = ("G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)"
          f"L({brightest}0000,50)")
    subprocess.run([
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
        "testsrc2=duration=4:size=256x144:rate=24", "-f", "lavfi", "-i",
        "sine=frequency=440:duration=4:sample_rate=48000",
        "-vf", f"hue=s={colour},scale=out_color_matrix=bt2020:out_range=tv",
        "-c:v", "libx265",
        "-preset", "ultrafast", "-pix_fmt", "yuv420p10le",
        "-x265-params", f"colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:"
                        f"hdr10=1:repeat-headers=1:master-display={md}:max-cll={brightest},400",
        "-color_primaries", "bt2020", "-color_trc", "smpte2084", "-colorspace", "bt2020nc",
        "-c:a", "aac", "-shortest", str(hdr)], check=True)


@needs_zscale
def test_the_colour_table_is_what_the_filters_make(tmp_path):
    """HDR to SDR: looked up, a colour is the one ffmpeg would have worked out."""
    hdr = tmp_path / "hdr.mkv"
    hdr10_clip(hdr)
    assert ffmpeg.signal_peak(FF, str(hdr), "smpte2084") == 10
    hdr10_clip(hdr, brightest=10000, colour=0.4)  # as in a film: no brighter than it says
    table = tmp_path / "it's a table.cube"
    table.write_text(ffmpeg.sdr_table(FF, str(hdr), "smpte2084"), encoding="utf-8")
    out = graph.Out("yuv420p", tonemap=frozenset([str(hdr)]), tables={str(hdr): str(table)})
    # ffmpeg 8 loses how bright the film gets before `tonemap` asks for it, so say it here
    filters = graph.TONEMAP.replace("tonemap=hable", "tonemap=hable:peak=100")
    assert filters != graph.TONEMAP
    made = []
    for chain in (filters, graph.to_sdr(str(hdr), out)):
        script = tmp_path / "filters.txt"
        script.write_text(f"[0:v]{chain}[v]", encoding="utf-8")
        film = tmp_path / f"sdr{len(made)}.mkv"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(hdr), ffmpeg.graph_option(FF),
                        str(script), "-map", "[v]", "-c:v", "ffv1", str(film)], check=True)
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(film), "-f", "rawvideo", "-"],
                             capture_output=True, check=True).stdout
        made.append(np.frombuffer(raw, np.uint8).astype(int))
    off = np.abs(made[0] - made[1])
    # a table with 33 points a side is three times as far off
    assert off.mean() < 0.3 and np.percentile(off, 99) <= 3, (off.mean(), np.percentile(off, 99))
    info = ffmpeg.probe(FF, str(film))["video"]
    assert info["color_transfer"] == "bt709" and info["color_primaries"] == "bt709"
    assert not ffmpeg.hdr10_params(FF, str(film))  # a TV must not take it for HDR


@pytest.mark.parametrize("container", ["mkv", "mp4"])
@pytest.mark.parametrize("open_pixels", [plan.OPEN_PIXELS, 1])  # in one go, and in pieces
def test_hdr10_survives_an_edited_render(tmp_path, monkeypatch, open_pixels, container):
    monkeypatch.setattr(plan, "OPEN_PIXELS", open_pixels)
    hdr = tmp_path / "hdr.mkv"
    hdr10_clip(hdr)
    cut = CutPlan([seg(str(hdr), 0.5, 2, video={"grade": {"saturation": 0.9}}),
                   seg(str(hdr), 2.5, 4, title={"text": "Harbor Lights", "duration": 0.6,
                                                "place": "end"})], [], [], 0, 3, CutOptions())
    out, work = tmp_path / f"graded.{container}", tmp_path / "w"
    work.mkdir()
    rp = plan.build_plan(cut, FF, out, work, lambda f: ffmpeg.probe(FF, f),
                         hdr_params=lambda f: ffmpeg.hdr10_params(FF, f))
    encode = rp.pieces[0].command if rp.pieces else rp.command
    assert len(rp.pieces) == (2 if open_pixels == 1 else 0)
    assert "libx265" in encode and any("master-display" in c for c in encode)
    run.execute(rp, work, lambda _p: None)
    assert duration(out) == pytest.approx(3, abs=0.1)
    info = ffmpeg.probe(FF, str(out))["video"]
    assert info["color_transfer"] == "smpte2084" and info["color_primaries"] == "bt2020"
    assert info["pix_fmt"] == "yuv420p10le"
    white = gray(out, 2.7, 256, 144, "gray10le").max() / 1023  # 203 nits, not all it can do
    assert white == pytest.approx(0.58, abs=0.06)
    assert "master-display=G(13250,34500)" in ffmpeg.hdr10_params(FF, str(out))


@pytest.mark.parametrize("bad", [
    {"speed": 3}, {"speed": 0.2}, {"hold": 11}, {"video": {"crop": [0.5, 0, 0.6, 1]}},
    {"video": {"grade": {"exposure": 5}}}, {"video": {"filter": "eq"}},
    {"transition": {"type": "wipe"}}, {"j_cut": 0.5, "l_cut": 0.5},
    {"audio": {"src": "NOPE"}}, {"audio": {"start": 3}}, {"title": {"text": "a\nb"}},
    {"title": {"text": "x" * 81}}, {"title": {"text": "x", "place": "top"}},
    {"audio": {"src": "S01E01", "file": "/etc/passwd"}},
])
def test_bounds_are_tight(bad):
    with pytest.raises(effects.EffectError):
        effects.validate(bad, "seg", {"S01E01": {"duration": 100}})


def test_effects_survive_recipe_validation():
    from fanscut.timeline import recipe

    doc = {"schema": 2, "kind": "timeline", "title": "T", "series": {"title": "T"},
           "sources": {"S01E01": {"duration": 100}, "S01E02": {"duration": 100}},
           "parts": [{"title": "P", "segments": [
               {"src": "S01E01", "start": 1, "end": 9, "speed": 0.9, "j_cut": 0.4,
                "audio": {"src": "S01E02", "start": 20, "fade_in": 1.5, "volume": 0.8},
                "video": {"fade_out": 1, "crop": [0.05, 0, 0.9, 1],
                          "grade": {"exposure": 0.1, "saturation": 0.95, "temperature": -3}},
                "transition": {"type": "dissolve", "duration": 0.5},
                "title": {"text": "Sixty years later", "duration": 3}}]}]}
    clean = recipe.validate(json.loads(json.dumps(doc)))["parts"][0]["segments"][0]
    assert clean["speed"] == 0.9 and clean["audio"]["src"] == "S01E02"
    assert clean["title"]["text"] == "Sixty years later"
