"""Drawn intermissions, and the user's own cover, of a virtual movie."""

import io
import json
import subprocess

import pytest
from PIL import Image

from fanscut.virtual import drawings
from tests.conftest import needs_ffmpeg
from tests.test_virtual_api import client, films, keys, library, make  # noqa: F401

pytestmark = needs_ffmpeg
TITLES = ["Tide Pool Two", "Tide Pool Three"]


def picture(colour: str, size=(drawings.WIDTH, drawings.HEIGHT), kind="JPEG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, kind)
    return out.getvalue()


def draw(client, style, title, colour="#c02020", count=drawings.FRAMES, **kw):  # noqa: F811
    return client.put(f"/api/virtual/intermissions/{style}", params={"title": title},
                      content=picture(colour, **kw) * count)


def colour_between(client, v, tmp_path):  # noqa: F811
    """The middle of the joined film's picture, 6 seconds before its second film."""
    whole = tmp_path / "whole.mkv"
    whole.write_bytes(client.get(f"/api/virtual/drive/{v['file']}").content)
    chapters = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(whole)],
        capture_output=True, check=True).stdout)["chapters"]
    seconds = float(chapters[1]["start_time"]) - 6
    out = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(seconds), "-i", str(whole),
                          "-frames:v", "1", "-vf", "scale=8:8", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return out[3 * 36:3 * 36 + 3]


def test_the_list(client):  # noqa: F811
    styles = client.get("/api/virtual/intermissions").json()["styles"]
    assert len(styles) == 50 and set(styles[0]) == {"id", "name", "group"}


def test_a_drawn_scene_plays_between_the_films(client, tmp_path):  # noqa: F811
    v = make(client)
    client.put(f"/api/virtual/{v['id']}", json={"style": "plain"})
    client.core.worker.run_pending()
    assert client.get(f"/api/virtual/{v['id']}").json()["undrawn"] == []

    url = f"/api/virtual/{v['id']}/undrawn"
    assert client.get(url, params={"style": "neon"}).json() == {"titles": TITLES}
    for title in TITLES:
        assert draw(client, "neon", title).status_code in (200, 204)
    assert client.get(url, params={"style": "neon"}).json() == {"titles": []}

    v = client.put(f"/api/virtual/{v['id']}", json={"style": "neon"}).json()
    assert v["state"] == "preparing"
    client.core.worker.run_pending()
    v = client.get(f"/api/virtual/{v['id']}").json()
    assert (v["state"], v["style"], v["undrawn"], v["restyle"]) == ("ready", "neon", [], False)
    red, green, blue = colour_between(client, v, tmp_path)
    assert red > 150 and green < 80 and blue < 80


def test_the_plain_card_stands_in_until_it_is_drawn(client):  # noqa: F811
    v = make(client)
    v = client.put(f"/api/virtual/{v['id']}", json={"style": "neon"}).json()
    client.core.worker.run_pending()
    v = client.get(f"/api/virtual/{v['id']}").json()
    assert (v["state"], v["undrawn"], v["restyle"]) == ("ready", TITLES, False)
    for title in TITLES:
        draw(client, "neon", title)
    v = client.get(f"/api/virtual/{v['id']}").json()
    assert (v["undrawn"], v["restyle"]) == ([], True)
    client.post(f"/api/virtual/{v['id']}/prepare")
    client.core.worker.run_pending()
    assert client.get(f"/api/virtual/{v['id']}").json()["restyle"] is False


def test_only_real_scenes_are_kept(client, monkeypatch):  # noqa: F811
    folder = client.core.virtual.drawings.folder
    assert draw(client, "nope", "A").status_code == 400
    assert draw(client, "neon", " ").status_code == 400
    assert draw(client, "neon", "A", count=20).status_code == 400
    assert draw(client, "neon", "A", size=(640, 272)).status_code == 400
    r = client.put("/api/virtual/intermissions/neon", params={"title": "A"}, content=b"hello")
    assert r.status_code == 400 and "not the pictures" in r.json()["detail"]
    assert not folder.is_dir() or list(folder.iterdir()) == []
    v = make(client)
    assert client.put(f"/api/virtual/{v['id']}", json={"style": "nope"}).status_code == 400
    monkeypatch.setattr(drawings, "MOST", 1000)
    monkeypatch.setattr("fanscut.routes.virtual.drawings.MOST", 1000)
    r = draw(client, "neon", "A")
    assert r.status_code == 400 and "more than" in r.json()["detail"]


def test_your_own_cover(client):  # noqa: F811
    v = make(client)
    was = v["cover_v"]
    r = client.put(f"/api/virtual/{v['id']}/cover", content=picture("#20c020", (900, 900), "PNG"))
    assert r.status_code == 200 and r.json()["state"] == "ready"  # not prepared again
    assert r.json()["cover"] == "own" and r.json()["cover_v"] != was
    shown = Image.open(io.BytesIO(client.get(f"/api/virtual/{v['id']}/cover").content))
    assert shown.size == (600, 900) and shown.convert("RGB").getpixel((300, 450))[1] > 150
    bad = client.put(f"/api/virtual/{v['id']}/cover", content=b"<html>")
    assert bad.status_code == 400
    # another style, and back to it
    client.put(f"/api/virtual/{v['id']}", json={"cover": "wall"})
    again = client.put(f"/api/virtual/{v['id']}", json={"cover": "own"}).json()
    assert again["cover_v"] == r.json()["cover_v"]


@pytest.mark.parametrize("used", [True, False])
def test_unused_scenes_are_cleaned(client, monkeypatch, used):  # noqa: F811
    v = make(client)
    draw(client, "neon", TITLES[0])
    monkeypatch.setattr(drawings, "UNUSED", -1)
    client.put(f"/api/virtual/{v['id']}", json={"style": "neon" if used else "plain"})
    client.core.worker.run_pending()
    assert bool(client.core.virtual.drawings.find("neon", TITLES[0])) is used
