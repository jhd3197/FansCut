"""Picture and sound stay together through a cut with many segments.

A silent black clip alternates with a white one that plays a tone, so each join shows as
a jump in brightness and one in loudness, and the two can be timed on their own. The
segment edges fall between frames on purpose: each one used to move picture and sound
apart by a fraction of a frame, and the fractions added up.

The sound is lossless on the way in and out. An AAC encoder adds peaks of its own, how
loud depends on the ffmpeg version, and a fade is timed by how loud it is.
"""

from __future__ import annotations

import subprocess
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest

from fanscut.config import FFmpegCfg
from fanscut.models import Segment
from fanscut.planner import CutOptions, CutPlan
from fanscut.render import ffmpeg, plan, reuse, run
from fanscut.render.effects import frame_ends
from tests.conftest import needs_ffmpeg

FF = FFmpegCfg(preset="ultrafast", crf=30)
FPS = 24000 / 1001
FRAME = 1 / FPS
COUNT = 41  # odd, so the cut ends on the silent clip and the last edge is not a join
FX = {
    "plain": {}, "xfade": {}, "speed": {"speed": 1.07},
    "hold": {"hold": 0.13}, "j_cut": {"j_cut": 0.12}, "l_cut": {"l_cut": 0.12},
    "dissolve": {"transition": {"type": "dissolve", "duration": 4 * FRAME}},
}
# how long after the picture's cut the sound changes over (a crossfade: at its middle)
SOUND_LAG = {"xfade": 0.05, "j_cut": -0.12, "l_cut": 0.12, "dissolve": 2 * FRAME}
PICTURE_LAG = {"dissolve": 2 * FRAME}


@pytest.fixture(scope="module")
def clips(tmp_path_factory) -> tuple[str, str]:
    d = tmp_path_factory.mktemp("clips")
    out = []
    for colour, sound in (("black", "anullsrc=r=48000:cl=mono"),
                          ("white", "sine=frequency=1000:sample_rate=48000,volume=6")):
        out.append(str(d / f"{colour}.mkv"))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"color={colour}:size=64x48:rate=24000/1001", "-f", "lavfi", "-i", sound,
                        "-t", "60", "-c:v", "libx264", "-preset", "ultrafast", "-g", "24",
                        "-pix_fmt", "yuv420p", "-c:a", "flac", out[-1]], check=True)
    return out[0], out[1]


def timeline(clips: tuple[str, str], kinds: list[str], backwards: bool = False) -> list[Segment]:
    segs = []
    for k, kind in enumerate(kinds):
        # a tenth of a frame before one frame to a tenth after another
        first = 24 + 30 * (len(kinds) - 1 - k if backwards else k)
        start, end = (first - 0.1) * FRAME, (first + 14 + k % 3 + 0.1) * FRAME
        segs.append(Segment(f"S{k}", clips[k % 2], round(start, 3), round(end, 3),
                            xfade_ms=100 if kind == "xfade" and k else 0, fx=dict(FX[kind])))
    return segs


