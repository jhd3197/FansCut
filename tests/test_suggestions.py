"""First-run suggestions: community recipes, Plex collections, canon cuts, install."""

import json
from types import SimpleNamespace

import pytest
import responses
from marcarr.common.errors import FFmpegError

from fanscut import suggest
from tests.conftest import PLEX, SERIES
from tests.test_api import E, matched  # noqa: F401  (fixture)

HOBBIT = [
    ("An Unexpected Journey", 2012, 49051),
    ("The Desolation of Smaug", 2013, 57158),
    ("The Battle of the Five Armies", 2014, 122917),
]

TOOK_RECIPE = {
    "schema": 2, "kind": "timeline", "title": "The Hobbit — There and Back Again (Took cut)",
    "series": {"title": "The Hobbit"},
    "sources": {f"M{tmdb}": {"kind": "movie", "tmdb": tmdb, "edition": "extended",
                             "duration": 7000.0} for _t, _y, tmdb in HOBBIT},
    "parts": [{"title": "There and Back Again", "segments": [
        {"src": f"M{tmdb}", "start": 300.0, "end": 6800.0} for _t, _y, tmdb in HOBBIT]}],
    "credits": {"author": "test"},
}


def plex_movie(i, title, year, tmdb, collection=None):
    m = {"ratingKey": str(100 + i), "title": f"{title} (Extended Edition)" if collection else title,
         "year": year, "Guid": [{"id": f"tmdb://{tmdb}"}],
         "Media": [{"duration": 6_000_000, "Part": [{"file": f"/movies/hobbit{i}.mkv"}]}]}
    if collection:
        m["Collection"] = [{"tag": collection}]
    return m


@pytest.fixture
def took_library(app_cfg, tmp_path):
    """Plex with the three extended Hobbit films in a 'The Hobbit Collection'."""
    app_cfg.library.plex.url = PLEX
    app_cfg.library.plex.token = "token"
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        rsps.add(responses.GET, f"{PLEX}/", json={"MediaContainer": {"machineIdentifier": "abc"}})
        rsps.add(responses.GET, f"{PLEX}/library/sections",
                 json={"MediaContainer": {"Directory": [
                     {"key": "2", "type": "movie", "title": "Movies"}]}})
        rsps.add(responses.GET, f"{PLEX}/library/sections/2/all",
                 json={"MediaContainer": {"Metadata": [
                     plex_movie(i, t, y, tmdb, "The Hobbit Collection")
                     for i, (t, y, tmdb) in enumerate(HOBBIT)]}})
        rdir = tmp_path / "data" / "recipes"
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "took.json").write_text(json.dumps(TOOK_RECIPE))
        yield rsps


def test_took_case_recipe_is_ready(client, took_library):
    """The reference case: the Took recipe on a library with the three extended films."""
    sugg = client.get("/api/suggestions").json()["suggestions"]
    took = next(s for s in sugg if s["id"] == "recipe:took.json")
    assert took["status"] == "ready", took["missing"]
    assert took["kind"] == "recipe" and took["detail"]["segments"] == 3


def test_collection_templates_appear(client, took_library):
    sugg = client.get("/api/suggestions").json()["suggestions"]
    merge = next(s for s in sugg if s["kind"] == "collection_merge")
    assert merge["status"] == "ready" and merge["title"].endswith(", as one movie")
    assert "2012" in str(merge["detail"]["years"])
    # the story runs in the order they came out: a playlist would be the same thing again
    assert not [s for s in sugg if s["kind"] == "watch_order"]


