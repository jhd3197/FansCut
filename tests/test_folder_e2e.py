"""Folder mode with real tiny videos: list, label, detect nothing, render, CLI."""

import json
import subprocess
import sys
from pathlib import Path
from shutil import copyfile

import pytest
from fastapi.testclient import TestClient

from fanscut import cli
from fanscut.server import create_app
from tests.conftest import make_video, needs_ffmpeg

pytestmark = needs_ffmpeg
KEY = "folder:Tide Pool"


@pytest.fixture
def media_client(cfg, tmp_path):
    root = tmp_path / "media" / "Tide Pool"
    root.mkdir(parents=True)
    for n in (1, 2, 3):
        make_video(root / f"Tide Pool - S01E{n:02d}.mkv", seconds=6)
    cfg.library.folder.path = str(tmp_path / "media")
    cfg.catalogues.offline = True
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        c.core = c.app.state.core  # type: ignore[attr-defined]
        yield c


def test_folder_series_and_probed_durations(media_client):
    series = media_client.get("/api/library/series").json()["series"]
    assert [(s["key"], s["episode_count"]) for s in series] == [(KEY, 3)]
    eps = media_client.get(f"/api/series/{KEY}/episodes").json()["episodes"]
    assert [e["id"] for e in eps] == ["S01E01", "S01E02", "S01E03"]
    assert all(e["duration"] == pytest.approx(6, abs=0.3) for e in eps)


def test_season_selection_matches_episode_table(media_client, tmp_path):
    media = tmp_path / "media" / "Tide Pool"
    for n in (1, 2, 3):
        copyfile(media / f"Tide Pool - S01E0{n}.mkv", media / f"Tide Pool - S02E0{n}.mkv")
    base = f"/api/series/{KEY}"
    media_client.put(f"{base}/match", json={"mal_id": 900001}).raise_for_status()
    episodes = media_client.get(f"{base}/episodes").json()["episodes"]
    expected = [e["id"] for e in episodes if e["season"] == 2 and e["include"]]
    assert expected == ["S02E01", "S02E03"]
    cut = media_client.post(f"{base}/cut", json={"seasons": [2]}).json()
    assert cut["kept_episodes"] == expected

    # An explicit season match still starts at catalogue episode one.
    media_client.put(f"{base}/match", json={"mal_id": 900001, "season": 2}).raise_for_status()
    cut = media_client.post(f"{base}/cut", json={"seasons": [2]}).json()
    assert cut["kept_episodes"] == ["S02E01"]


def test_render_job_end_to_end(media_client, cfg):
    media_client.put(f"/api/series/{KEY}/episodes/S01E02/override", json={"include": False})
    media_client.put(f"/api/series/{KEY}/episodes/S01E01/trims/outro", json={"start": 4, "end": 6})
    media_client.put(f"/api/series/{KEY}/settings", json={"pad": 0, "min_segment": 1})
    body = {"mode": "encode"}
    dry = media_client.post(f"/api/series/{KEY}/render", json={**body, "dry_run": True}).json()
    assert dry["cut"]["totals"]["kept"] == 2
    job = media_client.post(f"/api/series/{KEY}/render", json=body).json()
    media_client.core.worker.run_pending()
    done = media_client.get(f"/api/jobs/{job['id']}").json()
    assert done["status"] == "done", done["message"]
    out = done["result"]["output"]
    dest = Path(out)
    assert dest.name.startswith("Tide Pool - fan cut.") and dest.suffix == ".mkv"
    assert dest.parent == cfg.output_dir / "Tide Pool - fan cut"
    assert done["result"]["cached"] is False
    assert dest.is_file()
    nfo = dest.parent / "Tide Pool - fan cut.nfo"
    assert nfo.is_file() and "Tide Pool - fan cut" in nfo.read_text()
    assert done["result"]["nfo"] == str(nfo)
    if cfg.render.poster:
        assert (dest.parent / "poster.jpg").is_file() or done["result"]["poster"] in (
            None,
            str(dest.parent / "poster.jpg"),
        )
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", out],
        capture_output=True,
        text=True,
        check=True,
    )
    assert float(json.loads(probe.stdout)["format"]["duration"]) == pytest.approx(10, abs=0.4)
    # a second render of the same cut is a cache hit, not a new file
    job2 = media_client.post(f"/api/series/{KEY}/render", json=body).json()
    media_client.core.worker.run_pending()
    done2 = media_client.get(f"/api/jobs/{job2['id']}").json()["result"]
    assert done2["cached"] is True and done2["output"] == out
    renders = media_client.get("/api/renders").json()["renders"]
    assert [r["path"] for r in renders] == [out] and renders[0]["keep"] is True
    # refresh re-renders over the same deterministic path
    job3 = media_client.post(f"/api/series/{KEY}/render", json={**body, "refresh": True}).json()
    media_client.core.worker.run_pending()
    done3 = media_client.get(f"/api/jobs/{job3['id']}").json()["result"]
    assert done3["cached"] is False and done3["output"] == out


