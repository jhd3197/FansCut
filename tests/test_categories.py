"""Categories, and keeping them as collections in Plex and Jellyfin (both played by fakes
that answer as the real ones do)."""

import base64
import io
import json
import re
import threading
from urllib.parse import parse_qs, urlsplit

import pytest
import responses
from fastapi.testclient import TestClient
from PIL import Image

from fanscut.categories import lists
from fanscut.server import create_app
from fanscut.virtual import drawings
from tests.conftest import PLEX

JELLYFIN = "http://jellyfin.test:8096"
MAGIC = {671: ("Harry Potter and the Philosopher's Stone", 2001),
         672: ("Harry Potter and the Chamber of Secrets", 2002),
         767: ("Harry Potter and the Half-Blood Prince", 2009)}
OTHER = {680: ("Pulp Fiction", 1994)}


def picture(colour: str = "#204080", size=(600, 900)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "JPEG")
    return out.getvalue()


class FakePlex:
    def __init__(self):
        self.items = {}  # ratingKey -> {title, tmdb, section, file}
        self.boxes = {}  # ratingKey -> {title, section, items, labels, posters, home}
        self.next = 9000
        self.calls: list[str] = []

    def film(self, key, tmdb, title, section="1", file=""):
        self.items[key] = {"title": title, "tmdb": tmdb, "section": section,
                           "file": file or f"/films/{title}/{title}.mkv"}

    def box(self, title, section="1", items=(), labels=()):
        self.next += 1
        self.boxes[str(self.next)] = {"title": title, "section": section, "items": list(items),
                                      "labels": list(labels), "posters": [], "home": None}
        return str(self.next)

    def named(self, title):
        return next((b for b in self.boxes.values() if b["title"] == title), None)

    def __call__(self, request):
        url = urlsplit(request.url)
        q = {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
        path, method = url.path, request.method
        assert request.headers["X-Plex-Token"] == "tok"
        if method != "GET":
            self.calls.append(f"{method} {path}")
        found = self.answer(method, path, q, request.body)
        if found is None:
            return 404, {}, "<html>not found</html>"
        return 200, {}, json.dumps({"MediaContainer": found}) if found != "" else ""

    def answer(self, method, path, q, body):
        if path == "/":
            return {"machineIdentifier": "abc"}
        if path == "/library/sections":
            return {"Directory": [{"key": "1", "type": "movie", "title": "Movies"},
                                  {"key": "2", "type": "movie", "title": "Virtual"},
                                  {"key": "3", "type": "show", "title": "TV"}]}
        if m := re.fullmatch(r"/library/sections/(\d)/all", path):
            if method == "PUT":
                box = self.boxes[q["id"]]
                assert q["type"] == "18" and box["section"] == m[1]
                box["title"] = q.get("title.value", box["title"])
                if "label[0].tag.tag" in q:
                    box["labels"].append(q["label[0].tag.tag"])
                return ""
            if q.get("type") == "18":
                return {"Metadata": [{"ratingKey": k, "title": b["title"]}
                                     for k, b in self.boxes.items() if b["section"] == m[1]]}
            return {"Metadata": [
                {"ratingKey": k, "title": i["title"], "Guid": [{"id": f"tmdb://{i['tmdb']}"}],
                 "Media": [{"Part": [{"file": i["file"]}]}]}
                for k, i in self.items.items() if i["section"] == m[1]]}
        if path == "/library/collections":
            assert method == "POST" and q["type"] == "1" and q["smart"] == "0"
            key = self.box(q["title"], q["sectionId"], self.keys(q["uri"]))
            return {"Metadata": [{"ratingKey": key, "title": q["title"]}]}
        if m := re.fullmatch(r"/library/collections/(\d+)(/children|/items)?(?:/(\d+))?", path):
            box = self.boxes.get(m[1])
            if box is None:
                return None
            if method == "DELETE" and m[3]:
                box["items"].remove(m[3])
            elif method == "DELETE":
                del self.boxes[m[1]]
            elif method == "PUT":
                box["items"] += [k for k in self.keys(q["uri"]) if k not in box["items"]]
            else:
                return {"Metadata": [{"ratingKey": k} for k in box["items"]]}
            return ""
        if m := re.fullmatch(r"/library/metadata/(\d+)(/posters?)?", path):
            if m[1] in self.items:
                return {"Metadata": []}  # a film without posters
            box = self.boxes[m[1]]
            if not m[2]:
                return {"Metadata": [{"ratingKey": m[1],
                                      "Label": [{"tag": t} for t in box["labels"]]}]}
            if method == "POST":
                width, height = Image.open(io.BytesIO(body)).size
                assert width * 3 == height * 2
                box["posters"].append({"ratingKey": f"upload://posters/{len(box['posters'])}"})
                return ""
            if method == "PUT":
                for p in box["posters"]:
                    p["selected"] = p["ratingKey"] == q["url"]
                return ""
            return {"Metadata": box["posters"]}
        if m := re.fullmatch(r"/hubs/sections/(\d)/manage(?:/custom\.collection\.\d\.(\d+))?",
                             path):
            box = self.boxes[m[2] or q["metadataItemId"]]
            if method == "PUT" and box["home"] is None:
                return None  # it has to be put there first
            box["home"] = q["promotedToOwnHome"] == "1"
            return ""
        if path == "/photo/:/transcode":
            return None
        raise AssertionError(f"Plex has no {method} {path}")

    def keys(self, uri):
        m = re.fullmatch(r"server://abc/com\.plexapp\.plugins\.library/library/metadata/([\d,]+)",
                         uri)
        assert m, uri
        assert all(k in self.items for k in m[1].split(","))
        return m[1].split(",")


class FakeJellyfin:
    def __init__(self):
        self.items = {f"i{t}": {"Name": n, "Type": "Movie", "ProviderIds": {"Tmdb": str(t)},
                                "Path": f"/films/{n}.mkv"} for t, (n, _) in MAGIC.items()}
        self.boxes: dict[str, dict] = {}

    def __call__(self, request):
        url = urlsplit(request.url)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if request.headers.get("Authorization") != 'MediaBrowser Token="jelly"':
            return 401, {}, ""
        found = self.answer(request.method, url.path, q, request.body)
        if isinstance(found, int):
            return found, {}, ""
        return 200, {}, json.dumps(found)

    def answer(self, method, path, q, body):
        if path == "/System/Info":
            return {"ServerName": "Den", "Version": "12.4.0", "Id": "x"}
        if path == "/Users":
            return [{"Id": "kid", "Policy": {}},
                    {"Id": "boss", "Policy": {"IsAdministrator": True}}]
        if path == "/Items":
            assert q["recursive"] == "true"  # without it a box set looks empty
            if "parentId" in q:
                all_ = [{"Id": i} for i in self.boxes[q["parentId"]]["items"]]
            elif q["includeItemTypes"] == "BoxSet":
                all_ = [{"Id": k, "Name": b["Name"]} for k, b in self.boxes.items()]
            else:
                all_ = [{"Id": k, **v} for k, v in self.items.items()]
            start = int(q["startIndex"])
            return {"Items": all_[start:start + 2], "TotalRecordCount": len(all_)}  # small pages
        if path == "/Collections":
            ids = q["ids"].split(",")
            if not set(ids) <= set(self.items):
                return 400
            self.boxes[f"b{len(self.boxes)}"] = {"Name": q["name"], "items": ids, "image": None}
            return {"Id": f"b{len(self.boxes) - 1}"}
        if m := re.fullmatch(r"/Collections/(\w+)/Items", path):
            box, ids = self.boxes[m[1]], q["ids"].split(",")
            box["items"] = ([*box["items"], *ids] if method == "POST"
                            else [i for i in box["items"] if i not in ids])
            return 204
        if m := re.fullmatch(r"/Items/(\w+)/Images/Primary", path):
            self.boxes[m[1]]["image"] = base64.b64decode(body, validate=True)
            return 204
        if m := re.fullmatch(r"/Items/(\w+)", path):
            if method == "DELETE":
                del self.boxes[m[1]]
                return 204
            if method == "GET":
                return {"Id": m[1], "Name": self.boxes[m[1]]["Name"], "Overview": "kept",
                        "Tags": None} if q.get("userId") == "boss" else 400
            sent = json.loads(body)
            assert sent["Overview"] == "kept" and sent["Tags"] == [] and sent["ProviderIds"] == {}
            self.boxes[m[1]]["Name"] = sent["Name"]
            return 204
        raise AssertionError(f"Jellyfin has no {method} {path}")


@pytest.fixture
def web():
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        yield mock


@pytest.fixture
def plex(web):
    fake = FakePlex()
    for i, (tmdb, (title, _)) in enumerate({**MAGIC, **OTHER}.items()):
        fake.film(str(100 + i), tmdb, title)
    for method in (responses.GET, responses.PUT, responses.POST, responses.DELETE):
        web.add_callback(method, re.compile(re.escape(PLEX)), fake)
    return fake


@pytest.fixture
def jellyfin(web):
    fake = FakeJellyfin()
    for method in (responses.GET, responses.POST, responses.DELETE):
        web.add_callback(method, re.compile(re.escape(JELLYFIN)), fake)
    return fake


def app(cfg, tmp_path):
    films = tmp_path / "films"
    for tmdb, (title, year) in {**MAGIC, **OTHER}.items():
        folder = films / f"{title} ({year}) {{tmdb-{tmdb}}}"
        folder.mkdir(parents=True)
        (folder / "film.mkv").write_bytes(b"")
        (folder / "poster.jpg").write_bytes(picture())
    cfg.library.movies.path = str(films)
    cfg.catalogues.offline = True
    client = TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False))
    client.core = client.app.state.core
    return client


