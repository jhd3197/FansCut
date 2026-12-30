"""Virtual movies through the API: create, prepare, play from the drive, change, delete."""

import hashlib
import io
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from fanscut.server import create_app
from fanscut.virtual import finder, service
from tests.conftest import needs_ffmpeg
from tests.test_virtual import X264, film, frames

pytestmark = needs_ffmpeg
NAMES = ("Tide Pool (2001) {tmdb-901}", "Tide Pool Two (2003) {tmdb-902}",
         "Tide Pool Three (2005) {tmdb-903}")


@pytest.fixture(scope="module")
def films(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("films")
    for i, name in enumerate(NAMES):
        film(root / name / "film.mkv", tone=300 + 200 * i,
             video=(*X264, "-refs", str(i + 1), "-bf", "2"))
    return root


def digest(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*.mkv"))}


@pytest.fixture
def library(films, tmp_path) -> Path:
    shutil.copytree(films, tmp_path / "movies")
    return tmp_path / "movies"


@pytest.fixture
def client(cfg, tmp_path, library):
    cfg.library.movies.path = str(library)
    cfg.catalogues.offline = True
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        c.core = c.app.state.core  # type: ignore[attr-defined]
        yield c


def keys(client) -> list[str]:
    ms = client.get("/api/library/movies").json()["movies"]
    return [m["key"] for m in sorted(ms, key=lambda m: m["year"])]


def make(client, **body) -> dict:
    """Create one and run its prepare job."""
    r = client.post("/api/virtual", json={"title": "All the Tides", "movies": keys(client), **body})
    assert r.status_code == 201, r.text
    assert r.json()["state"] == "preparing"
    client.core.worker.run_pending()
    return client.get(f"/api/virtual/{r.json()['id']}").json()


def test_three_films_play_as_one(client, library, tmp_path):
    before = digest(library)
    v = make(client)
    assert v["state"] == "ready", v
    assert v["file"] == "All the Tides/All the Tides.mkv"
    # nothing cut yet: 3 films of 8 s and 2 intermissions of 12 s
    assert v["duration"] == pytest.approx(3 * 8 + 2 * 12, abs=1.5)
    assert v["extra"] < v["size"]
    assert [f["credits"] for f in v["films"]] == [None, None, None]

    r = client.put(f"/api/virtual/{v['id']}", json={
        "credits_seconds": 1, "intermission_seconds": 3,
        "films": [{"key": f["key"], "credits": 3.0} for f in v["films"]]})
    assert r.status_code == 200 and r.json()["state"] == "preparing"
    assert r.json()["served"]  # the earlier version still plays while this one is made
    client.core.worker.run_pending()
    v = client.get(f"/api/virtual/{v['id']}").json()
    # two films stop about 4 s in, the last one plays to its end whatever its credits say
    assert v["duration"] == pytest.approx(4.5 + 3 + 4.5 + 3 + 8, abs=2.5)
    got = client.get(f"/api/virtual/drive/{v['file']}")
    out = tmp_path / "joined.mkv"
    out.write_bytes(got.content)
    whole = frames(out)
    assert whole[-192:] == frames(library / NAMES[2] / "film.mkv")
    first = frames(library / NAMES[0] / "film.mkv")
    assert whole[:90] == first[:90]
    assert digest(library) == before  # the films were only read


def test_the_drive_lists_and_serves_byte_ranges(client):
    v = make(client, title="Tides: 100% & more?")
    folder = v["file"].split("/")[0]
    assert folder == "Tides 100% & more"
    top = client.get("/api/virtual/drive/")
    assert re.findall(r'href="([^"]+)"', top.text) == ["Tides%20100%25%20%26%20more/"]
    inside = client.get("/api/virtual/drive/Tides%20100%25%20%26%20more/")
    link = re.findall(r'href="([^"]+)"', inside.text)
    assert link == ["Tides%20100%25%20%26%20more.mkv", "poster.jpg"]
    url = f"/api/virtual/drive/Tides%20100%25%20%26%20more/{link[0]}"

    head = client.head(url)
    size = int(head.headers["content-length"])
    assert head.status_code == 200 and head.content == b"" and size == v["size"]
    assert head.headers["accept-ranges"] == "bytes" and head.headers["last-modified"]
    whole = client.get(url).content
    assert len(whole) == size
    for asked, first, last in (("bytes=0-99", 0, 99), ("bytes=5000-", 5000, size - 1),
                               ("bytes=-50", size - 50, size - 1),
                               (f"bytes=100-{size + 9}", 100, size - 1)):
        r = client.get(url, headers={"Range": asked})
        assert r.status_code == 206, asked
        assert r.headers["content-range"] == f"bytes {first}-{last}/{size}"
        assert r.content == whole[first:last + 1]
    r = client.get(url, headers={"Range": f"bytes={size}-"})
    assert r.status_code == 416 and r.headers["content-range"] == f"bytes */{size}"
    assert client.get("/api/virtual/drive/Nope/").status_code == 404
    assert client.get("/api/virtual/drive/Nope/Nope.mkv").status_code == 404
    assert client.get("/api/virtual/drive/..%2f..%2fconfig.yaml").status_code == 404


def test_a_film_that_does_not_fit_is_named_and_can_be_left_out(client, library):
    big = library / NAMES[1] / "film.mkv"
    film(big, size="320x240")
    v = make(client)
    assert v["state"] == "blocked" and not v["served"]
    assert v["problems"] == [{"film": 1, "text": "it has a 320x240 picture; "
                                                 "the others have a 160x120 picture"}]
    assert client.get("/api/virtual/drive/").text.count("href") == 0
    kept = [{"key": f["key"]} for i, f in enumerate(v["films"]) if i != 1]
    client.put(f"/api/virtual/{v['id']}", json={"films": kept})
    client.core.worker.run_pending()
    assert client.get(f"/api/virtual/{v['id']}").json()["state"] == "ready"


def test_other_containers_are_refused_by_name(client, library):
    d = library / NAMES[0]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(d / "film.mkv"), "-map", "0:v",
                    "-bsf:v", "h264_mp4toannexb", "-c", "copy", str(d / "film.avi")], check=True)
    (d / "film.mkv").unlink()
    client.post("/api/library/refresh")
    v = make(client)
    assert v["problems"] == [{"film": 0, "text": "its file is AVI: only MKV and MP4 films can be "
                                                 "joined so far"}]


