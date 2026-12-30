"""Real ffmpeg on tiny synthetic videos. Skipped when ffmpeg is not installed."""

import json
import subprocess
import threading
import wave
from pathlib import Path

import numpy as np
import pytest
from marcarr.common.errors import FFmpegError, JobCancelled

from fanscut.config import FFmpegCfg, FingerprintCfg
from fanscut.fingerprint.detect import analyze_files
from fanscut.models import Segment
from fanscut.planner import CutOptions, CutPlan
from fanscut.render import ffmpeg
from fanscut.render import plan as rp
from fanscut.render import run as runner
from tests.conftest import make_video, needs_ffmpeg

pytestmark = needs_ffmpeg
FF = FFmpegCfg()


def cut_of(segs, **opts):
    return CutPlan(segs, [], [], 0, sum(s.duration for s in segs), CutOptions(**opts))


def probe_out(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_chapters",
         str(path)], capture_output=True, check=True, text=True).stdout
    return json.loads(out)


def render(tmp_path, segs, mode="auto", **opts):
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    plan = rp.build_plan(cut_of(segs, **opts), FF, tmp_path / "out" / "cut.mkv", work,
                         lambda f: ffmpeg.probe(FF, f), {}, mode)
    seen = []
    runner.execute(plan, work, seen.append)
    return plan, seen


@pytest.fixture
def videos(tmp_path):
    return make_video(tmp_path / "a.mkv"), make_video(tmp_path / "b.mkv")


def test_probe(videos):
    info = ffmpeg.probe(FF, str(videos[0]))
    assert info["duration"] == pytest.approx(6, abs=0.3)
    assert info["video"]["codec"] == "h264" and info["video"]["width"] == 160
    assert info["audio"]["codec"] == "aac"


def test_prober_caches_in_sqlite(videos, db, monkeypatch):
    prober = ffmpeg.Prober(FF, db)
    first = prober(str(videos[0]))
    monkeypatch.setattr(ffmpeg, "probe", lambda *_a: pytest.fail("should hit the cache"))
    assert prober(str(videos[0])) == first


def test_probe_bad_file_raises(tmp_path):
    bad = tmp_path / "x.mkv"
    bad.write_text("not video")
    with pytest.raises(FFmpegError):
        ffmpeg.probe(FF, str(bad))


def test_copy_render_with_chapters(tmp_path, videos):
    a, b = videos
    segs = [Segment("S01E01", str(a), 1, 5), Segment("S01E02", str(b), 0, 4)]
    plan, progress = render(tmp_path, segs)
    assert plan.mode == "copy"
    out = tmp_path / "out" / "cut.mkv"
    assert out.is_file() and not (tmp_path / "out" / "cut.part.mkv").exists()
    meta = probe_out(out)
    assert float(meta["format"]["duration"]) == pytest.approx(8, abs=1.5)  # keyframe-loose
    assert len(meta["chapters"]) == 2
    assert progress and progress[-1] == 1.0


def test_encode_render_is_frame_accurate_and_mixes_sizes(tmp_path):
    a = make_video(tmp_path / "a.mkv")
    c = make_video(tmp_path / "c.mkv", size="240x160")
    segs = [Segment("S01E01", str(a), 0.5, 3.5), Segment("S01E02", str(c), 1.25, 4.25)]
    plan, _ = render(tmp_path, segs)
    assert plan.mode == "encode"
    meta = probe_out(tmp_path / "out" / "cut.mkv")
    assert float(meta["format"]["duration"]) == pytest.approx(6, abs=0.35)
    assert len(meta["chapters"]) == 2


def test_a_loud_surround_film_does_not_distort_in_stereo(tmp_path):
    loud = tmp_path / "loud.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=24:d=4",
                    "-f", "lavfi", "-i", "aevalsrc='0.9*sin(2*PI*220*t)':d=4:s=48000",
                    "-af", "pan=5.1(side)|" + "|".join(
                        f"{c}=c0" for c in ("FL", "FR", "FC", "LFE", "SL", "SR")),
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "pcm_s16le", str(loud)],
                   check=True)
    for fx in ({}, {"speed": 1.5}):  # scenes as they are, and edited ones
        segs = [Segment("a", str(loud), 0, 1, fx=fx), Segment("a", str(loud), 2, 3, fx=fx)]
        out, work = tmp_path / f"out{len(fx)}.mkv", tmp_path / f"work{len(fx)}"
        work.mkdir()
        plan = rp.build_plan(cut_of(segs), FF, out, work, lambda f: ffmpeg.probe(FF, f),
                             stereo=True)
        runner.execute(plan, work, lambda _x: None)
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "f32le", "-"],
                             capture_output=True, check=True).stdout
        heard = np.abs(np.frombuffer(raw, np.float32)).max()
        assert 0.7 < heard < 1.0, heard  # without the ceiling it goes to 2.1 and is cut off


