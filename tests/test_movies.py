"""Movie sources: scanning, Radarr client, edition-aware resolution, validation."""

import pytest
import responses

from fanscut.library.paths import map_path  # noqa: F401  (keeps import surface honest)
from fanscut.library.scan import list_movies_folder
from fanscut.library.service import Library
from fanscut.timeline import recipe as tl
from tests.test_timeline import TWO_PART

RADARR = "http://radarr.test:7878"


def test_folder_movies_parse_tmdb_and_year(tmp_path):
    root = tmp_path / "movies"
    (root / "Tide Pool Film (2021) Theatrical {tmdb-555}").mkdir(parents=True)
    (root / "Tide Pool Film (2021) Theatrical {tmdb-555}" / "film.mkv").write_bytes(b"x")
    (root / "Tide Pool Film (2021) Extended {tmdb-555}").mkdir()
    (root / "Tide Pool Film (2021) Extended {tmdb-555}" / "film-ext.mkv").write_bytes(b"x")
    (root / "Empty Folder").mkdir()
    movies = list_movies_folder(root)
    assert len(movies) == 2
    assert all(m.tmdb_id == 555 and m.file for m in movies)
    assert {m.title for m in movies} == {"Tide Pool Film (2021) Theatrical",
                                         "Tide Pool Film (2021) Extended"}


def test_a_sample_is_not_the_film(tmp_path):
    for name in ("Harbor Lights (2016)/Harbor.Lights.2016.1080p.sample.mkv",
                 "Tide Pool (2001)/a/Sample/tide.mkv", "Tide Pool (2001)/tide.mkv",
                 "The Sample (2014)/The Sample.mkv", "Free Samples (2012)/x.mkv"):
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
    assert {m.title: (m.file or "")[len(str(tmp_path)) + 1:].replace("\\", "/")
            for m in list_movies_folder(tmp_path)} == {
        "Tide Pool": "Tide Pool (2001)/tide.mkv", "The Sample": "The Sample (2014)/The Sample.mkv",
        "Free Samples": "Free Samples (2012)/x.mkv"}


def test_find_movie_prefers_the_asked_edition(cfg, tmp_path):
    root = tmp_path / "movies"
    for ed in ("Theatrical", "Extended"):
        d = root / f"Tide Pool Film (2021) {ed} {{tmdb-555}}"
        d.mkdir(parents=True)
        (d / "film.mkv").write_bytes(b"x")
    cfg.library.movies.path = str(root)
    lib = Library(cfg)
    th = lib.find_movie(555, edition="theatrical")
    assert th is not None and "Theatrical" in th.key
    ex = lib.find_movie(555, edition="extended")
    assert ex is not None and "Extended" in ex.key
    assert lib.find_movie(999) is None


def test_a_plain_folder_of_films_is_known_by_title_and_year(cfg, tmp_path, monkeypatch):
    from fanscut.virtual import finder

    monkeypatch.setattr(finder, "_titles", lambda: {"tide pool the deep end": [(2003, 902)]})
    root = tmp_path / "movies"
    for name in ("Tide Pool - The Deep End (2003)", "Tide Pool - The Deep End (1961)"):
        (root / name).mkdir(parents=True)
        (root / name / f"{name} {{edition-Extended}}.mkv").write_bytes(b"x")
    cfg.library.movies.path = str(root)
    found = Library(cfg).find_movie(902, edition="Extended")
    assert found is not None and found.year == 2003
    assert Library(cfg).find_movie(903) is None


def test_radarr_client_lists_movies():
    from marcarr.common.clients import RadarrClient

    with responses.RequestsMock() as rsps:
        rsps.add(responses.GET, f"{RADARR}/api/v3/movie",
                 json=[{"id": 12, "title": "Tide Pool Film", "year": 2021, "tmdbId": 555,
                        "movieFile": {"path": "/movies/tide-pool.mkv",
                                      "mediaInfo": {"runTime": "01:45:00"}}}])
        rsps.add(responses.GET, f"{RADARR}/api/v3/system/status", json={"version": "5.0.0"})
        c = RadarrClient(RADARR, "key")
        assert c.system_status()["version"] == "5.0.0"
        assert c.list_movies()[0]["tmdbId"] == 555


