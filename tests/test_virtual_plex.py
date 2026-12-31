"""Add to Plex: the library, the scan and the cover with a Plex that answers as the real one
does, and the drive with a stand-in for rclone."""

import errno
import json
import os
import re
import sys
import time
from base64 import b64decode
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import responses
from fastapi.testclient import TestClient
from marcarr.common.errors import AppError, JobCancelled

from fanscut.server import create_app
from fanscut.virtual import copies, finder, service, sharing
from fanscut.virtual import drive as drives
from fanscut.virtual import plex as plexes
from fanscut.virtual.readymade import ReadyMade
from tests.conftest import PLEX, needs_ffmpeg
from tests.test_virtual import film

pytestmark = needs_ffmpeg
NEW = ("tv.plex.agents.none", "Plex Video Files")
OLD = ("com.plexapp.agents.none", "Plex Video Files Scanner")


class FakePlex:
    """A Plex that sees the folders in `drive`."""

    def __init__(self, root: str):
        self.root, self.drive = root, []
        self.takes = {NEW}  # the kinds of library it can make
        self.edits = True  # a library's folders can be changed
        self.gone = set()  # folders it can't open any more
        self.sections = [{"key": "1", "type": "movie", "title": "Movies", "scanner": "Plex Movie",
                          "agent": "tv.plex.agents.movie", "Location": [{"path": "/films"}]}]
        self.prefs = {"enableBIFGeneration": "1", "enableCreditsMarkerGeneration": "scheduled",
                      "enableLoudnessAnalysis": "true",
                      "hidden": "0"}
        self.items, self.posters, self.calls = {}, {}, []
        self.scanned = []  # (library, folder) that were looked at

    def library(self, title="Mine", kind=NEW):
        self.sections.append({"key": str(len(self.sections) + 1), "type": "movie", "title": title,
                              "agent": kind[0], "scanner": kind[1], "language": "xn",
                              "Location": [{"path": self.root}]})

    def __call__(self, request):
        url = urlsplit(request.url)
        q = {k: v if k == "location" and request.method == "PUT" else v[0]
             for k, v in parse_qs(url.query).items()}
        assert request.headers["X-Plex-Token"] == "tok"
        if request.method != "GET":
            self.calls.append((request.method, url.path, q))
        found = self.answer(request.method, url.path, q, request.body)
        if found is None:
            return 400, {}, "<html>bad request</html>"
        return 200, {}, json.dumps({"MediaContainer": found})

    def answer(self, method, path, q, body):
        if path in ("/", "/identity"):
            return {"machineIdentifier": "abc"}
        if path == "/library/sections":
            if method == "GET":
                return {"Directory": self.sections}
            if (q["agent"], q["scanner"]) not in self.takes or q["location"] != self.root:
                return None
            self.library(q["name"], (q["agent"], q["scanner"]))
            return {}
        if path.startswith("/services/browse/"):
            if b64decode(path.rsplit("/", 1)[1]).decode() in self.gone:
                return None
            return {"size": len(self.drive)} if self.drive else None
        if path.endswith("/prefs"):
            return {"Setting": [{"id": k, "value": v} for k, v in self.prefs.items()]}
        if path.endswith("/refresh") and method != "GET":
            return None  # as Plex itself
        if m := re.fullmatch(r"/library/sections/(\d+)(/refresh|/all)?", path):
            if method == "PUT" and "location" in q:
                if not self.edits:
                    return None
                self.sections[int(m[1]) - 1]["Location"] = [{"path": at} for at in q["location"]]
            if method == "PUT" and not m[2]:
                self.prefs |= {k[6:-1]: v for k, v in q.items() if k.startswith("prefs[")}
            if m[2] == "/refresh":
                self.scanned.append((m[1], q.get("path", "")))
            if m[2] == "/refresh" and m[1] != "1":
                self.items = {str(100 + i): n for i, n in enumerate(self.drive)}
            if m[2] == "/all" and m[1] != "1":
                return {"Metadata": [
                    {"ratingKey": k, "title": n, "Media": [{"Part": [
                        {"file": plexes.inside(self.root, n, f"{n}.mkv")}]}]}
                    for k, n in self.items.items()]}
            return {}
        if m := re.fullmatch(r"/library/metadata/(\d+)/posters?", path):
            if method == "POST":
                self.posters.setdefault(m[1], []).append(body)
            return {"Metadata": [{"ratingKey": f"upload://{i}"}
                                 for i in range(len(self.posters.get(m[1], [])))]}
        return None


