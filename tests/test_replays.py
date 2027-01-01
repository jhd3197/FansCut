"""Rendered-film replay checks with generated frames and invented dialogue."""

import json
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import numpy as np
import pytest
from marcarr.common.errors import AppError, JobCancelled
from marcarr.common.jobs import JobContext

from fanscut import cli, replay
from fanscut.models import Segment
from fanscut.render import replays
from fanscut.render.subs import Cue
from tests.conftest import needs_ffmpeg
from tests.test_virtual import film


def test_motion_repeating_across_a_processing_block_but_not_a_hold():
    rng = np.random.default_rng(42)
    frames = rng.integers(0, 255, (1260, 18, 32), dtype=np.uint8)
    frames[12:90] = frames[0]
    frames[1220:1236] = frames[1192:1208]
    frames[1225] = 0  # an inserted reaction
    result = replays.pictures(frames, lambda: None)
    assert result == [replays.Match("picture", 305, 309, 298)]


def test_distant_shots_across_blocks_with_brightness_shift_and_an_insert():
    rng = np.random.default_rng(513)
    frames = rng.integers(0, 230, (15620, 18, 32), dtype=np.uint8)
    frames[15592:15620] = frames[1190:1218] + 18
    frames[15600:15602] = 0
    frames[600:660] = frames[4900:4960] = frames[4]  # holds
    assert replays.pictures(frames, lambda: None) == [
        replays.Match("picture", 3898, 3905, 297.5)]


@pytest.mark.parametrize("offset", [360, 364, 480])
def test_repeated_drawing_requires_motion_in_both_passages(offset):
    frames = np.zeros((600, 18, 32), dtype=np.uint8)
    frames[:20] = frames[offset:offset + 20] = np.random.default_rng(536).integers(
        0, 200, (1, 18, 32), dtype=np.uint8)
    frames[4:6, 10:12, 12:16] = frames[11:14, 10:12, 12:16] = 105
    assert not replays.pictures(frames, lambda: None)
    frames[offset:offset + 20] = frames[:20]
    assert any(m.start - m.earlier == offset / 4 for m in replays.pictures(frames, lambda: None)
               if m.earlier is not None)


def test_distant_check_handles_long_holds_and_cancellation():
    frames = np.zeros((3000, 18, 32), dtype=np.uint8)
    assert not replays.pictures(frames, lambda: None)
    with pytest.raises(JobCancelled):
        replays.pictures(frames, Mock(side_effect=[None, None, None, JobCancelled()]))


def test_long_freeze_crossing_a_block_is_one_warning():
    frames = np.random.default_rng(3).integers(0, 255, (1460, 18, 32), dtype=np.uint8)
    frames[0:160] = 0  # shorter than the threshold
    frames[1120:1360] = frames[1120]
    frames[1250, 0, 0] = 100  # tiny encoding difference
    assert replays.freezes(frames) == [replays.Match("freeze", 280, 340)]
    assert replays.freezes(frames[:1]) == []


def test_dialogue_new_lead_and_subtitle_breaks():
    cues = [Cue(8, 9, "Well, wait for the last ferry"),
            Cue(9, 11, "to leave the harbor."),
            Cue(72, 76, "<i>Wait for the last ferry to leave the harbor!</i>")]
    assert replays.lines(cues) == [replays.Match("dialogue", 72, 76, 8)]
    assert replays.lines([*cues[:2], Cue(160, 165, cues[-1].text)]) == [
        replays.Match("dialogue", 160, 165, 8)]
    assert not replays.lines([Cue(0, 4, "Go! " * 12), Cue(8, 12, "Go! " * 12)])


def test_whole_film_dialogue_keeps_the_new_reply_outside_both_matches():
    cues = [Cue(3, 5, "If I stay"), Cue(5, 6, "who gets the boat?"),
            Cue(9, 12, "Now we can leave this island together."),
            Cue(325, 328, "If I stay, who gets the boat?"),
            Cue(330, 332, "You can keep it and the oars."),
            Cue(335, 338, "Now we can leave this island together.")]
    assert replays.lines(cues) == [replays.Match("dialogue", 325, 328, 3),
                                   replays.Match("dialogue", 335, 338, 9)]