def test_each_speaker_of_a_surround_film_keeps_its_own_sound(tmp_path):
    """One tone per speaker. A stereo film's sound stays in front, a mono one's in the centre."""
    def film(name, tones, layout, codec):
        sound = "|".join(f"0.3*sin(2*PI*{f}*t)" for f in tones)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc=duration=6:size=160x120:rate=24", "-f", "lavfi", "-i",
                        f"aevalsrc={sound}:c={layout}:s=48000:d=6", "-c:v", "libx264", "-pix_fmt",
                        "yuv420p", "-c:a", codec, "-b:a", "256k", str(tmp_path / name)],
                       check=True)
        return str(tmp_path / name)

    speakers = [300, 500, 700, 60, 1100, 1300]  # front left, right, centre, bass, both sides
    plan, _ = render(tmp_path, [
        Segment("S01E01", film("a.mkv", speakers, "5.1(side)", "ac3"), 1, 3),
        Segment("S01E02", film("b.mkv", [400, 600], "stereo", "aac"), 1, 3),
        Segment("S01E03", film("c.mkv", [800], "mono", "aac"), 1, 3)], mode="encode")
    audio = ffmpeg.probe(FF, plan.output)["audio"]
    assert (audio["codec"], audio["channels"]) == ("ac3", 6)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", plan.output, "-map", "0:a", "-f", "f32le",
                          "-"], capture_output=True, check=True).stdout
    sound = np.frombuffer(raw, np.float32).reshape(-1, 6)
    assert len(sound) == pytest.approx(6 * 48000, abs=1600)
    for k, tones in enumerate([speakers, [400, 600, 0, 0, 0, 0], [0, 0, 800, 0, 0, 0]]):
        scene = sound[(2 * k * 48000 + 24000):(2 * k * 48000 + 72000)]  # a second in its middle
        for channel, tone in enumerate(tones):
            heard = np.abs(np.fft.rfft(scene[:, channel])) / 24000
            if tone:
                assert heard.argmax() == pytest.approx(tone, abs=1)
                assert heard.max() == pytest.approx(0.3, abs=0.03)
            else:
                assert heard.max() < 0.002


def test_fade_render_runs(tmp_path, videos):
    a, b = videos
    segs = [Segment("S01E01", str(a), 0, 3), Segment("S01E02", str(b), 0, 3)]
    plan, _ = render(tmp_path, segs, transition="fade")
    assert plan.mode == "encode"
    assert float(probe_out(tmp_path / "out" / "cut.mkv")["format"]["duration"]) == pytest.approx(6, abs=0.4)


def test_mp4_container(tmp_path, videos):
    a, _ = videos
    work = tmp_path / "w"
    work.mkdir()
    plan = rp.build_plan(cut_of([Segment("S01E01", str(a), 0, 3)]), FFmpegCfg(container="mp4"),
                         tmp_path / "o" / "cut.mp4", work, lambda f: ffmpeg.probe(FF, f), {}, "encode")
    runner.execute(plan, work, lambda _p: None)
    assert (tmp_path / "o" / "cut.mp4").is_file()


def test_cancelled_render_leaves_no_output(tmp_path, videos):
    a, _ = videos
    work = tmp_path / "work"
    work.mkdir()
    plan = rp.build_plan(cut_of([Segment("S01E01", str(a), 0, 5)]), FF, tmp_path / "o" / "cut.mkv",
                         work, lambda f: ffmpeg.probe(FF, f), {}, "encode")
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(JobCancelled):
        runner.execute(plan, work, lambda _p: None, cancel)
    assert not (tmp_path / "o" / "cut.mkv").exists()
    assert not (tmp_path / "o" / "cut.part.mkv").exists()


