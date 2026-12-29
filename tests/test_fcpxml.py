"""A cut as the file video editors open."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from fanscut.models import Segment
from fanscut.timeline import fcpxml

ROOT = Path(__file__).resolve().parent
A, B = str(ROOT / "Tide Pool & Co #1.mkv"), str(ROOT / "Harbor.mkv")
FILMS = {
    A: {"duration": 6000.0, "video": {"fps": 24000 / 1001, "width": 1920, "height": 800},
        "audio": {"channels": 6, "sample_rate": 48000}},
    B: {"duration": 1200.0, "video": {"fps": 25.0, "width": 720, "height": 576}},
}


def seg(file=A, start=10.0, end=20.0, desc="A scene", audio_file=None, **fx):
    return Segment("M1", file, start, end, desc, fx=fx, audio_file=audio_file)


def read(*parts):
    root = ET.fromstring(fcpxml.write("My <cut>", list(parts), FILMS.__getitem__))
    return root, root.findall(".//spine/asset-clip")


def sec(text):
    return Fraction(text.removesuffix("s"))


def test_the_scenes_follow_each_other_on_whole_frames():
    root, clips = read(("One", [seg(start=10.01, end=20.02), seg(start=300, end=301.5)]),
                       ("Two", [seg(B, 5, 9)]))
    frame = Fraction(1001, 24000)
    at = Fraction(0)
    for c in clips:
        assert sec(c.get("offset")) == at
        for key in ("offset", "start", "duration"):
            assert (sec(c.get(key)) / frame).denominator == 1
        at += sec(c.get("duration"))
    assert sec(root.find(".//sequence").get("duration")) == at
    assert abs(float(sec(clips[0].get("start"))) - 10.01) < 0.03


def test_a_scene_and_its_sound_stop_where_their_film_does():
    _, clips = read(("One", [seg(start=5990, end=6003),
                             seg(B, 0, 30, audio_file=A, audio={"start": 5980.0})]))
    for c in (clips[0], clips[1].find("asset-clip")):
        assert 5999 < float(sec(c.get("start")) + sec(c.get("duration"))) <= 6000
    assert float(sec(clips[1].get("duration"))) == pytest.approx(30, abs=0.05)


def test_the_movie_is_like_the_film_most_of_it_is_from():
    root, clips = read(("One", [seg(B, 0, 4), seg(A, 0, 60)]))
    fmt = {f.get("id"): f for f in root.iter("format")}
    main = fmt[root.find(".//sequence").get("format")]
    assert (main.get("width"), main.get("height"), main.get("frameDuration")) == (
        "1920", "800", "1001/24000s")
    assert clips[0].find("conform-rate") is not None and clips[1].find("conform-rate") is None


def test_a_film_is_named_once_and_found_by_its_address():
    root, clips = read(("One", [seg(), seg(start=50, end=60), seg(B, 0, 1)]))
    assets = root.findall("resources/asset")
    assert len(assets) == 2 and clips[0].get("ref") == clips[1].get("ref")
    src = assets[0].find("media-rep").get("src")
    assert src.startswith("file:///") and src.endswith("/Tide%20Pool%20%26%20Co%20%231.mkv")
    assert assets[0].get("hasAudio") == "1" and assets[1].get("hasAudio") is None


def test_speed_volume_and_borrowed_sound():
    _, clips = read(("One", [seg(speed=2.0), seg(audio={"volume": 0.5}),
                             seg(B, 0, 4, audio_file=A, audio={"start": 100.0, "volume": 0})]))
    points = clips[0].findall("timeMap/timept")
    assert float(sec(clips[0].get("duration"))) == pytest.approx(5, abs=0.05)
    took = [float(sec(p.get("value"))) for p in points]
    assert took[1] - took[0] == pytest.approx(10, abs=0.1)
    assert clips[1].find("adjust-volume").get("amount") == "-6.0dB"
    assert clips[2].get("srcEnable") == "video"
    sound = clips[2].find("asset-clip")
    assert sound.get("lane") == "-1" and sound.get("srcEnable") == "audio"
    assert float(sec(sound.get("start"))) == pytest.approx(100, abs=0.05)
    assert sound.find("adjust-volume").get("amount") == "-96dB"


def test_parts_become_chapters():
    _, clips = read(("One", [seg(), seg()]), ("Two & three", [seg()]))
    assert [c.find("chapter-marker").get("value") if c.find("chapter-marker") is not None else None
            for c in clips] == ["One", None, "Two & three"]
    _, clips = read(("Only", [seg()]))
    assert clips[0].find("chapter-marker") is None


def test_what_the_file_cannot_hold_is_named():
    assert fcpxml.left_out([seg()]) == []
    assert fcpxml.left_out([seg(video={"grade": {"exposure": 1}}), seg(title={"text": "x"}),
                            seg(audio={"fade_in": 1.0})]) == ["colour", "fades", "titles"]


@pytest.mark.parametrize("fps, want", [(23.976, "24000/1001"), (25.0, "25"), (0, "24000/1001"),
                                       (29.97, "30000/1001"), (23.98, "24000/1001"), (15.0, "15")])
def test_frame_rates(fps, want):
    assert str(fcpxml.rate_of(fps)) == want


def test_a_cut_is_saved_for_an_editor(client, monkeypatch, tmp_path):
    core = client.app_ref.state.core
    film = str(tmp_path / "one.mkv")
    monkeypatch.setattr(core, "_source_files", lambda _key, doc: {
        s: (film if s != "S01E02" else None, 1440.0) for s in doc["sources"]})
    monkeypatch.setattr(core, "prober", lambda _path: FILMS[A])
    cut = {"schema": 2, "kind": "timeline", "title": "Low Tide", "series": {"title": "Harbor"},
           "sources": {"S01E01": {"duration": 1440.0}},
           "parts": [{"title": "Low Tide", "segments": [
               {"src": "S01E01", "start": 5, "end": 9, "title": {"text": "Later", "duration": 2}}]}]}
    tid = client.post("/api/series/sonarr:7/timelines", json=cut).json()["id"]
    got = client.get(f"/api/timelines/{tid}/editor").json()
    assert got["name"] == "Low Tide.fcpxml" and got["left_out"] == ["titles"]
    assert len(ET.fromstring(got["text"]).findall(".//spine/asset-clip")) == 1

    cut["sources"] = {"S01E02": {"duration": 1440.0}}
    cut["parts"][0]["segments"][0]["src"] = "S01E02"
    tid = client.post("/api/series/sonarr:7/timelines", json=cut).json()["id"]
    r = client.get(f"/api/timelines/{tid}/editor")
    assert r.status_code == 400 and "no file" in r.json()["detail"]
    assert client.get("/api/timelines/nope/editor").status_code == 404
