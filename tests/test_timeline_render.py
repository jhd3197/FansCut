"""Timeline render end to end: Plex-style layout, chapters, per-part cache."""

import json
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fanscut.render import plan
from fanscut.server import create_app
from tests.conftest import make_video, needs_ffmpeg

pytestmark = needs_ffmpeg
KEY = "folder:Tide Pool"
TL = {
    "schema": 2, "kind": "timeline", "title": "Tide Pool — Chronological",
    "series": {"title": "Tide Pool"},
    "sources": {f"S01E0{n}": {"duration": 6.0} for n in (1, 2, 3)},
    "parts": [
        {"title": "The Beginning", "segments": [
            {"src": "S01E03", "start": 1.0, "end": 4.0},
            {"src": "S01E01", "start": 0.5, "end": 3.5}]},
        {"title": "The Middle", "segments": [
            {"src": "S01E02", "start": 2.0, "end": 5.5}]},
    ],
    "credits": {"author": "test"},
}
SHOW_DIR = Path("Tide Pool (Chronological)") / "Season 01"


@pytest.fixture
def tl_client(cfg, tmp_path):
    root = tmp_path / "media" / "Tide Pool"
    root.mkdir(parents=True)
    for n in (1, 2, 3):
        make_video(root / f"Tide Pool - S01E{n:02d}.mkv", seconds=6)
    cfg.library.folder.path = str(tmp_path / "media")
    cfg.catalogues.offline = True
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        c.core = c.app.state.core  # type: ignore[attr-defined]
        yield c


def _render(tl_client):
    tid = tl_client.post(f"/api/series/{KEY}/timelines", json=TL).json()["id"]
    tl_client.post(f"/api/timelines/{tid}/sync")
    tl_client.core.worker.run_pending()  # sync
    job = tl_client.post(f"/api/timelines/{tid}/render", json={"mode": "encode"}).json()
    tl_client.core.worker.run_pending()  # render
    return tid, tl_client.get(f"/api/jobs/{job['id']}").json()


def _chapters(path: str) -> list[str]:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", path],
                       capture_output=True, text=True, check=True)
    return [c["tags"]["title"] for c in json.loads(r.stdout)["chapters"]]


def test_timeline_renders_plex_layout(tl_client, cfg):
    tid, done = _render(tl_client)
    assert done["status"] == "done", done["message"]
    res = done["result"]
    assert res["parts"] == 2 and res["cached"] == 0
    out_dir = Path(cfg.paths.output_dir) / SHOW_DIR
    p1 = out_dir / "Tide Pool (Chronological) - S01E01 - The Beginning.mkv"
    p2 = out_dir / "Tide Pool (Chronological) - S01E02 - The Middle.mkv"
    assert [Path(o).name for o in res["outputs"]] == [p1.name, p2.name]
    assert p1.is_file() and p2.is_file()
    assert _chapters(str(p1)) == ["S01E03", "S01E01"]  # one chapter per source episode
    assert (out_dir / "Tide Pool (Chronological) - S01E01 - The Beginning.nfo").is_file()
    assert (out_dir.parent / "tvshow.nfo").is_file()
    assert "Chronological" in (out_dir.parent / "tvshow.nfo").read_text()

    # A cache hit must retain every part when Keep is requested.
    for row in tl_client.core.list_renders():
        tl_client.core.set_render_keep(row["hash"], False)
    job2 = tl_client.post(f"/api/timelines/{tid}/render",
                          json={"mode": "encode", "keep": True}).json()
    tl_client.core.worker.run_pending()
    res2 = tl_client.get(f"/api/jobs/{job2['id']}").json()["result"]
    assert res2["cached"] == 2 and res2["outputs"] == res["outputs"]
    assert [r["keep"] for r in tl_client.core.list_renders()] == [True, True]


def _optional_timeline(tl_client, *, all_optional=False):
    doc = deepcopy(TL)
    doc["toggles"] = [{"id": "extra", "label": "Extra", "default": False, "needs": []}]
    doc["variants"] = [{"id": "long", "label": "Extended", "toggles": {"extra": True}}]
    for part in doc["parts"][0 if all_optional else 1:]:
        for segment in part["segments"]:
            segment["when"] = "extra"
    tid = tl_client.post(f"/api/series/{KEY}/timelines", json=doc).json()["id"]
    tl_client.post(f"/api/timelines/{tid}/sync").raise_for_status()
    tl_client.core.worker.run_pending()
    return f"/api/timelines/{tid}/render"


def test_variant_reusing_first_part_builds_in_its_own_folder(tl_client):
    endpoint = _optional_timeline(tl_client)

    def render(variant):
        job = tl_client.post(endpoint, json={"mode": "encode", "variant": variant}).json()
        tl_client.core.worker.run_pending()
        done = tl_client.get(f"/api/jobs/{job['id']}").json()
        assert done["status"] == "done", done["message"]
        return done["result"]

    original = render(None)
    variant = render("long")
    assert len(variant["outputs"]) == 2
    for name in variant["outputs"]:
        assert "Extended" in name and Path(name).is_file()
        assert Path(name).with_suffix(".nfo").is_file()
    assert render(None)["outputs"] == original["outputs"]
    assert render("long")["cached"] == 2


