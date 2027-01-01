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
    assert not replays.lines([*cues[:2], Cue(160, 165, cues[-1].text)])
    assert not replays.lines([Cue(0, 4, "Go! " * 12), Cue(8, 12, "Go! " * 12)])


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
    assert result["captions"]
    assert any(x["kind"] == "dialogue" and x["earlier"] == 1 and x["start"] == 8
               for x in result["matches"])
    path.write_bytes(b"bad input")
    with pytest.raises(AppError, match="FFmpeg"):
        replays.scan(cfg.ffmpeg, path, None, [])
