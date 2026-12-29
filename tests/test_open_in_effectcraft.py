"""Open in EffectCraft: the scenes as files of their own, in a project that is opened."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fanscut.config import FFmpegCfg
from fanscut.models import Segment
from fanscut.render import effectcraft as engine
from fanscut.render import ffmpeg
from fanscut.server import create_app
from fanscut.timeline import effectcraft
from tests.conftest import needs_ffmpeg
from tests.test_virtual import X264, X265, film

FF = FFmpegCfg()
RATE = 24000 / 1001


def picture(path: str | Path, frame: float) -> bytes:
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", f"{(frame - 0.4) / RATE:.5f}", "-i", str(path),
         "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"],
        check=True, capture_output=True).stdout


@needs_ffmpeg
@pytest.mark.parametrize("video", [(*X264, "-bf", "3"), (*X265, "-bf", "3")])
def test_a_scene_that_is_copied_starts_on_its_picture(tmp_path, video):
    """ffmpeg steps back before it looks for a keyframe, and a copy with B-frames doesn't
    start at 0. Both used to shift the scene."""
    source = str(film(tmp_path / "a.mkv", seconds=8, video=video))
    info = ffmpeg.probe(FF, source)
    for frame in (0, 48, 49, 77):  # the start, on a keyframe, right behind one, between two
        seg = Segment("M1", source, frame / RATE, frame / RATE + 1)
        piece, offset = engine.cut_piece(FF, seg, info, tmp_path, f"p{frame}", ("h264", "hevc"))
        assert ffmpeg.probe(FF, str(piece))["video"]["codec"] == info["video"]["codec"]
        first = engine._first_pts(FF, piece)  # -ss counts from there
        assert picture(piece, round((offset - first) * RATE) + 0.01) == picture(source, frame)


def test_it_is_found_with_its_tool_and_not_in_a_container(cfg, tmp_path, monkeypatch):
    exe = ".exe" if sys.platform == "win32" else ""
    for name in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"):
        monkeypatch.setenv(name, str(tmp_path / "none"))
    monkeypatch.setenv("PATH", str(tmp_path / "none"))
    cfg.render.effectcraft_cli = str(tmp_path / f"effectcraft-cli{exe}")
    (tmp_path / f"effectcraft-cli{exe}").touch(mode=0o755)
    if sys.platform != "darwin":  # a Mac's folder for apps is always looked in
        assert effectcraft.found(cfg) is None
    (tmp_path / f"effectcraft{exe}").touch(mode=0o755)
    app, cli = effectcraft.found(cfg)
    assert (app.stem, cli.stem) == ("effectcraft", "effectcraft-cli")
    real = Path.exists
    monkeypatch.setattr(Path, "exists", lambda p: p.name == ".dockerenv" or real(p))
    assert effectcraft.found(cfg) is None


def seen_from(app, host):
    """The app as a browser at that address gets it."""
    async def asgi(scope, receive, send):
        await app({**scope, "client": (host, 5000)} if scope["type"] == "http" else scope,
                  receive, send)
    return TestClient(asgi, base_url="http://localhost")


@pytest.fixture
def client(cfg, tmp_path, monkeypatch):
    """A FansCut on this computer, with a cut of two parts, and an EffectCraft that only
    writes down what it was asked."""
    a = film(tmp_path / "movies" / "Tide Pool (2001) {tmdb-901}" / "film.mkv", seconds=6)
    film(tmp_path / "movies" / "Low Tide (2003) {tmdb-902}" / "film.mkv", seconds=6, tone=900)
    cfg.library.movies.path = str(a.parent.parent)
    cfg.catalogues.offline = True
    cfg.render.language = "spa"
    asked = []

    def run(cmd, timeout):
        steps = json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))
        asked.append(steps)
        Path(cmd[cmd.index("--save-as") + 1]).write_text("{}", encoding="utf-8")

    monkeypatch.setattr(effectcraft, "found", lambda _cfg: (Path("app"), Path("cli")))
    monkeypatch.setattr(effectcraft.engine, "_run", run)
    monkeypatch.setattr(effectcraft, "_start", asked.append)
    app = create_app(cfg, tmp_path / "config.yaml", start_worker=False)
    with seen_from(app, "127.0.0.1") as c:
        c.core, c.asked, c.away = app.state.core, asked, seen_from(app, "192.0.2.7")
        doc = {"schema": 2, "kind": "timeline", "title": "Tides", "series": {"title": "Tides"},
               "sources": {f"M{t}": {"kind": "movie", "tmdb": t, "duration": 6}
                           for t in (901, 902)},
               "parts": [{"title": "One", "segments": [
                              {"src": "M901", "start": 1, "end": 2, "desc": "A pool"},
                              {"src": "M902", "start": 2, "end": 4, "desc": "Fast",
                               "speed": 2.0, "video": {"fade_in": 0.2}}]},
                         {"title": "One", "segments": [
                              {"src": "M901", "start": 3, "end": 4, "desc": "The end"}]}]}
        made = c.post("/api/series/movie:901/timelines", json=doc)
        assert made.status_code == 201, made.text
        c.at = f"/api/timelines/{made.json()['id']}/effectcraft"
        yield c


@needs_ffmpeg
def test_the_picked_scenes_become_a_project_that_opens(client):
    view = client.get(client.at).json()
    assert [(s["name"], s["seconds"]) for s in view["scenes"]] == [
        ("A pool", 1), ("Fast", 1), ("The end", 1)]
    assert all(s["bytes"] > 0 for s in view["scenes"]) and not view["made"]

    asked = client.post(client.at, json={"first": 2, "last": 3})
    assert asked.status_code == 202
    client.core.worker.run_pending()
    view = client.get(client.at).json()
    assert view["job"]["status"] == "done", view["job"]
    [made] = view["made"]
    assert (made["first"], made["last"], made["scenes"], made["left_out"]) == (2, 3, 2, ["fades"])
    folder = client.core.cfg.data_dir / "effectcraft" / client.at.split("/")[3] / "1"
    assert sorted(p.name for p in (folder / "scenes").iterdir()) == [
        "002.mp4", "002.wav", "003.mp4", "003.wav"]
    steps, opened = client.asked
    assert steps == [{"command": "file.importTimeline",
                      "params": {"path": str(folder / "cut.fcpxml")}}]
    assert opened == ["app", str(folder / "Tides.ecproj")]
    text = (folder / "cut.fcpxml").read_text(encoding="utf-8")
    assert text.count("<chapter-marker") == 2 and "film.mkv" not in text
    # the sound of a scene at double speed is as long as its picture
    fast = ffmpeg.probe(FF, str(folder / "scenes" / "002.wav"))
    assert fast["duration"] == pytest.approx(2, abs=0.1)  # 1 s, and half of each second around it

    # another one leaves the first alone, and either opens again
    client.post(client.at, json={"first": 1, "last": 1})
    client.core.worker.run_pending()
    assert [m["id"] for m in client.get(client.at).json()["made"]] == [2, 1]
    again = client.post(f"{client.at}/1/open")
    assert again.status_code == 200 and client.asked[-1] == opened
    deleted = client.delete(f"{client.at}/1")
    assert deleted.status_code == 200 and not folder.exists()
    gone = client.post(f"{client.at}/1/open")
    assert gone.status_code == 404


@needs_ffmpeg
def test_nothing_is_left_of_one_that_failed(client, monkeypatch):
    def fail(_cmd, timeout):
        raise engine.EffectCraftError("it said no")

    monkeypatch.setattr(effectcraft.engine, "_run", fail)
    client.post(client.at, json={"last": 1})
    client.core.worker.run_pending()
    view = client.get(client.at).json()
    assert view["job"]["status"] == "failed" and "it said no" in view["job"]["message"]
    assert not view["made"]
    assert not list((client.core.cfg.data_dir / "effectcraft").glob("*/*"))


@needs_ffmpeg
def test_it_needs_the_room_and_a_scene(client, monkeypatch):
    none = client.post(client.at, json={"first": 9, "last": 9})
    assert "at least one" in none.text
    monkeypatch.setattr(effectcraft.room, "free_in", lambda _p: 10)
    r = client.post(client.at, json={"last": 3})
    assert r.status_code == 400 and "Pick fewer scenes" in r.text


@needs_ffmpeg
def test_only_this_computer_can_start_it(client):
    assert client.get("/api/effectcraft").json() == {"ready": True}
    away = {"X-Forwarded-For": "192.0.2.7"}
    assert client.get("/api/effectcraft", headers=away).json() == {"ready": False}
    for r in (client.post(client.at, json={"last": 1}, headers=away),
              client.post(f"{client.at}/1/open", headers=away)):
        assert r.status_code == 400 and "localhost" in r.text
    assert client.away.get("/api/effectcraft").json() == {"ready": False}
    refused = client.away.post(client.at, json={"last": 1})
    assert refused.status_code == 400
    assert not client.asked