def test_an_mp4_plays_among_mkvs(client, library):
    d = library / NAMES[1]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(d / "film.mkv"), "-map", "0",
                    "-c", "copy", "-c:s", "mov_text", str(d / "film.mp4")], check=True)
    want = frames(d / "film.mkv")
    (d / "film.mkv").unlink()
    client.post("/api/library/refresh")
    v = make(client)
    assert v["state"] == "ready" and v["problems"] == []
    out = library.parent / "joined.mkv"
    out.write_bytes(client.get(f"/api/virtual/drive/{v['file']}").content)
    got = frames(out)
    assert any(got[k:k + len(want)] == want for k in range(len(got) - len(want) + 1))


def test_a_replaced_film_is_noticed(client, library, monkeypatch):
    v = make(client)
    url = f"/api/virtual/drive/{v['file']}"
    path = library / NAMES[2] / "film.mkv"
    film(path, seconds=5, video=(*X264, "-refs", "2"))
    assert client.get(f"/api/virtual/{v['id']}").json()["state"] == "changed"
    r = client.get(url)
    assert r.status_code == 400 and "has changed" in r.json()["detail"]
    assert client.post(f"/api/virtual/{v['id']}/prepare").status_code == 202
    client.core.worker.run_pending()
    again = client.get(f"/api/virtual/{v['id']}").json()
    assert again["state"] == "ready" and again["duration"] < v["duration"] - 2
    assert client.head(url).status_code == 200
    film(path, seconds=6)  # while it plays: noticed at the next look at the files
    monkeypatch.setattr(service, "LOOK_AGAIN", 0)
    assert client.get(url).status_code == 400
    path.unlink()
    assert "can't be opened" in client.get(url).json()["detail"]


