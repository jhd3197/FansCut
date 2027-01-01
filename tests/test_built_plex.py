"""Add to Plex for a cut that was built, from two small films to a Plex that reads folders."""

import os
import re
from base64 import b64decode
from pathlib import Path

import pytest
import responses
from fastapi.testclient import TestClient
from marcarr.common.errors import AppError

from fanscut.config import PathMapping
from fanscut.library.paths import map_path, remote_path
from fanscut.server import create_app
from fanscut.timeline.render import shown_as
from fanscut.virtual import plex as plexes
from tests.conftest import PLEX, needs_ffmpeg
from tests.test_virtual import film
from tests.test_virtual_plex import NEW, FakePlex


class FolderPlex(FakePlex):
    """A Plex that opens the folders of its libraries and lists the films in them."""

    def __init__(self):
        super().__init__("")
        self.said = {}  # item -> what somebody wrote there: title, titleSort, summary

    def answer(self, method, path, q, body):
        if path == "/library/sections" and method == "POST":
            if (q["agent"], q["scanner"]) not in self.takes or not os.path.isdir(q["location"]):
                return None
            self.sections.append({"key": str(len(self.sections) + 1), "type": "movie",
                                  "title": q["name"], "agent": q["agent"], "language": "xn",
                                  "scanner": q["scanner"], "Location": [{"path": q["location"]}]})
            return {}
        if path.startswith("/services/browse/"):
            at = b64decode(path.rsplit("/", 1)[1]).decode()
            inside = list(Path(at).iterdir()) if os.path.isdir(at) and at not in self.gone else []
            # Plex says "nothing in it" for a folder it can't open, and names files when asked
            found = {"Path": [p.name for p in inside if p.is_dir()],
                     "File": [p.name for p in inside if p.is_file()
                              and q.get("includeFiles") == "1"]}
            return {"size": sum(map(len, found.values())), **{k: v for k, v in found.items() if v}}
        if path.endswith("/refresh") and method != "GET":
            return None  # as Plex itself
        if m := re.fullmatch(r"/library/sections/(\d+)/(refresh|all)", path):
            folders = [at["path"] for at in self.sections[int(m[1]) - 1]["Location"]]
            if method == "PUT":
                assert q["type"] == "1"
                self.said.setdefault(q["id"], {}).update(
                    {k.removesuffix(".value"): v for k, v in q.items() if k.endswith(".value")})
                return {}
            if m[2] == "refresh":
                self.scanned.append((m[1], q.get("path", "")))
                for f in sorted(f for at in folders for f in Path(at).rglob("*.mkv")):
                    self.items.setdefault(str(f), str(100 + len(self.items)))
            return {"Metadata": [{"ratingKey": k, "title": Path(f).stem,
                                  "Media": [{"Part": [{"file": f}]}]}
                                 for f, k in self.items.items()
                                 if any(plexes.below(at, f) for at in folders)]}
        if m := re.fullmatch(r"/library/metadata/(\d+)", path):
            file = next(f for f, k in self.items.items() if k == m[1])
            said = self.said.get(m[1], {})
            return {"Metadata": [{"ratingKey": m[1], "title": Path(file).stem, **said,
                                  "Media": [{"Part": [{"file": file}]}],
                                  "Field": [{"locked": True, "name": k} for k in said]}]}
        return super().answer(method, path, q, body)


