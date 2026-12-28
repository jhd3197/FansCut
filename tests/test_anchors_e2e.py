"""Anchors vs six synthetic 'other releases' of the same episode (real ffmpeg)."""

import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from fanscut.config import FFmpegCfg, FingerprintCfg
from fanscut.render import ffmpeg
from fanscut.timeline import anchors
from tests.conftest import needs_ffmpeg

pytestmark = needs_ffmpeg

FF = FFmpegCfg()
FP = FingerprintCfg()
DUR = 120.0
CUTS = [30.5, 61.2, 100.0]
# a moving chirp over a music bed + noise: every 8 s window sounds different
BASE_AUDIO = ("aevalsrc=0.2*sin(6.283*220*t)+0.25*sin(6.283*(300+500*t/120)*t)"
              "+0.15*random(0):s=8000:duration=120")
# a real dub shares no waveform with the original: pure noise forces the video path
DUB_AUDIO = "anoisesrc=color=white:seed=9:amplitude=0.5:duration=122"


def _run(args, out: Path):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args, str(out)], check=True)


def _probe_dur(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return float(json.loads(r.stdout)["format"]["duration"])


@pytest.fixture(scope="module")
def releases(tmp_path_factory):
    """The author's file plus six ways someone else's copy can differ."""
    d = tmp_path_factory.mktemp("releases")
    base = d / "base.mkv"
    _run(["-f", "lavfi", "-i", "mandelbrot=size=320x240:rate=24", "-t", "120",
          "-f", "lavfi", "-i", BASE_AUDIO, "-c:v", "libx264", "-g", "24", "-pix_fmt", "yuv420p",
          "-c:a", "aac", "-shortest"], base)
    out = {"base": base}

    shifted = d / "shifted.mkv"  # +2.3 s bumper
    _run(["-i", str(base), "-vf", "tpad=start_duration=2.3", "-af", "adelay=2300",
          "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"], shifted)
    out["shifted"] = shifted

    reenc = d / "reenc.mkv"  # different codec and bitrate
    _run(["-i", str(base), "-c:v", "mpeg4", "-q:v", "9", "-c:a", "aac", "-b:a", "64k"], reenc)
    out["reenc"] = reenc

    tempo = d / "tempo.mkv"  # PAL speedup: 25 fps, tempo x1.0427
    _run(["-i", str(base), "-vf", "setpts=PTS/1.0427,fps=25", "-af", "atempo=1.0427",
          "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"], tempo)
    out["tempo"] = tempo

    block = d / "blockcut.mkv"  # 30 s removed from the middle (ads)
    _run(["-i", str(base), "-filter_complex",
          "[0:v]trim=0:50,setpts=PTS-STARTPTS[v0];[0:a]atrim=0:50,asetpts=PTS-STARTPTS[a0];"
          "[0:v]trim=80:120,setpts=PTS-STARTPTS[v1];[0:a]atrim=80:120,asetpts=PTS-STARTPTS[a1];"
          "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]",
          "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-pix_fmt", "yuv420p"], block)
    out["blockcut"] = block

    letter = d / "letterbox.mkv"  # black bars
    _run(["-i", str(base), "-vf", "pad=320:290:0:25:black",
          "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "copy"], letter)
    out["letterbox"] = letter

    dub = d / "dub.mkv"  # different voice track, video shifted 1.7 s
    _run(["-i", str(base), "-f", "lavfi", "-i", DUB_AUDIO,
          "-filter_complex", "[0:v]tpad=start_duration=1.7[v];[1:a]adelay=1700[a]",
          "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
          "-c:a", "aac", "-shortest"], dub)
    out["dub"] = dub
    return out


@pytest.fixture(scope="module")
def author_anchors(releases):
    return {t: anchors.make_anchors(FF, str(releases["base"]), t, FP) for t in CUTS}


def _corrected(release, t, anchor):
    r = anchors.find_in_file(FF, FP, str(release), t, anchor)
    assert r["method"] != "none", f"no match at t={t} in {release}"
    return r


@pytest.mark.parametrize("name", ["base", "letterbox"])
def test_the_pictures_are_read_once_an_edge(releases, monkeypatch, name):
    path = str(releases[name])
    asked = []
    look = anchors._look
    monkeypatch.setattr(anchors, "_look", lambda *a: asked.append(a[3]) or look(*a))
    monkeypatch.setattr(anchors, "_bars", {})
    for t in CUTS:
        bars = ffmpeg.detect_crop(FF, path, t - anchors.WINDOW, 2 * anchors.WINDOW)
        frames = ffmpeg.decode_video(FF, path, t - anchors.WINDOW, 2 * anchors.WINDOW,
                                     anchors.VIDEO_FPS, bars)
        assert anchors.make_anchors(FF, path, t, FP, ("v",)) == {
            "v": anchors.encode_hashes(anchors.video_hashes(frames))}
    assert len(asked) == len(CUTS) + 1  # the black bars are only news the first time


def test_a_card_that_cannot_read_the_file(releases, author_anchors, monkeypatch):
    monkeypatch.setattr(ffmpeg, "card_works", lambda *a: True)
    monkeypatch.setattr(anchors, "ON_CARD", ["-hwaccel", "none-of-that"])
    made = anchors.make_anchors(FFmpegCfg(nvenc=True), str(releases["base"]), 61.2, FP)
    assert made == author_anchors[61.2]


def test_a_scene_is_looked_for_near_its_time_first(releases, author_anchors, monkeypatch):
    read = []
    decode = ffmpeg.decode_audio
    monkeypatch.setattr(ffmpeg, "decode_audio", lambda *a: read.append(a[3]) or decode(*a))
    near, far = 2 * (anchors.NEAR + anchors.WINDOW), 2 * (anchors.SEARCH + anchors.WINDOW)
    a = author_anchors[61.2]
    assert abs(_corrected(releases["base"], 59.0, a)["offset"] - 2.2) <= 0.05
    assert read == [near]
    read.clear()
    assert abs(_corrected(releases["base"], 81.2, a)["offset"] + 20) <= 0.11
    assert read == [near, far]


def test_same_release_is_exact(releases, author_anchors):
    for t, a in author_anchors.items():
        r = _corrected(releases["base"], t, a)
        assert abs(r["time"] - t) <= 0.05 and r["method"] == "audio"


def test_bumper_shift_corrects(releases, author_anchors):
    for t, a in author_anchors.items():
        r = _corrected(releases["shifted"], t, a)
        assert abs(r["time"] - (t + 2.3)) <= 0.25  # frame grid + codec priming near file end


def test_reencode_survives(releases, author_anchors):
    for t, a in author_anchors.items():
        r = _corrected(releases["reenc"], t, a)
        assert abs(r["time"] - t) <= 0.25  # codec shift + frame grid


def test_tempo_speedup_lands_close(releases, author_anchors):
    for t, a in author_anchors.items():
        r = _corrected(releases["tempo"], t, a)
        assert abs(r["time"] - t / 1.0427) <= 0.3  # resolves through video at 4 fps
    # and reconcile recognises the drift as a speedup
    pts = [{"t": t, "offset": _corrected(releases["tempo"], t, a)["offset"], "confidence": 0.9}
           for t, a in author_anchors.items()]
    assert anchors.reconcile(pts)["strategy"] == "linear"


def test_blockcut_resolves_after_the_gap(releases, author_anchors):
    r = _corrected(releases["blockcut"], 100.0, author_anchors[100.0])
    assert abs(r["time"] - 70.0) <= 0.2
    r = _corrected(releases["blockcut"], 30.5, author_anchors[30.5])
    assert abs(r["time"] - 30.5) <= 0.15
    gone = anchors.find_in_file(FF, FP, str(releases["blockcut"]), 61.2, author_anchors[61.2],
                                widen=True)
    assert gone["method"] == "none"  # content is gone: no false match


def test_letterbox_matches_via_crop(releases, author_anchors):
    v_only = {t: {"v": a["v"]} for t, a in author_anchors.items()}
    for t, a in v_only.items():
        r = _corrected(releases["letterbox"], t, a)
        assert abs(r["time"] - t) <= 0.3 and r["method"] == "video"


def test_a_cut_near_the_beginning_or_the_end_is_not_off(releases):
    """Its anchor has less than 4 s on one side."""
    for t in (0.8, 2.5, 118.2):
        marks = anchors.make_anchors(FF, str(releases["base"]), t, FP)
        for kind, close in (("a", 0.3), ("v", 0.4)):
            for name, off in (("base", 0.0), ("shifted", 2.3)):
                r = anchors.find_in_file(FF, FP, str(releases[name]), t, {kind: marks[kind]})
                assert r["offset"] == pytest.approx(off, abs=close), (t, kind, name, r)


def test_dub_resolves_through_video(releases, author_anchors):
    for t, a in author_anchors.items():
        r = _corrected(releases["dub"], t, a)
        assert abs(r["time"] - (t + 1.7)) <= 0.3
        assert r["method"] == "video"


def test_reconcile_blockcut_per_boundary(releases, author_anchors):
    pts = []
    for t, a in author_anchors.items():
        r = anchors.find_in_file(FF, FP, str(releases["blockcut"]), t, a)
        pts.append({"t": t, "offset": r["offset"], "confidence": r["confidence"]})
    rec = anchors.reconcile(pts)
    by_t = {b["t"]: b for b in rec["boundaries"]}
    assert abs(by_t[100.0]["corrected"] - 70.0) <= 0.3
    assert abs(by_t[30.5]["corrected"] - 30.5) <= 0.3
    assert by_t[61.2]["low_confidence"] is True


def _frames_moved(releases, name: str, t: float) -> int:
    """The truth, one frame at a time: how many frames later `name` shows what base shows at t,
    both asked for the way a build asks (these files start their sound before the picture)."""
    def frames(path, start: float, n: int) -> np.ndarray:
        raw = ffmpeg.run_capture(
            [FF.binary, "-v", "error", "-ss", f"{start:.6f}", "-i", str(path), "-frames:v", str(n),
             "-vf", "scale=160:120,format=gray", "-fps_mode", "passthrough", "-f", "rawvideo",
             "-"], timeout=60)
        return np.frombuffer(raw, np.uint8).reshape(-1, 120, 160).astype(int)
    off = np.abs(frames(releases[name], t - 5 / 24, 75) - frames(releases["base"], t, 1))
    return int(off.mean((1, 2)).argmin()) - 5


@pytest.mark.parametrize(("name", "about"), [("base", 0), ("reenc", 0), ("shifted", 2.3),
                                             ("dub", 1.7)])
def test_a_whole_cut_moves_with_the_picture(releases, author_anchors, name, about):
    """A tenth of a second off is a flash of the next shot at every cut."""
    path = str(releases[name])
    frames = np.mean([_frames_moved(releases, name, t) for t in CUTS])
    assert frames / 24 == pytest.approx(about, abs=0.2)
    found = [{"t": t, **anchors.find_in_file(FF, FP, path, t, a)}
             for t, a in author_anchors.items()]
    rec, moved = anchors.settle(FF, FP, path, anchors.reconcile(found),
                                list(author_anchors.values()))
    assert moved(12.0) * 24 == pytest.approx(frames)
    assert [b["corrected"] for b in rec["boundaries"]] == [
        round(t + frames / 24, 3) for t in author_anchors]


def _settled(path: str, marks: dict[float, dict[str, str]]) -> dict[float, dict]:
    found = [{"t": t, **anchors.find_in_file(FF, FP, path, t, a)} for t, a in marks.items()]
    rec, _ = anchors.settle(FF, FP, path, anchors.reconcile(found), list(marks.values()))
    return {b["t"]: b for b in rec["boundaries"]}


@pytest.mark.parametrize("late", [0, 2300])
def test_a_silent_moment_is_not_out_of_step(releases, tmp_path, late):
    """As at the end of the credits: silence fits 4 seconds earlier just as well."""
    film, copy = tmp_path / "film.mkv", tmp_path / "copy.mkv"
    _run(["-i", str(releases["base"]), "-af", "volume=0:enable='between(t,50,72)'",
          "-c:v", "copy", "-c:a", "aac"], film)
    _run(["-i", str(film), "-vf", f"tpad=start_duration={late / 1000}", "-af", f"adelay={late}",
          "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"], copy)
    marks = {t: anchors.make_anchors(FF, str(film), t, FP)
             for t in (15.0, 30.5, 61.0, 85.0, 100.0)}
    got = _settled(str(copy), marks)
    assert not any(b["outlier"] or b["low_confidence"] for b in got.values())
    moved = [round(b["corrected"] - t, 3) for t, b in got.items()]
    assert moved == [moved[0]] * len(marks)
    assert moved[0] == pytest.approx(late / 1000, abs=0.2)


def test_a_scene_that_really_moved_stays_in_doubt(releases):
    marks = {t: anchors.make_anchors(FF, str(releases["base"]), t, FP)
             for t in (10.0, 20.0, 30.5, 40.0, 100.0)}
    got = _settled(str(releases["blockcut"]), marks)
    assert [t for t, b in got.items() if b["outlier"]] == [100.0]
    assert got[100.0]["offset"] == pytest.approx(-30, abs=0.3)


def test_a_nearly_still_picture_does_not_move_the_cut():
    """It fits one frame as well as the next, so the places that are sure decide."""
    assert anchors.agreed([(-60, 2.0), (-60, 0.8), (-60, 1.1), (-60, 0.4), (-61, 0.01)]) == -60
    assert anchors.agreed([(55, 1.0), (56, 1.0)]) == 55.5  # the frames fall between each other
    assert anchors.agreed([(3, 0.0), (3, 0.0), (9, 2.0)]) == 3


def test_a_black_picture_leaves_it_to_the_sound(monkeypatch):
    """Films fade to black: that fits every frame, and the first one tried was taken."""
    black = np.zeros((32, 8, 9), np.uint8)
    monkeypatch.setattr(ffmpeg, "detect_crop", lambda *_: None)
    monkeypatch.setattr(ffmpeg, "decode_video", lambda *_: black)
    mark = anchors.encode_hashes(anchors.video_hashes(black))
    assert anchors.frames_moved(FF, "x", 24, 48, 2, [(26.0, mark)]) == 48


def test_a_picture_alone_is_not_late(releases, author_anchors):
    """It said 0.1 s too much in every file, the author's own too."""
    for t, a in author_anchors.items():
        r = anchors.find_in_file(FF, FP, str(releases["base"]), t, {"v": a["v"]})
        assert r["method"] == "video" and abs(r["offset"]) <= 0.05
