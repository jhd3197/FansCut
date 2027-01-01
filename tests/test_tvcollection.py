"""TV collections opt in at the repo root. Each edition installs and updates on its own."""

from __future__ import annotations

import json

import pytest
import responses

from fanscut import community, tvcollection
from fanscut.timeline import recipe

REPO = community.Repo("somebody", "harbor-cut")
API = f"https://api.github.com/repos/{REPO.slug}"
RAW = f"https://raw.githubusercontent.com/{REPO.slug}"
FIRST, NEXT = "a" * 40, "b" * 40
STANDARD, SONGS = "tv/cuts/H01.cut.json", "tv/songs/H01.cut.json"
ROW = {"id": "H01", "number": 1, "season": 1, "code": "S01E01", "title": "Fog",
       "tvdb_id": 111, "recipe": "cuts/H01.cut.json", "poster": "art/H01.jpg",
       "main": 1, "full": 1, "seconds": 87.5, "songs": "songs/H01.cut.json", "song_seconds": 95}
LISTING = {"schema": 1, "title": "Harbor Cut", "poster": "art/title.png", "songs_default": True,
           "seasons": [{"number": 1, "title": "Winter", "poster": "art/first.webp"}],
           "episodes": [ROW]}
FILM = {"schema": 2, "kind": "timeline", "title": "Fog", "series": {"title": "Harbor Lights", "tvdb_id": 111},
        "sources": {"S01E01": {"duration": 100}}, "parts": [{"title": "Fog", "segments": [
            {"src": "S01E01", "start": 0, "end": 87.5}]}]}
MAIN = {**FILM, "title": "The old cut", "collection": "tv/episodes.json"}


def _read(**fields):
    return tvcollection.read(json.dumps({**LISTING, **fields}).encode(), REPO)


def test_picker_only_includes_declared_fields_and_repo_paths():
    doc = _read(episodes=[{**ROW, "installed": "claimed", "unsafe": "x"}])
    assert doc["songs_default"] and doc["poster"] == f"{RAW}/HEAD/tv/art/title.png"
    assert doc["seasons"][0]["poster"] == f"{RAW}/HEAD/tv/art/first.webp"
    row = tvcollection.entry(doc, STANDARD)
    assert row == tvcollection.entry(doc, SONGS)
    assert row["poster"] == f"{RAW}/HEAD/tv/art/H01.jpg"
    assert "installed" not in row and "unsafe" not in row
    bare = {k: v for k, v in ROW.items() if k not in ("songs", "song_seconds")}
    with pytest.raises(community.CommunityError, match="not listed"):
        tvcollection.entry(_read(episodes=[bare]), SONGS)


@pytest.mark.parametrize("change", [
    {"schema": True}, {"songs_default": 1}, {"poster": "https://other.test/art.jpg"},
    {"background": "art/../a.jpg"}, {"title": "bad\nname"}, {"title": "x" * 201},
    {"seasons": []}, {"seasons": LISTING["seasons"] * 2}, {"episodes": []},
    {"episodes": [None]}, {"episodes": [ROW] * (tvcollection.MAX_EPISODES + 1)},
    {"episodes": [ROW, {**ROW, "number": 2, "code": "S01E02"}]},
    {"episodes": [ROW, {**ROW, "id": "H02"}]},
])
def test_reject_bad_collections(change):
    with pytest.raises(community.CommunityError):
        _read(**change)


@pytest.mark.parametrize("change", [
    {"id": "../a"}, {"recipe": "/cuts/H01.cut.json"}, {"recipe": "songs/H01.cut.json"},
    {"songs": "songs/H01.cut.json?ref=other"}, {"songs": "songs/../other.cut.json"},
    {"season": 0}, {"code": "S01E02"}, {"number": True}, {"tvdb_id": -1}, {"seconds": 0},
    {"seconds": float("inf")}, {"song_seconds": float("nan")}, {"main": "1"}, {"full": -1},
])
def test_reject_bad_episode(change):
    with pytest.raises(community.CommunityError):
        _read(episodes=[{**ROW, **change}])


def test_exact_opt_in_and_distinct_extra_paths():
    assert recipe.validate(MAIN)["collection"] == tvcollection.MANIFEST
    for value in ("https://other.test/tv/episodes.json", "../episodes.json", [], None, True):
        with pytest.raises(recipe.TimelineError, match="collection"):
            recipe.validate({**FILM, "collection": value})
    with pytest.raises(recipe.TimelineError, match="extras"):
        recipe.validate({**FILM, "extras": [STANDARD]})
    with pytest.raises(community.CommunityError, match="not listed"):
        community.read_cut(json.dumps(FILM).encode(), REPO, STANDARD, lambda d: d)