@pytest.fixture(scope="module")
def movies(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("films")
    for i, name in enumerate(("Tide Pool (2001)", "Tide Pool Two (2003)")):
        film(root / name / "film.mkv", seconds=4, tone=300 + 200 * i)
    return root


@pytest.fixture
def plex(cfg):
    fake = FakePlex("V:\\")
    cfg.library.plex.url, cfg.library.plex.token = PLEX, "tok"
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rs:
        for method in ("GET", "POST", "PUT", "DELETE"):
            rs.add_callback(method, re.compile(re.escape(PLEX) + "/.*"), fake)
        yield fake


@pytest.fixture
def client(cfg, tmp_path, movies, plex, monkeypatch):
    """Plex on this computer, with the drive on as soon as it is asked for."""
    cfg.library.movies.path = str(movies)
    cfg.catalogues.offline = True
    monkeypatch.setattr(plexes, "is_here", lambda url: True)
    monkeypatch.setattr(plexes, "ASK_AGAIN", 0.0)
    monkeypatch.setattr(plexes.time, "sleep", lambda s: None)
    monkeypatch.setattr(drives.Drive, "missing", staticmethod(lambda: []))
    monkeypatch.setattr(drives.Drive, "shut_out", staticmethod(lambda: False))
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        core = c.app.state.core

        def start(self):
            self.save(on=True, at="V:")
            plex.drive = core.virtual.folders()
            return "V:\\"

        monkeypatch.setattr(drives.Drive, "start", start)
        monkeypatch.setattr(drives.Drive, "names", lambda self, at: set(plex.drive))
        c.core = core  # type: ignore[attr-defined]
        yield c


def make(client, **body) -> str:
    keys = sorted(m["key"] for m in client.get("/api/library/movies").json()["movies"]
                  if "Tide" in m["title"])
    r = client.post("/api/virtual", json={"title": "All the Tides", "movies": keys, **body})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def add(client, vid, **body) -> dict:
    r = client.post(f"/api/virtual/{vid}/plex", json=body)
    assert r.status_code == 202, r.text
    client.core.worker.run_pending()
    return client.get(f"/api/virtual/{vid}/plex").json()


def made(plex) -> list[dict]:
    return [q for m, path, q in plex.calls if (m, path) == ("POST", "/library/sections")]


def test_one_button_from_nothing_to_a_movie_in_plex(client, plex):
    assert client.get("/api/virtual/plex").json()["ready"]
    vid = make(client)  # asked for at once: it waits until the movie is prepared
    now = add(client, vid)
    assert now["job"]["status"] == "done", now["job"]
    assert now["added"]["library"] == plexes.LIBRARY
    assert now["added"]["url"].endswith("key=%2Flibrary%2Fmetadata%2F100")
    assert not now["old"]
    library = made(plex)[0]
    assert (library["type"], library["location"]) == ("movie", "V:\\")
    # nothing that would read 60 GB of films from start to end
    assert plex.prefs == {"enableBIFGeneration": "0", "enableCreditsMarkerGeneration": "0",
                          "enableLoudnessAnalysis": "0",
                          "hidden": "0"}
    assert plex.posters["100"][0].startswith(b"\xff\xd8")


def test_one_button_when_a_film_needs_a_copy(client, plex, movies):
    odd = next(d for d in sorted(movies.iterdir()) if "Tide" in d.name) / "film.mkv"
    whole = odd.read_bytes()  # the other tests use it too
    try:
        film(odd, size="320x240")
        vid = make(client, copies=True)
        assert client.post(f"/api/virtual/{vid}/plex", json={}).status_code == 202
        assert client.core.worker.run_pending("light") == 0  # not before the copy is there
        assert client.core.worker.run_pending("heavy") == 2
    finally:
        odd.write_bytes(whole)
    now = client.get(f"/api/virtual/{vid}/plex").json()
    assert now["job"]["status"] == "done" and now["added"], now["job"]
    assert sum(f["converted"] for f in client.get(f"/api/virtual/{vid}").json()["films"]) == 1


@pytest.fixture
def ready_made(monkeypatch):
    """A ready-made cut of the two films in the library. Returns the cut."""
    ids = {"M901": 901, "M902": 902}
    monkeypatch.setattr(finder, "_titles", lambda: {
        "tide pool": [(2001, 901)], "tide pool two": [(2003, 902)]})
    cut = sharing.read({
        "schema": 2, "kind": "timeline", "title": "Both Tides", "series": {"title": "Both Tides"},
        "sources": {k: {"kind": "movie", "tmdb": n, "duration": 4} for k, n in ids.items()},
        "parts": [{"title": "All", "segments": [{"src": k, "start": 0, "end": 4} for k in ids]}]})
    monkeypatch.setattr(ReadyMade, "known", lambda self: {"tides": {"about": "", "cut": cut}})
    return cut


@pytest.fixture
def odd(movies):
    """The second film at another frame rate than the first."""
    file = movies / "Tide Pool Two (2003)" / "film.mkv"
    whole = file.read_bytes()  # the other tests use it too
    film(file, seconds=4, rate="30000/1001")
    yield file
    file.write_bytes(whole)


def from_ready(client) -> str:
    r = client.post("/api/virtual/from-cut", json={"ready": "tides"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def jobs(client, *kinds) -> list[dict]:
    """The jobs of these kinds, the oldest first."""
    return [j for j in reversed(client.core.jobs.list(limit=200)) if j["kind"] in kinds]


def test_one_button_for_a_ready_made_cut(client, plex, ready_made):
    """Its places are looked for before it is prepared, and Plex waits for all of it."""
    vid = from_ready(client)
    now = add(client, vid)
    v = client.get(f"/api/virtual/{vid}").json()
    assert v["state"] == "ready" and not any(f["converted"] for f in v["films"])
    assert now["job"]["status"] == "done" and now["added"], now["job"]


def test_one_button_for_all_of_them(client, plex, ready_made, monkeypatch):
    """Each is made and added. The ones without copies go first, one the library has only
    some films of is left out, and one that can't be made holds up none of the others."""
    cut = ready_made
    part = {**cut, "title": "Three Tides", "sources": {
        **cut["sources"], "M903": {"kind": "movie", "tmdb": 903, "duration": 4}}, "parts": [
            {**cut["parts"][0], "segments": [*cut["parts"][0]["segments"],
                                             {"src": "M903", "start": 0, "end": 4}]}]}
    all_of = {n: {"about": "", "cut": {**cut, "title": n}}
              for n in ("Big", "Broken", "New", "Tides")}
    monkeypatch.setattr(ReadyMade, "known",
                        lambda self: {**all_of, "part": {"about": "", "cut": part}})
    looked = {"Big": {"copies": {"films": ["x"], "size": 9, "duration": 8}},
              "Broken": {"copies": None}, "Tides": {"copies": None}}  # nobody has at New yet
    monkeypatch.setattr(client.core.virtual_sets, "known", lambda sid, films: looked.get(
        sid.removeprefix(finder.READY), {}))
    make_one = client.core.virtual.create_from_cut

    def made_from(raw, series="", ready=""):
        if ready == "Broken":
            raise AppError("its films are gone")
        return make_one(raw, series, ready)
    monkeypatch.setattr(client.core.virtual, "create_from_cut", made_from)

    r = client.post("/api/virtual/plex", json={})
    assert r.status_code == 202, r.text
    assert [m["title"] for m in r.json()["added"]] == ["Tides", "Big", "New"]
    assert r.json()["failed"] == [{"title": "Broken", "why": "its films are gone"}]
    waiting = client.get("/api/virtual/plex").json()["movies"]
    assert [(m["title"], m["status"]) for m in waiting] == [
        ("Tides", "queued"), ("Big", "queued"), ("New", "queued")]
    client.core.worker.run_pending()
    assert set(plex.items.values()) == {"Tides", "Big", "New"} and len(made(plex)) == 1
    assert {m["status"] for m in client.get("/api/virtual/plex").json()["movies"]} == {"done"}
    done = [j["title"] for j in jobs(client, "virtual_plex") if "is in Plex" in j["message"]]
    assert done == ["Add Tides to Plex", "Add Big to Plex", "Add New to Plex"]
    # pressed again: nothing is made a second time
    assert client.post("/api/virtual/plex", json={}).json()["added"] == []
    assert len(client.get("/api/virtual").json()["virtual"]) == 3


def test_the_page_says_how_far_they_are_and_what_failed(client, plex, ready_made, monkeypatch):
    vid = client.post("/api/virtual/plex", json={}).json()["added"][0]["id"]
    seen = []
    find = client.core.virtual._find_cuts

    def looking(row, ctx):
        ctx.progress(0.5)
        seen.extend(client.get("/api/virtual/plex").json()["movies"])
        return find(row, ctx)
    monkeypatch.setattr(client.core.virtual, "_find_cuts", looking)
    with monkeypatch.context() as m:
        m.setattr(client.core.in_plex, "find", lambda *a: None)  # Plex does not find it in time
        client.core.worker.run_pending()
    assert [(m["id"], m["status"], m["progress"]) for m in seen] == [(vid, "running", 0.5)]
    [left] = client.get("/api/virtual/plex").json()["movies"]
    assert left["status"] == "failed" and "Plex has not found" in left["message"]
    assert add(client, vid)["added"]
    assert [m["status"] for m in client.get("/api/virtual/plex").json()["movies"]] == ["done"]
    client.delete(f"/api/virtual/{vid}")
    assert client.get("/api/virtual/plex").json()["movies"] == []


def test_all_of_them_wait_until_plex_is_set_up(client, plex, ready_made, monkeypatch):
    monkeypatch.setattr(drives.Drive, "missing", staticmethod(
        lambda: [{"id": "rclone", "name": "rclone"}]))
    r = client.post("/api/virtual/plex", json={})
    assert r.status_code == 400 and "Install rclone first" in r.text
    assert client.get("/api/virtual").json()["virtual"] == []  # none is made for nothing


def test_one_button_makes_the_copies_a_ready_made_cut_needs(client, plex, ready_made, odd):
    """One film has another frame rate: it is converted without a question, then Plex has it."""
    assert not client.get("/api/virtual/ready").json()["ready"][0]["checked"]
    for _ in range(2):  # the second time it is still known
        client.post("/api/virtual/sets/look")
        client.core.worker.run_pending()
    [tile] = client.get("/api/virtual/ready").json()["ready"]  # it says so before that
    assert tile["checked"] and len(tile["copies"]["films"]) == 1
    vid = from_ready(client)
    now = add(client, vid)
    v = client.get(f"/api/virtual/{vid}").json()
    assert v["state"] == "ready" and [f["converted"] for f in v["films"]] == [False, True]
    assert now["job"]["status"] == "done" and now["added"], now["job"]
    assert list(plex.items.values()) == ["Both Tides"]
    assert 0 < v["extra"] <= tile["copies"]["size"]


def test_a_ready_made_cut_plays_the_copy_that_is_there(client, plex, ready_made, odd, monkeypatch):
    """Another movie has made it: it is not made a second time."""
    make(client, copies=True)
    client.core.worker.run_pending()
    monkeypatch.setattr(client.core.virtual.converted, "make", None)
    vid = from_ready(client)
    now = add(client, vid)
    v = client.get(f"/api/virtual/{vid}").json()
    assert v["state"] == "ready" and [f["converted"] for f in v["films"]] == [False, True]
    assert now["job"]["status"] == "done" and now["added"], now["job"]


def test_a_ready_made_cut_that_waits_for_copies_gets_them(client, plex, ready_made, odd,
                                                          monkeypatch):
    """One from before FansCut made them by itself, or whose copies were cancelled."""
    def stopped(*a):
        raise JobCancelled("cancelled")
    with monkeypatch.context() as m:
        m.setattr(client.core.virtual, "_convert", stopped)
        vid = from_ready(client)
        client.core.worker.run_pending()
    v = client.get(f"/api/virtual/{vid}").json()
    assert (v["state"], v["mends"]) == ("blocked", True)
    now = add(client, vid)
    assert now["job"]["status"] == "done" and now["added"], now["job"]
    assert not client.get(f"/api/virtual/{vid}").json()["mends"]


def test_a_film_that_was_replaced_gets_its_copy_by_itself(client, plex, ready_made, movies):
    """A quick job prepares it again; the copy is made in one with the renders."""
    vid = from_ready(client)
    add(client, vid)
    file = movies / "Tide Pool Two (2003)" / "film.mkv"
    whole = file.read_bytes()
    try:
        film(file, seconds=4, rate="30000/1001")
        client.post(f"/api/virtual/{vid}/prepare")
        assert client.core.worker.run_pending("light") == 1
        v = client.get(f"/api/virtual/{vid}").json()
        assert v["state"] == "preparing"
        client.core.worker.run_pending()
        v = client.get(f"/api/virtual/{vid}").json()
        now = client.get(f"/api/virtual/{vid}/plex").json()
    finally:
        file.write_bytes(whole)
    assert v["state"] == "ready" and [f["converted"] for f in v["films"]] == [False, True]
    assert (now["old"], now["job"]["status"]) == (False, "done")  # Plex has the new one


def test_a_copy_that_fails_is_not_tried_for_ever(client, plex, ready_made, odd, monkeypatch):
    tried = []

    def make(*a, **kw):
        tried.append(1)
        raise copies.CopyError("the encoder gave up")
    monkeypatch.setattr(client.core.virtual.converted, "make", make)
    vid = from_ready(client)
    job = add(client, vid)["job"]
    assert job["status"] == "failed" and "Its page says why" in job["message"]
    v = client.get(f"/api/virtual/{vid}").json()
    assert (v["state"], v["mends"], len(tried)) == ("blocked", False, 1)
    assert "the encoder gave up" in v["films"][1]["fix"]["why"]
    add(client, vid)  # asked again: nothing has changed
    assert len(tried) == 1
    client.post(f"/api/virtual/{vid}/prepare")  # "Check again" does try once more
    client.core.worker.run_pending()
    assert len(tried) == 2 and not made(plex)
    assert not [j for j in client.core.jobs.list(limit=200) if j["status"] in ("queued", "running")]


def test_a_movie_the_user_put_together_asks_before_it_copies(client, plex, odd):
    """Copies take room on the disk: Add to Plex leaves that to the user."""
    vid = make(client)
    job = add(client, vid)["job"]
    assert job["status"] == "failed" and "Its page says why" in job["message"]
    v = client.get(f"/api/virtual/{vid}").json()
    assert (v["state"], v["mends"]) == ("blocked", False)
    assert v["films"][1]["fix"]["size"] and not any(f["converted"] for f in v["films"])
    assert not made(plex) and not any(j["payload"].get("copies") for j in jobs(client, service.KIND))


def test_the_movie_in_plex_is_not_taken_for_a_film(client, plex):
    before = client.get("/api/library/movies").json()["movies"]
    add(client, make(client))
    client.core.library.cache.clear()
    listed = client.get("/api/library/movies").json()["movies"]
    assert [m["key"] for m in listed] == [m["key"] for m in before]
    assert "Metadata" in plex.answer("GET", "/library/sections/2/all", {}, None)  # Plex has it


def test_again_brings_plex_up_to_date_without_a_second_library(client, plex):
    vid = make(client)
    add(client, vid)
    assert add(client, vid)["job"]["status"] == "done"
    assert len(made(plex)) == 1

    client.put(f"/api/virtual/{vid}", json={"style": "plain"})
    client.put(f"/api/virtual/{vid}", json={"cover": "fan"})
    assert client.get(f"/api/virtual/{vid}/plex").json()["old"]
    sent = len(plex.posters["100"])
    client.core.worker.run_pending()  # preparing it again asks for Plex too
    now = client.get(f"/api/virtual/{vid}/plex").json()
    assert (now["old"], now["job"]["status"]) == (False, "done")
    assert len(plex.posters["100"]) == sent + 1


@pytest.mark.parametrize("takes", [{OLD}, {("com.plexapp.agents.none", "Plex Video Files")}])
def test_older_and_newer_plex_name_the_library_kind_differently(client, plex, takes):
    plex.takes = takes
    assert add(client, make(client))["added"]["library"] == plexes.LIBRARY
    assert (plex.sections[-1]["agent"], plex.sections[-1]["scanner"]) in takes


def test_a_kind_the_user_already_has_is_tried_first(client, plex):
    kind = ("some.new.agents.none", "Some New Scanner")
    plex.takes = {kind}
    plex.library("Home videos", kind)
    plex.sections[-1]["Location"] = [{"path": "D:\\home"}]
    assert add(client, make(client))["job"]["status"] == "done"
    assert [(q["agent"], q["scanner"]) for q in made(plex)] == [kind]


def test_a_library_made_by_hand_is_used_and_left_as_it_is(client, plex):
    plex.library("My virtual films")
    plex.sections[-1]["Location"] = [{"path": "v:"}]
    now = add(client, make(client))
    assert now["added"]["library"] == "My virtual films"
    assert made(plex) == [] and plex.prefs["enableBIFGeneration"] == "1"
    assert "turn off video previews" in now["added"]["notes"][0]


def at(plex, key: int) -> list[str]:
    return [f["path"] for f in plex.sections[key - 1]["Location"]]


def move(client, plex, monkeypatch, root: str):
    """The drive comes back under another letter."""
    def start(self):
        self.save(on=True, at=root.rstrip("\\"))
        plex.root, plex.drive = root, client.core.virtual.folders()
        return root
    monkeypatch.setattr(drives.Drive, "start", start)


def test_another_letter_moves_the_library_with_every_movie(client, plex, monkeypatch):
    one, two = make(client), make(client, title="Tides Again")
    add(client, one)
    add(client, two)
    move(client, plex, monkeypatch, "W:\\")
    plex.gone = {"V:\\"}
    assert add(client, one)["job"]["status"] == "done"
    assert (len(made(plex)), at(plex, 2)) == (1, ["W:\\"])
    # the other one has a new place in Plex too, and was looked up there
    assert {i["ref"]: i["detail"]["root"] for i in client.core.plex_items(plexes.ITEM)} == {
        one: "W:\\", two: "W:\\"}


def test_the_old_letter_stays_when_something_else_has_it_now(client, plex, monkeypatch):
    vid = make(client)
    add(client, vid)
    move(client, plex, monkeypatch, "W:\\")
    add(client, vid)
    assert (len(made(plex)), at(plex, 2)) == (1, ["V:\\", "W:\\"])


def test_a_second_fanscut_shares_the_library_of_the_first(client, plex):
    plex.library(plexes.LIBRARY)
    plex.sections[-1]["Location"] = [{"path": "X:\\"}]
    plex.gone = {"X:\\"}  # that one is not running now: its movies stay
    now = add(client, make(client))
    assert now["job"]["status"] == "done" and now["added"]["library"] == plexes.LIBRARY
    assert (made(plex), at(plex, 2)) == ([], ["X:\\", "V:\\"])


def test_only_a_library_of_that_kind_is_shared(client, plex):
    plex.library(plexes.LIBRARY, ("tv.plex.agents.movie", "Plex Movie"))
    plex.sections[-1]["Location"] = [{"path": "D:\\films"}]
    add(client, make(client))
    assert (len(made(plex)), at(plex, 2)) == (1, ["D:\\films"])


def test_a_plex_that_refuses_the_folder_gets_a_new_library(client, plex):
    plex.library(plexes.LIBRARY)
    plex.sections[-1]["Location"] = [{"path": "X:\\"}]
    plex.edits = False
    assert add(client, make(client))["job"]["status"] == "done"
    assert (len(made(plex)), at(plex, 2)) == (1, ["X:\\"])


def test_when_plex_takes_no_library_it_says_how_to_add_one(client, plex):
    plex.takes = set()
    job = add(client, make(client))["job"]
    assert job["status"] == "failed"
    assert "type Other Videos" in job["message"] and "V:\\" in job["message"]


def test_when_plex_never_finds_it(client, plex, monkeypatch):
    monkeypatch.setattr(plexes, "FOUND_IN", 0.0)
    vid = make(client)
    client.core.worker.run_pending()
    monkeypatch.setattr(FakePlex, "answer", lambda self, method, path, q, body, was=FakePlex.answer:
                        {} if path.endswith("/refresh") else was(self, method, path, q, body))
    assert "has not found All the Tides yet" in add(client, vid)["job"]["message"]
    plex.drive = []
    monkeypatch.setattr(drives.Drive, "names", lambda self, at: {"All the Tides"})
    monkeypatch.setattr(drives.Drive, "start", lambda self: "V:\\")
    assert "Plex can't open V:\\" in add(client, vid)["job"]["message"]


def test_a_movie_that_cannot_play_is_not_added(client, plex):
    vid = make(client)
    client.core.worker.run_pending()
    client.core.db.execute("UPDATE virtuals SET built = '{}'")
    assert "can't play yet" in add(client, vid)["job"]["message"]
    assert not made(plex)


def test_a_film_that_changed_since_is_said_at_once(client, plex):
    vid = make(client)
    client.core.worker.run_pending()
    built = json.loads(client.core.db.query("SELECT built FROM virtuals")[0]["built"])
    built["parts"][0]["mtime"] -= 60
    client.core.db.execute("UPDATE virtuals SET built = ?", (json.dumps(built),))
    assert "has changed; open this movie in FansCut" in add(client, vid)["job"]["message"]
    assert not made(plex)


def test_deleting_the_movie_asks_plex_to_look_again(client, plex):
    vid = make(client)
    add(client, vid)
    plex.scanned.clear()
    client.delete(f"/api/virtual/{vid}")
    assert plex.scanned == [("2", "")]
    assert client.core.plex_items(plexes.ITEM) == []


def test_plex_on_another_computer_needs_the_folder_once(client, plex, monkeypatch):
    monkeypatch.setattr(plexes, "is_here", lambda url: False)
    client.core.in_plex._here = ("", False)
    vid = make(client)
    client.core.worker.run_pending()
    r = client.post(f"/api/virtual/{vid}/plex", json={})
    assert r.status_code == 400 and "which folder" in r.json()["detail"]
    plex.root, plex.drive = "/mnt/fanscut", ["All the Tides"]
    now = add(client, vid, folder=" /mnt/fanscut ")
    assert now["job"]["status"] == "done" and now["folder"] == "/mnt/fanscut" and now["ready"]
    assert not now["drive"]["on"]  # FansCut's own drive has no part in it


def test_what_is_missing_is_said_before_anything_is_queued(client, monkeypatch):
    monkeypatch.setattr(drives.Drive, "missing", staticmethod(lambda: [drives.RCLONE,
                                                                       drives.WINFSP]))
    vid = make(client)
    now = client.get(f"/api/virtual/{vid}/plex").json()
    assert ([m["name"] for m in now["missing"]], now["ready"]) == (["rclone", "WinFsp"], False)
    r = client.post(f"/api/virtual/{vid}/plex", json={})
    assert r.json()["detail"] == "Install rclone and WinFsp first"
    monkeypatch.setattr(drives.Drive, "missing", staticmethod(lambda: []))
    monkeypatch.setattr(drives.Drive, "shut_out", staticmethod(lambda: True))
    now = client.get(f"/api/virtual/{vid}/plex").json()
    assert now["shut_out"] and not now["ready"]
    r = client.post(f"/api/virtual/{vid}/plex", json={})
    assert r.status_code == 400 and "user_allow_other" in r.json()["detail"]
    client.core.cfg.library.plex.token = ""
    assert not client.get("/api/virtual/plex").json()["set_up"]
    assert "Settings" in client.post(f"/api/virtual/{vid}/plex", json={}).json()["detail"]


# -- the drive ------------------------------------------------------------------------------

class Movies:
    def folders(self):
        return ["All the Tides"]


class LittleCore:
    def __init__(self, cfg):
        self.cfg, self.virtual = cfg, Movies()


@pytest.fixture
def drive(cfg, tmp_path, monkeypatch):
    """A drive whose rclone is a small program that makes the folder and stays."""
    Path(cfg.data_dir).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(drives, "PAUSE", 0.05)
    monkeypatch.setattr(drives.Drive, "missing", staticmethod(lambda: []))
    monkeypatch.setattr(drives.Drive, "_free_place", lambda self: str(tmp_path / "mount"))
    program = ("import os, sys, time\nos.makedirs(sys.argv[1] + '/All the Tides', exist_ok=True)"
               "\ntime.sleep(60)")
    monkeypatch.setattr(drives.Drive, "_command",
                        lambda self, at: [sys.executable, "-c", program, at])
    d = drives.Drive(LittleCore(cfg))
    yield d
    d.close()


def until(ask, seconds=20.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if ask():
            return True
        time.sleep(0.05)
    return False


def test_the_drive_starts_comes_back_and_stops(drive, tmp_path):
    assert drive.start() == str(tmp_path / "mount")
    assert drive.saved() == {"on": True, "at": str(tmp_path / "mount"), "folder": ""}
    first = drive._proc
    assert drive.start() and drive._proc is first  # on already: the same one
    first.kill()
    assert until(lambda: drive._proc is not first and drive.running())
    again = drive._proc
    drive.close()  # with FansCut: it is on again next time
    assert again.poll() is not None and not drive.running() and drive.saved()["on"]
    drive.off()
    assert drive.saved()["on"] is False and drive.saved()["at"] == ""


def test_a_drive_that_fails_says_why(drive, monkeypatch):
    said = "2026/12/26 05:00:00 CRITICAL: Fatal error: cannot find winfsp"
    monkeypatch.setattr(drives.Drive, "_command",
                        lambda self, at: [sys.executable, "-c", f"print({said!r})"])
    with pytest.raises(AppError, match="did not start: Fatal error: cannot find winfsp"):
        drive.start()
    assert not drive.running() and not drive.saved()["on"]


def test_the_key_is_not_on_the_command_line(cfg, monkeypatch):
    monkeypatch.setattr(drives, "find_rclone", lambda: "rclone")
    cfg.server.auth, cfg.server.api_key, cfg.server.viewer_key = "api_key", "all", 'look,"only'
    cfg.server.host, cfg.server.port = "0.0.0.0", 7000
    d = drives.Drive(LittleCore(cfg))
    command = d._command("V:")
    assert "http://127.0.0.1:7000/api/virtual/drive/" in command and "--read-only" in command
    assert not any("look" in part for part in command)
    assert d._environment()["RCLONE_HTTP_HEADERS"] == 'X-Api-Key,"look,""only"'
    d.listening = ("::1", 7001)  # from the command line, not the settings
    assert d.address() == "http://[::1]:7001/api/virtual/drive/"


def test_rclone_is_found_where_an_app_does_not_look(monkeypatch, tmp_path):
    monkeypatch.setattr(drives, "WINDOWS", False)
    monkeypatch.setattr(drives, "BINS", (str(tmp_path / "none"), str(tmp_path)))
    monkeypatch.setenv("PATH", str(tmp_path / "system"))
    assert drives.find_rclone() is None
    program = tmp_path / ("rclone.bat" if sys.platform == "win32" else "rclone")
    program.write_text("")
    program.chmod(0o755)
    assert Path(drives.find_rclone()).samefile(program)


def test_a_crashed_drive_is_taken_away_first(monkeypatch, tmp_path):
    at, ran, real = tmp_path / "drive", [], os.stat
    dead = {str(at)}

    def look(path, *args, **kwargs):
        if str(path) in dead:
            raise OSError(errno.ENOTCONN, "Transport endpoint is not connected")
        return real(path, *args, **kwargs)

    def run(command, **_):
        ran.append(command)
        dead.clear()
    monkeypatch.setattr(drives, "WINDOWS", False)
    monkeypatch.setattr(drives.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(drives.subprocess, "run", run)
    monkeypatch.setattr(drives.os, "stat", look)
    drives.Drive._tidy(str(at))
    assert ran == [["/bin/fusermount3", "-uz", str(at)]] and at.is_dir()
    drives.Drive._tidy(str(at))  # a folder that is fine is left alone
    assert len(ran) == 1


def test_the_user_plex_runs_as(monkeypatch, tmp_path):
    monkeypatch.setattr(drives, "PROC", tmp_path)
    assert drives.plex_user() is None
    (tmp_path / "1").mkdir()  # one that just ended
    (tmp_path / "1" / "status").write_text("")
    assert drives.plex_user() is None
    for pid, name, user in (("2", "init", 0), ("20", "Plex Media Serv", 997), ("x", "Plex", 5)):
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "status").write_text(f"Name:\t{name}\nState:\tS\nUid:\t{user}\t{user}\n")
    assert drives.plex_user() == 997


@pytest.mark.skipif(sys.platform != "linux", reason="other systems have one user for both")
def test_plex_gets_a_drive_it_can_reach(monkeypatch, cfg, tmp_path):
    home, tmp = tmp_path / "home", tmp_path / "tmp"
    home.mkdir(mode=0o750)
    tmp.mkdir()
    monkeypatch.setattr(drives, "OPEN", tmp)
    cfg.paths.data_dir = str(home / "data")
    d, let_in = drives.Drive(LittleCore(cfg)), [False]
    monkeypatch.setattr(drives, "_others_may_look", lambda: let_in[0])
    monkeypatch.setattr(drives, "plex_user", lambda: os.geteuid() + 1)
    assert d.shut_out() and d._free_place() == str(home / "data" / "drive")
    let_in[0] = True
    place = Path(d._free_place())
    assert not d.shut_out() and place.parent == tmp and place.is_dir()
    assert d._free_place() == str(place)  # always the same one, so Plex keeps its movies
    place.rmdir()
    place.symlink_to(home)  # someone else was first
    with pytest.raises(AppError, match="belongs to someone else"):
        d._free_place()


def test_which_computer_plex_runs_on(monkeypatch):
    if Path("/.dockerenv").exists():
        pytest.skip("in a container nothing else is here")
    assert plexes.is_here("http://localhost:32400") and plexes.is_here("http://127.0.0.1:32400")
    assert not plexes.is_here("http://192.0.2.7:32400")  # an address nobody has
    assert not plexes.is_here("http://no-such-host.invalid:32400")


def test_paths_are_written_as_the_computer_with_plex_writes_them():
    assert plexes.inside("V:\\", "A", "A.mkv") == "V:\\A\\A.mkv"
    assert plexes.inside("/mnt/fanscut/", "A") == "/mnt/fanscut/A"
    assert plexes.same_folder("v:", "V:\\") and not plexes.same_folder("V:\\", "W:\\")