def test_empty_timeline_does_not_report_success(tl_client, cfg, monkeypatch):
    endpoint = _optional_timeline(tl_client, all_optional=True)
    monkeypatch.setattr(tl_client.core, "_plex_refresh", lambda: pytest.fail("unexpected scan"))
    dry = tl_client.post(endpoint, json={"dry_run": True}).json()
    assert all(part["skipped"] for part in dry["parts"])
    job = tl_client.post(endpoint, json={}).json()
    tl_client.core.worker.run_pending()
    done = tl_client.get(f"/api/jobs/{job['id']}").json()
    assert done["status"] == "failed" and "Nothing to render" in done["message"]
    assert not list(cfg.output_dir.rglob("*.nfo"))
    assert not tl_client.core.list_renders()


def test_timeline_render_requires_sync(tl_client):
    tid = tl_client.post(f"/api/series/{KEY}/timelines", json=TL).json()["id"]
    r = tl_client.post(f"/api/timelines/{tid}/render", json={})
    assert r.status_code == 400 and "sync" in r.json()["detail"]


def test_timeline_dry_run_matches_render(tl_client):
    tid, done = _render(tl_client)
    dry = tl_client.post(f"/api/timelines/{tid}/render", json={"dry_run": True}).json()
    assert dry["show"] == "Tide Pool (Chronological)" and dry["synced"] is True
    assert [p["title"] for p in dry["parts"]] == ["The Beginning", "The Middle"]
    assert dry["parts"][0]["runtime"] == pytest.approx(6.0, abs=0.2)
    assert dry["parts"][0]["command"][0] == "ffmpeg"
    assert [Path(p["output"]).name for p in dry["parts"]] == [
        Path(o).name for o in done["result"]["outputs"]]


def test_missing_source_fails_loudly(tl_client):
    doc = dict(TL)
    doc["parts"] = [{"title": "p", "segments": [{"src": "S01E09", "start": 0, "end": 3}]}]
    doc["sources"]["S01E09"] = {"duration": 100.0}
    r = tl_client.post(f"/api/series/{KEY}/timelines", json=doc)
    assert r.json()["missing"] == [{"src": "S01E09", "parts": [1], "note": ""}]
    tid = r.json()["id"]
    tl_client.post(f"/api/timelines/{tid}/sync")
    tl_client.core.worker.run_pending()
    r = tl_client.post(f"/api/timelines/{tid}/render", json={"dry_run": True})
    assert r.status_code == 400 and "no file" in r.json()["detail"]


def test_a_changed_cut_is_built_from_its_film_and_the_new_scenes(tl_client, cfg, monkeypatch):
    monkeypatch.setattr(plan, "OPEN_PIXELS", 1)  # each scene is a piece
    doc = deepcopy(TL)
    del doc["parts"][1]
    scenes = doc["parts"][0]["segments"] = [
        {"src": "S01E03", "start": 1.0, "end": 4.0},
        {"src": "S01E01", "start": 0.5, "end": 3.5, "xfade_ms": 200},  # can't just be copied
        {"src": "S01E02", "start": 2.0, "end": 5.5}]
    tid = tl_client.post(f"/api/series/{KEY}/timelines", json=doc).json()["id"]

    def build(**body):
        tl_client.post(f"/api/timelines/{tid}/sync")
        tl_client.core.worker.run_pending()
        job = tl_client.post(f"/api/timelines/{tid}/render", json=body).json()
        tl_client.core.worker.run_pending()
        done = tl_client.get(f"/api/jobs/{job['id']}").json()
        assert done["status"] == "done", done["message"]
        return done["result"]

    first = build()
    assert first["stats"][0]["copied"] == 0
    scenes.insert(0, {"src": "S01E01", "start": 4.0, "end": 5.0})
    assert tl_client.put(f"/api/timelines/{tid}", json=doc).status_code == 200
    tl_client.post(f"/api/timelines/{tid}/sync")
    tl_client.core.worker.run_pending()
    est = tl_client.get(f"/api/timelines/{tid}/estimate").json()
    assert est["best"]["copied"] >= 9
    # what is copied is as big as it is in the film that is there
    size = Path(first["outputs"][0]).stat().st_size
    assert 0.8 * size < est["best"]["bytes"] < 1.4 * size
    again = build()
    assert again["cached"] == 0 and again["outputs"] == first["outputs"]
    assert 9 <= again["stats"][0]["copied"] <= 10 and "from the film before" in again["message"]
    assert _chapters(again["outputs"][0]) == ["S01E01", "S01E03", "S01E01", "S01E02"]
    assert not list(Path(again["outputs"][0]).parent.glob(".*pieces"))
    assert all("pieces" not in r for r in tl_client.core.list_renders())
    speed = tl_client.core._measured_speed("encode", "sd", False)  # noqa: SLF001
    assert speed == pytest.approx(first["stats"][0]["runtime"] / first["stats"][0]["seconds"])

    # "Render again" makes all of it, and so does a film that isn't the one we made
    assert build(refresh=True)["stats"][0]["copied"] == 0
    scenes.pop(0)
    tl_client.put(f"/api/timelines/{tid}", json=doc)
    with open(again["outputs"][0], "ab") as f:
        f.write(b"\0")
    assert build()["stats"][0]["copied"] == 0
