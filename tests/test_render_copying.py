"""Scenes that are copied out of a film start where a copy can start."""

import subprocess
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest

from fanscut.config import FFmpegCfg
from fanscut.models import Segment
from fanscut.planner import CutOptions, CutPlan
from fanscut.render import copying, ffmpeg
from fanscut.render import plan as rp
from fanscut.render import run as runner
from fanscut.render.cache import render_hash
from tests.conftest import needs_ffmpeg

FF = FFmpegCfg()
FILM = {"duration": 100.0, "audio": {"codec": "aac", "sample_rate": 48000, "channels": 2},
        "video": {"codec": "h264", "width": 1920, "height": 1080, "fps": 25.0,
                  "pix_fmt": "yuv420p"}}


def plan_of(segs, work=Path("/work"), probe=lambda _f: FILM, **kw):
    cut = CutPlan(segs, [], [], 0, sum(s.duration for s in segs), CutOptions())
    return rp.build_plan(cut, FF, work / "Low Tide.mkv", work, probe,
                         {"S01E01": "Pilot", "S01E02": "Two"}, **kw)


@pytest.fixture
def keyframes(monkeypatch):
    """Films with a keyframe every ten seconds, and one half a second behind 50."""
    def look(_probe, file, times):
        if "odd" in file:
            raise ValueError("no keyframes")
        return copying.Landing([max(k for k in (*range(0, 100, 10), 50.4) if k <= t)
                                for t in times], 0.1, 100.0)
    monkeypatch.setattr(copying, "look", look)


def entries(plan):
    """(inpoint, outpoint, duration) of each scene in the list ffmpeg gets."""
    found = []
    for line in plan.files["concat.txt"].splitlines():
        word, value = line.split(" ", 1)
        if word == "file":
            found.append({})
        else:
            found[-1][word] = float(value)
    return [(e["inpoint"], e["outpoint"], e.get("duration")) for e in found]


def test_scenes_start_at_a_keyframe_and_say_how_long_they_are(keyframes):
    plan = plan_of([Segment("S01E01", "/m/a.mkv", 0, 25), Segment("S01E01", "/m/a.mkv", 42, 49),
                    Segment("S01E02", "/m/b.mkv", 50, 100)])
    copying.settle(plan)
    assert entries(plan) == [
        (0, pytest.approx(24.9), 25),
        (pytest.approx(40.01), pytest.approx(48.9), 9),  # two seconds early
        (pytest.approx(50.41), 100, pytest.approx(49.6)),  # a moment late; up to the film's end
    ]
    assert plan.total_seconds == pytest.approx(83.6)
    assert [(c["title"], c["start"], c["end"]) for c in plan.chapters] == [
        ("Pilot", 0, 34), ("Two", 34, pytest.approx(83.6))]
    assert "START=34000" in plan.files["chapters.ffmeta"]


def test_what_can_not_be_left_out_does_not_play_twice(keyframes):
    """There is no keyframe between the end of one scene and the start of the next."""
    plan = plan_of([Segment("S01E01", "/m/a.mkv", 0, 63), Segment("S01E01", "/m/a.mkv", 66, 80)])
    copying.settle(plan)
    assert entries(plan) == [(0, pytest.approx(79.9), 80)]
    # an earlier scene that comes later in the cut is no such case
    back = plan_of([Segment("S01E01", "/m/a.mkv", 60, 80), Segment("S01E01", "/m/a.mkv", 22, 30)])
    copying.settle(back)
    assert [e[0] for e in entries(back)] == [pytest.approx(60.01), pytest.approx(20.01)]


def test_a_film_that_does_not_say_is_copied_as_before(keyframes):
    plan = plan_of([Segment("S01E01", "/m/odd.mkv", 12, 25), Segment("S01E02", "/m/b.mkv", 42, 60)])
    copying.settle(plan)
    assert entries(plan) == [(12, 25, None), (pytest.approx(40.01), pytest.approx(59.9), 20)]


