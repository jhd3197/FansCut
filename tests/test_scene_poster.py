"""A trailer, a song or a short gets a poster out of its own scenes; a movie doesn't."""

import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from fanscut import scene_poster as sp
from fanscut.server import create_app

EXTRA = {"schema": 2, "kind": "timeline", "series": {"title": "Tide"}, "title": "The harbour song", "type": "song", "extra_of": {"title": "Tide"},
         "sources": {"A": {"kind": "movie", "tmdb": 1}}, "parts": [{"title": "One", "segments": [
             {"src": "A", "start": n * 10, "end": n * 10 + 4} for n in range(8)]}]}


def picture(kind: str, size=(320, 180)) -> bytes:
    w, h = size
    px = np.zeros((h, w, 3), dtype=np.uint8)
    if kind == "good":  # half light, half dark, with edges and colours
        px[:, ::8] = (240, 150, 60)
        px[:, 4::8] = (40, 90, 200)
        px[h // 2:, :] //= 2
    elif kind == "dull":
        px[:] = 110
    out = io.BytesIO()
    Image.fromarray(px).save(out, "PNG")
    return out.getvalue()


def test_a_picture_with_something_in_it_wins():
    good, dull, black = (sp.of(picture(k)) for k in ("good", "dull", "black"))
    assert good > sp.GOOD > dull > black


def test_black_bars_are_left_out_and_the_shape_is_a_poster():
    lum = np.zeros((180, 320), dtype=np.uint8)
    lum[24:156, :] = 120
    assert sp.bars(lum) == (0, 24, 320, 156)
    assert sp.bars(np.zeros((10, 20), dtype=np.uint8)) == (0, 0, 20, 10)
    with Image.open(io.BytesIO(sp.cropped(picture("good", (1920, 1080))))) as im:
        assert (im.format, im.size) == ("JPEG", (1000, 1500))


def test_the_strip_with_the_most_in_it_is_taken():
    lum = np.zeros((100, 300), dtype=np.uint8)
    lum[:, 200:260:2] = 255
    assert 160 <= sp.window(lum, 100) <= 200
    assert sp.window(lum, 400) == 0


def test_only_extras_get_one():
    assert sp.ScenePosters.wanted(EXTRA)
    assert sp.ScenePosters.wanted({"type": "trailer"})
    assert not sp.ScenePosters.wanted({"type": "movie"})


@pytest.fixture
def pc(cfg, tmp_path, monkeypatch):
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        core = c.core = c.app.state.core
        c.doc = dict(EXTRA)
        c.seen = []
        c.film = tmp_path / "a.mkv"
        c.film.write_bytes(b"film")
        monkeypatch.setattr(core, "get_timeline", lambda tid, with_doc=True: {"id": tid, "doc": c.doc})
        monkeypatch.setattr(core.posters, "_doc", lambda tid: c.doc)
        monkeypatch.setattr(core, "_timeline_ctx", lambda tid: (c.doc, "", {}))
        monkeypatch.setattr(core, "_source_files", lambda key, doc: {"A": (str(c.film), 100.0)})

        def frame(place, width):
            c.seen.append(place)
            return picture("good" if place[1] > 30 else "black", (320, 180))

        monkeypatch.setattr(core.posters.scenes, "_frame", frame)
        yield c


def test_an_extra_shows_a_scene_and_another_when_asked(pc):
    first = pc.get("/api/timelines/t1/poster")
    assert first.status_code == 200 and first.content[:2] == b"\xff\xd8"
    asked = len(pc.seen)
    assert {f for f, _ in pc.seen} == {str(pc.film)}
    assert pc.get("/api/timelines/t1/poster").status_code == 200
    assert len(pc.seen) == asked  # made once
    before = pc.core.posters.current("t1").stat().st_mtime_ns
    st = pc.post("/api/timelines/t1/poster/scene")
    assert st.status_code == 200 and st.json()["chosen"].startswith("scene-")
    assert pc.core.posters.current("t1").stat().st_mtime_ns != before


def test_a_movie_shows_no_scene(pc):
    pc.doc = {**EXTRA, "type": "movie"}
    del pc.doc["extra_of"]
    assert pc.get("/api/timelines/t1/poster").status_code == 404
    assert not pc.seen


def test_no_films_no_scene(pc, monkeypatch):
    monkeypatch.setattr(pc.core, "_source_files", lambda key, doc: {"A": (None, None)})
    assert pc.get("/api/timelines/t1/poster").status_code == 404
    assert pc.post("/api/timelines/t1/poster/scene").status_code == 404


def test_the_finished_movie_is_used_when_there_is_one(pc, monkeypatch, tmp_path):
    film = tmp_path / "song.mkv"
    monkeypatch.setattr(pc.core.built_in_plex, "built", lambda tid: [film])
    monkeypatch.setattr(pc.core, "prober", lambda f: {"duration": 240.0})
    assert pc.get("/api/timelines/t1/poster").status_code == 200
    assert {f for f, _ in pc.seen} == {str(film)}


def test_a_cut_plays_from_the_films_before_it_is_made(pc, monkeypatch):
    out = pc.get("/api/cuts/preview?id=t1").json()
    assert (out["made"], out["total"], len(out["scenes"])) == (False, 32.0, 8)
    assert out["pieces"][1] == {"src": "A", "start": 10.0, "end": 14.0, "at": 4.0}
    assert pc.get("/api/cuts/preview").status_code == 400
    bad = pc.get("/api/cuts/preview/clip?id=t1&src=Z&start=0&end=3")
    assert bad.status_code == 404
    assert pc.get("/api/cuts/preview/clip?id=t1&src=A&start=3&end=1").status_code == 400
    still = pc.get("/api/cuts/preview/still?id=t1")
    assert still.status_code == 200 and still.headers["content-type"] == "image/jpeg"


def test_a_long_scene_is_cut_into_pieces():
    from fanscut.preview import windows

    assert windows(0, 5) == [(0, 5)]
    assert windows(10, 60) == [(10, 16.0), (16.0, 36.0), (36.0, 60)]


def test_an_extra_leaves_the_poster_to_its_movie(pc, tmp_path, monkeypatch):
    """Up to 0.1.17 everything that came with a cut was given the poster of that cut."""
    poster = tmp_path / "tide.jpg"
    poster.write_bytes(picture("good"))
    rows = {"main": "fanscut.json", "extra": "cuts/song.cut.json"}
    monkeypatch.setattr(pc.core.db, "one", lambda sql, args=(): {
        "poster": str(poster), "path": rows[args[0]]})
    assert pc.core.posters.own("main") == poster
    assert pc.core.posters.own("extra") is None
    pc.doc["poster"] = "song.jpg"  # one it brings itself
    assert pc.core.posters.own("extra") == poster