def measured_joins(out: Path) -> tuple[np.ndarray, np.ndarray]:
    """When the brightness and when the loudness jump, in seconds."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-fps_mode", "passthrough",
                          "-vf", "scale=1:1,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    probed = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                             "packet=pts_time", "-of", "csv=p=0", str(out)],
                            capture_output=True, check=True, text=True).stdout
    times = np.array(sorted(float(x.strip(",")) for x in probed.split()))
    bright = np.frombuffer(raw, np.uint8) > 125
    assert len(bright) == len(times)
    pcm = np.abs(ffmpeg.decode_audio(FF, str(out), 0, 600, 48000))
    peaks = pcm[:len(pcm) // 48 * 48].reshape(-1, 48).max(axis=1)  # per ms: one tone period
    tone = np.median(peaks[peaks > peaks.max() / 2])
    assert peaks.max() <= tone * 1.02  # no join is louder than what it joins
    loud = peaks > tone / 2
    return times[1:][bright[1:] != bright[:-1]], (np.flatnonzero(loud[1:] != loud[:-1]) + 1) / 1000


def sound_start(path: str) -> str:
    """The time of the first bit of sound. It is below zero: an encoder starts early."""
    return subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                           "stream=start_time", "-of", "csv=p=0", path],
                          capture_output=True, check=True, text=True).stdout.strip()


def lossless(rp: plan.RenderPlan) -> None:
    command = rp.sound.command if rp.sound else rp.command
    if "aac" in command:
        # not FLAC: FFmpeg 9 can't start that with a very short first piece of sound
        command[command.index("aac")] = "pcm_s16le"


def check(tmp_path: Path, segs: list[Segment], kinds: list[str]) -> None:
    total = sum(s.duration for s in segs)
    out = tmp_path / "out.mkv"
    rp = plan.build_plan(CutPlan(segs, [], [], 0, total, CutOptions()), FF, out, tmp_path,
                         lambda f: ffmpeg.probe(FF, f), mode="encode")
    lossless(rp)
    run.execute(rp, tmp_path, lambda _p: None)
    picture, sound = measured_joins(out)
    planned = np.cumsum([s.duration for s in segs])[:-1]
    assert len(picture) == len(planned) and len(sound) == len(planned)
    picture = picture - [PICTURE_LAG.get(k, 0) for k in kinds[1:]]
    sound = sound - [SOUND_LAG.get(k, 0) for k in kinds[1:]]
    assert np.abs(picture - planned).max() <= FRAME
    assert np.abs(sound - planned).max() <= FRAME
    assert np.abs(picture - sound).max() <= 0.01


@needs_ffmpeg
@pytest.mark.parametrize("kind", list(FX))
def test_many_cuts_between_frames_do_not_drift(tmp_path, clips, kind):
    kinds = [kind] * COUNT
    if kind == "hold":  # a held frame is silent, so only hold where there is no tone
        kinds[1::2] = ["plain"] * (COUNT // 2)
    check(tmp_path, timeline(clips, kinds), kinds)


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["xfade", "dissolve"])
def test_crossfade_keeps_sound_that_sits_earlier_in_the_file(tmp_path, clips, kind):
    """The second sound is read out first there; both have to be heard all the same."""
    kinds = [kind] * COUNT
    check(tmp_path, timeline(clips, kinds, backwards=True), kinds)


def every_kind() -> list[str]:
    kinds = [list(FX)[k % len(FX)] for k in range(COUNT)]
    return ["plain" if x == "hold" and k % 2 else x for k, x in enumerate(kinds)]


@needs_ffmpeg
@pytest.mark.parametrize("open_pixels", [plan.OPEN_PIXELS, 1])  # in one go, and in pieces
def test_every_kind_of_join_in_one_cut(tmp_path, clips, monkeypatch, open_pixels):
    monkeypatch.setattr(plan, "OPEN_PIXELS", open_pixels)
    kinds = every_kind()
    check(tmp_path, timeline(clips, kinds), kinds)


@needs_ffmpeg
@pytest.mark.parametrize("container", ["mkv", "mp4"])
@pytest.mark.parametrize("kinds", [["plain"] * COUNT, every_kind()], ids=["plain", "edited"])
def test_a_cut_made_in_pieces_is_the_same_cut(tmp_path, clips, monkeypatch, kinds, container):
    """Same pictures at the same times and the same sound, sample for sample."""
    segs = timeline(clips, kinds)
    cut = CutPlan(segs, [], [], 0, sum(s.duration for s in segs), CutOptions())
    made = []
    for name, open_pixels in (("whole", plan.OPEN_PIXELS), ("pieces", 1)):
        monkeypatch.setattr(plan, "OPEN_PIXELS", open_pixels)
        work = tmp_path / name
        work.mkdir()
        rp = plan.build_plan(cut, FF, tmp_path / f"{name}.{container}", work,
                             lambda f: ffmpeg.probe(FF, f), mode="encode")
        assert bool(rp.pieces) == (name == "pieces")
        seen: list[float] = []
        run.execute(rp, work, seen.append)
        assert seen == sorted(seen) and seen[-1] == 1
        times = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "packet=pts_time", "-of", "csv=p=0", rp.output],
                               capture_output=True, check=True, text=True).stdout
        grey = subprocess.run(["ffmpeg", "-v", "error", "-i", rp.output, "-fps_mode", "passthrough",
                               "-vf", "scale=1:1,format=gray", "-f", "rawvideo", "-"],
                              capture_output=True, check=True).stdout
        made.append((np.array(sorted(float(x.strip(",")) for x in times.split())),
                     np.frombuffer(grey, np.uint8).astype(int),
                     ffmpeg.decode_audio(FF, rp.output, 0, 600, 48000), sound_start(rp.output)))
    (t0, v0, a0, s0), (t1, v1, a1, s1) = made
    assert len(t0) == len(t1) and np.abs(t0 - t1).max() < 0.002
    assert np.abs(v0 - v1).max() <= 3
    assert np.array_equal(a0, a1) and s0 == s1
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(  # no piece is left behind
        ["whole", "pieces", f"whole.{container}", f"pieces.{container}"])


@needs_ffmpeg
def test_crossfades_longer_than_a_short_scene(tmp_path, clips):
    """A scene shorter than the crossfades around it still keeps the cut's length."""
    segs = [Segment("A", clips[1], 1, 3), Segment("B", clips[1], 5, 5.25, xfade_ms=400),
            Segment("C", clips[1], 8, 10, xfade_ms=400)]
    for name, fx in (("plain", {}), ("edited", {"video": {"mirror": True}})):
        segs[0].fx = fx
        out = tmp_path / f"{name}.mkv"
        rp = plan.build_plan(CutPlan(segs, [], [], 0, 4.25, CutOptions()), FF, out, tmp_path,
                             lambda f: ffmpeg.probe(FF, f), mode="encode")
        run.execute(rp, tmp_path, lambda _p: None)
        pcm = np.abs(ffmpeg.decode_audio(FF, str(out), 0, 600, 48000))
        assert len(pcm) / 48000 == pytest.approx(4.25, abs=0.05)
        loud = pcm[4800:len(pcm) // 4800 * 4800 - 4800].reshape(-1, 480).max(axis=1)  # per 10 ms
        assert loud.min() > loud.max() * 0.4  # the tone never drops out at a join


def test_frame_ends_follow_the_plan_without_adding_up():
    lengths = [0.5 + 0.013 * (k % 7) for k in range(3000)]
    ends = frame_ends(lengths, FPS)
    assert np.abs(np.array(ends) / FPS - np.cumsum(lengths)).max() <= FRAME / 2 + 1e-9
    assert frame_ends([1.0, 0.001, 0.001, 1.0], 24) == [24, 25, 26, 48]  # never an empty segment
    assert all(b > a for a, b in pairwise(ends))


@needs_ffmpeg
def test_fade_between_episodes_keeps_the_planned_length(tmp_path, clips):
    segs = timeline(clips, ["plain"] * COUNT)
    total = sum(s.duration for s in segs)
    rp = plan.build_plan(CutPlan(segs, [], [], 0, total, CutOptions(transition="fade")), FF,
                         tmp_path / "out.mkv", tmp_path, lambda f: ffmpeg.probe(FF, f))
    run.execute(rp, tmp_path, lambda _p: None)
    streams = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0",
                              "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0",
                              rp.output], capture_output=True, check=True, text=True).stdout
    assert int(streams.strip().strip(",")) == round(total * FPS)
    assert len(ffmpeg.decode_audio(FF, rp.output, 0, 600, 48000)) / 48000 == pytest.approx(
        total, abs=0.05)


