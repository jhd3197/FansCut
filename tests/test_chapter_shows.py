"""Chapter shows use a trusted local recipe and only expose published episodes."""

import json
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from marcarr.common.errors import AppError, NotFoundError
from pydantic import ValidationError

from fanscut.routes import virtual
from fanscut.virtual import chapter_shows as shows
from tests.conftest import make_video, needs_ffmpeg

ROOT = "/api/chapter-files/"
SEASON = ROOT + "harbor/Season 02/"
STEM = SEASON + "Harbor Lights - S02E01"


def manifest(folder, **changes):
    doc = {
        "id": "harbor", "title": "Harbor Lights", "stills": "art",
        "volumes": [
            {"title": "Dawn", "file": "first.mp4"},
            {"title": "Dusk & Night", "file": "second.mp4", "poster": "art/night.jpg"},
        ],
    }
    path = folder / "show.json"
    path.write_text(json.dumps(doc | changes), encoding="utf-8")
    return path


def test_registration_resolves_paths_and_rejects_collisions(cfg, tmp_path):
    first = shows.register(cfg, manifest(tmp_path))
    assert shows.recipe(cfg, "harbor") == first
    assert first.volumes[0].file == (tmp_path / "first.mp4").resolve()
    assert first.volumes[1].poster == first.stills / "night.jpg"
    assert not shows.active(cfg, first.id).exists()
    update = shows.register(cfg, manifest(tmp_path, summary="A lighthouse at dusk."))
    for other in ({"title": "Other"}, {"id": "another", "title": "HARBOR LIGHTS"}):
        with pytest.raises(AppError, match="already uses"):
            shows.register(cfg, manifest(tmp_path, **other))
    for invalid in ({"id": "../wrong"}, {"title": "../wrong"}, {"unexpected": True}):
        with pytest.raises(ValidationError):
            shows.register(cfg, manifest(tmp_path, **invalid))
    with pytest.raises(AppError, match="local"):
        shows.register(cfg, manifest(tmp_path, volumes=[{"title": "A", "file": "other.txt"}]))
    with pytest.raises(NotFoundError):
        shows.recipe(cfg, "../harbor")
    assert shows.recipe(cfg, "harbor") == update


def markers(title="Lights <out> & away"):
    return [
        {"start_time": "0", "end_time": "1.125", "tags": {"title": title}},
        {"start_time": "1.125", "end_time": "3"},
    ]


def test_planner_handles_each_volume_independently(cfg, tmp_path, monkeypatch):
    names = ["missing", "good", "whole", "single", "overlap", "broken", "unsafe"]
    volumes = [{"title": n, "file": n + ".mov", "chapters": n != "whole"} for n in names]
    show = shows.register(cfg, manifest(tmp_path, volumes=volumes))
    for v in show.volumes[1:]:
        v.file.write_bytes(b"source")
    probed = []

    def probe(args, timeout):
        name = Path(args[-1]).stem
        probed.append(name)
        cuts = markers()
        if name == "broken":
            raise OSError("unreadable")
        if name == "single":
            cuts.pop()
        if name == "overlap":
            cuts[1]["start_time"] = "1"
        return json.dumps({"format": {"duration": "3"}, "chapters": cuts})

    def clip(path, start, end):
        if path.stem == "unsafe" and start:
            raise ValueError("missing keyframe")

    monkeypatch.setattr(shows, "run_capture", probe)
    monkeypatch.setattr(shows, "chapter", clip)
    planned = shows.plan(cfg, show)
    assert [c.mode for c in planned] == ["missing", "chapters", *["full"] * 5]
    assert planned[1].number == 2
    assert planned[1].episodes[1] == shows.Episode("Chapter 2", 1125, 3000)
    assert all(c.reason and not c.episodes for c in planned if c.mode != "chapters")
    assert "overlap" in planned[4].reason and "keyframe" in planned[6].reason
    assert list(shows.directory(show, planned)) == ["Season 02"]
    assert probed == ["good", "single", "overlap", "broken", "unsafe"]
    probed.clear()
    offline = shows.plan(cfg, show, "drive unavailable")
    assert all(c.mode == "full" for c in offline[1:]) and not probed
    assert offline[1].reason == "drive unavailable"
    # A missing file can become available without renumbering the rest.
    show.volumes[0].file.write_bytes(b"new")
    assert [c.number for c in shows.plan(cfg, show) if c.mode == "chapters"] == [1, 2]