def test_radarr_movies_in_library(cfg):
    cfg.library.radarr.url = RADARR
    cfg.library.radarr.api_key = "key"
    with responses.RequestsMock() as rsps:
        rsps.add(responses.GET, f"{RADARR}/api/v3/movie",
                 json=[{"id": 12, "title": "Tide Pool Film", "year": 2021, "tmdbId": 555,
                        "movieFile": {"path": "/movies/tide-pool.mkv",
                                      "mediaInfo": {"runTime": "01:45:00"}}}])
        movies, errors = Library(cfg).list_movies()
    assert errors == {}
    m = movies[0]
    assert (m.key, m.tmdb_id, m.duration) == ("radarr:12", 555, 6300.0)
    assert m.file.endswith("tide-pool.mkv")


MOVIE_SRC = {"kind": "movie", "tmdb": 555, "edition": "extended", "duration": 6300.0}


def test_movie_source_validation():
    doc = dict(TWO_PART)
    doc["sources"] = {"M555": MOVIE_SRC, "S01E01": {"duration": 1440.0}}
    doc["parts"] = [{"title": "p", "segments": [
        {"src": "M555", "start": 10, "end": 90, "xfade_ms": 400},
        {"src": "S01E01", "start": 0, "end": 60}]}]
    clean = tl.validate(doc)
    assert clean["sources"]["M555"]["edition"] == "extended"
    assert clean["parts"][0]["segments"][0]["xfade_ms"] == 400.0


@pytest.mark.parametrize("src,entry", [
    ("M555", {"kind": "movie", "duration": 100}),                    # no tmdb
    ("M556", {"kind": "movie", "tmdb": 555, "duration": 100}),       # key/tmdb disagree
    ("S01E01", {"kind": "movie", "tmdb": 555, "duration": 100}),     # episode key, movie kind
    ("M555", {"kind": "movie", "tmdb": -1, "duration": 100}),        # bad tmdb
    ("S01E01", {"kind": "documentary", "duration": 100}),            # bad kind
])
def test_bad_movie_sources_rejected(src, entry):
    doc = dict(TWO_PART)
    doc["sources"] = {src: entry}
    doc["parts"] = [{"title": "p", "segments": [{"src": src, "start": 0, "end": 5}]}]
    with pytest.raises(tl.TimelineError):
        tl.validate(doc)


@pytest.mark.parametrize("xfade", [-1, 0, 20_000, "fast"])
def test_bad_xfade_rejected(xfade):
    doc = dict(TWO_PART)
    doc["parts"] = [{"title": "p", "segments": [
        {"src": "S01E01", "start": 0, "end": 5, "xfade_ms": xfade}]}]
    with pytest.raises(tl.TimelineError):
        tl.validate(doc)


def test_a_film_known_by_its_name_has_its_id_on_the_cut_page(client, cfg, tmp_path, monkeypatch):
    """The cut page looks up "Owned" by TMDB id, and a plain folder has none in its name."""
    from fanscut.library import service

    (tmp_path / "films" / "Low Water (2012)").mkdir(parents=True)
    (tmp_path / "films" / "Low Water (2012)" / "Low Water (2012) {edition-Extended}.mkv").write_bytes(b"x")
    monkeypatch.setattr(service, "_tmdb_by_title",
                        lambda title, year: 901 if (title, year) == ("Low Water", 2012) else None)
    client.app_ref.state.core.cfg.library.movies.path = str(tmp_path / "films")
    films = client.get("/api/scenes/films").json()["films"]
    assert [f["tmdb_id"] for f in films if f["title"] == "Low Water"] == [901]
