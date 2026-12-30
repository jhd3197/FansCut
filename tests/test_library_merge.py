"""Sonarr/Radarr and Plex on together: one entry per show and per file."""

from __future__ import annotations

import os

from fanscut.config import Config
from fanscut.library.service import Library, _merge_movies, _merge_series, same_show
from fanscut.models import Movie, Series


def test_same_show_from_sonarr_and_plex_is_listed_once_as_sonarrs():
    out = _merge_series([
        Series("sonarr:1", "sonarr", "Attack on Titan", 2013, tvdb_id=267440, is_anime=True),
        Series("plex:9", "plex", "Attack on Titan", 2013, tvdb_id=267440, tmdb_id=1429),
        Series("plex:10", "plex", "Alpha Males", 2022),
    ])
    assert [s.key for s in out] == ["sonarr:1", "plex:10"]
    assert out[0].is_anime and out[0].tmdb_id == 1429


def test_show_without_ids_matches_on_title_and_year():
    out = _merge_series([Series("sonarr:1", "sonarr", "12 12 12", 2026, tvdb_id=5),
                         Series("plex:2", "plex", "12 12 12", 2026)])
    assert [s.key for s in out] == ["sonarr:1"]


def test_different_tvdb_ids_with_one_title_stay_apart():
    out = _merge_series([Series("sonarr:1", "sonarr", "Shogun", 2024, tvdb_id=1),
                         Series("plex:2", "plex", "Shogun", 2024, tvdb_id=2)])
    assert len(out) == 2


def test_same_file_from_radarr_and_plex_keeps_radarr_with_plex_collections():
    out = _merge_movies([
        Movie("radarr:1", "radarr", "The Hobbit", 2012, 49051, file=r"M:\Movies\Hobbit.mkv"),
        Movie("plexmovie:7", "plex", "The Hobbit", 2012, 49051, file="M:/Movies/Hobbit.mkv",
              duration=10950.0, collections=["The Hobbit Collection"]),
    ])
    assert [m.key for m in out] == ["radarr:1"]
    assert out[0].collections == ["The Hobbit Collection"] and out[0].duration == 10950.0


def test_a_second_edition_file_stays():
    out = _merge_movies([
        Movie("radarr:1", "radarr", "The Two Towers", 2002, 121, file="M:/a/ttt.mkv"),
        Movie("plexmovie:1", "plex", "The Two Towers", 2002, 121, file="M:/a/ttt.mkv"),
        Movie("plexmovie:2", "plex", "The Two Towers", 2002, 121, file="E:/b/ttt-ext.mkv"),
    ])
    assert [m.key for m in out] == ["radarr:1", "plexmovie:2"]


def test_radarr_path_gone_after_a_rename_gives_way_to_the_real_file(tmp_path):
    real = tmp_path / "The Hobbit (2012) {edition-Extended}.mkv"
    real.write_bytes(b"x")
    other = tmp_path / "Other Edition.mkv"
    other.write_bytes(b"x")
    out = _merge_movies([
        Movie("radarr:1", "radarr", "The Hobbit", 2012, 49051, file=str(tmp_path / "old.mkv")),
        Movie("plexmovie:2", "plex", "The Hobbit", 2012, 49051, file=str(real),
              collections=["The Hobbit"]),
        Movie("plexmovie:3", "plex", "The Hobbit", 2012, 49051, file=str(other)),
    ])
    assert [m.key for m in out] == ["plexmovie:2", "plexmovie:3"]


def test_radarr_entry_without_a_file_gives_way_to_plexs_copy():
    out = _merge_movies([
        Movie("radarr:3", "radarr", "1917", 2019, 530915),
        Movie("plexmovie:4", "plex", "1917", 2019, 530915, file="E:/Movies/1917.mkv"),
        Movie("radarr:5", "radarr", "Dune Part Three", 2026, 9),
    ])
    assert [m.key for m in out] == ["plexmovie:4", "radarr:5"]


def test_the_show_of_a_cut_file_is_found_however_it_is_written():
    old = Series("plex:1", "plex", "Harbor: Lights", 2005, tvdb_id=7)
    new = Series("plex:2", "plex", "Harbor: Lights", 2024, tvdb_id=8)
    named = Series("folder:Kaito", "folder", "Kaito", alt_titles=["The Night Boat"])
    for shows in ([old, new, named], [named, new, old]):  # not by which comes first
        assert same_show(shows, {"title": "Harbor - Lights", "year": 2005}) is old
        assert same_show(shows, {"title": "harbor lights", "year": 2023}) is new
        assert same_show(shows, {"title": "Something else", "tvdb_id": 8}) is new
        assert same_show(shows, {"title": "Harbor: Lights", "tvdb_id": 9}) is None
        assert same_show(shows, {"title": "Harbor: Lights", "year": 2015}) is None
        assert same_show(shows, {"title": "The night boat", "year": 1999}) is named
        assert same_show(shows, {"title": "..."}) is None
    assert same_show([old], {"title": "Harbor Lights"}) is old


def test_the_disk_is_asked_once_until_a_source_is_read_again(tmp_path, monkeypatch):
    """A film in two versions makes the list look on the disk, and a page asks for the list many
    times: on a network drive that a build reads from, each look takes a moment."""
    lib = Library(Config())
    lib.cfg.library.movies.path = str(tmp_path)
    first, second = tmp_path / "Harbor Lights.mkv", tmp_path / "Harbor Lights Extended.mkv"
    first.write_bytes(b"x")
    second.write_bytes(b"x")
    monkeypatch.setattr(lib, "_movies_of", lambda _src: [
        Movie("foldermovie:1", "folder", "Harbor Lights", 2001, 990001, file=str(first)),
        Movie("foldermovie:2", "folder", "Harbor Lights", 2001, 990001, file=str(second))])
    asked, exists = [], os.path.exists
    monkeypatch.setattr(os.path, "exists", lambda p: asked.append(p) or exists(p))

    got = lib.list_movies()[0]
    assert len(got) == 2 and asked
    got[0].title = "Tide Pool"  # what a page does with its copy stays there
    asked.clear()
    assert lib.find_movie(990001, edition="Extended").key == "foldermovie:2"
    assert [m.title for m in lib.list_movies()[0]] == ["Harbor Lights"] * 2
    assert asked == []

    first.unlink()
    lib.refresh()
    assert [m.key for m in lib.list_movies()[0]] == ["foldermovie:2"]

    lib.not_series = lambda: {"Rainy days"}  # another list is another answer, without a refresh
    asked.clear()
    lib.list_movies()
    assert asked
