"""Reading a plain folder of films or shows: what is found, what it is called, how it fails."""

import os
import threading
import time
from pathlib import Path

import pytest

from fanscut.library import scan
from fanscut.library.service import Library


def put(root: Path, *files: str) -> None:
    for f in files:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_bytes(b"x")


@pytest.mark.parametrize(("folder", "title", "year", "tmdb"), [
    ("Tide Pool (2001)", "Tide Pool", 2001, None),
    ("Tide Pool (2001) {tmdb-901}", "Tide Pool", 2001, 901),
    ("Tide Pool (2001) {tmdb=901}", "Tide Pool", 2001, 901),
    ("Tide Pool (2001) [tmdbid-901]", "Tide Pool", 2001, 901),  # as Jellyfin wants it
    ("Tide Pool (2001) [tmdbid=901]", "Tide Pool", 2001, 901),
    ("Tide Pool (2001) {imdb-tt0000901}", "Tide Pool", 2001, None),
    ("Tide Pool (2001) [imdbid-tt0000901] [tmdbid-901]", "Tide Pool", 2001, 901),
    ("Tide Pool [2001]", "Tide Pool [2001]", None, None),
])
def test_a_folder_name_tells_the_title_the_year_and_the_id(tmp_path, folder, title, year, tmdb):
    put(tmp_path, f"{folder}/film.mkv")
    [film] = scan.list_movies_folder(tmp_path)
    assert (film.title, film.year, film.tmdb_id) == (title, year, tmdb)
    assert film.key == f"foldermovie:{folder}"  # what was saved about a film goes by this


@pytest.mark.parametrize("folder", ["Harbor Lights (2010) {tvdb-77}",
                                    "Harbor Lights (2010) [tvdbid-77]",
                                    "Harbor Lights (2010) {imdb-tt0000077} {tvdb-77}"])
def test_a_show_has_its_id_in_the_name_too(tmp_path, folder):
    put(tmp_path, f"{folder}/Season 01/Harbor Lights S01E01.mkv")
    [show] = scan.list_folder_series(tmp_path)
    assert (show.title, show.year, show.tvdb_id) == ("Harbor Lights", 2010, 77)


def test_many_folders_are_read_at_once_and_stay_in_order(tmp_path):
    names = [f"Tide Pool {n:03} (2001)" for n in range(3 * scan.READERS)]
    for name in names:
        put(tmp_path, f"{name}/{name}.mkv", f"{name}/Extras/more/behind.mkv", f"{name}/poster.jpg",
            f"{name}/Trailers/a.mkv")
    put(tmp_path, ".hidden/film.mkv", "loose.mkv", "Empty (2001)/readme.txt")
    films = scan.list_movies_folder(tmp_path)
    assert [f.title for f in films] == [n.removesuffix(" (2001)") for n in names]
    assert films[0].file == str(tmp_path / names[0] / "Extras" / "more" / "behind.mkv")
    assert [p.name for p in scan._videos(tmp_path / names[0])] == ["behind.mkv", f"{names[0]}.mkv"]


@pytest.mark.parametrize(("error", "passes"), [(PermissionError, True), (FileNotFoundError, False),
                                               (OSError, False)])
def test_a_folder_that_fails_does_not_hide_films_unless_it_is_closed(tmp_path, monkeypatch, error,
                                                                     passes):
    put(tmp_path, "Tide Pool (2001)/film.mkv", "Tide Pool (2001)/Extras/behind.mkv")
    real = os.scandir

    def scandir(at):
        if Path(at).name == "Extras":
            raise error("no")
        return real(at)

    monkeypatch.setattr(scan.os, "scandir", scandir)
    if passes:
        assert [f.title for f in scan.list_movies_folder(tmp_path)] == ["Tide Pool"]
    else:  # the list before it is kept then
        with pytest.raises(error):
            scan.list_movies_folder(tmp_path)


def test_a_folder_that_is_gone_is_empty(tmp_path):
    assert scan._videos(tmp_path / "gone") == []
    put(tmp_path, "film.mkv")
    assert scan._videos(tmp_path / "film.mkv") == []


def test_episodes_are_measured_at_once_and_a_broken_one_hides_nothing(tmp_path, cfg):
    put(tmp_path, *(f"Harbor Lights/Harbor Lights S01E{n:02}.mkv" for n in range(1, 21)))
    together, inside, lock = [], 0, threading.Lock()

    def prober(path):
        nonlocal inside
        with lock:
            inside += 1
            together.append(inside)
        time.sleep(0.02)
        with lock:
            inside -= 1
        if "E07" in path:
            raise OSError("not a video")
        return {"duration": float(path[-6:-4])}

    cfg.library.folder.path = str(tmp_path)
    found = Library(cfg, prober).episodes("folder:Harbor Lights")
    assert [e.number for e in found] == list(range(1, 21))
    assert [e.duration for e in found] == [None if n == 7 else float(n) for n in range(1, 21)]
    assert 1 < max(together) <= scan.READERS


def test_a_cut_measures_only_the_episodes_it_takes(tmp_path, cfg):
    put(tmp_path, *(f"Harbor Lights/Harbor Lights S01E{n:02}.mkv" for n in range(1, 21)))
    read = []

    def prober(path):
        read.append(path[-6:-4])
        return {"duration": 60.0}

    cfg.library.folder.path = str(tmp_path)
    library = Library(cfg, prober)
    for _ in range(2):
        found = library.episodes("folder:Harbor Lights", only=["S01E02", "S01E03", "FILM1"])
        assert len(found) == 20 and [e.number for e in found if e.duration] == [2, 3]
    assert sorted(read) == ["02", "03"]
    assert all(e.duration for e in library.episodes("folder:Harbor Lights"))
    read.clear()  # all of them are known now, so nothing is read for a cut
    assert all(e.duration for e in library.episodes("folder:Harbor Lights", only=["S01E09"]))
    assert not read
