"""Sharing a cut with the community, and making someone else's from one's own files."""

import json
import re
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
import responses
from fastapi.testclient import TestClient

from fanscut.server import create_app
from fanscut.shares import read_list
from fanscut.timeline import effects, recipe
from fanscut.virtual import finder
from tests.conftest import FIXTURES, needs_ffmpeg
from tests.test_virtual import film

AT = "https://community.test"
ROOT = Path(__file__).parent.parent


class Service:
    """What community/worker.js does, in a few lines. The real one has its own tests, and
    test_with_the_real_service below talks to it."""

    def __init__(self):
        self.cuts, self.keys, self.live, self.down = {}, {}, True, False

    def __call__(self, request):
        path, key = request.path_url, request.headers.get("Authorization", "")
        if self.down:
            return 503, {}, "<html>"
        if path == "/index.json":
            return 200, {}, json.dumps({"schema": 1, "cuts": [
                e for e, _ in self.cuts.values()] if self.live else []})
        if request.method == "POST":
            body = json.loads(request.body)
            cut = body["cut"]
            cid = next((c for c, k in self.keys.items() if k == key), None) or \
                re.sub(r"[^a-z0-9]+", "-", cut["title"].lower())
            entry = {"id": cid, "name": cut["title"], "by": body["by"], "note": body["note"],
                     "made": body["made"], "count": sum(len(p["segments"]) for p in cut["parts"]),
                     "seconds": 8, "at": "2026-12-26", "sources": [
                         {"tmdb": s["tmdb"], "title": s["note"]} for s in cut["sources"].values()],
                     **({"type": body["type"]} if "type" in body else {})}
            self.cuts[cid], self.keys[cid] = (entry, cut), key
            return 201, {}, json.dumps({**entry, "live": self.live})
        cid = path.removeprefix("/cuts/").removesuffix(".json")
        if cid not in self.cuts:
            return 404, {}, '{"detail": "no such cut"}'
        if request.method == "DELETE":
            if self.keys[cid] != key:
                return 403, {}, '{"detail": "someone else shared this one"}'
            del self.cuts[cid]
            return 200, {}, '{"ok": true}'
        return 200, {}, json.dumps(self.cuts[cid][1])


