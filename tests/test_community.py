"""Community catalogue: index validation, availability, install by repo URL, updates."""

from __future__ import annotations

import json
import threading

import pytest
import responses
from marcarr.common.errors import AppError
from marcarr.common.jobs import JobContext

from fanscut import community
from fanscut.catalogues import tvmaze
from fanscut.core import Core
from fanscut.models import Segment

SHA1 = "a" * 40
SHA2 = "b" * 40
API = "https://api.github.com/repos/somebody/both-tides"
INDEX = "https://raw.githubusercontent.com/jhd3197/fanscut-community/main/index.json"
STARS = "https://raw.githubusercontent.com/jhd3197/fanscut-community/stars/stars.json"

TIDES = {"schema": 2, "kind": "timeline", "id": "somebody/both-tides", "version": "0.1.0",
        "title": "Both Tides", "category": "Fantasy", "tagline": "Two films as one",
        "series": {"title": "Both Tides"}, "poster": "https://example.org/tides.jpg",
        "sources": {"AUJ": {"kind": "movie", "tmdb": 555, "title": "Tide Pool"}},
        "parts": [{"title": "Both Tides", "segments": [{"src": "AUJ", "start": 1.0, "end": 9.0}]}],
        "credits": {"author": "somebody", "license": "CC-BY-4.0"}}

ENTRY = {"name": "Both Tides", "repo": "https://github.com/somebody/both-tides", "kind": "merge",
         "category": "Fantasy", "tagline": "Two films as one",
         "sources": [{"tmdb": 555, "title": "Tide Pool"},
                     {"tmdb": 120, "title": "Tide Pool Two", "optional": True}],
         "variants": ["Book cut", "Long cut"]}


def test_parse_repo():
    assert community.parse_repo("https://github.com/somebody/both-tides.git").slug == "somebody/both-tides"
    for bad in ("http://github.com/a/b", "https://gitlab.com/a/b", "https://github.com/a",
                "https://github.com/a/b/../c", "file:///etc/passwd"):
        with pytest.raises(community.CommunityError):
            community.parse_repo(bad)


def test_index_drops_bad_entries_only():
    entries = community.validate_index({"schema": 1, "cuts": [
        ENTRY, {"name": "x", "repo": "https://evil.example/x"},
        {**ENTRY, "poster": "http://insecure/x.jpg"}]})
    assert [e["name"] for e in entries] == ["Both Tides"]
    with pytest.raises(community.CommunityError):
        community.validate_index({"cuts": []})


def test_availability_names_missing_and_optional():
    e = community.validate_index({"schema": 1, "cuts": [ENTRY]})[0]
    assert community.availability(e, {555}, set())[0] == "ready"
    status, missing = community.availability(e, set(), set())
    assert status == "missing" and missing[0]["src"] == "Tide Pool"
    assert "optional" in missing[1]["reason"]


@pytest.fixture
def app_cfg(app_cfg):
    app_cfg.community.index_url = INDEX
    return app_cfg


def _core(client) -> Core:
    return client.app_ref.state.core


def _mock_repo(rsps, sha=SHA1, doc=TIDES):
    rsps.add(responses.GET, API, json={"default_branch": "dev"})
    rsps.add(responses.GET, f"{API}/branches/dev", json={"commit": {"sha": sha}})
    rsps.add(responses.GET, f"{API}/contents/fanscut.json?ref={sha}", body=json.dumps(doc))
    rsps.add(responses.GET, "https://example.org/tides.jpg", body=b"\xff\xd8jpeg",
             content_type="image/jpeg")


