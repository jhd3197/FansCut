"""A build that doesn't fit on the disk is not started, and says why."""

import json
import os
import shutil
from copy import deepcopy
from pathlib import Path

import pytest
import responses
from fastapi.testclient import TestClient

from fanscut.core import Core
from fanscut.render import plan, run
from fanscut.server import create_app
from fanscut.timeline import made, room
from tests.conftest import make_video, needs_ffmpeg

GB = 1_000_000_000
KEY = "folder:Tide Pool"
REPO = "https://github.com/someone/low-tide"
TL = {
    "schema": 2, "kind": "timeline", "title": "Low Tide", "series": {"title": "Tide Pool"},
    "sources": {f"S01E0{n}": {"duration": 6.0} for n in (1, 2)},
    "parts": [{"title": "Low Tide", "segments": [
        {"src": "S01E02", "start": 1.0, "end": 4.0},
        {"src": "S01E01", "start": 0.5, "end": 3.5, "xfade_ms": 200}]}],  # so it is encoded
    "credits": {"author": "someone"},
}


def part(out: Path, size: int, in_pieces: bool = True, reused: bool = False) -> dict:
    return {"output": str(out), "bytes": size, "in_pieces": in_pieces, "reused": reused}


def test_a_long_cut_is_there_twice_while_it_is_made(tmp_path):
    a, b, c = (tmp_path / f"{n}.mkv" for n in "abc")
    assert room.needed([part(a, 40)]) == 80
    assert room.needed([part(a, 40, in_pieces=False)]) == 40
    assert room.needed([part(a, 40, reused=True)]) == 0
    # one part after the other: the first is finished when the second is in pieces
    assert room.needed([part(a, 40), part(b, 30), part(c, 90, reused=True)]) == 100
    # the film of the last build goes when the new one takes its place, not before
    a.write_bytes(b"x" * 35)
    assert room.needed([part(a, 40)]) == 80
    assert room.needed([part(a, 40), part(b, 40)]) == 85


def test_what_a_killed_build_left_behind_is_no_reason_to_refuse(tmp_path):
    out = tmp_path / "Low Tide.mkv"
    (tmp_path / "Low Tide.part.mkv").write_bytes(b"x" * 10)
    pieces = tmp_path / ".Low Tide.pieces"
    pieces.mkdir()
    (pieces / "0001.mp4").write_bytes(b"x" * 25)
    assert room.needed([part(out, 40)]) == 45
    assert room.needed([part(out, 40, in_pieces=False)]) == 30  # doesn't touch the pieces
    # the pieces of a show are not called like its file
    show = {**part(tmp_path / "Tide Pool.0a1b2c.mkv", 40), "pieces_dir": str(pieces)}
    assert room.needed([show]) == 55


def test_it_says_how_much_is_needed_and_free_and_where(tmp_path, monkeypatch):
    out = tmp_path / "not there yet" / "Low Tide"
    monkeypatch.setattr(room.os.path, "ismount", lambda p: Path(p) == tmp_path.resolve())
    disk = tmp_path.drive or str(tmp_path.resolve())
    usage = shutil.disk_usage(tmp_path)

    def free(n: int) -> None:
        monkeypatch.setattr(room.shutil, "disk_usage", lambda _: usage._replace(free=n))

    free(int(69.9 * GB))
    assert room.missing([part(out, int(44.1 * GB))], out) == (
        f"It needs up to 89 GB on {disk} while it is made, and 69 GB is free.")
    free(int(88.2 * GB))
    assert room.missing([part(out, int(44.1 * GB))], out) == ""
    free(950_000)
    assert "up to 1.3 GB on" in room.missing([part(out, 640_000_000)], out)
    assert room.missing([part(out, 640_000_000)], out).endswith("and 0.9 MB is free.")
    # two sizes that are nearly the same never read as the same
    free(int(69.2 * GB))
    assert "up to 70 GB" in room.missing([part(out, int(34.7 * GB))], out)