# -- built again over its own film (render/reuse.py) -------------------------------------
FEW = 13  # each scene is a piece here, and a piece is a run of ffmpeg


def built(tmp_path: Path, segs: list[Segment], out: Path, old: reuse.Film | None = None,
          ff: FFmpegCfg = FF) -> plan.RenderPlan:
    cut = CutPlan(segs, [], [], 0, sum(s.duration for s in segs), CutOptions())
    rp = plan.build_plan(cut, ff, out, tmp_path, lambda f: ffmpeg.probe(ff, f), mode="encode",
                         old=old)
    lossless(rp)
    run.execute(rp, tmp_path, lambda _p: None)
    return rp


def film(rp: plan.RenderPlan) -> reuse.Film:
    known = reuse.recall(rp.output, reuse.remember(rp.output, rp.fps, rp.made, "me"), "me")
    assert known
    return known


def pictures(path: str) -> tuple[np.ndarray, np.ndarray]:
    times = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "packet=pts_time", "-of", "csv=p=0", path],
                           capture_output=True, check=True, text=True).stdout
    grey = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-fps_mode", "passthrough", "-vf",
                           "scale=1:1,format=gray", "-f", "rawvideo", "-"],
                          capture_output=True, check=True).stdout
    return (np.array(sorted(float(x.strip(",")) for x in times.split())),
            np.frombuffer(grey, np.uint8).astype(int))