@pytest.fixture
def client(cfg, tmp_path, plex, jellyfin):
    cfg.library.plex.url, cfg.library.plex.token = PLEX, "tok"
    cfg.library.jellyfin.url, cfg.library.jellyfin.api_key = JELLYFIN, "jelly"
    return app(cfg, tmp_path)


class Ctx:
    """A job's own context, for a run outside of the queue."""

    def __getattr__(self, _name):
        return lambda *_a: None


def put(client, cid="magic", **body):
    r = client.put(f"/api/categories/{cid}", json=body)
    assert r.status_code == 200, r.text
    client.core.worker.run_pending()
    return client.get(f"/api/categories/{cid}").json()


# -- the lists ----------------------------------------------------------------------------
def test_the_lists_are_sound():
    known = lists.known()
    scenes = {s["id"] for s in drawings.styles()}
    assert len(known) > 50 and len(scenes) == 50
    for c in known.values():
        assert re.fullmatch(r"[a-z0-9-]+", c.id) and c.name and c.scene in scenes, c.id
        assert len(set(c.films)) == len(c.films) >= 15, c.id
    assert len({c.name.lower() for c in known.values()}) == len(known)
    assert set(MAGIC) <= set(known["magic"].films)


def test_the_intermission_follows_the_films():
    assert lists.scene_for(MAGIC) == "spellbound"
    assert lists.scene_for([None, 1]) == lists.ANY_SCENE
    assert lists.scene_for([]) == lists.ANY_SCENE