def test_a_disk_without_a_name_is_told_by_the_folder(monkeypatch):
    monkeypatch.setattr(room, "_there", lambda _: Path("/"))
    monkeypatch.setattr(room.Path, "resolve", lambda self: self)
    monkeypatch.setattr(room.os.path, "ismount", lambda _: True)
    assert room.disk_of(Path("films")) == "the disk of films"


def test_a_disk_that_does_not_say_what_is_free_stops_nothing(tmp_path, monkeypatch):
    def broken(_path):
        raise OSError("not supported")

    usage = shutil.disk_usage(tmp_path)
    huge = [part(tmp_path / "Low Tide.mkv", 10**18)]
    assert room.missing(huge, tmp_path)
    monkeypatch.setattr(room.shutil, "disk_usage", broken)
    assert room.missing(huge, tmp_path) == ""
    monkeypatch.setattr(room.shutil, "disk_usage", lambda _: usage._replace(total=0, free=0))
    assert room.missing(huge, tmp_path) == ""


# -- building -----------------------------------------------------------------------------
@pytest.fixture
def films(cfg, tmp_path):
    root = tmp_path / "media" / "Tide Pool"
    root.mkdir(parents=True)
    for n in (1, 2):
        make_video(root / f"Tide Pool - S01E{n:02d}.mkv", seconds=6)
    cfg.library.folder.path = str(tmp_path / "media")
    cfg.catalogues.offline = True
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        c.core = c.app.state.core  # type: ignore[attr-defined]
        yield c


def add(films, doc=TL) -> str:
    tid = films.post(f"/api/series/{KEY}/timelines", json=doc).json()["id"]
    films.post(f"/api/timelines/{tid}/sync")
    films.core.worker.run_pending()
    return tid


def free(monkeypatch, n: int | None) -> None:
    monkeypatch.setattr(room, "free_in", lambda _: n)


def renders(films) -> list[dict]:
    return [j for j in films.get("/api/jobs").json()["jobs"] if j["kind"] == "timeline_render"]


@needs_ffmpeg
def test_a_build_that_does_not_fit_is_not_queued(films, monkeypatch):
    tid = add(films)
    est = films.get(f"/api/timelines/{tid}/estimate").json()
    assert est["best"]["no_room"] == "" and est["best"]["bytes"] > 1000
    free(monkeypatch, 1000)
    est = films.get(f"/api/timelines/{tid}/estimate").json()
    assert est["best"]["no_room"].startswith("It needs up to ")
    r = films.post(f"/api/timelines/{tid}/render", json={})
    assert r.status_code == 400
    assert r.json()["detail"] == "There is not enough free space. " + est["best"]["no_room"]
    assert renders(films) == []
    # pieces next to the movie: it needs exactly twice as much then
    free(monkeypatch, round(est["best"]["bytes"] * 1.5))
    assert films.get(f"/api/timelines/{tid}/estimate").json()["best"]["no_room"] == ""
    monkeypatch.setattr(plan, "PIECE_SECONDS", 3.0)
    assert films.get(f"/api/timelines/{tid}/estimate").json()["best"]["no_room"]


@needs_ffmpeg
def test_a_disk_that_filled_up_stops_the_build_before_it_encodes(films, cfg, monkeypatch):
    tid = add(films)
    job = films.post(f"/api/timelines/{tid}/render", json={}).json()
    free(monkeypatch, 1000)
    monkeypatch.setattr(run, "execute", lambda *_a: pytest.fail("it was encoded"))
    films.core.worker.run_pending()
    done = films.get(f"/api/jobs/{job['id']}").json()
    assert done["status"] == "failed"
    assert done["message"].startswith("There is not enough free space. It needs up to ")
    assert not list(cfg.output_dir.rglob("*.*"))