@pytest.mark.parametrize("change", [
    {"series": {"title": "Other", "tvdb_id": 222}}, {"type": "short"},
    {"parts": []}, {"parts": FILM["parts"] * 2}, {"parts": [{"title": "Draft", "segments": []}]},
    {"sources": {**FILM["sources"], "ONE": {"kind": "movie", "tmdb": 101}}},
])
def test_selected_recipe_must_match_the_listing(change):
    with pytest.raises(community.CommunityError):
        community.read_cut(json.dumps({**FILM, **change}).encode(), REPO, STANDARD,
                           lambda d: d, collection=_read())


def _mock_repo(rsps, sha, main=MAIN):
    rsps.add(responses.GET, API, json={"default_branch": "dev"})
    rsps.add(responses.GET, f"{API}/branches/dev", json={"commit": {"sha": sha}})
    rsps.add(responses.GET, f"{RAW}/{sha}/fanscut.json", json=main)
    rsps.add(responses.GET, f"{RAW}/{sha}/tv/episodes.json", json=LISTING)


def test_install_requires_opt_in_and_pinned_listing_before_downloading_selected_file(client, sonarr_mock):
    core = client.app_ref.state.core
    _mock_repo(sonarr_mock, FIRST, FILM)
    with pytest.raises(community.CommunityError, match="no TV collection"):
        core.install_cut(REPO.url, extra=STANDARD)
    _mock_repo(sonarr_mock, NEXT)
    with pytest.raises(community.CommunityError, match="not listed"):
        core.install_cut(REPO.url, extra="tv/cuts/OTHER.cut.json")
    assert not any(".cut.json" in c.request.url for c in sonarr_mock.calls)
    assert not core.db.query("SELECT * FROM timelines")


def test_standalone_editions_pin_once_and_update_independently(client, sonarr_mock):
    core = client.app_ref.state.core
    _mock_repo(sonarr_mock, FIRST)
    sonarr_mock.add(responses.GET, f"{RAW}/{FIRST}/{STANDARD}",
                    json={**MAIN, "id": REPO.slug, "extra_of": "user/other", "extras": ["cuts/song.cut.json"]})
    sonarr_mock.add(responses.GET, f"{RAW}/{FIRST}/{SONGS}", json={**FILM, "title": "With songs"})
    sonarr_mock.add(responses.GET, f"{RAW}/{FIRST}/tv/art/H01.jpg", body=b"\xff\xd8jpeg", content_type="image/jpeg")
    standard = core.install_cut(REPO.url, extra=STANDARD)["id"]
    assert core.main_cut(REPO.slug)[0] is None
    assert core.posters.own(standard).is_file()
    songs = core.install_cut(REPO.url, extra=SONGS)["id"]
    assert standard != songs
    assert sum(c.request.url.endswith("/branches/dev") for c in sonarr_mock.calls) == 1
    assert sum(c.request.url.endswith("/tv/episodes.json") for c in sonarr_mock.calls) == 1
    doc = core.get_timeline(standard)["doc"]
    assert not {"extra_of", "extras", "collection"}.intersection(doc)
    assert doc["poster"] == f"{RAW}/HEAD/tv/art/H01.jpg"

    sonarr_mock.add(responses.GET, f"{API}/contents/fanscut.json?ref={FIRST}", json=MAIN)
    archive = core.install_cut(REPO.url)["id"]
    assert core.extras_of(archive) == []
    _mock_repo(sonarr_mock, NEXT)
    sonarr_mock.add(responses.GET, f"{API}/contents/fanscut.json?ref={NEXT}", json=MAIN)
    before = len(sonarr_mock.calls)
    updates = client.get("/api/cuts/updates").json()["installs"]
    assert {u["id"] for u in updates if u["update"]} == {archive, standard, songs}
    assert sum(c.request.url.endswith("/branches/dev") for c in sonarr_mock.calls[before:]) == 1
    core.update_cut(archive)
    assert not any("/tv/" in c.request.url for c in sonarr_mock.calls[before:])

    sonarr_mock.add(responses.GET, f"{RAW}/{NEXT}/{STANDARD}", json={**FILM, "title": "Revised"})
    result = client.post(f"/api/cuts/{standard}/update").json()
    assert result["id"] == standard and result["title"] == "Revised"
    assert {r["timeline_id"]: r["sha"] for r in core.db.query("SELECT * FROM installs")} == {
        archive: NEXT, standard: NEXT, songs: FIRST}

    # A repo change elsewhere should not queue a multi-hour build of the same film.
    core.db.execute("UPDATE timelines SET auto_rebuild = 1 WHERE id = ?", (songs,))
    sonarr_mock.add(responses.GET, f"{RAW}/{NEXT}/{SONGS}", json={**FILM, "title": "With songs"})
    result = client.post(f"/api/cuts/{songs}/update").json()
    assert result["sha"] == NEXT and not result["changed"] and not result["rebuild"]