def test_it_plays_after_a_restart_without_the_library(client, cfg, tmp_path, library):
    v = make(client)
    want = client.get(f"/api/virtual/drive/{v['file']}").content
    cfg.library.movies.path = str(tmp_path / "gone")
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        assert c.get(f"/api/virtual/drive/{v['file']}").content == want


def test_names_are_unique_and_requests_are_checked(client, library):
    v = make(client)
    second = client.post("/api/virtual", json={"title": "All the Tides", "movies": keys(client)})
    assert second.json()["title"] == "All the Tides (2)"
    ks = keys(client)
    for body, status in (({"movies": ks[:1]}, 400), ({"movies": [ks[0], ks[0]]}, 400),
                         ({"movies": [*ks, "foldermovie:nope"]}, 404), ({"title": "  "}, 400)):
        assert client.post("/api/virtual", json={
            "title": "x", "movies": ks, **body}).status_code == status, body
    url = f"/api/virtual/{v['id']}"
    assert client.put(url, json={"films": [{"key": k, "credits": 900} for k in ks]}
                      ).status_code == 400  # past the film's end
    assert client.put(url, json={"credits_seconds": -1}).status_code == 422
    assert client.put(url, json={"title": "Just Tides"}).json()["file"].startswith("Just Tides/")
    assert client.get("/api/virtual/nope").status_code == 404


def test_my_cuts_lists_it_and_delete_leaves_the_films(client, library, tmp_path):
    before = digest(library)
    v = make(client)
    row = next(c for c in client.get("/api/cuts").json()["cuts"] if c["kind"] == "virtual")
    assert row["id"] == v["id"] and row["tmdb_ids"] == [901, 902, 903] and row["served"]
    assert list((tmp_path / "data" / "virtual" / v["id"]).glob("*.mkv"))
    deleted = client.delete(f"/api/virtual/{v['id']}")
    assert deleted.json() == {"ok": True}
    assert not (tmp_path / "data" / "virtual" / v["id"]).exists()
    assert client.core.db.query("SELECT * FROM mkv_facts") == []
    assert client.get("/api/virtual").json() == {"virtual": []}
    assert digest(library) == before


def test_the_drive_needs_the_key_when_auth_is_on(client):
    v = make(client)
    client.core.cfg.server.auth = "api_key"
    client.core.cfg.server.viewer_key = "look-only"
    url = f"/api/virtual/drive/{v['file']}"
    assert client.get(url).status_code == 401
    assert client.head(url, headers={"X-Api-Key": "look-only"}).status_code == 200


# -- another copy of a film -------------------------------------------------------------
def test_a_copy_that_fits_better_is_played_and_can_be_changed(client, library, tmp_path):
    """Film 1 has a cartoon-shaped copy and one with black bars, no Spanish audio and its
    subtitles where the others have Spanish: only the second can join them."""
    d = library / NAMES[0]
    film(d / "film.mkv", size="160x160", video=(*X264, "-qp", "1"))  # the larger file
    film(d / "film.v2.mkv", seconds=10, tone=350, audio=("ac3",), langs=("eng",),
         extra=("-vf", "pad=160:184:0:32:black"))
    v = make(client)
    assert v["state"] == "ready", v["problems"]
    one = v["films"][0]
    assert one["playing"] == "film.v2.mkv" and one["duration"] == pytest.approx(10, abs=.2)
    assert [c["name"] for c in one["copies"]] == ["film.mkv", "film.v2.mkv"]
    assert [n["film"] for n in v["notes"]] == [0, 0]  # its bars, and the copy
    assert v["warnings"] == ["Tide Pool has no Spanish audio: its English audio plays on the "
                             "Spanish track."]
    url = f"/api/virtual/drive/{v['file']}"
    whole = client.get(url).content
    client.core.virtual._layouts.clear()  # as after a restart: built from what is stored
    assert client.get(url).content == whole
    out = tmp_path / "joined.mkv"
    out.write_bytes(whole)
    assert len(frames(out)) == 240 + 288 + 192 + 288 + 192
    # frames to pick credits from come from the copy that plays: the other ends at 8 s
    frame = f"/api/virtual/{v['id']}/films/0/frame"
    assert client.get(frame, params={"t": 9}).headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/virtual/{v['id']}/films/9/frame", params={"t": 1}).status_code == 404

    # credits picked in one copy stay with it, even where another would now do
    films = [{"key": f["key"], "credits": 9 if i == 0 else None} for i, f in enumerate(v["films"])]
    r = client.put(f"/api/virtual/{v['id']}", json={"films": films, "credits_seconds": 0}).json()
    assert r["films"][0]["file"] == "film.v2.mkv"
    films[0] = {"key": films[0]["key"], "file": "film.mkv"}
    client.put(f"/api/virtual/{v['id']}", json={"films": films})
    client.core.worker.run_pending()
    v = client.get(f"/api/virtual/{v['id']}").json()
    assert v["state"] == "blocked" and "160x160 picture" in v["problems"][0]["text"]
    films[0]["file"] = "../film.mkv"
    assert client.put(f"/api/virtual/{v['id']}", json={"films": films}).status_code == 404