def changed(clips: tuple[str, str], segs: list[Segment]) -> list[Segment]:
    """The same cut with another opening, a scene less and one that ends earlier."""
    now = [replace(s) for s in segs]
    now[8] = replace(now[8], end=round(now[8].end - 3 * FRAME, 3))
    del now[4]
    opening = [Segment("N1", clips[0], 40.1, 40.9), Segment("N2", clips[1], 42.03, 42.71)]
    return [*opening, replace(now[1], fx={}, xfade_ms=0), *now[2:]]


@needs_ffmpeg
@pytest.mark.parametrize(("kinds", "container", "codec"), [
    (["plain"] * FEW, "mkv", "h264"), (["plain"] * FEW, "mp4", "hevc"),
    (every_kind()[:FEW], "mkv", "hevc"), (every_kind()[:FEW], "mp4", "h264")],
    ids=["plain-mkv", "plain-mp4", "edited-mkv", "edited-mp4"])
def test_a_changed_cut_takes_the_rest_from_its_film(tmp_path, clips, monkeypatch, kinds,
                                                    container, codec):
    monkeypatch.setattr(plan, "OPEN_PIXELS", 1)
    ff = FF.model_copy(update={"video_codec": codec, "container": container})
    before = timeline(clips, kinds)
    out = tmp_path / f"cut.{container}"
    first = built(tmp_path, before, out, ff=ff)
    assert not first.copied_seconds
    now = changed(clips, before)
    again = built(tmp_path, now, out, film(first), ff)
    fresh = built(tmp_path, now, tmp_path / f"fresh.{container}", ff=ff)
    assert sum(p.copied for p in again.pieces) >= len(again.pieces) / 2
    assert 0 < again.copied_seconds < again.total_seconds
    (t0, v0), (t1, v1) = pictures(fresh.output), pictures(again.output)
    assert len(t0) == len(t1) and np.abs(t0 - t1).max() < 0.003
    assert (np.abs(v0 - v1) > 3).sum() <= len(now)  # a join may sit a frame to the side
    sound = [len(ffmpeg.decode_audio(ff, rp.output, 0, 600, 48000)) for rp in (fresh, again)]
    assert abs(sound[0] - sound[1]) <= 48
    # and once more, from the film that was partly copied itself: nothing is left to encode
    third = built(tmp_path, now, out, film(again), ff)
    assert all(p.copied for p in third.pieces)
    assert np.array_equal(pictures(third.output)[1], v1)


@needs_ffmpeg
def test_picture_and_sound_stay_together_in_a_cut_built_again(tmp_path, clips, monkeypatch):
    monkeypatch.setattr(plan, "OPEN_PIXELS", 1)
    out = tmp_path / "cut.mkv"
    before = timeline(clips, ["plain"] * FEW)
    segs = [Segment("N", clips[1], 40.013, 40.861), *before]  # moves all by part of a frame
    rp = built(tmp_path, segs, out, film(built(tmp_path, before, out)))
    assert [p.copied for p in rp.pieces] == [False] + [True] * FEW
    picture, sound = measured_joins(out)
    planned = np.cumsum([s.duration for s in segs])[:-1]
    assert len(picture) == len(planned) and len(sound) == len(planned)
    assert np.abs(picture - planned).max() <= 1.5 * FRAME + 0.001
    assert np.abs(picture - sound).max() <= 0.01