# -- without Plex or Jellyfin ---------------------------------------------------------------
def test_a_category_shows_the_films_of_the_library(cfg, tmp_path):
    client = app(cfg, tmp_path)
    all_ = client.get("/api/categories").json()
    assert all_["shelves"] == {"plex": False, "jellyfin": False}
    magic = next(c for c in all_["categories"] if c["id"] == "magic")
    assert (magic["films"], magic["name"], magic["plex"]) == (3, "Magic", False)
    one = client.get("/api/categories/magic").json()
    assert {f["tmdb"] for f in one["films"]} == set(MAGIC)
    r = client.get("/api/categories/magic/cover")
    shown = Image.open(io.BytesIO(r.content))
    assert shown.size == (1000, 1500)
    empty = next(c for c in all_["categories"] if not c["films"] and not c["made"])
    assert client.get(f"/api/categories/{empty['id']}/cover").status_code == 404
    assert client.get("/api/categories/nope").status_code == 404
    assert client.core.categories.nightly() == {
        "skipped": "no category is kept in Plex or Jellyfin"}


def test_films_go_in_and_out(cfg, tmp_path):
    client = app(cfg, tmp_path)
    key = {f["tmdb"]: f["key"] for f in client.get("/api/categories/magic").json()["films"]}
    pulp = next(m["key"] for m in client.get("/api/library/movies").json()["movies"]
                if m["title"] == "Pulp Fiction")
    c = put(client, add=[pulp], drop=[key[671]], name="Wands")
    assert c["name"] == "Wands" and c["own_name"]
    assert {f["tmdb"] for f in c["films"]} == {672, 767, 680}
    assert [f["tmdb"] for f in c["films"] if f["added"]] == [680]
    assert [f["tmdb"] for f in c["without"]] == [671]
    c = put(client, add=[key[671]], drop=[pulp], name="")
    assert c["name"] == "Magic" and {f["tmdb"] for f in c["films"]} == set(MAGIC)
    assert c["without"] == []
    r = client.put("/api/categories/magic", json={"name": "heists"})
    assert r.status_code == 400 and "already" in r.json()["detail"]