def test_sparse_caption_break_splits_a_phrase_but_not_the_episode():
    cues = [Cue(0, 2, "Who would leave"), Cue(90, 92, "the only boat to you?"),
            Cue(120, 123, "Who would leave the only boat to you?"),
            Cue(200, 202, "Who would leave"), Cue(3700, 3702, "the only boat to you?"),
            Cue(4000, 4001, "Who would leave"), Cue(4002, 4004, "the only boat to you?")]
    assert replays.lines(cues) == [replays.Match("dialogue", 4000, 4004, 120)]


def test_adjacent_copies_after_a_shared_last_word():
    text = "Who would leave the only boat to you?"
    cues = [Cue(0, 2, "For you"), Cue(2, 5, text), Cue(5, 9, text)]
    assert replays.lines(cues) == [replays.Match("dialogue", 5, 9, 2)]


def test_combining_loop_matches_does_not_extend_over_the_original():
    first = replays.Match("picture", 10, 16, 0)
    next_loop = replays.Match("audio", 15, 21, 5)
    assert replays.combine([first, next_loop]) == [first, next_loop]


def test_overlapping_evidence_for_one_passage_is_one_warning():
    picture = replays.Match("picture", 600, 606, 0)
    audio = replays.Match("audio", 601.1, 606, 1.3)
    caption = replays.Match("dialogue", 602, 608, 2)
    other = replays.Match("dialogue", 603, 608, 90)
    gap = replays.Match("pause", 580, 620, join=605)
    assert replays.combine([audio, caption, gap, other, picture]) == [
        gap, replays.Match("picture", 600, 608, 0, also=("audio", "dialogue")), other]


def test_pause_must_be_bounded_and_span_source_change():
    frames = np.zeros((260, 18, 32), dtype=np.uint8)
    cues = [Cue(1, 2, "Wait."), Cue(63, 65, "Now!")]
    assert replays.pauses(frames, cues, [25]) == [replays.Match("pause", 2, 63, join=25)]
    assert not replays.pauses(frames, [], [25])
    assert not replays.pauses(frames, cues, [1])
    assert not replays.pauses(frames, [*cues[:1], Cue(1, 53, "Long line"), cues[1]], [25])
    frames[::2] = 220
    assert not replays.pauses(frames, cues, [25])
    assert replay.boundaries([Segment("a", "", 1, 5, fx={"speed": 2}),
                              Segment("a", "", 5, 7, fx={"hold": 1}),
                              Segment("b", "", 0, 8)]) == [5]


def test_decision_is_bound_to_file_subtitles_and_boundaries(cfg, tmp_path, monkeypatch):
    movie = tmp_path / "Ferry.mkv"
    movie.write_bytes(b"sample")
    movie.with_suffix(".eng.forced.srt").touch()
    assert replays.subtitles(movie, "") is None
    mock = Mock(return_value={"matches": [{"kind": "picture", "start": 4, "end": 7}]})
    monkeypatch.setattr(replays, "scan", mock)
    ctx = JobContext(Mock(), "test", Event())
    held = replay.hold(cfg, [movie], ctx, [[2]])
    assert held and not held["plex_added"]
    review = held["replay_review"]
    assert replay.pending(cfg, [movie]) == review
    assert replay.hold(cfg, [movie], ctx, approved=review["id"]) is None
    assert mock.call_count == 1
    assert replay.hold(cfg, [movie], ctx, [[3]]) != held
    movie.with_suffix(".eng.srt").write_text("captions")
    assert replay.pending(cfg, [movie]) is None
    with pytest.raises(AppError, match="out of date"):
        replay.hold(cfg, [movie], ctx, approved=review["id"])
    assert mock.call_count == 3
    assert mock.call_args.args[3] == [3]
    current = replay.pending(cfg, [movie])
    replay.accept(cfg, [movie], current["id"])
    movie.with_suffix(".eng.srt").write_text("captions")
    assert replay.pending(cfg, [movie]) is None
    assert replay.hold(cfg, [movie], ctx) is None
    assert mock.call_count == 3
    movie.with_suffix(".eng.srt").write_text("new dialogue")
    assert replay.hold(cfg, [movie], ctx)["replay_review"]["id"] != current["id"]
    assert mock.call_count == 4 and mock.call_args.args[3] == [3]
    movie.write_bytes(b"a changed build")
    assert replay.pending(cfg, [movie]) is None
    assert replay.hold(cfg, [movie], ctx)["replay_review"]["id"] != current["id"]
    assert mock.call_count == 5 and mock.call_args.args[3] == []
    ctx.cancel.set()
    with pytest.raises(JobCancelled):
        replay.hold(cfg, [movie], ctx)