def test_a_story_told_in_another_order_gets_a_playlist_too(client, took_library, monkeypatch):
    first, second, third = (tmdb for _, _, tmdb in HOBBIT)
    monkeypatch.setattr(suggest, "STORY_ORDERS", ((7, 8), (third, first, second)))
    sugg = client.get("/api/suggestions").json()["suggestions"]
    merge, order = (next(s for s in sugg if s["kind"] == kind)
                    for kind in ("collection_merge", "watch_order"))
    assert merge["tmdb_ids"] == [first, second, third]
    assert order["tmdb_ids"] == [third, first, second] and order["tagline"] == "in story order"
    rsps = took_library
    rsps.add(responses.POST, f"{PLEX}/playlists",
             json={"MediaContainer": {"Metadata": [{"ratingKey": "777"}]}})
    rsps.add(responses.PUT, f"{PLEX}/playlists/777/items", json={})
    assert client.post(f"/api/suggestions/{order['id']}/install").json()["action"] == "playlist"
    from urllib.parse import unquote
    sent = [unquote(c.request.url) for c in rsps.calls if c.request.method in ("POST", "PUT")]
    assert ["library/metadata/10" + n in url for n, url in zip("201", sent, strict=True)] == [True] * 3


def test_the_story_order_must_be_known_for_every_film(monkeypatch):
    monkeypatch.setattr(suggest, "STORY_ORDERS", ((3, 1, 2),))
    one, two, three, other = (SimpleNamespace(tmdb_id=n) for n in (1, 2, 3, None))
    assert suggest.in_story_order([one, two, three]) == [three, one, two]
    assert suggest.in_story_order([one, three]) == [three, one]
    assert suggest.in_story_order([one, two]) is None  # the same order
    assert suggest.in_story_order([one, two, three, other]) is None
    assert suggest.in_story_order([]) is None


def test_no_film_is_in_two_story_orders():
    ids = [n for told in suggest.STORY_ORDERS for n in told]
    assert len(ids) == len(set(ids))


def test_suggestions_name_the_library_items_they_use(client, took_library):
    """Movie and Show pages filter /suggestions by these keys."""
    movie_keys = {m["key"] for m in client.get("/api/library/movies").json()["movies"]}
    sugg = client.get("/api/suggestions").json()["suggestions"]
    took = next(s for s in sugg if s["id"] == "recipe:took.json")
    merge = next(s for s in sugg if s["kind"] == "collection_merge")
    assert len(took["keys"]) == 3 and set(took["keys"]) <= movie_keys
    assert set(merge["keys"]) == set(took["keys"])


def test_one_broken_film_does_not_hide_the_rest(client, took_library, monkeypatch):
    core = client.app.state.core
    core.cfg.render.language = "eng"
    broken = next(m for m in core.library.list_movies()[0] if m.file).file
    real = core.prober

    def prober(path):
        if str(path) == str(broken):
            raise FFmpegError("Invalid data found when processing input")
        return real(path)

    monkeypatch.setattr(core, "prober", prober)
    r = client.get("/api/suggestions")
    assert r.status_code == 200 and len(r.json()["suggestions"]) >= 2
    assert core.virtual.length(broken) is None


def test_missing_edition_is_named(client, took_library, tmp_path):
    doc = json.loads(json.dumps(TOOK_RECIPE))  # deep copy: the fixture is shared
    doc["sources"] = {"M49051": {"kind": "movie", "tmdb": 49051, "edition": "extended",
                                 "duration": 7000.0},
                      "M99999": {"kind": "movie", "tmdb": 99999, "edition": "extended",
                                 "duration": 7000.0}}
    doc["parts"][0]["segments"] = [{"src": "M49051", "start": 1, "end": 100},
                                   {"src": "M99999", "start": 1, "end": 100}]
    (tmp_path / "data" / "recipes" / "partial.json").write_text(json.dumps(doc))
    sugg = client.get("/api/suggestions").json()["suggestions"]
    s = next(x for x in sugg if x["id"] == "recipe:partial.json")
    assert s["status"] == "partly"
    assert s["missing"] == [{"src": "M99999",
                             "reason": "movie 99999 (extended) not in the library"}]