@pytest.fixture(scope="module")
def movies(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("films")
    for i, name in enumerate(("Tide Pool (2001) {tmdb-901}", "Tide Pool Two (2003) {tmdb-902}")):
        film(root / name / "film.mkv", seconds=4, tone=300 + 200 * i)
    return root


@pytest.fixture
def service():
    fake = Service()
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rs:
        for method in ("GET", "POST", "DELETE"):
            rs.add_callback(method, re.compile(re.escape(AT) + "/.*"), fake)
        yield fake


@pytest.fixture
def people(cfg, tmp_path, movies):
    """people(name): the FansCut of someone who has the two films."""
    opened = []

    def make(name: str, url: str = AT, root: Path = movies) -> TestClient:
        own = cfg.model_copy(deep=True)
        own.paths.data_dir = str(tmp_path / name / "data")
        own.library.movies.path = str(root)
        own.catalogues.offline = True
        own.community.share_url, own.community.index_url = url, ""
        (tmp_path / name).mkdir()
        c = TestClient(create_app(own, tmp_path / name / "config.yaml", start_worker=False))
        c.__enter__()
        opened.append(c)
        c.core = c.app.state.core
        return c
    yield make
    for c in opened:
        c.__exit__(None, None, None)


def join(c, title="All the Tides") -> str:
    keys = sorted(m["key"] for m in c.get("/api/library/movies").json()["movies"])
    r = c.post("/api/virtual", json={"title": title, "movies": keys, "intermission": False})
    assert r.status_code == 201, r.text
    vid = r.json()["id"]
    films = [{"key": keys[0], "credits": 3.0}, {"key": keys[1]}]
    r = c.put(f"/api/virtual/{vid}", json={"films": films, "credits_seconds": 0})
    assert r.is_success
    c.core.worker.run_pending()
    return vid


def in_plex(c, vid) -> None:
    c.core._remember_plex("virtual", vid, "100", "x", {"url": "x"})


def scenes(c, title="Low tide", **more) -> str:
    key = c.get("/api/library/movies").json()["movies"][0]["key"]
    doc = {"schema": 2, "kind": "timeline", "title": title, "series": {"title": "Tides"},
           "sources": {"M901": {"kind": "movie", "tmdb": 901, "duration": 4.0},
                       "M902": {"kind": "movie", "tmdb": 902, "duration": 4.0}},
           "parts": [{"title": "All", "segments": [
               {"src": "M901", "start": 1.0, "end": 2.0, "desc": "He says he'll be back",
                "note": "So that he can be back"}]}],
           "notes": ["Everyone should be back by the end"],
           "credits": {"author": "me@example.org"}, "poster": "https://example.org/x.jpg",
           **more}
    r = c.post(f"/api/series/{key}/timelines", json=doc)
    assert r.is_success, r.text
    return r.json()["id"]


def later_on(c) -> None:
    """The list is only read every ten minutes."""
    c.core.shares._seen = ("", 0.0, [], False)


def share(c, kind, xid, **body) -> dict:
    r = c.post(f"/api/community/mine/{kind}/{xid}", json={"name": "Tides", "by": "Ana", **body})
    assert r.status_code == 202, r.text
    c.core.worker.run_pending()
    return c.get(f"/api/community/mine/{kind}/{xid}").json()


# -- the whole way ------------------------------------------------------------------------

@needs_ffmpeg
def test_a_shared_movie_is_made_again_by_someone_else(people, service):
    ana, ben = people("ana"), people("ben")
    vid = join(ana)
    in_plex(ana, vid)
    assert ana.get("/api/community").json()["asks"] == [
        {"kind": "virtual", "id": vid, "title": "All the Tides", "count": 2, "noun": "film",
         "plays": True}]
    now = ana.get(f"/api/community/mine/virtual/{vid}").json()
    assert now["name"] == "All the Tides" and now["by"] == "" and not now["wrong"]
    assert [(r["title"], r["start"], r["end"]) for r in now["rows"]] == [
        ("Tide Pool", None, 3.0), ("Tide Pool Two", None, None)]

    now = share(ana, "virtual", vid, note="Both,  with no break.")
    assert now["job"]["status"] == "done" and now["job"]["message"] == "Tides is shared"
    assert now["shared"]["url"] == f"{AT}/tides" and now["shared"]["live"]
    assert not now["shared"]["changed"] and now["shared"]["size"] > 300
    assert ana.get("/api/community").json()["asks"] == []
    assert [c["shared"] for c in ana.get("/api/cuts").json()["cuts"]] == ["tides"]
    assert ana.get("/api/community").json()["cuts"][0]["mine"]
    key = ana.core.db.one("SELECT key FROM shares")["key"]
    assert service.keys["tides"] == f"Bearer {key}"
    for path in ("/api/community", "/api/community/tides", f"/api/community/mine/virtual/{vid}",
                 "/api/cuts", "/api/jobs", "/api/settings"):
        r = ana.get(path)
        assert r.status_code == 200 and key not in r.text, path

    [cut] = ben.get("/api/community").json()["cuts"]
    assert (cut["name"], cut["by"], cut["note"]) == ("Tides", "Ana", "Both, with no break.")
    assert (cut["status"], cut["needs"], cut["here"], cut["mine"]) == ("ready", "", None, False)
    assert len(cut["art"]) == 2 and all(s["have"] and s["key"] for s in cut["sources"])
    r = ben.post("/api/community/tides/add")
    assert r.status_code == 201 and r.json()["missing"] == []
    ben.core.worker.run_pending()
    got = ben.get(f"/api/virtual/{r.json()['id']}").json()
    assert got["title"] == "Tides" and got["state"] == "ready"
    assert [f["credits"] for f in got["films"]] == [3.0, None]
    # once is enough, and it is not his to share
    r = ben.post("/api/community/tides/add")
    assert r.json()["id"] == got["id"]
    assert ben.get("/api/community").json()["cuts"][0]["here"]["id"] == got["id"]
    in_plex(ben, got["id"])
    assert ben.get("/api/community").json()["asks"] == []
    assert "came from" in ben.get(f"/api/community/mine/virtual/{got['id']}").json()["wrong"]
    r = ben.post(f"/api/community/mine/virtual/{got['id']}", json={"name": "Mine"})
    assert r.status_code == 400
    r = ben.delete("/api/community/tides")
    assert r.status_code == 404


@needs_ffmpeg
def test_only_the_places_leave_the_house(people, service, movies):
    ana = people("ana")
    share(ana, "timeline", scenes(ana), name="Tide scenes")
    entry, cut = service.cuts["tide-scenes"]
    assert entry["made"] == "scenes"
    sent = json.dumps(cut)
    for own in ("example.org", "be back", "film.mkv", str(movies), "folder", "Low tide"):
        assert own not in sent
    assert cut["sources"] == {"M901": {"kind": "movie", "tmdb": 901, "duration": 4.0,
                                       "note": "Tide Pool"}}  # the one that is used, by name
    assert set(cut["parts"][0]["segments"][0]) == {"src", "start", "end", "anchors"}

    ben = people("ben")
    r = ben.post("/api/community/tide-scenes/add").json()
    assert r["kind"] == "timeline"
    assert ben.get(f"/api/timelines/{r['id']}").json()["doc"]["title"] == "Tide scenes"
    assert ben.core.jobs.list(limit=1)[0]["kind"] == "timeline_sync"


@needs_ffmpeg
def test_a_link_to_a_cut_that_is_newer_than_the_list(people, service):
    ana, ben = people("ana"), people("ben")
    assert ben.get("/api/community").json()["cuts"] == []
    share(ana, "virtual", join(ana))
    url, _, *rest = ben.core.shares._seen
    ben.core.shares._seen = (url, time.monotonic(), *rest)  # however long the sharing took
    assert ben.get("/api/community").json()["cuts"] == []  # read a moment ago
    r = ben.get("/api/community/tides")
    assert r.status_code == 404 and "isn't shared" in r.json()["detail"]
    url, at, *rest = ben.core.shares._seen
    ben.core.shares._seen = (url, at - 11, *rest)  # eleven seconds later
    assert ben.get("/api/community/tides").json()["status"] == "ready"
    assert len(ben.get("/api/community").json()["cuts"]) == 1
    service.down = True
    ben.core.shares._seen = (url, at - 11, *rest)
    assert "can't be reached" in ben.get("/api/community/other").json()["detail"]


@needs_ffmpeg
def test_films_known_by_title_and_year(people, service, movies, tmp_path, monkeypatch):
    """A library of plain folders has no TMDB ids: a film is found by its title and year."""
    monkeypatch.setattr(finder, "_titles", lambda: {
        "tide pool": [(2001, 901)], "tide pool two": [(2003, 902)]})
    ana = people("ana")
    share(ana, "virtual", join(ana))
    share(ana, "timeline", scenes(ana), name="Tide scenes")
    plain = tmp_path / "plain"
    for folder in movies.iterdir():
        shutil.copytree(folder, plain / folder.name.partition(" {")[0])
    ben = people("ben", root=plain)
    status = {c["id"]: c["status"] for c in ben.get("/api/community").json()["cuts"]}
    assert status == {"tides": "ready", "tide-scenes": "ready"}
    for cut in status:
        r = ben.post(f"/api/community/{cut}/add")
        assert r.status_code == 201 and r.json()["missing"] == []


@needs_ffmpeg
def test_changing_it_and_taking_it_down(people, service):
    ana = people("ana")
    vid = join(ana)
    share(ana, "virtual", vid)
    v = ana.get(f"/api/virtual/{vid}").json()
    ana.put(f"/api/virtual/{vid}", json={"films": [
        {"key": f["key"], "credits": 2.0 if i == 0 else None} for i, f in enumerate(v["films"])]})
    ana.core.worker.run_pending()
    assert ana.get(f"/api/community/mine/virtual/{vid}").json()["shared"]["changed"]
    now = share(ana, "virtual", vid, name="Tides, shorter")
    assert now["shared"]["id"] == "tides" and not now["shared"]["changed"]  # the link stays
    assert service.cuts["tides"][1]["parts"][0]["segments"][0]["end"] == 2.0
    assert len(ana.get("/api/community").json()["cuts"]) == 1

    ana.delete(f"/api/virtual/{vid}")  # her own is gone: the shared one can still be taken down
    assert ana.get("/api/community").json()["cuts"][0]["mine"]
    r = ana.delete("/api/community/tides")
    assert r.status_code == 200
    assert not service.cuts and ana.get("/api/community").json()["cuts"] == []


@needs_ffmpeg
def test_one_that_waits_for_a_look(people, service):
    ana = people("ana")
    vid = join(ana)
    service.live = False
    now = share(ana, "virtual", vid)
    assert now["shared"]["live"] is False and "looked at" in now["job"]["message"]
    assert ana.get("/api/community").json()["cuts"] == []
    service.live = True
    later_on(ana)
    assert ana.get(f"/api/community/mine/virtual/{vid}").json()["shared"]["live"]


@needs_ffmpeg
def test_a_teaser_says_so(people, service):
    ana, ben = people("ana"), people("ben")
    tid = scenes(ana, category="Trailer")
    at = f"/api/community/mine/timeline/{tid}"
    assert ana.get(at).json()["teaser"] is True  # its category says it, so the box is ticked
    assert share(ana, "timeline", tid)["teaser"] is True
    assert ben.get("/api/community").json()["cuts"][0]["teaser"] is True
    r = ben.post("/api/community/tides/add")
    assert r.status_code == 201, r.text
    assert ben.get(f"/api/timelines/{r.json()['id']}").json()["doc"]["type"] == "trailer"

    assert share(ana, "timeline", tid, teaser=False)["teaser"] is False
    assert "type" not in service.cuts["tides"][0]  # a service from before teasers takes it too
    assert share(ana, "timeline", tid)["teaser"] is False  # and it stays that way


@needs_ffmpeg
def test_a_joined_movie_is_no_teaser(people, service):
    ana = people("ana")
    share(ana, "virtual", join(ana), teaser=True)
    assert "type" not in service.cuts["tides"][0]


# -- when to ask --------------------------------------------------------------------------

@needs_ffmpeg
def test_not_now_is_not_asked_again(people, service):
    ana = people("ana")
    vid = join(ana)
    in_plex(ana, vid)
    r = ana.post(f"/api/community/mine/virtual/{vid}/later")
    assert r.json() == {"ok": True}
    assert ana.get("/api/community").json()["asks"] == []
    assert not ana.get(f"/api/community/mine/virtual/{vid}").json()["wrong"]  # still possible
    r = ana.post("/api/community/mine/virtual/nope/later")
    assert r.status_code == 404


@needs_ffmpeg
def test_it_asks_only_when_sharing_would_work(people, service):
    ana = people("ana")
    vid = join(ana)
    assert ana.get("/api/community").json()["asks"] == []  # not in Plex yet
    in_plex(ana, vid)
    service.down = True
    later_on(ana)
    now = ana.get("/api/community").json()
    assert now == {"up": False, "on": True, "cuts": [], "asks": []}
    service.down = False
    later_on(ana)
    assert len(ana.get("/api/community").json()["asks"]) == 1
    ana.core.cfg.community.ask = False
    assert ana.get("/api/community").json()["asks"] == []
    ana.core.cfg.community.ask = True
    # somebody else shared the same two films already
    ben = people("ben")
    share(ben, "virtual", join(ben))
    later_on(ana)
    assert ana.get("/api/community").json()["asks"] == []


@needs_ffmpeg
def test_a_movie_with_an_unknown_film_is_not_asked_about(people, service, movies, tmp_path):
    plain = tmp_path / "plain"
    for folder in movies.iterdir():
        shutil.copytree(folder, plain / folder.name.partition(" {")[0])
    ana = people("ana", root=plain)
    vid = join(ana)
    in_plex(ana, vid)
    assert ana.get("/api/community").json()["asks"] == []
    assert ana.get(f"/api/community/mine/virtual/{vid}").json()["wrong"]


@needs_ffmpeg
def test_a_cut_that_was_built_is_asked_about(people, service):
    ana = people("ana")
    tid = scenes(ana)
    job = ana.core.worker.submit("timeline_render", "Build it", {"timeline_id": tid})
    assert ana.get("/api/community").json()["asks"] == []
    ana.core.jobs.update(job["id"], status="done")
    assert ana.get("/api/community").json()["asks"] == [
        {"kind": "timeline", "id": tid, "title": "Low tide", "count": 1, "noun": "scene",
         "plays": False}]


# -- when it goes wrong -------------------------------------------------------------------

@needs_ffmpeg
def test_what_is_wrong_is_said_before_the_work(people, service):
    ana = people("ana")
    vid = join(ana)
    ask = f"/api/community/mine/virtual/{vid}"
    for body, said in (({"name": " "}, "Give it a name"),
                       ({"name": "x" * 81}, "over 80"),
                       ({"name": "Tides", "note": "see www.example.org"}, "link"),
                       ({"name": "Tides", "by": "example.com"}, "link")):
        r = ana.post(ask, json=body)
        assert r.status_code == 400 and said in r.json()["detail"], r.text
    assert ana.get("/api/community/mine/virtual/nope").status_code == 404
    assert ana.get(f"/api/community/mine/playlist/{vid}").status_code == 422
    empty = ana.post("/api/series/x/timelines", json={
        "schema": 2, "kind": "timeline", "title": "Nothing", "series": {"title": "x"},
        "sources": {}, "parts": []}).json()["id"]
    assert "no scene" in ana.get(f"/api/community/mine/timeline/{empty}").json()["wrong"]


@needs_ffmpeg
def test_the_service_goes_away_halfway(people, service):
    ana = people("ana")
    vid = join(ana)
    service.down = True
    now = share(ana, "virtual", vid)
    assert now["job"]["status"] == "failed" and "can't be reached" in now["job"]["message"]
    assert now["shared"] is None and now["by"] == "Ana"  # what was typed is still there
    service.down = False
    assert share(ana, "virtual", vid)["shared"]["id"] == "tides"
    service.down = True
    r = ana.delete("/api/community/tides")
    assert r.status_code == 400
    assert ana.get(f"/api/community/mine/virtual/{vid}").json()["shared"]  # not lost
    r = ana.post("/api/community/nobody/add")
    assert r.status_code == 404


@contextmanager
def one_answer_each():
    """The service, over a line that is dead once it has given an answer: what happens to a
    kept connection while the places of a long film are read."""
    fake = Service()

    class Line(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        used = False

        def answer(self):
            if self.used:
                self.close_connection = True
                return
            self.used = True
            sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            status, _, said = fake(SimpleNamespace(
                method=self.command, path_url=self.path, headers=self.headers, body=sent))
            self.send_response(status)
            self.send_header("Content-Length", str(len(said.encode())))
            self.end_headers()
            self.wfile.write(said.encode())
        do_GET = do_POST = do_DELETE = answer

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Line) as run:
        threading.Thread(target=run.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{run.server_port}", fake
        finally:
            run.shutdown()


@needs_ffmpeg
def test_a_share_that_took_long_still_arrives(people):
    with one_answer_each() as (url, fake):
        ana = people("ana", url)
        now = share(ana, "virtual", join(ana))
        assert now["shared"], now["job"]
        assert list(fake.cuts) == ["tides"]
        r = ana.delete("/api/community/tides")
        assert r.status_code == 200
        assert not fake.cuts


@needs_ffmpeg
def test_turned_off(people):
    ana = people("ana", url="")
    assert ana.get("/api/community").json() == {"up": False, "on": False, "cuts": [], "asks": []}


# -- the list -----------------------------------------------------------------------------

GOOD = {"id": "tides", "made": "joined", "name": "Tides", "by": "", "note": "", "count": 2,
        "seconds": 8, "at": "2026-12-26", "sources": [{"tmdb": 901, "title": "Tide Pool"}]}


def test_a_bad_entry_does_not_hide_the_others():
    bad = [None, {}, {**GOOD, "id": "../x"}, {**GOOD, "made": "stolen"}, {**GOOD, "name": ""},
           {**GOOD, "count": "2"}, {**GOOD, "sources": [{"title": "x"}]},
           {**GOOD, "note": "a\x00b"}, {**GOOD, "seconds": True}, {**GOOD, "sources": 4}]
    assert [e["id"] for e in read_list({"schema": 1, "cuts": [*bad, GOOD]})] == ["tides"]
    for doc in (None, [], {"schema": 2, "cuts": []}, {"schema": 1}):
        with pytest.raises(ValueError, match="not a list"):
            read_list(doc)


@needs_ffmpeg
@pytest.mark.parametrize(("sources", "status", "needs"), [
    ([{"tmdb": 901, "title": "Tide Pool"}, {"tmdb": 5, "title": "Reef"}], "partly",
     "You don't have Reef"),
    ([{"tmdb": n, "title": f"Reef {n}"} for n in (5, 6)] + [{"tmdb": 901, "title": "Tide Pool"}],
     "partly", "You have 1 of its 3 films"),
    ([{"tmdb": n, "title": f"Reef {n}"} for n in (5, 6)], "missing",
     "You have none of its 2 films"),
    ([{"tmdb": 901, "title": "Tide Pool"}, {"tmdb": 5, "title": "Reef", "optional": True}],
     "ready", ""),
    ([{"title": "Harbor Lights", "year": 2020, "episodes": 6}], "missing",
     "You don't have Harbor Lights"),
])
def test_what_the_library_lacks(people, service, sources, status, needs):
    service.cuts["x"] = ({**GOOD, "sources": sources}, {})
    [cut] = people("ana").get("/api/community").json()["cuts"]
    assert (cut["status"], cut["needs"]) == (status, needs)


def test_a_show_goes_by_its_episodes(client, sonarr_mock):
    core = client.app_ref.state.core
    core.cfg.community.share_url = AT
    service = Service()
    sonarr_mock.add_callback("GET", re.compile(re.escape(AT) + "/.*"), service)
    for n, needs in ((6, ""), (9, "You have 6 of its 9 episodes")):
        service.cuts["x"] = ({**GOOD, "sources": [
            {"title": "Other name", "tvdb": 111, "episodes": n}]}, {})
        core.shares._seen = ("", 0.0, [], False)
        [cut] = client.get("/api/community").json()["cuts"]
        assert cut["needs"] == needs


# -- the real service -----------------------------------------------------------------------

def test_both_sides_know_the_same_fields():
    """community/worker.test.mjs sends this file through the service's own rules."""
    doc = json.loads((FIXTURES / "shared-cut.json").read_text("utf-8"))
    assert recipe.validate(doc) == doc
    used = {k for p in doc["parts"] for s in p["segments"] for k in s}
    assert set(effects.FX_KEYS) <= used, "a new effect: add it to shared-cut.json and cut.js"


def _node() -> str | None:
    node = shutil.which("node")
    said = subprocess.run([node, "--version"], capture_output=True, text=True).stdout if node else ""
    version = tuple(int(n) for n in re.findall(r"\d+", said)[:2])
    return node if version >= (22, 13) else None


@needs_ffmpeg
@pytest.mark.skipif(not _node(), reason="needs Node 22.13 or newer")
def test_with_the_real_service(people):
    with subprocess.Popen([_node() or "", str(ROOT / "community" / "local.mjs"), "--port", "0"],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as run:
        try:
            assert run.stdout is not None
            url = next(line.strip() for line in run.stdout if line.startswith("http"))
            ana, ben = people("ana", url), people("ben", url)
            now = share(ana, "virtual", join(ana), note="Both, straight through")
            assert now["shared"], now["job"]
            assert now["shared"]["url"] == f"{url}/tides"
            share(ana, "timeline", scenes(ana), name="Tide scenes", teaser=True)
            cuts = ben.get("/api/community").json()["cuts"]
            assert {c["id"]: c["teaser"] for c in cuts} == {"tides": False, "tide-scenes": True}
            assert {c["id"]: c["status"] for c in cuts} == {"tides": "ready",
                                                           "tide-scenes": "ready"}
            for cid in ("tides", "tide-scenes"):
                r = ben.post(f"/api/community/{cid}/add")
                assert r.status_code == 201
                r = ben.delete(f"/api/community/{cid}")
                assert r.status_code == 404
                r = ana.delete(f"/api/community/{cid}")
                assert r.status_code == 200
            assert ana.get("/api/community").json()["cuts"] == []
        finally:
            run.kill()
