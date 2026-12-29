"""Which pieces of a changed cut come from the film that is there (render/reuse.py)."""

import shutil
import threading
import time

import pytest
from marcarr.common.errors import JobCancelled

from fanscut.config import FFmpegCfg
from fanscut.models import Segment
from fanscut.render import ffmpeg, reuse, run
from fanscut.render.effects import frame_ends
from fanscut.render.plan import Piece


def old(names: str, start: int = 0) -> reuse.Old:
    return reuse.Old(list(names), [10] * len(names), start)


def film(*pieces: reuse.Old) -> reuse.Film:
    return reuse.Film("film.mkv", 24.0, list(pieces))


def pieces(scenes: str, there: reuse.Film | None) -> list[tuple[str, bool]]:
    groups = [(k, k) for k in range(len(scenes))]
    got = reuse.spans(groups, list(scenes), there, lambda g: [(g[0][0], g[-1][1])] if g else [])
    return [(scenes[a:b + 1], o is not None) for (a, b), o in got]


def test_what_stayed_is_copied_and_the_rest_is_made():
    there = film(old("abc"), old("de", 30), old("f", 50))
    assert pieces("abcdef", there) == [("abc", True), ("de", True), ("f", True)]
    assert pieces("xyabcdef", there) == [("xy", False), ("abc", True), ("de", True), ("f", True)]
    assert pieces("fabcde", there) == [("f", True), ("abc", True), ("de", True)]
    # a piece with one scene changed is made again, with its new neighbours
    assert pieces("abcdxf", there) == [("abc", True), ("dx", False), ("f", True)]
    assert pieces("abc", None) == [("abc", False)]


def test_the_longest_piece_wins_and_unknown_scenes_never_match():
    there = film(old("a"), old("abc", 10), reuse.Old(["", "b"], [10, 10], 40))
    assert pieces("abca", there) == [("abc", True), ("a", True)]
    groups, scenes = [(0, 0), (1, 1)], ["", "b"]
    assert reuse.spans(groups, scenes, there, lambda g: [(0, 1)]) == [((0, 1), None)]


def test_each_film_is_looked_at_once_however_many_scenes_it_has(monkeypatch):
    class Made:
        files: dict[str, str] = {}

        def picture(self, first, last):
            return [f"null[v{k}]" for k in range(first, last + 1)]

    asked = []
    monkeypatch.setattr(reuse, "_identity",
                        lambda f: asked.append(f) or (None if f == "gone.mkv" else [f, 1, 1]))
    segs = [Segment("a", f, 0.0, 10.0) for f in ("a.mkv", "b.mkv", "a.mkv", "gone.mkv", "a.mkv")]
    seen = reuse.shown(Made(), segs, [(k, k) for k in range(len(segs))], ["x264"])
    assert sorted(asked) == ["a.mkv", "b.mkv", "gone.mkv"]
    assert seen[0] == seen[2] == seen[4] != seen[1] and seen[3] == ""


def test_copies_never_drift_from_the_plan():
    """Each copy here is 0.9 of a frame longer than planned."""
    n, fps = 40, 24.0
    durations = [9.1 / fps] * n
    got, fixed = reuse.fitted([((k, k), old("a")) for k in range(n)], durations, fps)
    ends = frame_ends(durations, fps, fixed)
    assert 0 < len(fixed) < n and len(fixed) == sum(o is not None for _, o in got)
    for k, end in enumerate(ends):
        assert abs(end - (k + 1) * 9.1) <= reuse.OFF


def test_a_film_that_changed_is_not_used(tmp_path):
    path = tmp_path / "film.mkv"
    path.write_bytes(b"film")
    kept = reuse.remember(str(path), 24.0, [old("ab")], "ffmpeg 7")
    assert reuse.recall(str(path), kept, "ffmpeg 7") == reuse.Film(str(path), 24.0, [old("ab")])
    assert reuse.recall(str(path), kept, "ffmpeg 8") is None
    assert reuse.recall(str(path), "", "ffmpeg 7") is None
    path.write_bytes(b"other film")
    assert reuse.recall(str(path), kept, "ffmpeg 7") is None
    path.unlink()
    assert reuse.recall(str(path), kept, "ffmpeg 7") is None
    assert reuse.remember(str(path), 24.0, [old("ab")], "ffmpeg 7") == ""