@pytest.fixture(scope="module")
def movies(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("films")
    for i, name in enumerate(("Tide Pool (2001) {tmdb-901}", "Tide Pool Two (2003) {tmdb-902}")):
        film(root / name / f"{name}.mkv", seconds=6, tone=300 + 200 * i)
    return root


@pytest.fixture
def plex(cfg):
    fake = FolderPlex()
    cfg.library.plex.url, cfg.library.plex.token = PLEX, "tok"
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rs:
        for method in ("GET", "POST", "PUT", "DELETE"):
            rs.add_callback(method, re.compile(re.escape(PLEX) + "/.*"), fake)
        yield fake


@pytest.fixture
def client(cfg, tmp_path, movies, plex, monkeypatch):
    cfg.library.movies.path = str(movies)
    cfg.catalogues.offline = True
    cfg.paths.output_dir = str(tmp_path / "output")
    monkeypatch.setattr(plexes, "ASK_AGAIN", 0.0)
    monkeypatch.setattr(plexes.time, "sleep", lambda s: None)
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        c.core = c.app.state.core  # type: ignore[attr-defined]
        yield c


def cut(client, parts=1, built=True, **more) -> str:
    """The first seconds of both films as one cut, matched and built."""
    key = client.get("/api/library/movies").json()["movies"][0]["key"]
    segs = [{"src": "M901", "start": 1, "end": 3}, {"src": "M902", "start": 2, "end": 4}]
    doc = {"schema": 2, "kind": "timeline", "title": "Low Tide", "series": {"title": "Tide Pool"},
           "sources": {f"M{t}": {"kind": "movie", "tmdb": t, "duration": 6} for t in (901, 902)},
           "parts": [{"title": f"Part {n + 1}", "segments": segs} for n in range(parts)],
           **more}
    made = client.post(f"/api/series/{key}/timelines", json=doc)
    assert made.status_code == 201, made.text
    tid: str = made.json()["id"]
    job = client.post(f"/api/timelines/{tid}/sync").json()
    client.core.worker.run_pending()
    assert "used as they are" in client.get(f"/api/jobs/{job['id']}").json()["message"]
    if built:
        build(client, tid)
    return tid


def build(client, tid, **body) -> dict:
    job = client.post(f"/api/timelines/{tid}/render", json={"refresh": True, **body}).json()
    client.core.worker.run_pending()
    done = client.get(f"/api/jobs/{job['id']}").json()
    assert done["status"] == "done", done["message"]
    result: dict = done["result"]
    return result


def add(client, tid) -> dict:
    asked = client.post(f"/api/cuts/{tid}/plex")
    assert asked.status_code == 202, asked.text
    assert asked.json()["job"]["status"] == "queued"
    client.core.worker.run_pending()
    seen: dict = client.get(f"/api/cuts/{tid}/in-plex").json()
    return seen


@needs_ffmpeg
def test_one_button_puts_a_built_cut_in_the_library_of_the_joined_movies(client, plex, tmp_path):
    plex.library("FansCut movies")
    plex.sections[1]["Location"] = [{"path": "X:\\"}]  # the drive, which is off right now
    plex.gone = {"X:\\"}
    client.core._remember_plex("virtual", "v1", "35883", "All the Tides", {"root": "X:\\"})
    tid = cut(client)
    before = client.get(f"/api/cuts/{tid}/in-plex").json()
    folder = before["folder"]
    assert Path(folder).parent == (tmp_path / "output").resolve() and before["built"] == 1
    assert before["added"] is None and before["set_up"]
    assert client.get(f"/api/cuts/{tid}/plex").status_code == 404

    seen = add(client, tid)
    assert seen["job"]["status"] == "done", seen["job"]["message"]
    assert seen["added"] == {"library": "FansCut movies"} and not seen["old"]
    # only the cut's own folder joins, and the drive stays although it is off
    assert [at["path"] for at in plex.sections[1]["Location"]] == ["X:\\", folder]
    assert len(plex.sections) == 2
    item = plex.items[str(next(Path(folder).glob("*.mkv")))]
    url = client.get(f"/api/cuts/{tid}/plex").json()["url"]
    assert url.endswith(f"%2Flibrary%2Fmetadata%2F{item}")
    assert plex.posters[item] == [(Path(folder) / "poster.jpg").read_bytes()]
    # FansCut does not take its own cut for a film
    assert len(client.get("/api/library/movies?refresh=true").json()["movies"]) == 2

    # built again: Plex looks at the new file by itself, nothing is added twice
    plex.scanned.clear()
    again = build(client, tid)
    assert again["plex_added"] and "FansCut movies" in again["plex"]
    assert ("2", folder) in plex.scanned
    assert add(client, tid)["job"]["status"] == "done"
    assert [at["path"] for at in plex.sections[1]["Location"]] == ["X:\\", folder]


@needs_ffmpeg
def test_a_first_built_cut_makes_the_library(client, plex):
    tid = cut(client)
    seen = add(client, tid)
    assert seen["added"] == {"library": "FansCut movies"}
    made = plex.sections[1]
    assert (made["agent"], made["scanner"]) == NEW
    assert [at["path"] for at in made["Location"]] == [seen["folder"]]


@needs_ffmpeg
def test_after_a_build_plex_looks_for_new_files(client, plex):
    made = build(client, cut(client, built=False))
    assert made["plex"].startswith("plex refreshed 1 section(s)")
    assert plex.scanned == [("1", str(Path(made["outputs"][0]).parent.resolve()))]


def in_plex_as(client, plex, tid) -> tuple[str, dict]:
    item = client.get(f"/api/cuts/{tid}/plex").json()["url"].rsplit("%2F", 1)[1]
    return item, plex.said.get(item, {})


@needs_ffmpeg
def test_a_cut_has_its_own_title_in_plex_and_not_that_of_its_file(client, plex):
    tid = cut(client, title="Tide Pool II: Low Tide", tagline="The way back to the shore")
    folder = Path(add(client, tid)["folder"])
    assert folder.name == "Tide Pool (II Low Tide)"
    item, said = in_plex_as(client, plex, tid)
    assert said == {"title": "Tide Pool II: Low Tide", "titleSort": "Tide Pool II: Low Tide",
                    "summary": "The way back to the shore"}
    nfo = next(folder.glob("*.nfo")).read_text(encoding="utf-8")
    assert "<title>Tide Pool II: Low Tide</title>" in nfo
    assert "<plot>The way back to the shore</plot>" in nfo

    # what somebody wrote in Plex stays, and the rest follows the cut
    said["title"] = "My tides"
    doc = client.get(f"/api/timelines/{tid}").json()["doc"] | {"tagline": "Back to the shore"}
    client.put(f"/api/timelines/{tid}", json=doc).raise_for_status()
    assert add(client, tid)["job"]["status"] == "done"
    assert in_plex_as(client, plex, tid) == (item, {
        "title": "My tides", "titleSort": "Tide Pool II: Low Tide",
        "summary": "Back to the shore"})


@needs_ffmpeg
def test_only_an_explicit_pending_add_retries_the_title(client, plex):
    tid = cut(client, title="Tide Pool II: Low Tide")
    add(client, tid)
    item, _said = in_plex_as(client, plex, tid)
    had = client.core.plex_items("cut")[0]
    old = {k: v for k, v in had["detail"].items() if k != "called"}  # as up to 0.1.20
    client.core._remember_plex("cut", tid, item, had["title"], old)
    client.core._remember_plex("cut", "gone", "5", "A deleted cut", old)
    plex.said.clear()
    client.core.built_in_plex.mend()
    assert not plex.said
    client.core._remember_plex("cut", tid, item, had["title"], {**old, "called": None})
    client.core.built_in_plex.mend()
    assert plex.said == {item: {"title": "Tide Pool II: Low Tide",
                                "titleSort": "Tide Pool II: Low Tide"}}
    plex.said.clear()  # somebody took it back
    client.core.built_in_plex.mend()
    assert not plex.said


@needs_ffmpeg
def test_custom_sort_title_stays_when_a_cut_gets_a_new_name(client, plex):
    tid = cut(client, title="Tide Pool II: Low Tide")
    add(client, tid)
    item, said = in_plex_as(client, plex, tid)
    had = client.core.plex_items("cut")[0]["detail"]
    assert had["called"]["titleSort"] == "Tide Pool II: Low Tide"
    said["titleSort"] = "My shelf order"
    changed = client.core.in_plex.call(had["section"], item, had["file"],
                                       {"title": "Another Tide", "summary": ""}, had["called"])
    assert changed == {"title": "Another Tide"}
    assert said == {"title": "Another Tide", "titleSort": "My shelf order"}


@needs_ffmpeg
def test_reused_plex_id_cannot_change_an_unrelated_item(client, plex):
    tid = cut(client, title="Tide Pool II: Low Tide")
    add(client, tid)
    had = client.core.plex_items("cut")[0]
    old = had["detail"]
    item = had["rating_key"]
    plex.items = {str(Path("/elsewhere") / Path(old["file"]).name): item}
    plex.said.clear()
    client.core._remember_plex("cut", tid, item, had["title"], {**old, "called": None})
    client.core.built_in_plex.mend()
    assert not plex.said
    with pytest.raises(AppError, match="this cut's file"):
        client.core.in_plex.call(old["section"], item, old["file"],
                                 {"title": "Another Tide", "summary": ""}, {})
    assert not plex.said


def test_the_name_of_a_finished_film():
    def named(title, name="Tide Pool (x)", series="Tide Pool"):
        return shown_as({"title": title, "series": {"title": series}}, "Tide Pool (x)", name)

    assert named("Tide Pool II: Low Tide") == "Tide Pool II: Low Tide"
    assert named("Tide Pool II", "Tide Pool (x) - Book Order") == "Tide Pool II - Book Order"
    assert named("tide pool, short", "Another file") == "tide pool, short"
    assert named("Low Tide") == "Tide Pool (x)"  # which tide would not be clear
    assert named("Low Tide", series="") == "Tide Pool (x)"


@needs_ffmpeg
def test_review_blocks_auto_refresh_and_manual_add_until_reviewed(client, plex, monkeypatch):
    from fanscut.render import replays

    report = {"matches": [{"kind": "picture", "start": 2, "end": 3, "earlier": 0}]}
    monkeypatch.setattr(replays, "scan", lambda *_: report)
    tid = cut(client, built=False)
    made = build(client, tid, to_plex=True)
    assert not plex.scanned and not plex.items and not made["plex_added"]
    path = f"/api/cuts/{tid}"
    state = client.get(path + "/in-plex").json()
    assert state["job"] is None
    token = made["replay_review"]["id"]
    assert state["replay_review"]["id"] == token
    assert add(client, tid)["replay_review"]["id"] == token
    assert not plex.scanned
    assert client.post(path + "/plex", json={"review": token}).status_code == 202
    client.core.worker.run_pending()
    after = client.get(path + "/in-plex").json()
    assert after["added"] and not after["replay_review"] and plex.scanned
    Path(made["outputs"][0]).with_suffix(".eng.srt").write_text("changed")
    assert client.post(path + "/plex", json={"review": token}).status_code >= 400


@needs_ffmpeg
def test_several_parts_require_the_review_for_the_whole_build(client, plex, monkeypatch):
    from fanscut.render import replays

    monkeypatch.setattr(replays, "scan", lambda *_: {"matches": [{"kind": "pause"}]})
    tid = cut(client, parts=2, built=False)
    job = client.post(f"/api/timelines/{tid}/render", json={}).json()
    client.core.worker.run_pending()
    path = f"/api/jobs/{job['id']}"
    review = client.get(path).json()["result"]["replay_review"]
    assert len(review["parts"]) == 2 and not plex.scanned
    with monkeypatch.context() as stopped:
        def offline(outputs):
            raise AppError("Offline")

        stopped.setattr(client.core, "_plex_refresh", offline)
        during = client.post(path + "/reviewed-plex", json={"review": review["id"]})
        client.core.worker.run_pending()
        failed = client.get("/api/jobs/" + during.json()["id"]).json()
        assert failed["status"] == "failed" and "Offline" in failed["message"]
        assert client.get(f"/api/cuts/{tid}/in-plex").json()["replay_review"] == review
    client.core.cfg.render.plex_refresh = False  # an explicit refresh still works
    reply = client.post(path + "/reviewed-plex", json={"review": review["id"]})
    assert reply.status_code == 202
    client.core.worker.run_pending()
    done = client.get("/api/jobs/" + reply.json()["id"]).json()
    assert done["status"] == "done", done["message"]
    assert plex.scanned and not client.get(f"/api/cuts/{tid}/in-plex").json()["replay_review"]


@needs_ffmpeg
def test_one_step_builds_the_cut_and_puts_it_in_plex(client, plex):
    tid = cut(client, built=False)
    made = build(client, tid, to_plex=True)
    assert made["plex"] == "“Tide Pool (Low Tide)” goes into Plex now"
    seen = client.get(f"/api/cuts/{tid}/in-plex").json()
    assert seen["job"]["status"] == "done", seen["job"]["message"]
    assert seen["added"] == {"library": "FansCut movies"} and not seen["old"]
    item = plex.items[str(Path(made["outputs"][0]))]
    assert plex.posters[item] == [(Path(seen["folder"]) / "poster.jpg").read_bytes()]

    # it is there: the next build only has Plex look at the new file
    assert build(client, tid, to_plex=True)["plex_added"]
    jobs = client.get("/api/jobs").json()["jobs"]
    assert [j["kind"] for j in jobs].count("cut_plex") == 1


@needs_ffmpeg
def test_a_build_for_plex_stops_at_once_when_plex_cannot_open_the_folder(client, plex, tmp_path):
    tid = cut(client, built=False)
    folder = (tmp_path / "output" / "Tide Pool (Low Tide)").resolve()
    plex.gone = {str(folder)}
    job = client.post(f"/api/timelines/{tid}/render", json={"to_plex": True}).json()
    client.core.worker.run_pending()
    done = client.get(f"/api/jobs/{job['id']}").json()
    assert done["status"] == "failed" and "Plex can't open" in done["message"]
    assert not list(folder.glob("*.mkv"))
    assert client.get(f"/api/cuts/{tid}/in-plex").json()["job"] is None
    assert build(client, tid)["outputs"]  # without Plex it can still be built


@needs_ffmpeg
def test_a_build_for_plex_is_refused_before_it_is_queued(client, plex, cfg):
    show = cut(client, parts=2, built=False)
    asked = client.post(f"/api/timelines/{show}/render", json={"to_plex": True})
    assert asked.status_code == 400 and "library of TV shows" in asked.json()["detail"]
    cfg.library.plex.url = ""
    asked = client.post(f"/api/timelines/{show}/render", json={"to_plex": True})
    assert asked.status_code == 400 and "not set up" in asked.json()["detail"]


@needs_ffmpeg
def test_cuts_and_joined_movies_share_one_library(client, plex, tmp_path):
    low, high = (str(tmp_path / n) for n in ("Low Tide", "High Tide"))
    for at in (low, high):
        os.mkdir(at)
    core = client.core
    core.in_plex.library(low, tidy=False)
    core._remember_plex("cut", "c1", "100", "Low Tide", {"folder": low})
    plex.sections[1]["title"] = "Our own films"  # the user gave it another name
    core.in_plex.library(high, tidy=False)
    plex.gone = {low}  # that build was deleted: the drive's clean-up leaves it alone
    core.in_plex.library("X:\\")
    assert len(plex.sections) == 2
    assert [at["path"] for at in plex.sections[1]["Location"]] == [low, high, "X:\\"]


@needs_ffmpeg
def test_a_library_that_has_the_output_folder_is_used_as_it_is(client, plex, tmp_path):
    plex.sections[0]["Location"].append({"path": str((tmp_path / "output").resolve())})
    seen = add(client, cut(client))
    assert seen["added"] == {"library": "Movies"} and len(plex.sections) == 1
    assert not [c for c in plex.calls if re.fullmatch(r"/library/sections(/\d+)?", c[1])]


@needs_ffmpeg
def test_a_movie_somebody_added_by_hand_is_known(client, plex):
    client.core.cfg.library.plex.movie_sections = ["Movies"]  # not the one it gets into
    tid = cut(client)
    seen = client.get(f"/api/cuts/{tid}/in-plex").json()
    assert seen["added"] is None
    film = next(Path(seen["folder"]).glob("*.mkv"))
    # its folder joins a library in Plex itself
    plex.library("Cuts")
    plex.sections[1]["Location"] = [{"path": seen["folder"]}]
    plex.items[str(film)] = "777"
    assert client.get(f"/api/cuts/{tid}/in-plex").json()["added"] is None  # it was just asked
    client.core.built_in_plex._ask.clear()
    plex.calls.clear()
    seen = client.get(f"/api/cuts/{tid}/in-plex").json()
    assert seen["added"] == {"library": "Cuts"} and not seen["old"]
    assert client.get(f"/api/cuts/{tid}/plex").json()["url"].endswith("%2F777")
    client.core.built_in_plex.mend()
    assert not plex.calls  # nothing is changed in Plex for that
    # it is no film of its own any more, and a new build shows up there by itself
    assert len(client.get("/api/library/movies").json()["movies"]) == 2
    assert "in Cuts" in build(client, tid)["plex"]


@needs_ffmpeg
def test_what_is_in_the_way_is_said(client, plex, tmp_path):
    tid = cut(client)
    folder = client.get(f"/api/cuts/{tid}/in-plex").json()["folder"]
    plex.gone = {folder}
    seen = add(client, tid)
    assert seen["job"]["status"] == "failed" and f"Plex can't open {folder}" in seen["job"]["message"]
    assert seen["added"] is None and len(plex.sections) == 1

    for f in Path(folder).glob("*.mkv"):
        f.unlink()
    assert client.get(f"/api/cuts/{tid}/in-plex").json()["built"] == 0
    assert "Build the cut first" in client.post(f"/api/cuts/{tid}/plex").json()["detail"]
    client.core.cfg.library.plex.token = ""
    assert "not set up" in client.post(f"/api/cuts/{tid}/plex").json()["detail"]
    assert client.get("/api/cuts/nope/in-plex").status_code == 404


@needs_ffmpeg
def test_a_cut_in_parts_needs_a_library_of_shows(client, plex, tmp_path):
    tid = cut(client, parts=2)
    assert client.get(f"/api/cuts/{tid}/in-plex").json()["built"] == 2
    said = client.post(f"/api/cuts/{tid}/plex").json()["detail"]
    assert "TV shows" in said and str((tmp_path / "output").resolve()) in said


def test_a_folder_as_plex_has_it():
    maps = [PathMapping(remote="/data", local="/mnt/data"),
            PathMapping(remote="D:\\Cuts", local="/mnt/data/cuts")]
    assert remote_path("/mnt/data/films/a", maps) == "/data/films/a"
    assert remote_path("/mnt/data/cuts/Low Tide", maps) == "D:\\Cuts\\Low Tide"
    assert remote_path("/mnt/database/a", maps) == "/mnt/database/a"
    assert map_path(remote_path("/mnt/data/cuts/a", maps), maps) == "/mnt/data/cuts/a"
    assert plexes.below("C:\\Out", "c:/out/Low Tide") and not plexes.below("/out", "/output/a")


def made_again(client, tid) -> dict:
    """The one button, pressed for a cut in My cuts."""
    out = client.post("/api/cuts/make", json={"id": tid, "to_plex": True})
    assert out.status_code == 202, out.text
    client.core.worker.run_pending()
    answer: dict = out.json()
    return answer


def renders(client) -> int:
    return [j["kind"] for j in client.get("/api/jobs").json()["jobs"]].count("timeline_render")


@needs_ffmpeg
def test_a_cut_added_twice_is_not_made_twice(client, plex):
    film = Path(build(client, cut(client, built=False))["outputs"][0])
    twin = cut(client, built=False)  # the same cut, as another one in My cuts
    assert client.get(f"/api/cuts/{twin}/films").json()["made"] == str(film.parent)
    assert twin in client.get("/api/cuts/made").json()["ids"]
    # it has a poster of its own. The one next to the film is of the first cut
    own = client.core.posters.folder(twin) / "chosen.png"
    own.parent.mkdir(parents=True)
    own.write_bytes(b"the poster of the twin")
    out = made_again(client, twin)
    assert out["made"] and renders(client) == 1
    seen = client.get(f"/api/cuts/{twin}/in-plex").json()
    assert seen["added"] == {"library": "FansCut movies"} and seen["folder"] == str(film.parent)
    # in Plex too there is only the one
    (item,) = [plex.items[f] for f in plex.items if "output" in f]
    assert plex.posters[item][-1] == own.read_bytes()

    # a scene more is another movie, although the first one is still there
    doc = client.get(f"/api/timelines/{twin}").json()["doc"]
    doc["parts"][0]["segments"].append({"src": "M901", "start": 4, "end": 5})
    client.put(f"/api/timelines/{twin}", json=doc).raise_for_status()
    assert client.get(f"/api/cuts/{twin}/films").json()["made"] == ""
    assert twin not in client.get("/api/cuts/made").json()["ids"]


@needs_ffmpeg
def test_a_list_of_cuts_reads_the_films_once(client, plex, monkeypatch):
    film = Path(build(client, cut(client, built=False))["outputs"][0])
    cuts = {cut(client, built=False) for _ in range(3)}
    made, walks = client.core.made, []
    films = made._films
    monkeypatch.setattr(made, "_films", lambda: walks.append(1) or films())
    assert cuts < set(client.get("/api/cuts/made").json()["ids"]) and len(walks) == 1
    film.unlink()
    assert client.get("/api/cuts/made").json()["ids"] == []


@needs_ffmpeg
def test_a_new_fanscut_knows_a_film_without_a_mark(client, plex, monkeypatch):
    """Made before films had a mark, by a FansCut whose memory is gone."""
    from fanscut.timeline import made

    with monkeypatch.context() as m:
        m.setattr(made, "mark", lambda doc, off: "")
        film = Path(build(client, cut(client, built=False))["outputs"][0])
    film = film.rename(film.with_name("Something else.mkv"))
    client.core.db.execute("DELETE FROM renders")
    client.core.db.execute("DELETE FROM jobs")
    twin = cut(client, built=False)
    assert client.get(f"/api/cuts/{twin}/films").json()["made"] == str(film.parent)
    # the same length, but one film ends sooner in it: that is another cut
    doc = client.get(f"/api/timelines/{twin}").json()["doc"]
    a, b = doc["parts"][0]["segments"]
    a["end"], b["end"] = a["end"] - 1, b["end"] + 1
    client.put(f"/api/timelines/{twin}", json=doc).raise_for_status()
    assert client.get(f"/api/cuts/{twin}/films").json()["made"] == ""


def test_the_mark_is_the_cut_and_not_its_name():
    from fanscut.timeline.made import mark

    doc = {"title": "Low Tide", "series": {"title": "Tide Pool"},
           "sources": {"M901": {"kind": "movie", "tmdb": 901, "duration": 6},
                       "ONE": {"kind": "movie", "tmdb": 901}},
           "parts": [{"segments": [{"src": "M901", "start": 1, "end": 3.5}]}]}
    seg = doc["parts"][0]["segments"][0]
    same = {**doc, "title": "Ebb", "parts": [{"title": "x", "segments": [
        {**seg, "src": "ONE", "start": 1.0, "note": "why", "anchors": {"start": {}}}]}]}
    assert mark(doc, set()) == mark(same, set())
    for change in ({"end": 3.4}, {"audio": {"volume": 0.5}}, {"speed": 0.9}):
        assert mark({**doc, "parts": [{"segments": [{**seg, **change}]}]}, set()) != mark(doc, set())
