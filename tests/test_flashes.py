"""A blink of something else at a scene's edge, such as the end credits after the picture went black."""

import subprocess

import numpy as np
import pytest
from marcarr.common.errors import JobCancelled

from fanscut.timeline import flashes
from tests.conftest import needs_ffmpeg

CUT = {"schema": 2, "kind": "timeline", "title": "Low Tide", "series": {"title": "Tide Pool"},
       "sources": {"M901": {"kind": "movie", "tmdb": 901}, "M902": {"kind": "movie", "tmdb": 902}},
       "parts": [{"title": "Low Tide", "segments": [
           {"src": "M901", "start": 0, "end": 10.5},  # half a second of what comes after the black
           {"src": "M901", "start": 13, "end": 14}, {"src": "M901", "start": 14, "end": 16},
           {"src": "M901", "start": 9.75, "end": 12},  # this one starts in the black
           {"src": "M902", "start": 1, "end": 2}]}]}


def seen(*parts):
    """Pictures from a scene's edge inwards: (how many, how bright)."""
    return np.concatenate([np.full((n, 18, 32), light, dtype=np.uint8) for n, light in parts])


@pytest.mark.parametrize(("frames", "found"), [
    (seen((12, 90), (24, 0), (24, 120)), (0.5, 1.0)),
    (seen((12, 90), (48, 5)), (0.5, 2.0)),  # the black goes on
    (seen((60, 90)), None),
    (seen((60, 0)), None),
    (seen((24, 0), (36, 90)), None),  # it ends in black, as it should
    (seen((12, 90), (1, 0), (47, 120)), None),  # one dark picture is not a black
    (seen((36, 90), (24, 0)), None),  # long enough to be meant
    (seen((0, 0)), None)])
def test_what_a_flash_is(frames, found):
    assert flashes.flash(frames) == found


def test_a_small_light_on_black_is_a_picture():
    frames = seen((60, 0)).copy()
    frames[:12, 4, 9] = 200
    assert flashes.flash(frames) == (0.5, 2.0)


@pytest.fixture
def film(client, tmp_path, monkeypatch):
    """A picture until 9 s, black until 10 s, then a picture again."""
    path = tmp_path / "film.mkv"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc2=duration=20:size=192x108:rate=24,drawbox=c=black:t=fill:enable='between(t,9,9.99)'",
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)], check=True)
    monkeypatch.setattr(client.app.state.core, "_source_files",
                        lambda key, doc: {"M901": (str(path), 20.0), "M902": (None, None)})
    return path


def look(client, tid):
    job = client.post(f"/api/timelines/{tid}/flashes").json()
    client.app.state.core.worker.run_pending()
    return client.get(f"/api/jobs/{job['id']}").json()


@needs_ffmpeg
def test_flashes_are_found_before_a_build(client, film):
    client.app.state.core.worker.stop()
    tid = client.post("/api/series/movie:901/timelines", json=CUT).json()["id"]
    job = look(client, tid)
    assert job["status"] == "done" and job["message"] == "1 flash at the edges of the scenes"
    (one,) = job["result"]["flashes"]
    assert (one["part"], one["segment"], one["side"], one["src"]) == (1, 1, "end", "M901")
    assert one["shows"] == pytest.approx(0.5, abs=0.05)
    assert one["better"] == pytest.approx(9.9, abs=0.05)
    assert job["result"]["not_read"] == ["M902"]

    # this ends a hair after the next picture has started, which a build leaves out
    segs = [{"src": "M901", "start": 0, "end": 10.005}, {"src": "M901", "start": 8.6, "end": 12}]
    client.put(f"/api/timelines/{tid}", json={
        **CUT, "parts": [{"title": "Low Tide", "segments": segs}]}).raise_for_status()
    (one,) = look(client, tid)["result"]["flashes"]
    assert (one["segment"], one["side"]) == (2, "start")
    assert one["better"] == pytest.approx(9.1, abs=0.05)


def test_it_can_be_stopped(client, tmp_path, monkeypatch):
    (tmp_path / "film.mkv").write_bytes(b"x")
    monkeypatch.setattr(client.app.state.core, "_source_files",
                        lambda key, doc: dict.fromkeys(doc["sources"], (str(tmp_path / "film.mkv"), 9.0)))
    tid = client.post("/api/series/movie:901/timelines", json=CUT).json()["id"]

    class Stopped:
        def check(self):
            raise JobCancelled("stopped")

        def progress(self, *_a):
            pass

    with pytest.raises(JobCancelled):
        client.app.state.core._job_timeline_flashes({"timeline_id": tid}, Stopped())
