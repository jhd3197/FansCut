"""The scene index FansCut makes itself when there is no Marcarr."""

from __future__ import annotations

import os
from types import SimpleNamespace

from fastapi.testclient import TestClient
from marcarr.common.errors import ClientError

from fanscut.config import Config, MarcarrCfg
from fanscut.scenes import link
from fanscut.server import create_app
from tests.conftest import needs_ffmpeg, needs_prompture_video
from tests.test_scenes import SRT, _film

# the second scene goes on into the third, the sound of the fourth and sixth is moved to fit
# their lines, and the last one stops during a sound, not a line
CUT = {"schema": 2, "kind": "timeline", "title": "Low Tide", "series": {"title": "Low Tide"},
       "sources": {"M901": {"kind": "movie", "tmdb": 901}},
       "parts": [{"title": "Low Tide", "segments": [
           {"src": "M901", "start": 0, "end": 5}, {"src": "M901", "start": 22, "end": 23},
           {"src": "M901", "start": 23, "end": 24.5}, {"src": "M901", "start": 2, "end": 3},
           {"src": "M901", "start": 10, "end": 12, "l_cut": 0.8},
           {"src": "M901", "start": 5, "end": 8, "j_cut": 1},
           {"src": "M901", "start": 10, "end": 26}]}]}
EDGES = [(1, "end", 3.833), (2, "start", 20.65), (4, "start", 0.65)]


@needs_ffmpeg
@needs_prompture_video
def test_a_film_is_read_without_marcarr(cfg: Config, tmp_path):
    folder = tmp_path / "movies" / "Tide Pool (2001) {tmdb-901}"
    folder.mkdir(parents=True)
    video = folder / "Tide Pool (2001).mkv"
    _film(video)
    video.with_suffix(".en.srt").write_text(SRT, encoding="utf-8")
    cfg.library.movies.path = str(tmp_path / "movies")
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        core = c.app.state.core
        film = c.get("/api/scenes/films").json()["films"][0]
        key = film["key"]
        assert not film["indexed"] and not film["in_marcarr"]
        assert c.get("/api/scenes/transcript", params={"key": key}).status_code >= 400
        assert c.get("/api/scenes/film", params={"key": key}).json()["index"] is None

        job = c.post("/api/scenes/index", json={"key": key}).json()
        assert (job["kind"], job["status"]) == ("scene_index", "queued")
        steps = c.get("/api/scenes/analysis", params={"key": key}).json()["steps"]
        assert [s["state"] for s in steps] == ["queued", "off", "todo", "off"]
        assert c.post("/api/scenes/analyse", json={"key": key}).json()["queued"] == []  # not twice
        ctx = SimpleNamespace(cancel=None, progress=lambda *_a: None, check=lambda: None)
        assert "4 lines" in core.scenes.own.run({"key": key}, ctx)["message"]

        assert c.get("/api/scenes/films").json()["films"][0]["indexed"]
        steps = c.get("/api/scenes/analysis", params={"key": key}).json()["steps"]
        assert [s["state"] for s in steps] == ["done", "off", "done", "off"]
        lines = c.get("/api/scenes/transcript", params={"key": key, "start": 20}).json()["lines"]
        assert [x["text"] for x in lines] == ["Quidditch practice tonight.", "[door slams]"]
        shots = c.get("/api/scenes/shots", params={"key": key}).json()["shots"]
        assert [round(a) for a, _ in shots] == [0, 10, 20]
        got = c.get("/api/scenes/film", params={"key": key}).json()
        assert got["index"]["scenes"][0]["n"] == 1 and got["cast"] == [] and got["tags"] == []

        cut = c.post("/api/series/movie:901/timelines", json=CUT).json()
        assert "id" in cut, cut
        got = c.get(f"/api/timelines/{cut['id']}/broken-lines").json()
        assert got["not_read"] == []
        assert [(e["segment"], e["side"], e["quiet"]) for e in got["broken"]] == EDGES

        os.utime(video, (1, 1))  # another file in its place: read it again
        assert c.get("/api/scenes/transcript", params={"key": key}).status_code >= 400


def test_a_marcarr_that_was_set_up_is_never_absent(cfg: Config, monkeypatch):
    def down(_self):
        raise ClientError("did not answer")

    def refused(_self):
        raise ClientError("wrong key", 401)

    monkeypatch.setattr(link.Link, "_list_titles", down)
    assert link.Link(lambda: cfg).absent  # no address
    cfg.marcarr.url = MarcarrCfg().url
    assert link.Link(lambda: cfg).absent  # nothing answers at the address it comes with
    cfg.marcarr.url = "http://nas:7470"
    assert not link.Link(lambda: cfg).absent
    cfg.marcarr.url, cfg.marcarr.api_key = MarcarrCfg().url, "mk_one"
    assert not link.Link(lambda: cfg).absent
    cfg.marcarr.api_key = ""
    monkeypatch.setattr(link.Link, "_list_titles", refused)
    assert not link.Link(lambda: cfg).absent


def test_an_unknown_film_cannot_be_read(client):
    assert client.post("/api/scenes/index", json={"key": "nope"}).status_code == 404