def test_one_of_your_own(cfg, tmp_path):
    client = app(cfg, tmp_path)
    keys = [m["key"] for m in client.get("/api/library/movies").json()["movies"]][:2]
    r = client.post("/api/categories", json={"name": " Rainy  days ", "movies": keys})
    assert r.status_code == 201 and r.json()["name"] == "Rainy days"
    cid = r.json()["id"]
    assert client.post("/api/categories", json={"name": "rainy days"}).status_code == 400
    assert len(client.get(f"/api/categories/{cid}").json()["films"]) == 2
    refused = client.delete("/api/categories/magic")
    assert refused.status_code == 400
    deleted = client.delete(f"/api/categories/{cid}")
    assert deleted.json() == {"ok": True}
    assert client.get(f"/api/categories/{cid}").status_code == 404


def test_a_cover_that_was_made_is_sent_at_once(cfg, tmp_path, monkeypatch):
    client = app(cfg, tmp_path)
    v = client.get("/api/categories/magic").json()["cover_v"]
    first = client.get("/api/categories/magic/cover", params={"v": v}).content
    dance = client.get("/api/categories/heists").json()["cover_v"]
    assert client.get("/api/categories/heists/cover", params={"v": dance}).status_code == 404
    monkeypatch.setattr(client.core.categories, "_here", None)  # the library is not read
    assert client.get("/api/categories/magic/cover", params={"v": v}).content == first
    assert client.get("/api/categories/heists/cover", params={"v": dance}).status_code == 404


def test_a_cover_has_the_films_whose_poster_is_on_the_web(cfg, tmp_path, monkeypatch):
    client = app(cfg, tmp_path)
    core, asked = client.core, []
    monkeypatch.setattr("fanscut.categories.service.art_ref", lambda m: (
        f"https://image.tmdb.org/t/p/original/p.jpg#k={m.key.replace(':', '%3A')}"))
    monkeypatch.setattr(core.art, "fetch", lambda key, kind, width: asked.append(key) or picture())
    keys = {f["key"] for f in client.get("/api/categories/magic").json()["films"]}
    assert client.get("/api/categories/magic/cover").status_code == 200
    assert {k.split("#k=")[-1].replace("%3A", ":") for k in keys} == set(asked)


def test_covers_are_made_before_the_page_asks(cfg, tmp_path):
    client = app(cfg, tmp_path)
    service = client.core.categories
    drawn = service.draw(threading.Event())
    assert drawn and service.draw(threading.Event()) == 0
    v = client.get("/api/categories/magic").json()["cover_v"]
    assert service._kept_cover("magic", v)[1]
    stop = threading.Event()
    stop.set()
    client.post("/api/categories", json={"name": "Mine", "movies": []})
    assert service.draw(stop) == 0


def test_your_own_poster(cfg, tmp_path):
    client = app(cfg, tmp_path)
    before = client.get("/api/categories/magic").json()["cover_v"]
    r = client.put("/api/categories/magic/cover", content=picture("#ff0000", (900, 900)))
    assert r.status_code == 200 and r.json()["own_cover"] and r.json()["cover_v"] != before
    shown = Image.open(io.BytesIO(client.get("/api/categories/magic/cover").content))
    assert shown.size == (600, 900) and shown.getpixel((300, 450))[0] > 240
    r = client.put("/api/categories/magic/cover", content=b"<svg/>")
    assert r.status_code == 400 and "picture" in r.json()["detail"]
    dropped = client.delete("/api/categories/magic/cover").json()
    assert dropped["cover_v"] == before