def test_only_published_names_are_visible_and_seeks_are_bounded(client, tmp_path, monkeypatch):
    core = client.app_ref.state.core
    cfg = core.cfg
    show = shows.register(cfg, manifest(tmp_path))
    source = show.volumes[1].file
    source.write_bytes(b"the original volume")
    show.stills.mkdir()
    (show.stills / "S02E01.jpg").write_bytes(b"still")
    show.volumes[1].poster.write_bytes(b"poster")
    monkeypatch.setattr(core.in_plex.chapter_drive, "problem", lambda: "")
    monkeypatch.setattr(shows, "run_capture", lambda *a, **kw: json.dumps(
        {"format": {"duration": "3"}, "chapters": markers()}))

    class Clip:
        size = 10

        def read(self, offset, length):
            yield b"abcdefghij"[offset:offset + length]

    def clip(path, start, end):
        assert path == source and (start, end) in ((0, 1125), (1125, 3000))
        return Clip()

    monkeypatch.setattr(shows, "chapter", clip)
    monkeypatch.setattr(virtual, "chapter", clip)
    overview = client.get("/api/chapter-shows")
    info = overview.json()["shows"][0]
    assert info["id"] == "harbor" and not info["published"]
    assert [x["mode"] for x in info["volumes"]] == ["missing", "chapters"]
    assert "second.mp4" not in overview.text
    assert "harbor/" not in client.get(ROOT).text
    assert client.get(STEM + ".mkv").status_code == 404
    files = shows.directory(show, shows.plan(cfg, show))
    shows.save(shows.active(cfg, show.id), json.dumps(files).encode())
    assert 'href="harbor/"' in client.get(ROOT).text
    assert 'href="Season%2002/"' in client.get(ROOT + "harbor/").text
    assert 'href="Harbor%20Lights%20-%20S02E01.mkv"' in client.get(SEASON).text
    assert client.get(SEASON + "Season02.jpg").content == b"poster"
    assert client.get(STEM + ".jpg").content == b"still"
    show.volumes[1].poster.unlink()
    assert client.get(SEASON + "Season02.jpg").status_code == 404
    xml = ET.fromstring(client.get(STEM + ".nfo").content)
    assert xml.findtext("title") == "Lights <out> & away"
    assert xml.findtext("season") == "2" and xml.findtext("episode") == "1"
    for url in (ROOT + "wrong/", ROOT + "%2e%2e/", ROOT + "harbor/Season 01/",
                SEASON + "second.mp4", SEASON + "%2e%2e%2fshow.json", STEM + ".txt"):
        assert client.get(url).status_code == 404
    url = STEM + ".mkv"
    head = client.head(url)
    assert not head.content and head.headers["content-length"] == "10"
    assert head.headers["content-type"] == "video/x-matroska"
    assert client.get(url).content == b"abcdefghij"
    part = client.get(url, headers={"Range": "bytes=1-4"})
    assert part.status_code == 206 and part.content == b"bcde"
    assert part.headers["content-range"] == "bytes 1-4/10"
    assert part.headers["etag"] == head.headers["etag"]
    assert client.get(url, headers={"Range": "bytes=-2"}).content == b"ij"
    assert client.get(url, headers={"Range": "bytes=10-"}).status_code == 416
    source.write_bytes(b"changed")
    assert client.get(url).status_code == 400
    source.unlink()
    assert client.get(url).status_code == 404


@needs_ffmpeg
def test_real_chapter_metadata_becomes_seekable_mkv_episodes(client, tmp_path):
    cfg = client.app_ref.state.core.cfg
    show = shows.register(cfg, manifest(tmp_path))
    raw = make_video(tmp_path / "source.mp4", seconds=3)
    meta = tmp_path / "markers.txt"
    meta.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=Dusk\n"
                    "[CHAPTER]\nTIMEBASE=1/1000\nSTART=1000\nEND=3000\ntitle=Night\n")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(raw), "-i", str(meta),
                    "-map_chapters", "1", "-c", "copy", str(show.volumes[1].file)], check=True)
    choices = shows.plan(cfg, show)
    assert [ep.title for ep in choices[1].episodes] == ["Dusk", "Night"]
    shows.save(shows.active(cfg, show.id), json.dumps(shows.directory(show, choices)).encode())
    for n in (1, 2):
        url = SEASON + f"Harbor Lights - S02E{n:02d}.mkv"
        data = client.get(url).content
        assert data.startswith(b"\x1A\x45\xDF\xA3")
        assert client.get(url, headers={"Range": "bytes=-100"}).content == data[-100:]
    assert not list(tmp_path.rglob("*.mkv"))
