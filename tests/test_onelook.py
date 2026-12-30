"""A page asks the film drive about each file once (onelook.py)."""

import os
from types import SimpleNamespace

import pytest

from fanscut import onelook
from fanscut.render import ffmpeg


@pytest.fixture
def asked(monkeypatch):
    """What the disk was asked for."""
    out: list[str] = []
    monkeypatch.setattr(onelook, "os",
                        SimpleNamespace(stat=lambda p: out.append(p) or os.stat(p)))
    return out


def test_the_first_look_counts_for_the_rest_of_an_answer(tmp_path, asked):
    film, gone = tmp_path / "Tide Pool.mkv", tmp_path / "gone.mkv"
    film.write_bytes(b"x")
    with onelook.once():
        assert onelook.stat(str(film)).st_size == 1
        film.write_bytes(b"xy")
        with onelook.once():  # a question inside a question
            assert onelook.stat(str(film)).st_size == 1
        assert onelook.stat(str(film)).st_size == 1
        for _ in range(2):
            with pytest.raises(FileNotFoundError):
                onelook.stat(str(gone))
    assert asked == [str(film), str(gone)]
    assert onelook.stat(str(film)).st_size == 2  # the next answer looks again


def test_it_ends_with_the_answer_also_when_that_fails(tmp_path, asked):
    film = tmp_path / "Tide Pool.mkv"
    film.write_bytes(b"x")

    @onelook.once()
    def answer():
        onelook.stat(str(film))
        raise ValueError

    for _ in range(2):
        with pytest.raises(ValueError):
            answer()
    onelook.stat(str(film))
    assert asked == [str(film)] * 3


def test_what_a_film_says_about_its_light_is_kept_for_that_file(client, tmp_path, monkeypatch):
    core, film, said = client.app.state.core, tmp_path / "Tide Pool.mkv", ["", "a", "b"]
    film.write_bytes(b"x")
    monkeypatch.setattr(ffmpeg, "hdr10_params", lambda _cfg, _path: said.pop(0))
    assert core._hdr_params(str(film)) == ""  # it may not have answered: asked again
    assert [core._hdr_params(str(film)) for _ in range(3)] == ["a"] * 3
    film.write_bytes(b"another one")
    assert core._hdr_params(str(film)) == "b"
    film.unlink()
    assert core._hdr_params(str(film)) == ""