# -- in Plex ------------------------------------------------------------------------------
def test_plex_gets_a_collection(client, plex):
    c = put(client, plex=True, home=True)
    assert c["problems"] == {} and c["kept"] == {"plex": 3} and c["places"] == {"plex": ["Movies"]}
    box = plex.named("Magic")
    assert sorted(box["items"]) == ["100", "101", "102"] and box["labels"] == ["FansCut"]
    assert box["home"] is True and box["posters"][0]["selected"]
    assert len(plex.boxes) == 1  # the library with none of them gets none

    # nothing new: nothing is written
    plex.calls.clear()
    client.post("/api/categories/sync")
    client.core.worker.run_pending()
    assert plex.calls == []

    # a film arrives, and what was taken out or put in by hand in Plex stays so
    plex.film("150", 673, "Harry Potter and the Prisoner of Azkaban")
    box["items"].remove("100")
    box["items"].append("103")
    client.core.categories.nightly()
    client.core.worker.run_pending()
    assert sorted(box["items"]) == ["101", "102", "103", "150"]

    # another name and poster, and off the home page
    client.put("/api/categories/magic/cover", content=picture())
    put(client, name="Wizards", home=False)
    assert box["title"] == "Wizards" and box["home"] is False
    assert [p["selected"] for p in box["posters"]] == [False, True]

    # off: FansCut's films leave, the one from the user stays, so the collection does too
    c = put(client, plex=False)
    assert box["items"] == ["103"] and c["kept"] == {}


def test_switching_off_removes_the_collection(client, plex):
    put(client, plex=True)
    assert len(plex.boxes) == 1
    put(client, plex=False)
    assert plex.boxes == {}


def test_a_collection_of_someone_else_is_left_alone(client, plex):
    plex.box("magic", items=["103"])
    c = put(client, plex=True)
    assert "already has a collection called Magic" in c["problems"]["plex"]
    assert plex.calls == []
    c = put(client, name="Magic films")
    assert c["problems"] == {} and len(plex.boxes) == 2


def test_one_made_by_fanscut_is_found_again(client, plex):
    mine = plex.box("Magic", items=["100", "103"], labels=["Family", "FansCut"])
    put(client, plex=True)
    assert list(plex.boxes) == [mine]
    assert sorted(plex.boxes[mine]["items"]) == ["100", "101", "102", "103"]


def test_a_deleted_collection_comes_back(client, plex):
    put(client, plex=True)
    plex.boxes.clear()
    client.core.categories.nightly()
    client.core.worker.run_pending()
    assert sorted(plex.named("Magic")["items"]) == ["100", "101", "102"]


def test_too_few_films_make_no_collection(client, plex):
    for k in ("101", "102"):
        del plex.items[k]
    c = put(client, plex=True)
    assert plex.boxes == {} and "too few" in c["problems"]["plex"]


def test_deleting_your_own_takes_its_collection_away(client, plex):
    keys = [m["key"] for m in client.get("/api/library/movies").json()["movies"]
            if m["title"] == "Pulp Fiction"]
    cid = client.post("/api/categories", json={"name": "Friday", "movies": keys}).json()["id"]
    put(client, cid, plex=True)
    assert plex.named("Friday")["items"] == ["103"]
    client.delete(f"/api/categories/{cid}")
    assert client.get(f"/api/categories/{cid}").status_code == 404
    client.core.worker.run_pending()
    assert plex.boxes == {}
    assert client.core.db.query("SELECT * FROM categories") == []


def test_plex_away_is_said_and_forgotten_later(client, plex, web):
    put(client, plex=True)
    web.remove(responses.GET, re.compile(re.escape(PLEX)))
    web.add(responses.GET, re.compile(re.escape(PLEX)), status=401)
    client.core.categories.submit()
    client.core.worker.run_pending()
    c = client.get("/api/categories/magic").json()
    assert "rejected the credentials" in c["problems"]["plex"]
    assert c["kept"] == {"plex": 3}  # still known: it is there
    web.remove(responses.GET, re.compile(re.escape(PLEX)))
    web.add_callback(responses.GET, re.compile(re.escape(PLEX)), plex)
    client.core.categories.submit()
    client.core.worker.run_pending()
    assert client.get("/api/categories/magic").json()["problems"] == {}


def test_a_step_that_fails_is_finished_next_time(client, plex):
    answer, broken = plex.answer, [True]

    def flaky(method, path, q, body):
        if method == "POST" and path.endswith("/posters") and broken:
            broken.pop()
            return None
        return answer(method, path, q, body)
    plex.answer = flaky
    c = put(client, plex=True)
    assert "404" in c["problems"]["plex"] and len(plex.boxes) == 1
    client.core.categories.submit()
    client.core.worker.run_pending()
    assert len(plex.boxes) == 1 and plex.named("Magic")["posters"]
    assert client.get("/api/categories/magic").json()["problems"] == {}