def test_cancelled_between_pieces_leaves_nothing(tmp_path, videos, monkeypatch):
    monkeypatch.setattr(rp, "OPEN_PIXELS", 1)
    a, b = videos
    work, out = tmp_path / "work", tmp_path / "o"
    work.mkdir()
    plan = rp.build_plan(cut_of([Segment("S01E01", str(a), 0, 5), Segment("S01E02", str(b), 0, 5)]),
                         FF, out / "cut.mkv", work, lambda f: ffmpeg.probe(FF, f), {}, "encode")
    Path(plan.pieces_dir).mkdir(parents=True)  # as a run that was killed leaves it
    (Path(plan.pieces_dir) / "0009.mp4").write_bytes(b"old")
    cancel, made = threading.Event(), []

    def progress(p):
        if p >= 0.4:  # the first piece is done
            made.extend(x.name for x in Path(plan.pieces_dir).iterdir())
            cancel.set()
    with pytest.raises(JobCancelled):
        runner.execute(plan, work, progress, cancel)
    assert "0001.mp4" in made and "0009.mp4" not in made
    assert list(out.iterdir()) == []


def test_files_the_card_cannot_read_are_read_without_it(tmp_path, videos, monkeypatch):
    a, _ = videos
    work = tmp_path / "work"
    work.mkdir()
    probe = lambda f: ffmpeg.probe(FF, f)  # noqa: E731
    cut = cut_of([Segment("S01E01", str(a), 0, 5)])
    on = rp.build_plan(cut, FF.model_copy(update={"nvenc": True}), tmp_path / "cut.mkv", work,
                       probe, {}, "encode")
    i = on.command.index("-hwaccel")
    assert on.command[i:i + 3] == ["-hwaccel", "cuda", "-i"]
    assert "-hwaccel" not in rp.build_plan(cut, FF, tmp_path / "cut.mkv", work, probe, {},
                                           "encode").command
    ran = []

    def fake(command, _seconds, _progress, _cancel):
        ran.append(command)
        if "-hwaccel" in command or len(ran) > 2:
            raise ffmpeg.FFmpegError("no such decoder on this card")
        Path(command[-1]).write_bytes(b"film")
    monkeypatch.setattr(ffmpeg, "run_with_progress", fake)
    runner.execute(on, work, lambda _p: None)
    assert ran == [on.command, on.command[:i] + on.command[i + 2:]]
    on.command = ran[1]
    with pytest.raises(ffmpeg.FFmpegError):  # it isn't the card: tried once, and reported
        runner.execute(on, work, lambda _p: None)
    assert len(ran) == 3


def test_failed_ffmpeg_reports_stderr(tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    plan = rp.RenderPlan("copy", "", str(tmp_path / "o.mkv"), str(tmp_path / "o.part.mkv"),
                         ["ffmpeg", "-v", "error", "-progress", "pipe:1", "-i", "/no/such.mkv",
                          str(tmp_path / "o.part.mkv")], {}, 1.0)
    with pytest.raises(FFmpegError, match="No such file"):
        runner.execute(plan, work, lambda _p: None)


def test_missing_binary_is_a_clean_error():
    assert ffmpeg.version(FFmpegCfg(binary="definitely-not-ffmpeg")) is None
    with pytest.raises(FFmpegError, match="not found"):
        ffmpeg.run_with_progress(["definitely-not-ffmpeg"], 1.0, lambda _p: None)


def test_decode_audio_length(videos):
    pcm = ffmpeg.decode_audio(FF, str(videos[0]), 1.0, 3.0, 8000)
    assert len(pcm) == pytest.approx(24000, abs=800)
    assert np.abs(pcm).max() > 0.05


def test_a_hole_in_the_sound_does_not_move_what_comes_after(tmp_path):
    whole, holed = tmp_path / "whole.mkv", tmp_path / "holed.mkv"
    beep = "sine=440:r=8000:d=12,volume='between(t,9,9.5)':eval=frame"
    # Packets left out of a finished file: some ffmpegs fill the holes a filter leaves.
    holes = "noise=drop='between(pts*tb,1,3)+between(pts*tb,5,6)'"
    for args in (["-f", "lavfi", "-i", beep, "-c:a", "pcm_s16le", str(whole)],
                 ["-i", str(whole), "-c", "copy", "-bsf:a", holes, str(holed)]):
        subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)
    packets = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "packet=duration_time", "-of", "csv=p=0",
         str(holed)], capture_output=True, check=True, text=True).stdout.split()
    assert sum(float(p.strip(",")) for p in packets) < 10  # it does have holes
    for path in (whole, holed):
        for start in (0.0, 4.0):
            pcm = np.abs(ffmpeg.decode_audio(FF, str(path), start, 12 - start, 8000))
            assert start + (pcm > 0.02).argmax() / 8000 == pytest.approx(9.0, abs=0.15)
            assert len(pcm) / 8000 == pytest.approx(12 - start, abs=0.15)