def test_update_cannot_switch_series_under_an_existing_timeline(client, sonarr_mock):
    core = client.app_ref.state.core
    _mock_repo(sonarr_mock, FIRST)
    sonarr_mock.add(responses.GET, f"{RAW}/{FIRST}/{STANDARD}", json=FILM)
    tid = core.install_cut(REPO.url, extra=STANDARD)["id"]
    _mock_repo(sonarr_mock, NEXT)
    sonarr_mock.replace(responses.GET, f"{RAW}/{NEXT}/tv/episodes.json",
                        json={**LISTING, "episodes": [{**ROW, "tvdb_id": 222}]})
    sonarr_mock.add(responses.GET, f"{RAW}/{NEXT}/{STANDARD}",
                    json={**FILM, "series": {"title": "Far Inland", "tvdb_id": 222}})
    with pytest.raises(community.CommunityError, match="another series"):
        core.update_cut(tid)
    assert core.get_timeline(tid)["doc"]["series"]["tvdb_id"] == 111
    assert core.db.one("SELECT sha FROM installs WHERE timeline_id = ?", (tid,))["sha"] == FIRST


def test_adding_the_picker_and_updating_other_films_do_not_rebuild_the_archive(client, sonarr_mock, monkeypatch):
    core = client.app_ref.state.core
    extra = "cuts/second.cut.json"
    original = {**FILM, "extras": [extra]}
    archive = {**original, "collection": tvcollection.MANIFEST}
    companion = {**FILM, "title": "Fog II"}
    queued = []
    monkeypatch.setattr(core, "submit_timeline_sync", lambda tid: queued.append(tid) or {"id": "sync"})
    monkeypatch.setattr(core, "submit_timeline_render", lambda tid, require_sync: {"id": "render"})

    def publish(sha, main, second):
        sonarr_mock.add(responses.GET, f"{API}/branches/dev", json={"commit": {"sha": sha}})
        sonarr_mock.add(responses.GET, f"{API}/contents/fanscut.json?ref={sha}", json=main)
        sonarr_mock.add(responses.GET, f"{API}/contents/{extra}?ref={sha}", json=second)

    publish(FIRST, original, companion)
    root = core.install_cut(REPO.url, "dev")["id"]
    other = core.install_cut(REPO.url, "dev", extra)["id"]
    core.db.execute("UPDATE timelines SET auto_rebuild = 1")
    for sha in (NEXT, "c" * 40):
        publish(sha, archive, companion)
        result = core.update_cut(root)
        assert not result["changed"] and not result["rebuild"] and not queued
        assert core.get_timeline(root)["doc"]["collection"] == tvcollection.MANIFEST
        assert {r["sha"] for r in core.db.query("SELECT * FROM installs")} == {sha}
    assert not any(c.request.url.startswith(RAW) for c in sonarr_mock.calls)

    revised = [{"title": "Fog", "segments": [{"src": "S01E01", "start": 4, "end": 87.5}]}]
    publish("d" * 40, {**archive, "parts": revised}, {**companion, "parts": revised})
    assert core.update_cut(root)["rebuild"] == ["sync", "render"]
    assert queued == [root, other]


@pytest.mark.parametrize("is_archive", [True, False])
def test_unchanged_extra_installed_alone_keeps_legacy_behavior_outside_collections(client, sonarr_mock, is_archive):
    core = client.app_ref.state.core
    extra = "cuts/second.cut.json"
    for sha in (FIRST, NEXT):
        sonarr_mock.add(responses.GET, f"{API}/branches/dev", json={"commit": {"sha": sha}})
        sonarr_mock.add(responses.GET, f"{API}/contents/{extra}?ref={sha}", json=FILM)
    sonarr_mock.add(responses.GET, f"{RAW}/{NEXT}/fanscut.json", json=MAIN if is_archive else FILM)
    tid = core.install_cut(REPO.url, "dev", extra)["id"]
    core.db.execute("UPDATE timelines SET auto_rebuild = 1 WHERE id = ?", (tid,))
    result = core.update_cut(tid)
    assert bool(result["rebuild"]) is not is_archive
    assert result["sha"] == NEXT