@pytest.mark.parametrize("setting", ["layout", "container", "output_folder"])
def test_export_matches_preview_after_setting_change(media_client, cfg, setting, tmp_path):
    endpoint = f"/api/series/{KEY}/render"

    def render():
        job = media_client.post(endpoint, json={"mode": "encode"}).json()
        media_client.core.worker.run_pending()
        done = media_client.get(f"/api/jobs/{job['id']}").json()
        assert done["status"] == "done", done["message"]
        return done["result"]

    first = render()
    if setting == "layout":
        cfg.render.series_layout = "flat"
    elif setting == "container":
        cfg.ffmpeg.container = "mp4"
    else:
        cfg.paths.output_dir = str(tmp_path / "new-output")
    dry = media_client.post(endpoint, json={"dry_run": True, "mode": "encode"}).json()
    assert not dry["cached"]
    second = render()
    assert second["output"] == dry["render"]["output"] != first["output"]
    assert Path(second["output"]).is_file() and Path(first["output"]).is_file()
    assert len(media_client.core.list_renders()) == 2
    assert render()["cached"]


def test_series_uses_preferred_audio(media_client, tmp_path, cfg):
    # Give the fixture two tagged tracks so FFprobe and the planner see real indices.
    for source in (tmp_path / "media" / "Tide Pool").glob("*.mkv"):
        temp = tmp_path / "tagged.mkv"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(source), "-map", "0:v:0",
                        "-map", "0:a:0", "-map", "0:a:0", "-c", "copy",
                        "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=jpn",
                        str(temp)], check=True)
        temp.replace(source)
    core = media_client.core
    first = core.dry_run(KEY, None, None, "encode")["render"]
    cfg.render.language = "jpn"
    second = core.dry_run(KEY, None, None, "encode")["render"]
    assert second["files"]["filter.txt"].count(":a:1]") == 3
    assert first["cache_key"] != second["cache_key"]
    assert core.dry_run(KEY, None, None, "auto")["render"]["mode"] == "encode"
    cfg.render.language = "spa"
    fallback = core.dry_run(KEY, None, None, "encode")["render"]
    assert fallback["cache_key"] == first["cache_key"]
    assert any("no 'spa' audio" in w for w in fallback["warnings"])


def test_flat_layout_keeps_the_legacy_path(media_client, cfg):
    cfg.render.series_layout = "flat"
    media_client.put(f"/api/series/{KEY}/settings", json={"pad": 0, "min_segment": 1})
    job = media_client.post(f"/api/series/{KEY}/render", json={"mode": "encode"}).json()
    media_client.core.worker.run_pending()
    done = media_client.get(f"/api/jobs/{job['id']}").json()
    assert done["status"] == "done", done["message"]
    dest = Path(done["result"]["output"])
    assert dest.parent == cfg.output_dir
    assert dest.name.startswith("Tide Pool - fan cut.") and dest.suffix == ".mkv"
    assert dest.is_file()
    assert Path(done["result"]["nfo"]).name == "Tide Pool - fan cut.nfo"


def test_cli_doctor_scan_and_help(cfg, tmp_path, capsys):
    path = tmp_path / "c.yaml"
    path.write_text(
        f"paths:\n  data_dir: {cfg.paths.data_dir}\n  output_dir: {cfg.paths.output_dir}\n"
        f"library:\n  folder:\n    path: {tmp_path / 'nothing'}\n"
    )
    assert cli.main(["--config", str(path), "doctor"]) == 1  # the media folder does not exist
    assert "ok   ffmpeg" in capsys.readouterr().out
    assert cli.main(["--config", str(path), "scan"]) == 0
    with pytest.raises(SystemExit):
        cli.main(["--version"])


def test_module_entrypoint_prints_help():
    out = subprocess.run(
        [sys.executable, "-m", "fanscut", "--help"], capture_output=True, text=True
    )
    assert out.returncode == 0 and "serve" in out.stdout


def test_render_with_relative_media_path(cfg, tmp_path, monkeypatch):
    root = tmp_path / "media" / "Harbor Lights"
    root.mkdir(parents=True)
    for n in (1, 2):
        make_video(root / f"Harbor Lights - S01E{n:02d}.mkv", seconds=4)
    monkeypatch.chdir(tmp_path)
    cfg.library.folder.path = "./media"
    cfg.paths.data_dir = "./data"
    cfg.paths.output_dir = "./output"
    cfg.catalogues.offline = True
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        key = "folder:Harbor Lights"
        job = c.post(f"/api/series/{key}/render", json={"mode": "copy"}).json()
        c.app.state.core.worker.run_pending()
        done = c.get(f"/api/jobs/{job['id']}").json()
        assert done["status"] == "done", done["message"]
