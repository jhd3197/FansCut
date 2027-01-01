"""The Community picker reads a listing once, then just the chosen film and edition."""

import json

import pytest

from fanscut import community, tvcollection

URL = "https://github.com/somebody/at-sea"
FIRST = "tv/cuts/L1.cut.json"
SONGS = "tv/songs/L1.cut.json"


def film(title, tvdb=111, end=60):
    return {"schema": 2, "kind": "timeline", "id": "somebody/at-sea", "version": "0.1.0",
            "series": {"tvdb_id": tvdb, "title": "Harbor Lights" if tvdb == 111 else "Inland"},
            "title": title, "sources": {"S01E01": {"duration": 1440.0}},
            "parts": [{"title": title, "segments": [{"src": "S01E01", "start": 0, "end": end}]}]}


@pytest.fixture
def shelf(monkeypatch):
    rows = [{"id": f"L{i}", "season": 1 if i <= 50 else 2, "number": i, "title": f"Part {i}",
             "seconds": 60, "tvdb_id": 111 if i <= 50 else 999, "recipe": f"cuts/L{i}.cut.json"}
            for i in range(1, 89)]
    rows[0].update(songs="songs/L1.cut.json", song_seconds=80)
    docs = {
        community.MAIN: {**film("First volume"), "collection": tvcollection.MANIFEST,
                         "extras": ["cuts/small.cut.json"]},
        tvcollection.MANIFEST: {"schema": 1, "title": "At sea", "songs_default": True,
                                "seasons": [{"number": 1, "title": "Spring"},
                                            {"number": 2, "title": "Winter"}], "episodes": rows},
        FIRST: film("Sightings"), SONGS: film("Sightings with songs", end=80),
        "tv/cuts/L88.cut.json": film("Home", 999),
    }
    calls = []

    def read(self, repo, path):
        calls.append(path)
        return json.dumps(docs[path]).encode()

    monkeypatch.setattr(community.GitHub, "newest", read)
    return docs, calls


def look(client, extra=""):
    response = client.get("/api/cuts/look", params={"url": URL, "extra": extra})
    assert response.status_code == 200, response.text
    return response.json()


def test_browsing_does_not_probe_a_show_or_import_the_archive(client, shelf, monkeypatch):
    docs, calls = shelf
    core = client.app_ref.state.core
    monkeypatch.setattr(core, "_timeline_key", lambda _: pytest.fail("looked up a show"))
    view = look(client)
    assert view["title"] == "At sea" and view["repo"] == URL
    assert len(view["collection"]["episodes"]) == 88
    assert view["collection"]["episodes"][0]["songs"] == SONGS
    assert view["collection"]["songs_default"]
    assert calls == [community.MAIN, tvcollection.MANIFEST]
    assert not core.db.query("SELECT * FROM installs")
    assert not core.db.query("SELECT * FROM timelines")


def test_look_and_preview_read_only_the_selected_edition(client, shelf):
    _, calls = shelf
    view = look(client, SONGS)
    assert view["films"][0]["have"] and view["extra_of"] is None
    entry = view["collection_entry"]
    assert (entry["title"], entry["code"], entry["recipe"]) == ("At sea", "S01E01", FIRST)
    for path, seconds in ((SONGS, 80), (FIRST, 60)):
        r = client.get("/api/cuts/preview", params={"url": URL, "extra": path})
        assert r.status_code == 200 and r.json()["total"] == seconds
        assert look(client, path)["runtime"] == seconds
    assert calls == [community.MAIN, tvcollection.MANIFEST, SONGS, FIRST]
    assert not look(client, "tv/cuts/L88.cut.json")["films"][0]["have"]


def test_picker_reads_current_installs_without_caching_them(client, shelf, monkeypatch):
    docs, calls = shelf
    core = client.app_ref.state.core
    monkeypatch.setattr(community.GitHub, "head", lambda *args: ("main", "b" * 40))
    monkeypatch.setattr(community.GitHub, "at", lambda self, repo, sha, path:
                        json.dumps(docs[path]).encode())
    before = look(client)["collection"]["episodes"][0]
    r = client.post("/api/cuts/install", json={"url": URL, "extra": SONGS})
    assert r.status_code == 200, r.text
    after = look(client)["collection"]["episodes"][0]
    assert after["songs_installed"] == look(client, SONGS)["installed"] == r.json()["id"]
    local = client.get(f"/api/cuts/{r.json()['id']}/films").json()
    assert local["collection_entry"]["path"] == SONGS
    assert not after["installed"] and not before["songs_installed"]
    assert len(core.db.query("SELECT * FROM installs")) == 1
    assert calls == [community.MAIN, tvcollection.MANIFEST, SONGS]


@pytest.mark.parametrize("route", ["look", "preview", "preview/still", "preview/clip"])
def test_unlisted_files_are_never_requested(client, shelf, route):
    _, calls = shelf
    for path in ("tv/songs/L88.cut.json", "tv/cuts/not_here.cut.json", "tv/cuts/../L1.cut.json"):
        r = client.get(f"/api/cuts/{route}", params={"url": URL, "extra": path, "src": "S01E01",
                                                       "start": 1, "end": 2, "at": 1})
        assert 400 <= r.status_code < 500
    assert calls == [community.MAIN, tvcollection.MANIFEST]


def test_a_collection_requires_opt_in_and_never_silently_falls_back(client, shelf):
    docs, calls = shelf
    docs[tvcollection.MANIFEST] = {"schema": 2}
    r = client.get("/api/cuts/look", params={"url": URL})
    assert 400 <= r.status_code < 500 and "schema" in r.text
    del docs[community.MAIN]["collection"]
    r = client.get("/api/cuts/look", params={"url": URL + "-other", "extra": FIRST})
    assert 400 <= r.status_code < 500 and "TV edition" in r.text
    assert calls == [community.MAIN, tvcollection.MANIFEST, community.MAIN]