def test_install_records_sha_poster_and_updates(client, sonarr_mock, tmp_path):
    core = _core(client)
    _mock_repo(sonarr_mock)
    r = client.post("/api/cuts/install", json={"url": "https://github.com/somebody/both-tides"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["sha"] == SHA1 and out["ref"] == "dev" and out["poster"]
    tl = client.get(f"/api/timelines/{out['id']}").json()
    assert tl["doc"]["sources"]["AUJ"]["note"] == "Tide Pool"
    row = core.db.one("SELECT * FROM installs WHERE timeline_id = ?", (out["id"],))
    assert row["repo"] == "somebody/both-tides" and row["poster"].endswith(".jpg")

    # same SHA: nothing changes
    sonarr_mock.add(responses.GET, f"{API}/branches/dev", json={"commit": {"sha": SHA1}})
    ups = client.get("/api/cuts/updates").json()["installs"]
    assert ups[0]["update"] is False

    # the repo moved on: update pulls the new recipe into the same timeline
    new = {**TIDES, "title": "Both Tides (v2)",
           "parts": [{"title": "Both Tides", "segments": [{"src": "AUJ", "start": 2.0, "end": 9.0}]}]}
    sonarr_mock.add(responses.GET, f"{API}/branches/dev", json={"commit": {"sha": SHA2}})
    sonarr_mock.add(responses.GET, f"{API}/contents/fanscut.json?ref={SHA2}",
                    body=json.dumps(new))
    ups = client.get("/api/cuts/updates").json()["installs"]
    assert ups[0]["update"] is True
    assert ups[0]["summary"] == "1 film re-timed, renamed to “Both Tides (v2)”"
    up = client.post(f"/api/cuts/{out['id']}/update").json()
    assert up["id"] == out["id"] and up["changed"] and up["sha"] == SHA2
    assert up["summary"].startswith("1 film re-timed")
    assert up["rebuild"] == []  # not asked for

    # with "rebuild when the recipe changes" on, an update queues sync then render
    assert client.put(f"/api/timelines/{out['id']}/options",
                      json={"auto_rebuild": True}).json() == {"auto_rebuild": True}
    newer = {**new, "parts": [{"title": "Both Tides", "segments": [
        {"src": "AUJ", "start": 3.0, "end": 9.0}]}]}
    sha3 = "c" * 40
    sonarr_mock.add(responses.GET, f"{API}/branches/dev", json={"commit": {"sha": sha3}})
    sonarr_mock.add(responses.GET, f"{API}/contents/fanscut.json?ref={sha3}",
                    body=json.dumps(newer))
    up2 = client.post(f"/api/cuts/{out['id']}/update").json()
    kinds = [client.get(f"/api/jobs/{j}").json()["kind"] for j in up2["rebuild"]]
    assert kinds == ["timeline_sync", "timeline_render"]
    assert client.put("/api/timelines/nope/options", json={"auto_rebuild": True}).status_code == 404
    assert client.get(f"/api/timelines/{out['id']}").json()["title"] == "Both Tides (v2)"


def test_a_tag_is_no_branch_and_still_installs(client, sonarr_mock):
    sonarr_mock.add(responses.GET, f"{API}/branches/v1", status=404)
    sonarr_mock.add(responses.GET, f"{API}/commits/v1", json={"sha": SHA2})
    sonarr_mock.add(responses.GET, f"{API}/contents/fanscut.json?ref={SHA2}",
                    body=json.dumps({k: v for k, v in TIDES.items() if k != "poster"}))
    r = client.post("/api/cuts/install",
                    json={"url": "https://github.com/somebody/both-tides", "ref": "v1"})
    assert r.status_code == 200 and r.json()["sha"] == SHA2


def test_a_busy_github_says_to_wait(client, sonarr_mock):
    sonarr_mock.add(responses.GET, API, status=429)
    r = client.post("/api/cuts/make", json={"url": "https://github.com/somebody/both-tides"})
    assert r.status_code == 502 and "try again" in r.json()["detail"]
    assert client.get("/api/cuts").json()["cuts"] == []


def test_a_look_says_what_it_takes_and_adds_nothing(client, sonarr_mock):
    raw = "https://raw.githubusercontent.com/somebody/both-tides/HEAD/fanscut.json"
    doc = {**TIDES, "sources": {"AUJ": {**TIDES["sources"]["AUJ"], "duration": 100.0}}}
    sonarr_mock.add(responses.GET, raw, body=json.dumps(doc))
    for _ in range(2):  # the second one is not asked again
        out = client.get("/api/cuts/look", params={"url": "https://github.com/somebody/both-tides"}).json()
    assert len([c for c in sonarr_mock.calls if c.request.url == raw]) == 1
    assert out["title"] == "Both Tides" and out["by"] == "somebody" and out["installed"] is None
    film = out["films"][0]
    assert (film["kept"], film["length"], film["bands"]) == (8, 100, [[10.0, 90.0, 0.0]])
    assert client.get("/api/cuts").json()["cuts"] == []


def test_a_look_names_the_films_that_are_not_here(client, sonarr_mock):
    """A cut's file may only have their numbers. FansCut knows some, the list names others."""
    from fanscut.library.known import KNOWN_MOVIES

    k = KNOWN_MOVIES[0]
    ids = {"ONE": k["tmdb"], "TWO": 902, "THREE": 903}
    doc = {**TIDES, "sources": {s: {"kind": "movie", "tmdb": n} for s, n in ids.items()},
           "parts": [{"title": "Both Tides", "segments": [
               {"src": s, "start": 1.0, "end": 9.0} for s in ids]}]}
    sonarr_mock.add(responses.GET, INDEX, json={"schema": 1, "cuts": [
        {**ENTRY, "sources": [{"tmdb": 902, "title": "Harbor Lights"}]}]})
    sonarr_mock.add(responses.GET, "https://raw.githubusercontent.com/somebody/both-tides/HEAD/"
                    "fanscut.json", body=json.dumps(doc))
    out = client.get("/api/cuts/look", params={"url": "https://github.com/somebody/both-tides"}).json()
    assert [f["title"] for f in out["films"]] == [k["title"], "Harbor Lights", "THREE"]


def test_a_look_finds_the_episodes_of_a_show(client, sonarr_mock):
    """Episodes are found by their show, and a cut that isn't added yet has to look it up."""
    def look(repo, series):
        doc = {**TIDES, "id": f"somebody/{repo}", "series": {"title": series}, "sources": {
            "S01E01": {"duration": 1440.0}, "S01E02": {"duration": 1440.0}},
            "parts": [{"title": "One", "segments": [
                {"src": "S01E01", "start": 0.0, "end": 60.0},
                {"src": "S01E02", "start": 60.0, "end": 90.0}]}]}
        sonarr_mock.add(responses.GET, f"https://raw.githubusercontent.com/somebody/{repo}/HEAD/"
                        "fanscut.json", body=json.dumps(doc))
        r = client.get("/api/cuts/look", params={"url": f"https://github.com/somebody/{repo}"})
        assert r.status_code == 200, r.text
        return [(f["src"], f["have"]) for f in r.json()["films"]]

    assert look("lights", "Harbor Lights") == [("S01E01", True), ("S01E02", True)]
    # a show that isn't here is missing, and the page still opens
    assert look("other", "Another Show") == [("S01E01", False), ("S01E02", False)]


SHOW_CUT = {**TIDES, "id": "somebody/tide", "series": {"title": "Tide, shorter", "tvdb_id": 4242},
            "sources": {"S01E01": {"duration": 6.0}, "S01E02": {"duration": 6.0}},
            "parts": [{"title": "One", "segments": [{"src": "S01E01", "start": 0.0, "end": 4.0},
                                                    {"src": "S01E02", "start": 1.0, "end": 5.0}]}]}


def test_a_plain_folder_has_the_show_of_a_cut_that_only_says_its_number(
        client, sonarr_mock, tmp_path, monkeypatch):
    """A folder has the name of a show, and a cut file may only have its number."""
    core = _core(client)
    for n in (1, 2):
        at = tmp_path / "shows" / "Tide Pool (2019)" / f"Tide Pool S01E0{n}.mkv"
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_bytes(b"0")
    core.cfg.library.folder.path = str(tmp_path / "shows")
    tracks = {n: [{"language": x} for x in langs]
              for n, langs in ((1, ["jpn", "en", "ger", ""]), (2, ["eng", "jpn", "fre"]))}
    info = {"duration": 6.0, "video": {"codec": "h264", "width": 160, "height": 120}}
    monkeypatch.setattr(type(core.prober), "__call__",
                        lambda _s, p: {**info, "audio_tracks": tracks[int(p[-5])]})
    sonarr_mock.add(responses.GET, "https://raw.githubusercontent.com/somebody/tide/HEAD/"
                    "fanscut.json", body=json.dumps(SHOW_CUT))
    url = {"url": "https://github.com/somebody/tide"}

    # nobody can say what the show is called: it is missing, and that is asked once
    core.http_jikan.offline = False
    sonarr_mock.add(responses.GET, tvmaze.URL, status=404)
    for _ in range(2):
        out = client.get("/api/cuts/look", params=url).json()
        assert [f["have"] for f in out["films"]] == [False, False] and out["sound"] is None
        assert out["show"] == {"title": "Tide, shorter", "art": None}
    asked = [c for c in sonarr_mock.calls if c.request.url.startswith(tvmaze.URL)]
    assert len(asked) == 1 and asked[0].request.params == {"thetvdb": "4242"}

    core._no_name.clear()
    sonarr_mock.replace(responses.GET, tvmaze.URL,
                        json={"name": "Tide Pool", "premiered": "2019-01-05"})
    out = client.get("/api/cuts/look", params=url).json()
    assert [f["have"] for f in out["films"]] == [True, True]
    assert out["show"] == {"title": "Tide Pool", "art": "folder:Tide Pool (2019)"}
    # only what both episodes have, whichever way a file writes its language
    assert out["sound"] == {"now": "jpn", "languages": [{"code": "jpn", "name": "Japanese"},
                                                        {"code": "eng", "name": "English"}]}
    core.cfg.render.language = "eng"
    assert client.get("/api/cuts/look", params=url).json()["sound"]["now"] == "eng"
    files = [str(p) for p in sorted((tmp_path / "shows").rglob("*.mkv"))]
    segments = [Segment(episode_id="S01E01", file=f, start=0.0, end=1.0) for f in files]
    assert core.audio_tracks(segments) == ({files[0]: 1}, [])  # "en" in one, "eng" in the other


def test_one_button_adds_it_and_makes_it_once(client, sonarr_mock):
    core = _core(client)
    core.worker.stop()  # the jobs stay queued, to be looked at
    _mock_repo(sonarr_mock)
    out = client.post("/api/cuts/make", json={"url": "https://github.com/somebody/both-tides",
                                              "to_plex": True}).json()
    jobs = [client.get(f"/api/jobs/{j}").json() for j in out["jobs"]]
    assert [j["kind"] for j in jobs] == ["timeline_sync", "timeline_render"]
    assert jobs[1]["payload"]["to_plex"] is False  # there is no Plex here
    again = client.post("/api/cuts/make", json={"id": out["id"]}).json()
    assert sorted(again["jobs"]) == sorted(out["jobs"])
    films = client.get(f"/api/cuts/{out['id']}/films").json()
    assert films["repo"] == "https://github.com/somebody/both-tides" and films["films"][0]["src"] == "AUJ"
    assert client.post("/api/cuts/make", json={"id": "nope"}).status_code == 404
    # nothing there is not the same as GitHub not answering
    _mock_repo_missing(sonarr_mock)
    gone = client.get("/api/cuts/look", params={"url": "https://github.com/somebody/nothing"})
    assert gone.status_code == 404


def _mock_repo_missing(rsps):
    rsps.add(responses.GET,
             "https://raw.githubusercontent.com/somebody/nothing/HEAD/fanscut.json", status=404)


def test_building_waits_until_the_films_are_lined_up(client, sonarr_mock):
    """The two jobs run at the same time: without the wait the first build of every cut fails."""
    core = _core(client)
    core.worker.stop()
    _mock_repo(sonarr_mock)
    out = client.post("/api/cuts/make", json={"url": "https://github.com/somebody/both-tides",
                                              "to_plex": False}).json()
    sync, render = out["jobs"]
    ctx = JobContext(core.jobs, render, threading.Event())
    waiting = threading.Thread(target=core._wait_for_sync, args=(out["id"], ctx))
    waiting.start()
    waiting.join(1)
    assert waiting.is_alive()
    core.jobs.update(sync, status="done")
    waiting.join(5)
    assert not waiting.is_alive()
    core.jobs.update(sync, status="failed", message="no file in this library")
    with pytest.raises(AppError, match="no file in this library"):
        core._wait_for_sync(out["id"], ctx)


def test_install_rejects_non_github(client):
    r = client.post("/api/cuts/install", json={"url": "https://example.org/x"})
    assert r.status_code == 400


def test_private_repo_names_the_token(client, sonarr_mock):
    sonarr_mock.add(responses.GET, API, status=404)
    r = client.post("/api/cuts/install", json={"url": "https://github.com/somebody/both-tides"})
    assert r.status_code == 404 and "GitHub token" in r.json()["detail"]


def test_catalogue_rates_entries(client, sonarr_mock):
    sonarr_mock.add(responses.GET, INDEX, json={"schema": 1, "cuts": [ENTRY]})
    cuts = client.get("/api/catalogue").json()["cuts"]
    assert cuts[0]["id"] == "repo:somebody/both-tides" and cuts[0]["status"] == "missing"
    assert cuts[0]["missing"][0]["src"] == "Tide Pool"


def test_stars_are_the_votes(client, sonarr_mock):
    other = {**ENTRY, "name": "Low Water", "repo": "https://github.com/somebody/Low-Water"}
    sonarr_mock.add(responses.GET, INDEX, json={"schema": 1, "cuts": [ENTRY, other]})
    sonarr_mock.add(responses.GET, STARS, json={"schema": 1, "stars": {
        "somebody/low-water": 12, "somebody/both-tides": "many", "x/y": True}})
    cuts = client.get("/api/catalogue").json()["cuts"]
    assert [(c["name"], c["stars"]) for c in cuts] == [("Low Water", 12), ("Both Tides", 0)]


def test_only_a_tag_needs_the_throttled_question(client, sonarr_mock):
    sonarr_mock.add(responses.GET, f"{API}/branches/v1", status=404)
    sonarr_mock.add(responses.GET, f"{API}/commits/v1", json={"sha": SHA2})
    sonarr_mock.add(responses.GET, f"{API}/contents/fanscut.json?ref={SHA2}",
                    body=json.dumps({k: v for k, v in TIDES.items() if k != "poster"}))
    r = client.post("/api/cuts/install",
                    json={"url": "https://github.com/somebody/both-tides", "ref": "v1"})
    assert r.status_code == 200 and r.json()["sha"] == SHA2


def test_adding_a_cut_while_github_is_busy_says_to_wait(client, sonarr_mock):
    sonarr_mock.add(responses.GET, API, status=429)
    r = client.post("/api/cuts/install", json={"url": "https://github.com/somebody/both-tides"})
    assert r.status_code == 502 and "try again" in r.json()["detail"]
    assert client.get("/api/cuts").json()["cuts"] == []


def test_the_list_works_without_stars(client, sonarr_mock):
    sonarr_mock.add(responses.GET, INDEX, json={"schema": 1, "cuts": [ENTRY]})
    sonarr_mock.add(responses.GET, STARS, status=404)
    assert client.get("/api/catalogue").json()["cuts"][0]["stars"] == 0
    assert community.stars_url(INDEX) == STARS
    assert community.stars_url("https://example.org/index.json") is None


def test_github_token_is_masked(client):
    core = _core(client)
    core.cfg.community.github_token = "ghp_secret"
    s = client.get("/api/settings").json()
    assert "ghp_secret" not in json.dumps(s)


def test_change_summary_words():
    def doc(*segs, parts=1, variants=()):
        return {"title": "T", "sources": {"S01E01": {}, "S01E02": {}},
                "variants": [{"id": v} for v in variants],
                "parts": [{"segments": list(segs)}] * parts}

    a = {"src": "S01E01", "start": 0, "end": 10}
    b = {"src": "S01E02", "start": 0, "end": 10}
    moved = {**a, "end": 12}
    assert community.change_summary(doc(a, b), doc(moved, {**b, "start": 1})) == \
        "2 episodes re-timed"
    assert community.change_summary(doc(a), doc(a, b)) == "1 scene added"
    assert community.change_summary(doc(a, b), doc(b, a)) == "2 scenes replaced"
    assert community.change_summary(doc(a), doc(a, variants=["x"])) == "1 new variant"
    assert community.change_summary(doc(a), doc(a)).startswith("details changed")


def test_index_can_be_a_local_file(client, tmp_path):
    """A draft index on disk, to try entries before they reach fanscut-community."""
    core = _core(client)
    f = tmp_path / "index.json"
    f.write_text(json.dumps({"schema": 1, "cuts": [ENTRY]}))
    for url in (str(f), f.as_uri()):
        core.cfg.community.index_url = url
        core._index_cache = None
        cuts = client.get("/api/catalogue").json()["cuts"]
        assert [c["id"] for c in cuts] == ["repo:somebody/both-tides"], url
    assert community.local_index_path(INDEX) is None


def test_default_index_is_fanscut_community():
    from fanscut.config import CommunityCfg

    assert CommunityCfg().index_url == INDEX
    assert "fanscut-community/main/index.json" in INDEX


def test_index_season_field_is_kept_or_dropped():
    good = community.validate_index({"schema": 1, "cuts": [{**ENTRY, "season": "christmas"}]})[0]
    bad = community.validate_index({"schema": 1, "cuts": [{**ENTRY, "season": "easter"}]})[0]
    assert good["season"] == "christmas" and bad["season"] is None


def test_catalogue_includes_sources_and_kind(client, sonarr_mock):
    sonarr_mock.add(responses.GET, INDEX, json={"schema": 1, "cuts": [ENTRY]})
    cut = client.get("/api/catalogue").json()["cuts"][0]
    assert cut["name"] == "Both Tides" and cut["source"] == "somebody/both-tides"
    assert cut["poster_kind"] == "merge"
    assert [s["title"] for s in cut["sources"]] == [
        "Tide Pool", "Tide Pool Two"]
    assert cut["sources"][1]["optional"] is True


def test_index_keeps_optional_tag_rules():
    raw = {**ENTRY, "kind": "supercut",
           "tag_rules": {"tags_any": ["christmas", "snow"], "status": "accepted",
                         "min_segment": 2}}
    e = community.validate_index({"schema": 1, "cuts": [raw]})[0]
    assert e["kind"] == "supercut"
    assert e["tag_rules"]["tags_any"] == ["christmas", "snow"]
    assert e["tag_rules"]["min_segment"] == 2.0
    # a typo in tag_rules must not hide the rest of the entry
    bad = community.validate_index({"schema": 1, "cuts": [
        {**ENTRY, "tag_rules": "nope"}]})[0]
    assert bad["name"] == "Both Tides" and "tag_rules" not in bad


def test_a_cut_that_only_says_film_1_is_named():
    """A film FansCut knows gets its name from its id; the file may keep names out."""
    from fanscut.library.known import KNOWN_MOVIES
    from fanscut.timeline import recipe

    k = KNOWN_MOVIES[0]
    entry = {"name": "Both Tides", "repo": "https://github.com/me/both-tides",
             "sources": [{"tmdb": k["tmdb"], "title": "Film 1"}, {"tmdb": 901, "title": "Film 2"}]}
    [cut] = community.validate_index({"schema": 1, "cuts": [entry]})
    assert [s["title"] for s in cut["sources"]] == [k["title"], "Film 2"]
    doc = recipe.validate({"schema": 2, "kind": "timeline", "title": "Both Tides", "series": {"title": "Both Tides"},
                           "sources": {"FILM1": {"kind": "movie", "tmdb": k["tmdb"]}},
                           "parts": [{"title": "Both Tides", "segments": [
                               {"src": "FILM1", "start": 1.0, "end": 2.0}]}]})
    assert recipe.missing_sources(doc, set())[0]["note"] == k["title"]


def _with_films(core, monkeypatch, **files):
    from fanscut.models import Movie

    films = [Movie(key=f"plex:{n}", title=title, year=2001, tmdb_id=n, source="plex",
                   file=f"/movies/{name}.mkv")
             for n, (title, name) in ((int(k[1:]), v) for k, v in files.items())]
    monkeypatch.setattr(core.library, "list_movies", lambda *a, **k: (films, []))


def test_catalogue_says_which_of_the_films_are_here(client, sonarr_mock, monkeypatch):
    """The page of a cut lists your films by the names they have here, and their artwork."""
    core = _core(client)
    entry = {**ENTRY, "sources": [
        {"tmdb": 555, "title": "Film 1", "edition": "Extended"},
        {"tmdb": 556, "title": "Film 2", "edition": "Extended"}, {"tmdb": 557, "title": "Film 3"}]}
    sonarr_mock.add(responses.GET, INDEX, json={"schema": 1, "cuts": [entry]})
    _with_films(core, monkeypatch, m555=("Tide Pool", "Tide Pool {edition-Extended}"),
                m556=("Tide Pool Two", "Tide Pool Two (2003)"))
    cut = client.get("/api/catalogue").json()["cuts"][0]
    assert cut["status"] == "partly" and cut["needs"] == "You don't have Film 3"
    assert [(s["title"], s["have"], s["unsure"]) for s in cut["sources"]] == [
        ("Tide Pool", 1, False), ("Tide Pool Two", 1, True), ("Film 3", 0, False)]
    assert [s["key"] for s in cut["sources"]] == ["plex:555", "plex:556", None]
    assert len(cut["art"]) == 2


def test_a_cut_shows_the_poster_it_came_with(client, sonarr_mock):
    """Until another one is picked, and again once that one is dropped."""
    _mock_repo(sonarr_mock)
    tid = client.post("/api/cuts/install", json={"url": "https://github.com/somebody/both-tides"}
                      ).json()["id"]
    r = client.get(f"/api/timelines/{tid}/poster")
    assert r.content == b"\xff\xd8jpeg" and r.headers["content-type"] == "image/jpeg"
    state = client.get(f"/api/timelines/{tid}/poster/ai").json()
    assert state["own"] and state["chosen"].startswith("own-")
    assert next(c for c in client.get("/api/cuts").json()["cuts"] if c["id"] == tid)["poster"]

    picked = _pick(client, tid)
    assert picked["chosen"].startswith("frame-") and picked["own"]
    assert client.get(f"/api/timelines/{tid}/poster").headers["content-type"] == "image/png"
    assert client.get(f"/api/timelines/{tid}/poster?own=1").content == b"\xff\xd8jpeg"
    small = client.get(f"/api/timelines/{tid}/poster?w=100")
    assert small.status_code == 200 and small.headers["content-type"] == "image/jpeg"
    dropped = client.delete(f"/api/timelines/{tid}/poster").json()
    assert dropped["chosen"].startswith("own-")


def _pick(client, tid):
    import base64
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (20, 30)).save(out, "PNG")
    return client.put(f"/api/timelines/{tid}/poster", json={
        "kind": "frame", "image": base64.b64encode(out.getvalue()).decode()}).json()


RAW = "https://raw.githubusercontent.com/somebody/both-tides/HEAD"
SONG = "cuts/first-song.cut.json"
TRAILER = "cuts/trailer.cut.json"


def _short(title, kind, **more):
    return {**{k: v for k, v in TIDES.items() if k not in ("poster", "category", "tagline")},
            "id": f"somebody/both-tides-{kind}", "title": title, "type": kind, "parts": [
                {"title": title, "segments": [{"src": "AUJ", "start": 1.0, "end": 3.0}]}], **more}


def _mock_extras(rsps, sha=SHA1, **docs):
    main = {**TIDES, "extras": [TRAILER, SONG, "cuts/gone.cut.json"]}
    _mock_repo(rsps, sha, main)
    rsps.add(responses.GET, f"{RAW}/fanscut.json", body=json.dumps(main))
    for path, doc in ((TRAILER, docs.get("trailer") or _short("Both Tides trailer", "trailer")),
                      (SONG, _short("Both Tides song", "song"))):
        rsps.add(responses.GET, f"{RAW}/{path}", body=json.dumps(doc))
        rsps.add(responses.GET, f"{API}/contents/{path}?ref={sha}", body=json.dumps(doc))
    rsps.add(responses.GET, f"{RAW}/cuts/gone.cut.json", status=404)


def test_extras_list_their_own_posters_until_installed(client, sonarr_mock):
    url = "https://github.com/somebody/both-tides"
    poster = "https://example.org/trailer.jpg"
    _mock_extras(sonarr_mock, trailer=_short("Both Tides trailer", "trailer", poster=poster))
    sonarr_mock.add(responses.GET, poster, body=b"\xff\xd8jpeg", content_type="image/jpeg")
    seen = client.get("/api/cuts/extras", params={"url": url}).json()["extras"]
    assert [e["poster"] for e in seen] == [poster, ""]
    assert not any(c.request.url == poster for c in sonarr_mock.calls)

    tid = client.post("/api/cuts/install", json={"url": url, "extra": TRAILER}).json()["id"]
    seen = client.get("/api/cuts/extras", params={"url": url}).json()["extras"]
    assert seen[0]["installed"] == tid and seen[0]["poster"] == ""
    assert client.get(f"/api/timelines/{tid}/poster").content == b"\xff\xd8jpeg"


def test_extras_are_offered_and_only_the_one_asked_for_is_added(client, sonarr_mock):
    core = _core(client)
    core.worker.stop()
    slow = {"src": "AUJ", "start": 1.0, "end": 3.0, "speed": 0.5, "hold": 1}
    _mock_extras(sonarr_mock, trailer=_short("Both Tides trailer", "trailer", parts=[
        {"title": "Both Tides trailer", "segments": [slow]}]))
    url = "https://github.com/somebody/both-tides"
    assert client.get("/api/cuts/look", params={"url": url}).json()["extras"] == 3
    # one that is listed but not there is left out, and looking adds nothing
    seen = client.get("/api/cuts/extras", params={"url": url}).json()["extras"]
    assert [(e["title"], e["type"], e["runtime"], e["installed"]) for e in seen] == [
        ("Both Tides trailer", "trailer", 5, None), ("Both Tides song", "song", 2, None)]
    assert client.get("/api/cuts").json()["cuts"] == []

    # an extra without its main cut
    made = client.post("/api/cuts/make", json={"url": url, "extra": SONG}).json()
    assert made["title"] == "Both Tides song"
    cuts = client.get("/api/cuts").json()["cuts"]
    assert [(c["title"], c["type"], c["repo"]) for c in cuts] == [("Both Tides song", "song", url)]
    films = client.get(f"/api/cuts/{made['id']}/films").json()
    assert films["extra_of"] == {"id": None, "title": "both-tides"} and films["waits"]
    assert client.get("/api/cuts/look", params={"url": url}).json()["installed"] is None

    main = client.post("/api/cuts/install", json={"url": url}).json()["id"]
    assert main != made["id"] and len(client.get("/api/cuts").json()["cuts"]) == 2
    films = client.get(f"/api/cuts/{made['id']}/films").json()
    assert films["extra_of"] == {"id": main, "title": "Both Tides"}
    seen = client.get("/api/cuts/extras", params={"url": url}).json()["extras"]
    assert [e["installed"] for e in seen] == [None, made["id"]]
    assert core.extras_of(main)[0][0] == made["id"]


def test_all_extras_are_made_with_one_press(client, sonarr_mock, monkeypatch, tmp_path):
    core = _core(client)
    core.worker.stop()
    long = {"src": "AUJ", "start": 1.0, "end": 9.0}
    _mock_extras(sonarr_mock, trailer=_short("Both Tides trailer", "trailer", parts=[
        {"title": "Both Tides trailer", "segments": [long]}]))
    url = "https://github.com/somebody/both-tides"

    def press() -> tuple[list[str], list[dict[str, str]]]:
        r = client.post("/api/cuts/extras", json={"url": url, "to_plex": True})
        assert r.status_code == 202, r.text
        names = {c["id"]: c["title"] for c in client.get("/api/cuts").json()["cuts"]}
        return [names[i] for i in r.json()["started"]], r.json()["failed"]

    assert press() == ([], [])  # the film isn't here
    film = tmp_path / "film.mkv"
    film.write_bytes(b"x")
    monkeypatch.setattr(core, "_source_files", lambda key, doc: {"AUJ": (str(film), 100.0)})
    asked = len([c for c in sonarr_mock.calls if c.request.url.startswith(API)])
    assert press() == (["Both Tides song", "Both Tides trailer"], [])  # the shortest first
    asked = len([c for c in sonarr_mock.calls if c.request.url.startswith(API)]) - asked
    assert asked == 4  # which version is the newest (2), then each file
    kinds = [j["kind"] for j in core.jobs.list(20)]
    assert kinds.count("timeline_render") == kinds.count("timeline_sync") == 2
    assert press() == ([], [])  # both are being made

    core.db.execute("UPDATE jobs SET status = 'failed'")
    room = core.timeline_no_room
    trailer = next(c["id"] for c in client.get("/api/cuts").json()["cuts"]
                   if c["title"] == "Both Tides trailer")
    monkeypatch.setattr(core, "timeline_no_room",
                        lambda t, *a, **k: "It needs 9 GB." if t == trailer else room(t, *a, **k))
    started, failed = press()
    assert started == ["Both Tides song"] and [f["title"] for f in failed] == ["Both Tides trailer"]
    assert "It needs 9 GB." in failed[0]["why"]


def test_another_movie_in_the_repo_has_a_page_of_its_own(client, sonarr_mock, monkeypatch,
                                                        tmp_path):
    core = _core(client)
    core.worker.stop()
    monkeypatch.setattr("fanscut.oneclick.LONG_MOVIE", 1.0)
    _mock_extras(sonarr_mock, trailer=_short("Both Tides II", "movie"))
    film = tmp_path / "film.mkv"
    film.write_bytes(b"x")
    monkeypatch.setattr(core, "_source_files", lambda key, doc: {"AUJ": (str(film), 100.0)})
    url = "https://github.com/somebody/both-tides"
    seen = client.get("/api/cuts/look", params={"url": url, "extra": TRAILER}).json()
    assert (seen["title"], seen["type"], seen["runtime"]) == ("Both Tides II", "movie", 2)
    assert seen["extra_of"] == {"id": None, "title": "Both Tides"}  # as its cut file says
    assert seen["installed"] is None and not seen["waits"]  # a movie doesn't wait for another
    assert client.get("/api/cuts/look", params={"url": url}).json()["extra_of"] is None
    bad = client.get("/api/cuts/look", params={"url": url, "extra": "../../else/where.json"})
    assert bad.status_code == 422

    # hours of work are not what "make all" is pressed for
    r = client.post("/api/cuts/extras", json={"url": url}).json()
    assert [c["title"] for c in client.get("/api/cuts").json()["cuts"]] == ["Both Tides song"]
    assert len(r["started"]) == 1 and r["failed"] == []
    main = client.post("/api/cuts/install", json={"url": url}).json()["id"]
    two = client.post("/api/cuts/make", json={"url": url, "extra": TRAILER}).json()["id"]
    seen = client.get("/api/cuts/look", params={"url": url, "extra": TRAILER}).json()
    assert seen["installed"] == two and seen["extra_of"] == {"id": main, "title": "Both Tides"}


def test_a_short_movie_is_made_with_the_other_extras(client, sonarr_mock, monkeypatch, tmp_path):
    core = _core(client)
    core.worker.stop()
    cover = "https://example.test/two.jpg"
    _mock_extras(sonarr_mock, trailer=_short("Both Tides II", "movie", poster=cover))
    film = tmp_path / "film.mkv"
    film.write_bytes(b"x")
    monkeypatch.setattr(core, "_source_files", lambda key, doc: {"AUJ": (str(film), 100.0)})
    url = "https://github.com/somebody/both-tides"
    seen = client.get("/api/cuts/extras", params={"url": url}).json()["extras"]
    assert [e["poster"] for e in seen] == [cover, ""]
    assert [(e["type"], e["own_page"]) for e in seen] == [("movie", False), ("song", False)]
    sonarr_mock.add(responses.GET, cover, status=404)
    r = client.post("/api/cuts/extras", json={"url": url}).json()
    assert len(r["started"]) == 2 and r["failed"] == []
    assert {c["title"] for c in client.get("/api/cuts").json()["cuts"]} == {
        "Both Tides II", "Both Tides song"}


def test_an_address_is_the_same_with_and_without_capitals(client, sonarr_mock):
    core = _core(client)
    core.worker.stop()
    _mock_extras(sonarr_mock)
    big = "https://github.com/somebody/Both-Tides"
    for r in sonarr_mock.registered():  # GitHub answers both
        if "somebody/both-tides" in r.url:
            sonarr_mock.add(responses.GET, r.url.replace("somebody/both-tides", "somebody/Both-Tides"),
                            body=r.body, status=r.status)
    tid = client.post("/api/cuts/install", json={"url": big.lower()}).json()["id"]
    song = client.post("/api/cuts/install", json={"url": big.lower(), "extra": SONG}).json()["id"]
    assert client.get("/api/cuts/look", params={"url": big}).json()["installed"] == tid
    seen = client.get("/api/cuts/extras", params={"url": big}).json()["extras"]
    assert song in [e["installed"] for e in seen]
    assert client.post("/api/cuts/install", json={"url": big}).json()["id"] == tid
    assert len(client.get("/api/cuts").json()["cuts"]) == 2


def test_extras_follow_the_main_cut(client, sonarr_mock):
    core = _core(client)
    core.worker.stop()
    _mock_extras(sonarr_mock)
    url = "https://github.com/somebody/both-tides"
    tid = client.post("/api/cuts/install", json={"url": url, "extra": TRAILER}).json()["id"]
    sonarr_mock.add(responses.GET, f"{API}/branches/dev", json={"commit": {"sha": SHA1}})
    ups = client.get("/api/cuts/updates").json()["installs"]
    assert [(u["id"], u["update"]) for u in ups] == [(tid, False)]
    main = client.post("/api/cuts/install", json={"url": url}).json()["id"]

    new = _short("Both Tides trailer", "trailer", version="0.2.0")
    sonarr_mock.replace(responses.GET, f"{API}/branches/dev", json={"commit": {"sha": SHA2}})
    sonarr_mock.add(responses.GET, f"{API}/contents/fanscut.json?ref={SHA2}",
                    body=json.dumps(TIDES))
    sonarr_mock.add(responses.GET, f"{API}/contents/{TRAILER}?ref={SHA2}", body=json.dumps(new))
    ups = client.get("/api/cuts/updates").json()["installs"]
    assert [(u["id"], u["update"]) for u in ups] == [(main, True)]  # said once
    client.post(f"/api/cuts/{main}/update")
    assert client.get(f"/api/timelines/{tid}").json()["doc"]["version"] == "0.2.0"
    assert {r["sha"] for r in core.db.query("SELECT sha FROM installs")} == {SHA2}


def test_only_cut_files_in_the_cuts_folder_are_extras(client):
    from fanscut.timeline import recipe

    for bad in ("song.json", "cuts/song.json", "cuts/../x.cut.json", "cuts/A.cut.json",
                "/cuts/a.cut.json", "https://example.org/cuts/a.cut.json", 3):
        with pytest.raises(recipe.TimelineError, match="extras"):
            recipe.validate({**TIDES, "extras": [bad]})
        r = client.post("/api/cuts/make", json={"url": "https://github.com/a/b", "extra": bad})
        assert r.status_code == 422
    assert recipe.validate({**TIDES, "type": "teaser"})["type"] == "trailer"
    with pytest.raises(recipe.TimelineError, match="movie | trailer | song"):
        recipe.validate({**TIDES, "type": "podcast"})
    assert recipe.cut_type(TIDES) == "movie"
    assert recipe.cut_type({**TIDES, "category": "Teaser"}) == "trailer"  # up to 0.1.14
    assert recipe.cut_type({**TIDES, "category": "Teaser", "type": "movie"}) == "movie"


def test_whose_extra_it_is_comes_from_the_repo():
    raw = json.dumps(_short("Both Tides trailer", "trailer", extra_of="someone/else", extras=[SONG]))
    repo = community.Repo("somebody", "both-tides")
    doc = community.read_cut(raw.encode(), repo, TRAILER, lambda d: d)
    assert doc["extra_of"] == "somebody/both-tides" and "extras" not in doc
    main = community.read_cut(raw.encode(), repo, community.MAIN, lambda d: d)
    assert "extra_of" not in main and main["extras"] == [SONG]
    assert "1 extra added" in community.change_summary(TIDES, {**TIDES, "extras": [SONG]})