def write_wav(path, samples, sr=8000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(samples, -1, 1) * 32000).astype("<i2").tobytes())


def test_detects_shared_intro_in_real_files(tmp_path):
    rng = np.random.default_rng(5)
    theme = rng.normal(0, 0.1, 8000 * 12).astype(np.float32)
    offsets = [3, 9, 6]
    files = []
    for n, off in enumerate(offsets):
        audio = np.concatenate([rng.normal(0, 0.1, 8000 * off), theme,
                                rng.normal(0, 0.1, 8000 * (30 - off - 12))]).astype(np.float32)
        write_wav(tmp_path / f"{n}.wav", audio)
        files.append((f"S01E0{n + 1}", str(make_video(tmp_path / f"{n}.mkv", 30, wav=tmp_path / f"{n}.wav")), 30.0))
    fp = FingerprintCfg(head_minutes=0.5, tail_minutes=0.2, min_segment_seconds=8, threshold=0.7)
    found = analyze_files(files, fp, FF)
    for (eid, _, _), off in zip(files, offsets, strict=True):
        s, e = found[eid]["intro"]
        assert abs(s - off) < 1.0 and abs(e - (off + 12)) < 1.0


def _frame(path, t):
    """One grey 32x24 frame at t, as raw bytes (for comparing content, not codecs)."""
    return subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(path),
                           "-frames:v", "1", "-vf", "scale=32:24,format=gray", "-f", "rawvideo",
                           "-"], capture_output=True, check=True).stdout


def _diff(a, b):
    return sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a)


def test_seeked_inputs_cut_the_same_frames(tmp_path):
    """A segment far into a file is read from a seeked input; the frames must still be the
    ones at those times (testsrc draws a moving pattern, so a wrong offset shows)."""
    src = make_video(tmp_path / "long.mkv", seconds=170)
    segs = [Segment("S01E01", str(src), 150.0, 153.0), Segment("S01E01", str(src), 2.0, 4.0)]
    plan, _ = render(tmp_path, segs, mode="encode")
    seeks = [plan.command[i + 1] for i, x in enumerate(plan.command) if x == "-ss"]
    assert seeks == ["135.000"]  # 150 s - 15 s margin; the 2 s segment needs no seek
    out = Path(plan.output)
    assert abs(float(probe_out(out)["format"]["duration"]) - 5.0) < 0.3
    hit = _diff(_frame(out, 1.0), _frame(src, 151.0))
    assert hit < 6 and _diff(_frame(out, 1.0), _frame(src, 136.0)) > hit  # the right frames
    assert _diff(_frame(out, 4.0), _frame(src, 3.0)) < 6


def test_seeked_inputs_work_through_the_effects_chain(tmp_path):
    src = make_video(tmp_path / "long.mkv", seconds=170)
    far = Segment("S01E01", str(src), 150.0, 153.0)
    far.fx = {"hold": 1.0}  # an effect: the part goes through effects.filter_script
    near = Segment("S01E01", str(src), 2.0, 4.0)
    near.fx = {"j_cut": 0.5}  # its audio starts early, under the far segment
    plan, _ = render(tmp_path, [far, near], mode="encode")
    assert [plan.command[i + 1] for i, x in enumerate(plan.command) if x == "-ss"] == ["135.000"]
    out = Path(plan.output)
    assert abs(float(probe_out(out)["format"]["duration"]) - 6.0) < 0.3  # 3 + 1 held + 2
    assert _diff(_frame(out, 1.0), _frame(src, 151.0)) < 6
    assert _diff(_frame(out, 5.0), _frame(src, 3.0)) < 6
