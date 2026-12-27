"""Which pieces of a changed cut come from the film that is there (render/reuse.py)."""

import shutil

from fanscut.config import FFmpegCfg
from fanscut.render import ffmpeg, reuse, run
from fanscut.render.effects import frame_ends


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