def test_missing_audio_language_is_named(client, took_library, app_cfg, monkeypatch):
    app_cfg.render.language = "jpn"
    core = client.app_ref.state.core
    core.prober = lambda _f: {"duration": 6000.0, "audio_tracks": [
        {"codec": "aac", "sample_rate": 48000, "channels": 2, "language": "eng"}]}
    sugg = client.get("/api/suggestions").json()["suggestions"]
    took = next(s for s in sugg if s["id"] == "recipe:took.json")
    assert took["status"] == "partly"
    assert took["missing"][0]["reason"] == "no 'jpn' audio track"


def test_canon_cut_suggestion(matched):  # noqa: F811  (matched = series matched to MAL)
    sugg = matched.get("/api/suggestions").json()["suggestions"]
    canon = next((s for s in sugg if s["kind"] == "canon_cut"), None)
    assert canon is not None and canon["detail"]["series_key"] == SERIES
    assert canon["detail"]["filler_episodes"] >= 1
    assert canon["keys"] == [SERIES]


def test_install_canon_queues_render(matched):  # noqa: F811
    r = matched.post(f"/api/suggestions/canon:{SERIES}/install").json()
    assert r["action"] == "render"
    job = matched.get(f"/api/jobs/{r['jobs'][0]}").json()
    assert job["kind"] == "render" and job["payload"]["options"] == {"preset": "canon_only"}


def test_install_recipe_queues_sync_then_render(client, took_library):
    r = client.post("/api/suggestions/recipe:took.json/install").json()
    assert r["action"] == "render"
    jobs = [client.get(f"/api/jobs/{j}").json() for j in r["jobs"]]
    assert [j["kind"] for j in jobs] == ["timeline_sync", "timeline_render"]
    tl = client.get(f"/api/timelines/{r['timeline']}").json()
    assert tl["doc"]["title"].startswith("The Hobbit")


def test_install_merge_builds_trilogy_doc(client, took_library):
    r = client.post("/api/suggestions/merge:The Hobbit Collection/install").json()
    doc = client.get(f"/api/timelines/{r['timeline']}").json()["doc"]
    assert len(doc["parts"]) == 1 and len(doc["parts"][0]["segments"]) == 3
    assert all(s["kind"] == "movie" for s in doc["sources"].values())
    jobs = [client.get(f"/api/jobs/{j}").json() for j in r["jobs"]]
    assert [j["kind"] for j in jobs] == ["timeline_sync", "timeline_render"]


def test_install_watch_order_makes_playlist_no_render(client, took_library):
    rsps = took_library
    rsps.add(responses.POST, f"{PLEX}/playlists",
             json={"MediaContainer": {"Metadata": [{"ratingKey": "777"}]}})
    rsps.add(responses.PUT, f"{PLEX}/playlists/777/items", json={})
    r = client.post("/api/suggestions/order:The Hobbit Collection/install").json()
    assert r == {"action": "playlist", "playlist_id": "777"}
    posts = [c for c in rsps.calls if c.request.method in ("POST", "PUT")]
    assert len(posts) == 3  # create with item 1, add items 2 and 3
    from urllib.parse import unquote
    assert "library/metadata/100" in unquote(posts[0].request.url)
    assert client.get("/api/jobs").json()["jobs"] == []  # nothing rendered

    # My cuts lists it (the Playlists filter), with a link into Plex
    cuts = client.get("/api/cuts").json()["cuts"]
    pl = next(c for c in cuts if c["kind"] == "playlist")
    assert pl["playlist_id"] == "777" and len(pl["films"]) == 3
    url = client.get("/api/playlists/777/plex").json()["url"]
    assert url == f"{PLEX}/web/index.html#!/server/abc/playlist?key=%2Fplaylists%2F777"
    assert client.get("/api/playlists/999/plex").status_code == 404