# -- covers -----------------------------------------------------------------------------
def picture(path: Path, size: tuple[int, int], colour: str) -> None:
    Image.new("RGB", size, colour).save(path)


def test_covers_are_made_of_the_films_posters(client, library):
    for name, colour in zip(NAMES, ("red", "green", "blue"), strict=True):
        picture(library / name / "poster.jpg", (400, 600), colour)
        picture(library / name / "fanart.jpg", (640, 360), colour)
    v = make(client)
    url = f"/api/virtual/{v['id']}/cover"
    r = client.get(url)
    first = Image.open(io.BytesIO(r.content))
    assert r.headers["content-type"] == "image/jpeg" and first.size == (1000, 1500)
    at = [first.getpixel((x, 600)) for x in (100, 500, 900)]
    assert [max(range(3), key=p.__getitem__) for p in at] == [0, 1, 2]  # in playing order
    looks = {c["id"]: client.get(url, params={"style": c["id"]}).content for c in v["covers"]}
    assert len(looks) == 4 and len(set(looks.values())) == 4 and looks[v["cover"]] == r.content
    assert client.get(url, params={"style": "nope"}).status_code == 400

    # choosing one is not a reason to prepare the movie again
    jobs = len(client.get("/api/jobs").json()["jobs"])
    one = f"film:{v['films'][1]['key']}"
    now = client.put(f"/api/virtual/{v['id']}", json={"cover": one}).json()
    assert now["state"] == "ready" and now["cover"] == one and now["cover_v"] != v["cover_v"]
    assert len(client.get("/api/jobs").json()["jobs"]) == jobs
    alone = Image.open(io.BytesIO(client.get(url).content))
    assert alone.getpixel((200, 300))[1] > 100 > alone.getpixel((200, 300))[0]

    # players find it next to the movie
    folder = "/api/virtual/drive/All the Tides/"
    assert re.findall(r'href="([^"]+)"', client.get(folder).text) == [
        "All%20the%20Tides.mkv", "poster.jpg", "fanart.jpg"]
    assert client.get(folder + "poster.jpg").content == client.get(url).content
    head = client.head(folder + "poster.jpg")
    assert int(head.headers["content-length"]) == len(client.get(url).content)
    part = client.get(folder + "poster.jpg", headers={"Range": "bytes=10-19"})
    assert part.status_code == 206 and part.content == client.get(url).content[10:20]
    wide = Image.open(io.BytesIO(client.get(folder + "fanart.jpg").content))
    assert wide.size == (1920, 1080)


def test_a_cover_survives_the_library_being_away(client, library, monkeypatch):
    for name in NAMES:
        picture(library / name / "poster.jpg", (400, 600), "red")
    v = make(client)
    url = f"/api/virtual/{v['id']}/cover"
    before = client.get(url).content
    monkeypatch.setattr(client.core.art, "get", lambda *a, **k: None)
    assert client.get(url).content == before
    # and films that never had one get their name on a plain sheet
    plain = client.get(url, params={"style": "grid"})
    assert plain.status_code == 200 and plain.content != before