@needs_ffmpeg
@pytest.mark.parametrize("wrong", ["place", "encoder"])
def test_a_copy_that_is_not_right_is_encoded_instead(tmp_path, clips, monkeypatch, wrong):
    monkeypatch.setattr(plan, "OPEN_PIXELS", 1)
    out = tmp_path / "cut.mkv"
    segs = timeline(clips, ["plain"] * FEW)
    first = built(tmp_path, segs, out, ff=FF if wrong == "place" else
                  FF.model_copy(update={"crf": 12}))
    old = film(first)
    if wrong == "place":  # no keyframe there
        for p in old.pieces:
            p.start += 5
        now = segs
    else:  # what is known about the film is wrong: its pieces don't fit the new ones
        fresh = built(tmp_path, segs, tmp_path / "other.mkv")
        for p, q in zip(old.pieces, fresh.made, strict=True):
            p.scenes = q.scenes
        now = [Segment("N", clips[1], 40, 41), *segs]
    again = built(tmp_path, now, out, old)
    assert any(p.copy for p in again.pieces) and not any(p.copied for p in again.pieces)
    assert not again.copied_seconds
    whole = built(tmp_path, now, tmp_path / "whole.mkv")
    assert np.array_equal(pictures(again.output)[1], pictures(whole.output)[1])


@pytest.fixture(scope="module")
def song(tmp_path_factory) -> str:
    """A film with a tone that never repeats: a moment left out or heard twice shows."""
    out = str(tmp_path_factory.mktemp("song") / "song.mkv")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "color=gray:size=64x48:rate=24000/1001", "-f", "lavfi", "-i",
                    "aevalsrc='0.4*sin(2*PI*(200*t+9*t*t))':s=48000", "-t", "60", "-c:v",
                    "libx264", "-preset", "ultrafast", "-g", "24", "-pix_fmt", "yuv420p",
                    "-c:a", "flac", out], check=True)
    return out


def heard(tmp_path: Path, segs: list[Segment]) -> np.ndarray:
    cut = CutPlan(segs, [], [], 0, sum(s.duration for s in segs), CutOptions())
    rp = plan.build_plan(cut, FF, tmp_path / "out.mkv", tmp_path,
                         lambda f: ffmpeg.probe(FF, f), mode="encode")
    lossless(rp)
    run.execute(rp, tmp_path, lambda _p: None)
    return ffmpeg.decode_audio(FF, rp.output, 0, 600, 48000)


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["song", "own", "xfade", "dissolve", "j_cut"])
def test_a_sound_that_carries_on_is_left_whole(tmp_path, clips, song, kind):
    """It dipped at each cut, and up to half a frame was skipped or heard twice there."""
    segs, at = [], 7.0
    for k in range(13):
        size = round((9.3 + k % 4 * 0.37) * FRAME, 3)
        fx = {"audio": {"src": "SONG", "start": round(at, 3), "volume": 0.9}}
        own = kind == "own" or (kind == "song" and k % 5 == 0)
        start = at if own else 3.0 + k
        fx = {"audio": {"volume": 0.9}} if own else fx
        fx |= FX.get(kind, {}) if k else {}
        segs.append(Segment("SONG" if own else f"S{k}", song if own else clips[k % 2],
                            round(start, 3), round(start + size, 3), fx=fx,
                            xfade_ms=100 if kind == "xfade" and k else 0,
                            audio_file=None if own else song))
        at += size
    pcm = heard(tmp_path, segs)
    want = ffmpeg.decode_audio(FF, song, 7.0, at - 7.0, 48000) * 0.9 * 0.5 ** 0.5  # now stereo
    n = min(len(pcm), len(want)) - 960  # the end fades out, over 10 ms
    assert abs(len(pcm) - len(want)) <= FRAME * 48000
    assert np.abs(pcm[960:n] - want[960:n]).max() < 0.01


@needs_ffmpeg
def test_a_sound_that_jumps_still_fades_at_the_cut(tmp_path, clips, song):
    def scene(k: int, at: float, **audio: float) -> Segment:
        return Segment(f"S{k}", clips[0], 1.0, 2.001, audio_file=song,
                       fx={"audio": {"src": "SONG", "start": at, **audio}})

    for second in (scene(1, 5.1), scene(1, 6.0 + 0.001, volume=0.5), scene(1, 6.001, fade_in=0.2)):
        pcm = np.abs(heard(tmp_path, [scene(0, 5.0), second]))
        cut = round(24 * FRAME * 48000)
        assert pcm[cut - 24:cut + 24].max() < 0.1 < pcm[cut - 2400:cut - 960].max()