@needs_ffmpeg
def test_nobody_knows_what_is_free_or_the_movie_is_there(films, monkeypatch):
    tid = add(films)

    def build() -> dict:
        job = films.post(f"/api/timelines/{tid}/render", json={}).json()
        films.core.worker.run_pending()
        return films.get(f"/api/jobs/{job['id']}").json()

    free(monkeypatch, None)
    done = build()
    assert done["status"] == "done", done["message"]
    # a movie that is taken as it is needs nothing, but making it again does
    free(monkeypatch, 0)
    done = build()
    assert done["status"] == "done" and done["result"]["cached"] == 1
    assert films.post(f"/api/timelines/{tid}/render", json={"refresh": True}).status_code == 400


@needs_ffmpeg
def test_a_build_waits_its_turn_when_another_one_fills_the_disk(films, monkeypatch):
    tid = add(films)
    free(monkeypatch, 0)
    films.core.db.execute(
        "INSERT INTO jobs (id, kind, status, payload, result, created_at, updated_at) VALUES"
        " ('b1', 'timeline_render', 'running', '{}', '{}', '2026-01-01', '2026-01-01')")
    assert films.get(f"/api/timelines/{tid}/estimate").json()["best"]["no_room"] == ""
    assert films.post(f"/api/timelines/{tid}/render", json={}).status_code == 200