def test_movie_play_links_into_plex(client, took_library):
    key = client.get("/api/library/movies").json()["movies"][0]["key"]
    url = client.get(f"/api/movies/{key}/plex").json()["url"]
    assert url.startswith(f"{PLEX}/web/index.html#!/server/abc/details?key=")
    assert url.endswith("%2Flibrary%2Fmetadata%2F100")


def test_cut_opens_in_plex_once_scanned(client, took_library):
    tid = client.post("/api/series/movie:49051/timelines", json=TOOK_RECIPE).json()["id"]
    # Plex's title filter also returns near misses (the Hobbit films): not the cut
    assert client.get(f"/api/cuts/{tid}/plex").status_code == 404  # not scanned yet
    core = client.app_ref.state.core
    from fanscut.timeline import render as tl_render

    doc = TOOK_RECIPE
    show = tl_render.show_name(core._timeline_series_title("movie:49051", doc), doc["title"])
    took_library.replace(responses.GET, f"{PLEX}/library/sections/2/all", json={
        "MediaContainer": {"Metadata": [{"ratingKey": "4242", "title": show}]}})
    url = client.get(f"/api/cuts/{tid}/plex").json()["url"]
    assert url.endswith("%2Flibrary%2Fmetadata%2F4242")
    assert core.db.one("SELECT rating_key FROM plex_items WHERE ref = ?", (tid,))[0] == "4242"


def test_genre_and_season_helpers():
    from fanscut import suggest

    assert suggest.rank_genres([["Adventure", "Fantasy"], ["Fantasy", "Action"], ["Fantasy"]]) \
        == ["Fantasy", "Adventure"]
    assert suggest.rank_genres([]) == []
    assert suggest.season_of(["Home Alone", "The Santa Clause 2"]) == "christmas"
    assert suggest.season_of(["Hocus Pocus"]) == "halloween"
    assert suggest.season_of(["The Hobbit"]) is None
    assert suggest.season_of(["The Hobbit"], "halloween") == "halloween"
    assert suggest.season_of(["Santana"]) is None  # whole words only
    beauty = ["Beauty and the Beast", "Beauty and the Beast: The Enchanted Christmas",
              "Belle's Magical World"]
    assert suggest.season_for("Beauty and the Beast", beauty) is None  # one sequel is not enough
    assert suggest.season_for("The Santa Clause", ["The Santa Clause", "The Santa Clause 2"])         == "christmas"
    assert suggest.season_for("Alien", ["Alien"], "halloween") == "halloween"


def test_suggestions_carry_genres_from_the_library(client, took_library):
    films = [plex_movie(i, t, y, tmdb, "The Hobbit Collection") for i, (t, y, tmdb) in enumerate(HOBBIT)]
    for f in films:
        f["Genre"] = [{"tag": "Adventure"}, {"tag": "Fantasy"}]
    films[0]["Genre"] = [{"tag": "Fantasy"}, {"tag": "Adventure"}]
    took_library.replace(responses.GET, f"{PLEX}/library/sections/2/all",
                         json={"MediaContainer": {"Metadata": films}})
    client.app_ref.state.core.library.refresh()
    sugg = client.get("/api/suggestions").json()["suggestions"]
    merge = next(s for s in sugg if s["kind"] == "collection_merge")
    assert merge["genres"] == ["Adventure", "Fantasy"] and merge["season"] is None


def test_library_reads_genres_from_every_source():
    from fanscut.library.service import Library

    lib = Library.__new__(Library)
    lib._map = lambda p: p
    assert lib._radarr_movie({"id": 1, "title": "x", "genres": ["Fantasy", 3]}).genres == ["Fantasy"]
    assert lib._plex_movie({"ratingKey": "1", "title": "x", "Genre": [{"tag": "Comedy"}]}).genres == ["Comedy"]
    assert Library._sonarr_series({"id": 1, "title": "x", "genres": ["Anime"]}).genres == ["Anime"]
    assert Library._plex_series({"ratingKey": "2", "title": "x", "Genre": [{"tag": "Drama"}]}).genres == ["Drama"]