# -- finding series ---------------------------------------------------------------------
@pytest.fixture
def series(monkeypatch):
    tides = finder.Series("tmdb-9", "Tide Pool", (
        (901, "Tide Pool", 2001), (902, "Tide Pool Two", 2003), (903, "Tide Pool Three", 2005),
        (904, "Tide Pool Four", 2009)))
    monkeypatch.setattr(finder, "known_series", lambda: (
        tides, finder.Series("Q1", "Tide Pool trilogy", tides.films[:3]),
        finder.Series("Q2", "Something Else", ((1, "One", 1990), (2, "Two", 1992)))))


def look(client) -> list[dict]:
    assert client.post("/api/virtual/sets/look").status_code == 202
    client.core.worker.run_pending()
    return client.get("/api/virtual/sets").json()["sets"]


def test_series_in_the_library_are_found_and_checked(client, library, series, monkeypatch):
    [s] = client.get("/api/virtual/sets").json()["sets"]  # the same films only once
    assert (s["id"], s["name"], s["state"]) == ("Q1", "Tide Pool trilogy", "unchecked")
    [s] = look(client)
    assert s["state"] == "ready" and s["duration"] == pytest.approx(24, abs=.5)
    assert [f["title"] for f in s["films"]] == ["Tide Pool", "Tide Pool Two", "Tide Pool Three"]
    assert s["joined"] is None

    checked = []
    real = client.core.virtual_sets._check
    monkeypatch.setattr(client.core.virtual_sets, "_check",
                        lambda *a: checked.append(1) or real(*a))
    look(client)
    assert not checked  # nothing changed: nothing is read again
    film(library / NAMES[2] / "film.mkv", size="320x240")
    [s] = look(client)
    assert checked and s["state"] == "some"
    assert s["fits"] == [f["key"] for f in s["films"][:2]]
    assert s["problems"][0]["film"] == 2
    third = [f["key"] for f in s["films"]][2]
    assert s["copies"]["films"] == [third] and s["copies"]["size"] > 10_000
    assert s["copies"]["duration"] > s["duration"] + 5

    v = make(client, title=s["name"], movies=s["fits"])
    assert v["state"] == "ready"
    [s] = client.get("/api/virtual/sets").json()["sets"]
    assert s["joined"] == {"id": v["id"], "title": "Tide Pool trilogy", "films": 2}


def test_every_reason_is_named_when_no_two_films_fit(client, library, series):
    d = library / NAMES[0]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(d / "film.mkv"), "-map", "0:v",
                    "-bsf:v", "h264_mp4toannexb", "-c", "copy", str(d / "film.avi")], check=True)
    (d / "film.mkv").unlink()
    film(library / NAMES[2] / "film.mkv", size="320x240")
    client.post("/api/library/refresh")
    [s] = look(client)
    assert s["state"] == "blocked" and s["fits"] == []
    assert "AVI" in s["problems"][0]["text"] and s["problems"][0]["film"] == 0
    assert any("picture" in p["text"] and p["film"] in (1, 2) for p in s["problems"][1:])
    # both reasons are known at once, so one go makes all the copies it takes
    assert len(s["copies"]["films"]) == 2
    v = make(client, copies=True)
    assert v["state"] == "ready" and v["problems"] == []
    assert sorted(f["id"] for f in v["films"] if f["converted"]) == sorted(s["copies"]["films"])
    assert sum(f["converted"] for f in v["films"]) == 2
    assert [j for j in client.core.jobs.list(limit=50) if j["kind"] == service.COPIES] == []