@needs_ffmpeg
def test_a_small_film_grows_when_it_is_encoded_again(films, cfg):
    def mbit(rate: float, height: int = 1080, codec: str = "h264") -> float:
        video = {"width": height * 16 // 9, "height": height}
        return films.core._encoded(video, rate * 1e6 / 8, codec) * 8 / 1e6

    cfg.ffmpeg.nvenc = True
    assert 2 < mbit(1.5) / 1.5 < 4  # it was made with great care, in a newer format
    assert mbit(40) / 40 < 0.7
    assert mbit(5, 720) < mbit(5) < mbit(5, 2160)
    assert 15 < mbit(25, 2160, "hevc") < 21  # as big as such a cut came out
    card = mbit(5)
    cfg.ffmpeg.nvenc = False
    assert mbit(5) < card
    assert films.core._encoded({}, 1e6, "h264") > 0  # a file that doesn't say how large it is


@needs_ffmpeg
def test_a_build_that_takes_long_can_copy_the_scenes_instead(films, cfg, tmp_path, monkeypatch):
    said = tmp_path / "media" / "Tide Pool" / "Tide Pool - S01E01.en.srt"
    said.write_text("1\n00:00:02,000 --> 00:00:03,000\nLow tide.\n", encoding="utf-8")
    doc = deepcopy(TL)
    del doc["parts"][0]["segments"][1]["xfade_ms"]
    tid = add(films, doc)

    def estimate() -> dict:
        return films.get(f"/api/timelines/{tid}/estimate").json()

    est = estimate()
    # both films are alike, but its scenes have to start on the right picture
    assert est["reasons"][1] == "re-encoded: scenes start or end in the middle of a film"
    assert est["copy"] is None  # it is quick as it is
    monkeypatch.setattr(Core, "LONG", 5)
    assert estimate()["copy"]["name"] == "Quick copy"
    job = films.post(f"/api/timelines/{tid}/render", json={"mode": "copy"}).json()
    films.core.worker.run_pending()
    done = films.get(f"/api/jobs/{job['id']}").json()
    assert done["status"] == "done", done["message"]
    assert done["result"]["stats"][0]["mode"] == "copy"
    # the second scene starts at 1.0 and not at 0.5, where there is no keyframe: so do its lines
    (srt,) = cfg.output_dir.rglob("*.srt")
    assert "00:00:04,000 --> 00:00:05,000" in srt.read_text(encoding="utf-8")
    # it is not as long as the cut, and known as its movie all the same
    monkeypatch.setattr(made, "ROUGH", 0.2)
    monkeypatch.setattr(made, "LEAST", 1)
    assert films.get("/api/cuts/made").json()["ids"] == [tid]

    # films that differ, or a scene with effects, can't be copied
    monkeypatch.setattr(plan, "compatible", lambda _infos: "files differ in size")
    assert estimate()["copy"] is None


# -- a whole show -------------------------------------------------------------------------
SHOW = f"/api/series/{KEY}/render"


def fits(films, **body) -> str:
    r = films.post(SHOW, json={"dry_run": True, **body})
    assert r.status_code == 200, r.text
    return r.json()["no_room"]


def build_show(films, **body) -> dict:
    job = films.post(SHOW, json=body).json()
    films.core.worker.run_pending()
    return films.get(f"/api/jobs/{job['id']}").json()


@needs_ffmpeg
def test_a_show_that_does_not_fit_stops_before_it_encodes(films, cfg, monkeypatch):
    assert fits(films) == ""
    free(monkeypatch, 1000)
    why = fits(films)
    assert why.startswith("It needs up to ") and why.endswith(" is free.")
    monkeypatch.setattr(run, "execute", lambda *_a: pytest.fail("it was encoded"))
    done = build_show(films)
    assert done["status"] == "failed"
    assert done["message"] == "There is not enough free space. " + why
    assert not cfg.output_dir.exists()


@needs_ffmpeg
def test_a_show_needs_its_own_size_and_twice_that_in_pieces(films, cfg, tmp_path, monkeypatch):
    episodes = sum(f.stat().st_size for f in (tmp_path / "media").rglob("*.mkv"))
    monkeypatch.setattr(films.core, "_encoded", lambda video, rate, codec: rate * 0.8)

    def fits_in(times: float, **body) -> bool:
        free(monkeypatch, round(episodes * times))
        return fits(films, **body) == ""

    assert fits_in(1.1) and not fits_in(0.9)  # copied as it is
    assert fits_in(0.9, mode="encode") and not fits_in(0.7, mode="encode")
    monkeypatch.setattr(plan, "PIECE_SECONDS", 3.0)
    assert fits_in(1.7, mode="encode") and not fits_in(1.5, mode="encode")
    # what a killed build left behind goes when the next one starts
    left = cfg.output_dir / ".Tide Pool - fan cut.pieces"
    left.mkdir(parents=True)
    (left / "0001.mp4").write_bytes(b"x" * round(episodes * 0.2))
    assert fits_in(1.5, mode="encode")
    done = build_show(films, mode="encode")
    assert done["status"] == "done", done["message"]
    assert not left.exists()


@needs_ffmpeg
def test_nobody_knows_what_is_free_or_the_show_is_there(films, monkeypatch):
    free(monkeypatch, None)
    assert fits(films) == ""
    done = build_show(films)
    assert done["status"] == "done", done["message"]
    free(monkeypatch, 0)
    assert fits(films) == ""
    done = build_show(films)
    assert done["status"] == "done" and done["result"]["cached"]
    # making it again does need the space
    assert fits(films, refresh=True)
    assert build_show(films, refresh=True)["status"] == "failed"


@needs_ffmpeg
def test_a_show_is_looked_at_again_when_it_is_its_turn(films, monkeypatch):
    free(monkeypatch, 0)
    films.core.db.execute(
        "INSERT INTO jobs (id, kind, status, payload, result, created_at, updated_at) VALUES"
        " ('b1', 'render', 'running', '{}', '{}', '2026-01-01', '2026-01-01')")
    assert fits(films) == ""
    job = films.post(SHOW, json={}).json()
    films.core.db.execute("UPDATE jobs SET status = 'done' WHERE id = 'b1'")
    films.core.worker.run_pending()
    assert films.get(f"/api/jobs/{job['id']}").json()["status"] == "failed"


# -- one button ---------------------------------------------------------------------------
@pytest.fixture
def github():
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        api = "https://api.github.com/repos/someone/low-tide"
        rsps.add(responses.GET, api, json={"default_branch": "main"})
        rsps.add(responses.GET, f"{api}/branches/main", json={"commit": {"sha": "a" * 40}})
        rsps.add(responses.GET, f"{api}/contents/fanscut.json?ref={'a' * 40}",
                 body=json.dumps(TL))
        rsps.add(responses.GET, "https://raw.githubusercontent.com/someone/low-tide/HEAD/"
                 "fanscut.json", body=json.dumps(TL))
        yield rsps


@needs_ffmpeg
def test_the_page_says_so_first_and_offers_the_smaller_one(films, github, monkeypatch):
    def look() -> dict:
        r = films.get("/api/cuts/look", params={"url": REPO})
        assert r.status_code == 200, r.text
        return r.json()["no_room"]

    assert look() is None
    free(monkeypatch, 10_000)
    said = look()
    assert said["why"].startswith("It needs up to ") and said["fast"] is None  # it is SD already
    monkeypatch.setattr(plan, "fast_differs", lambda _infos: True)
    assert look()["fast"] is None  # smaller, and still too large
    monkeypatch.setattr(Core, "FAST_BITRATE", 8_000)
    assert 0 < look()["fast"]["bytes"] <= 10_000 and look()["fast"]["seconds"] > 0

    # pressed all the same: nothing is lined up for a movie that can't be made
    r = films.post("/api/cuts/make", json={"url": REPO})
    assert r.status_code == 400 and "not enough free space" in r.json()["detail"]
    assert films.get("/api/jobs").json()["jobs"] == []
    out = films.post("/api/cuts/make", json={"url": REPO, "quality": "fast"}).json()
    # the time is that of the smaller one now, which is the one being made
    monkeypatch.setattr(Core, "_measured_speed", lambda _s, _m, _r, fast, _g: 0.01 if fast else 1)
    assert films.get(f"/api/cuts/{out['id']}/films").json()["seconds"] > 100
    assert [j["payload"]["quality"] for j in renders(films)] == ["fast"]


@needs_ffmpeg
def test_the_page_looks_at_each_film_once(films, github, tmp_path, monkeypatch):
    """On a network drive that a build reads from, every look can take a second."""
    tid, media = add(films), str(tmp_path / "media")
    pages = [lambda: films.get("/api/cuts/look", params={"url": REPO}),
             lambda: films.get(f"/api/cuts/{tid}/films"),
             lambda: films.get(f"/api/timelines/{tid}/estimate")]
    for page in pages:
        page().raise_for_status()
    asked, stat = [], os.stat
    monkeypatch.setattr(os, "stat", lambda p, *a, **k: asked.append(str(p)) or stat(p, *a, **k))
    for page in pages:
        asked.clear()
        page().raise_for_status()
        looks = [p for p in asked if p.startswith(media) and p.endswith(".mkv")]
        assert len(looks) == len(set(looks)) == 2


@needs_ffmpeg
def test_a_cut_without_its_films_is_not_called_too_large(films, github, monkeypatch):
    doc = deepcopy(TL)
    doc["parts"][0]["segments"][0]["src"] = "S01E09"
    doc["sources"]["S01E09"] = {"duration": 100.0}
    tid = films.post(f"/api/series/{KEY}/timelines", json=doc).json()["id"]
    free(monkeypatch, 0)
    assert films.get(f"/api/cuts/{tid}/films").json()["no_room"] is None


@needs_ffmpeg
def test_a_full_disk_does_not_hide_a_movie_that_is_finished(films, github, monkeypatch):
    tid = add(films)
    films.post(f"/api/timelines/{tid}/render", json={}).raise_for_status()
    films.core.worker.run_pending()
    film = films.get("/api/jobs").json()["jobs"][0]["result"]["outputs"][0]
    free(monkeypatch, 0)
    # the same cut on GitHub, which this FansCut doesn't have
    seen = films.get("/api/cuts/look", params={"url": REPO}).json()
    assert seen["installed"] is None and seen["no_room"] is None
    assert seen["made"] == str(Path(film).parent)
    out = films.post("/api/cuts/make", json={"url": REPO})
    assert out.status_code == 202, out.text
    assert out.json()["made"] and out.json()["jobs"] == [] and len(renders(films)) == 1
    mine = films.get(f"/api/cuts/{out.json()['id']}/films").json()
    assert mine["made"] and mine["no_room"] is None