def test_the_pieces_go_even_when_windows_holds_one_for_a_moment(tmp_path, monkeypatch):
    folder = tmp_path / ".film.pieces"
    folder.mkdir()
    (folder / "0000.mp4").write_bytes(b"x")
    really, tries, waits = shutil.rmtree, [], []

    def held(path, ignore_errors=False):
        tries.append(path)
        if len(tries) > 2:
            really(path, ignore_errors=ignore_errors)

    monkeypatch.setattr(run.shutil, "rmtree", held)
    monkeypatch.setattr(run.time, "sleep", waits.append)
    run._clear(str(folder))
    assert not folder.exists() and len(tries) == 3 and waits[0] == 0
    run._clear(str(folder))  # nothing there: no waiting
    assert waits[3:] == [0]


def make(monkeypatch, breaks, lanes=3, cancel=None, sound=True):
    """Runs seven pieces and the sound; `breaks(name, others running)` says which fail.

    The first ones wait until all that should run together do: a busy computer can start a
    thread late."""
    lock, running, most, order = threading.Lock(), set(), [], []
    together, all_here = lanes + bool(sound) if lanes > 1 else 1, threading.Event()

    def ffmpeg_run(command, _seconds, on_progress, stop):
        with lock:
            running.add(command[0])
            most.append(len(running - {"sound"}))
            order.append(command[0])
            broken = breaks(command[0], len(running) - 1)
            if len(running) == together:
                all_here.set()
        try:
            assert all_here.wait(30), f"{together} should run at the same time"
            # the sound ends first, and no fourth piece may take its place
            for k in range(1 if command[0] == "sound" else 4):
                time.sleep(0.01)
                on_progress(k / 4)
                if stop.is_set():
                    raise JobCancelled("stopped")
            if broken:
                raise ffmpeg.FFmpegError(f"{command[0]} failed")
        finally:
            with lock:
                running.discard(command[0])

    monkeypatch.setattr(ffmpeg, "run_with_progress", ffmpeg_run)
    seen: list[float] = []
    pieces = [Piece([str(k)], 10 + k) for k in range(7)]
    try:
        run._make(pieces, Piece(["sound"], 91) if sound else None, lanes, seen.append, cancel)
    finally:
        assert not running  # nothing goes on after it ends
    return max(most), order, seen


def test_pieces_are_made_side_by_side_the_longest_first(monkeypatch):
    most, order, seen = make(monkeypatch, lambda _name, _others: False)
    assert most == 3 and sorted(order) == [*"0123456", "sound"]
    assert set(order[:4]) == {"sound", "6", "5", "4"} and seen[-1] == 1
    assert make(monkeypatch, lambda *_a: False, lanes=1)[0] == 1
    assert run._make([], None, 3, seen.append, None) is None


def test_too_many_at_once_goes_on_one_at_a_time(monkeypatch):
    """A graphics card or a PC without the memory for three at once still makes the film."""
    most, order, seen = make(monkeypatch, lambda _name, others: others >= 2)
    assert most == 3 and set(order) == {*"0123456", "sound"} and seen[-1] == 1


def test_what_fails_on_its_own_stops_the_build(monkeypatch):
    with pytest.raises(ffmpeg.FFmpegError, match="5 failed"):
        make(monkeypatch, lambda name, _others: name == "5")


def test_cancel_ends_all_that_run(monkeypatch):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(JobCancelled):
        make(monkeypatch, lambda *_a: False, cancel=cancel)


def test_a_slow_answer_from_ffmpeg_does_not_make_a_film_all_over(tmp_path, monkeypatch):
    from fanscut.core import Core

    def slow(cmd, timeout=300):  # it says its version after 40 seconds
        if timeout < 40:
            raise ffmpeg.FFmpegError("timed out")
        return b"ffmpeg version 7\nbuilt with"

    monkeypatch.setattr(ffmpeg, "run_capture", slow)
    film = tmp_path / "film.mkv"
    film.write_bytes(b"film")
    kept = reuse.remember(str(film), 24.0, [reuse.Old(["a"], [24], 0)], "ffmpeg version 7")

    class Here:
        class cfg:  # noqa: N801
            ffmpeg = FFmpegCfg()

        class renders:  # noqa: N801
            pieces = staticmethod(lambda _path: kept)

        _encoder = Core._encoder

    found = Core._film_there(Here(), film)
    assert found and found.pieces == [reuse.Old(["a"], [24], 0)]