def test_a_change_while_copies_are_made_waits_for_them(client, library, monkeypatch):
    film(library / NAMES[1] / "film.mkv", size="320x240")
    r = client.post("/api/virtual", json={"title": "All the Tides", "movies": keys(client),
                                          "copies": True})
    vid = r.json()["id"]
    work, real = client.core.worker, client.core.virtual._convert

    def convert(*a):
        assert client.put(f"/api/virtual/{vid}", json={"credits_seconds": 5}).status_code == 200
        return real(*a)
    monkeypatch.setattr(client.core.virtual, "_convert", convert)
    assert work.run_pending("light") == 0  # it goes with the renders: quick jobs don't wait
    assert client.get(f"/api/virtual/{vid}").json()["state"] == "preparing"
    assert work.run_pending("heavy") == 2 and work.run_pending("light") == 0
    v = client.get(f"/api/virtual/{vid}").json()
    assert v["state"] == "ready" and [f["converted"] for f in v["films"]] == [False, True, False]
    client.put(f"/api/virtual/{vid}", json={"credits_seconds": 9})
    assert work.run_pending("light") == 1  # nothing to copy any more


def test_the_lists_say_how_a_movie_is_doing(client, library, monkeypatch):
    """One whose copies are being made was called a film that doesn't fit."""
    film(library / NAMES[1] / "film.mkv", size="320x240")

    def row() -> tuple:
        [a] = client.get("/api/virtual").json()["virtual"]
        [b] = [c for c in client.get("/api/cuts").json()["cuts"] if c["kind"] == "virtual"]
        assert all(a[k] == b[k] for k in ("served", "going", "problems"))
        return a["served"], a["going"], a["problems"]
    v = make(client)
    assert row() == (False, False, 1)
    client.post(f"/api/virtual/{v['id']}/copies", json={})
    assert row() == (False, True, 0)
    with monkeypatch.context() as m:
        m.setattr(client.core.virtual, "_convert", lambda *_: 1 / 0)
        client.core.worker.run_pending()
    assert row()[:2] == (False, False)
    client.post(f"/api/virtual/{v['id']}/copies", json={})
    client.core.worker.run_pending()
    assert row() == (True, False, 0)


def test_copies_are_made_only_when_asked_for(client, library, monkeypatch):
    film(library / NAMES[1] / "film.mkv", video=("-c:v", "libx265", "-preset", "ultrafast",
                                                 "-x265-params", "log-level=error"))
    v = make(client)
    assert v["state"] == "blocked" and "HEVC" in v["problems"][0]["text"]
    assert v["films"][1]["fix"]["size"] and not any(f["converted"] for f in v["films"])

    def full(_folder):
        return shutil._ntuple_diskusage(10**9, 10**9, 0)
    with monkeypatch.context() as m:
        m.setattr(service.shutil, "disk_usage", full)
        other = make(client, copies=True)
    assert other["state"] == "blocked"  # and its page says what went wrong with which film
    assert "not enough free space" in other["films"][1]["fix"]["why"]
    client.post(f"/api/virtual/{other['id']}/prepare")
    client.core.worker.run_pending()
    assert client.get(f"/api/virtual/{other['id']}").json()["films"][1]["fix"]["size"]


def test_missing_films_are_named(client, library, series):
    shutil.rmtree(library / NAMES[1])
    client.post("/api/library/refresh")
    [s] = client.get("/api/virtual/sets").json()["sets"]
    assert s["id"] == "Q1" and [f["key"] is None for f in s["films"]] == [False, True, False]
    assert s["films"][1]["title"] == "Tide Pool Two"


@pytest.mark.parametrize("kind", ["virtual_prepare", "timeline_sync"])
def test_looking_waits_while_a_movie_is_getting_ready(client, series, monkeypatch, kind):
    real, asked, said = client.core.jobs.list, [], []
    monkeypatch.setattr(finder.time, "sleep", lambda s: None)
    progress = client.core.jobs.update

    def jobs(**kw):
        asked.append(1)
        running = [{"kind": kind, "status": "running", "payload": {}}] if len(asked) < 4 else []
        return running + real(**kw)

    def update(*a, **kw):
        said.append(kw.get("message") or (a[2] if len(a) > 2 else None))
        return progress(*a, **kw)
    monkeypatch.setattr(client.core.jobs, "list", jobs)
    monkeypatch.setattr(client.core.jobs, "update", update)
    [s] = look(client)
    assert s["state"] == "ready" and len(asked) >= 4
    assert any("Paused" in str(m) for m in said)