def test_what_fanscut_made_is_a_category_too(client, plex):
    core = client.core
    keys = {f["tmdb"]: f["key"] for f in client.get("/api/categories/magic").json()["films"]}
    doc = {"films": [{"key": keys[t], "title": MAGIC[t][0], "year": 2001, "tmdb": t,
                      "credits": None, "file": ""} for t in MAGIC]}
    core.db.execute("INSERT INTO virtuals (id, title, doc, built, created_at, updated_at)"
                    " VALUES ('v1', 'All of it', ?, '{\"parts\": [{}]}', '', '')",
                    (json.dumps(doc),))
    plex.film("200", 0, "All of it", "2", r"V:\All of it\All of it.mkv")
    plex.film("201", 0, "An older cut", "2")
    plex.box("FansCut", "2", ["201"])  # there already: rendered cuts are added to it
    c = put(client, "cuts", plex=True)
    assert c["name"] == "FansCut" and [m["title"] for m in c["made"]] == ["All of it"]
    box = plex.named("FansCut")
    assert box["items"] == ["201", "200"] and len(plex.boxes) == 1
    assert box["posters"] == [] and box["labels"] == []  # it was not made by FansCut's list
    client.put("/api/categories/cuts/cover", content=picture())
    core.worker.run_pending()
    assert len(box["posters"]) == 1
    # and it belongs with Magic, as all its films do
    one = client.get("/api/categories/magic").json()
    assert [m["id"] for m in one["made"]] == ["v1"]
    assert client.put("/api/categories/cuts", json={"name": "x"}).status_code == 400
    put(client, "cuts", plex=False)
    assert box["items"] == ["201"] and len(plex.boxes) == 1


def test_a_name_that_is_still_in_use_there(client, plex):
    put(client, plex=True)
    client.put("/api/categories/magic", json={"name": "Wizards"})  # not in Plex yet
    keys = [m["key"] for m in client.get("/api/library/movies").json()["movies"]
            if m["title"] == "Pulp Fiction"]
    cid = client.post("/api/categories", json={"name": "Magic", "movies": keys}).json()["id"]
    c = client.core.categories
    c.change(cid, {"plex": True})
    c.sync({"category": cid}, Ctx())  # before the other one is renamed
    assert "still has another Magic" in c.one(cid)["problems"]["plex"]
    client.core.worker.run_pending()
    c.submit()
    client.core.worker.run_pending()
    assert c.one(cid)["problems"] == {}
    assert plex.named("Magic")["items"] == ["103"]
    assert sorted(plex.named("Wizards")["items"]) == ["100", "101", "102"]


def test_more_films_than_one_call_can_name(client, plex):
    for i in range(130):
        plex.film(str(300 + i), 671, "Another copy")
    put(client, plex=True)
    assert len(plex.named("Magic")["items"]) == 133
    assert sum(c == "POST /library/collections" for c in plex.calls) == 1


def test_its_collections_are_not_film_series(client, plex):
    put(client, plex=True)
    lib = client.core.library
    films = lib.list_movies(merged=False)[0]
    films[0].collections = ["Magic", "Pottermania"]
    lib._cached = lambda _key, _fn: [films[0]]
    assert lib.list_movies()[0][0].collections == ["Pottermania"]


# -- in Jellyfin -----------------------------------------------------------------------------
def test_jellyfin_gets_one_too(client, jellyfin):
    c = put(client, jellyfin=True)
    assert c["problems"] == {} and c["kept"] == {"jellyfin": 3}
    (box,) = jellyfin.boxes.values()
    assert box["Name"] == "Magic" and sorted(box["items"]) == ["i671", "i672", "i767"]
    shown = Image.open(io.BytesIO(box["image"]))
    assert shown.size == (1000, 1500)
    key = next(f["key"] for f in c["films"] if f["tmdb"] == 671)
    put(client, name="Wizards", drop=[key])
    assert box["Name"] == "Wizards" and sorted(box["items"]) == ["i672", "i767"]
    put(client, jellyfin=False)
    assert jellyfin.boxes == {}


def test_jellyfin_connection_test(client):
    r = client.post("/api/settings/test/jellyfin", json={}).json()
    assert r == {"ok": True, "message": "Jellyfin 12.4.0"}
    r = client.post("/api/settings/test/jellyfin", json={"url": JELLYFIN, "api_key": "no"}).json()
    assert r["ok"] is False
    shown = client.get("/api/settings").json()["library"]["jellyfin"]
    assert shown["url"] == JELLYFIN and shown["api_key"] != "jelly"