def test_cli_reports_matches_and_bad_input(cfg, tmp_path, monkeypatch, capsys):
    movie = tmp_path / "Ferry.mkv"
    movie.touch()
    monkeypatch.setattr(cli.config, "load", lambda _: cfg)
    scan = Mock(return_value={"matches": [{"kind": "picture", "start": 14}]})
    monkeypatch.setattr(replays, "scan", scan)
    args = ["replays", str(movie)]
    assert cli.main([*args, "--join", "12", "--join", "3.5"]) == 2
    assert json.loads(capsys.readouterr().out) == scan.return_value
    assert scan.call_args.args[3] == [3.5, 12]
    scan.return_value = {"matches": []}
    assert cli.main(args) == 0
    assert cli.main([*args, "--join", "nan"]) == 1
    assert scan.call_count == 2


def test_new_detector_rechecks_an_approved_file(cfg, tmp_path, monkeypatch):
    path = tmp_path / "Ferry.mkv"
    path.touch()
    scan = Mock(return_value={"matches": [{"kind": "audio", "start": 324, "earlier": 4}]})
    monkeypatch.setattr(replays, "scan", scan)
    with monkeypatch.context() as old:
        old.setattr(replays, "VERSION", 2)
        review = replay.hold(cfg, [path], None, [[123]])["replay_review"]
        replay.accept(cfg, [path], review["id"])
    assert replay.pending(cfg, [path]) is None
    fresh = replay.hold(cfg, [path], None)["replay_review"]
    assert fresh["id"] != review["id"] and scan.call_count == 2
    assert scan.call_args.args[3] == [123]


def test_check_errors_do_not_allow_publication(cfg, tmp_path, monkeypatch):
    p = tmp_path / "new.mkv"
    p.touch()
    ctx = JobContext(Mock(), "test", Event())
    monkeypatch.setattr(replays, "scan", Mock(side_effect=AppError("Failed")))
    result = replay.hold(cfg, [p], ctx)
    assert result["replay_review"]["error"] == "Failed"
    assert not result["plex_added"]
    cfg.render.plex_review = False
    assert replay.hold(cfg, [p], ctx) is None


@needs_ffmpeg
def test_finished_file_and_caption_replay(cfg, tmp_path: Path):
    path = tmp_path / "Ferry.mkv"
    film(path, seconds=12, tone=200)
    side = path.with_suffix(".eng.srt")
    side.write_text("1\n00:00:01,000 --> 00:00:03,000\nMeet me at the pier before the tide\n\n"
                    "2\n00:00:08,000 --> 00:00:10,000\nMeet me at the pier before the tide\n")
    result = replays.scan(cfg.ffmpeg, path, side, [])
    assert json.loads(json.dumps(result)) == result
    assert result["captions"] and result["audio"]
    assert any(x["kind"] == "dialogue" and x["earlier"] == 1 and x["start"] == 8
               for x in result["matches"])
    path.write_bytes(b"bad input")
    with pytest.raises(AppError, match="FFmpeg"):
        replays.scan(cfg.ffmpeg, path, None, [])


@needs_ffmpeg
def test_picture_only_film_and_first_audio_stream(cfg, tmp_path, monkeypatch):
    silent = film(tmp_path / "Wind.mkv", seconds=3, audio=(), subs=False)
    sound = film(tmp_path / "Gale.mkv", seconds=10, tone=300)
    def audio(samples, check):
        check()
        assert samples.dtype == "<i2"
        assert 9.99 < len(samples) / replays.replay_audio.RATE < 10.1
        assert np.argmax(np.abs(np.fft.rfft(samples[4000:8000]))) == 300
        return [(6, 9, 0)]

    monkeypatch.setattr(replays.replay_audio, "matches", audio)
    assert not replays.scan(cfg.ffmpeg, silent, None, [])["audio"]
    result = replays.scan(cfg.ffmpeg, sound, None, [])
    assert result["audio"] and not result["captions"]
    assert any(m["kind"] == "audio" and m["earlier"] == 0 for m in result["matches"])