def test_only_a_copy_is_settled():
    plan = plan_of([Segment("S01E01", "/m/a.mkv", 12, 25)], mode="encode")
    before = dict(plan.files)
    copying.settle(plan)
    assert plan.files == before and not plan.scenes


def test_exact_cuts_only_copy_whole_files():
    whole, inside = Segment("S01E01", "/m/a.mkv", 0, 99.95), Segment("S01E02", "/m/b.mkv", 12, 100)
    assert plan_of([whole], exact=True).mode == "copy"
    assert plan_of([whole, inside]).mode == "copy"
    plan = plan_of([whole, inside], exact=True)
    assert plan.mode == "encode" and "middle of a film" in plan.reason
    assert plan_of([whole, inside], exact=True, mode="copy").mode == "copy"  # when it is asked for


def test_copies_from_before_are_made_again():
    def key(start, mode="copy"):
        segs = [Segment("S01E01", "/m/a.mkv", start, 25)]
        cut = CutPlan(segs, [], [], 0, 25 - start, CutOptions())
        return render_hash("k", cut, mode, FF, [])

    assert key(0)[:10] == "9e19d11705"  # a whole file is what it was
    assert key(1)[:10] != "a12e52baa1"


W, H, FPS = 64, 32, 24


def numbered(path, seconds=30):
    """A film with keyframes far apart. Each picture says which one it is, in sixteen squares."""
    def picture(i):
        bits = np.array([i >> b & 1 for b in range(16)], np.uint8).reshape(2, 8) * 200 + 28
        return np.kron(bits, np.ones((H // 2, W // 8), np.uint8)).tobytes()

    grey = b"\x80" * (W * H // 2)
    raw = b"".join(picture(i) + grey for i in range(seconds * FPS))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p",
                    "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-f", "lavfi",
                    "-i", f"sine=d={seconds}", "-c:v", "libx264", "-g", "120", "-bf", "3",
                    "-sc_threshold", "0", "-crf", "12", "-c:a", "aac", "-shortest", str(path)],
                   input=raw, check=True, timeout=60)
    return str(path)


def numbers(path):
    """The number of each picture in a film, in the order they are shown."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-an", "-fps_mode",
                          "passthrough", "-pix_fmt", "gray", "-f", "rawvideo", "-"],
                         capture_output=True, check=True, timeout=60).stdout
    pictures = np.frombuffer(raw, np.uint8).reshape(-1, H, W)
    squares = pictures[:, H // 4::H // 2, W // 16::W // 8].reshape(len(pictures), 16) > 128
    return (squares * (1 << np.arange(16))).sum(axis=1).tolist()


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["mkv", "mp4"])
def test_no_picture_from_before_a_scene_gets_into_the_one_before_it(tmp_path, kind):
    film = numbered(tmp_path / f"film.{kind}")
    # keyframes at 0, 5, 10, ...: the second scene starts at 10, the third right at 20
    segs = [Segment("S01E01", film, 0, 4), Segment("S01E01", film, 13.5, 17),
            Segment("S01E01", film, 19.8, 24)]
    work = tmp_path / "work"
    work.mkdir()
    plan = plan_of(segs, work, lambda f: ffmpeg.probe(FF, f))
    runner.execute(plan, work, lambda _x: None)
    assert [(round(s.start, 1), s.end) for s in plan.scenes] == [(0, 4), (10, 17), (20, 24)]
    shown = numbers(work / "Low Tide.mkv")
    planned = [*range(4 * FPS), *range(10 * FPS, 17 * FPS), *range(20 * FPS, 24 * FPS)]
    # the last pictures of a scene are the only ones that may be off, by two or three
    assert abs(len(shown) - len(planned)) <= 9
    assert len(set(planned) - set(shown)) <= 9 and len(set(shown) - set(planned)) <= 9
    assert sum(b != a + 1 for a, b in pairwise(shown)) <= 9
