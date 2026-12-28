"""Copies of films that don't fit the others: made once, only what has to be is encoded."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from fanscut.render.ffmpeg import probe
from fanscut.virtual import copies, mkv
from fanscut.virtual.fit import lit_area
from tests.conftest import needs_ffmpeg
from tests.test_virtual import CFG, X264, film, frames, packets
from tests.test_virtual_show import SHOW, client, episodes, make, path_of, play, shows, view
from tests.test_virtual_soundtracks import by_clock, late, noisy

__all__ = ["client", "episodes", "shows"]  # fixtures
pytestmark = needs_ffmpeg


def odd(path: Path, **how) -> Path:
    """An episode like no other: a larger picture with bars at the sides, another rate and
    another kind of sound."""
    path.unlink(missing_ok=True)
    return film(path, **{"size": "240x180", "rate": "25", "audio": ("aac",), "channels": "2",
                         "video": (*X264, "-vf", "pad=320:180:40:0:black"), **how})


def source(path: Path, title="It") -> copies.Source:
    return copies.Source(title, str(path), path.stat().st_size, probe(CFG, str(path)))


def area(s: copies.Source):
    return lit_area("ffmpeg", s.path, s.info["duration"])


def test_an_odd_episode_gets_a_copy_that_fits(client, shows, tmp_path):
    whole = odd(path_of(shows, 1, 2))
    before = whole.read_bytes()
    v = make(client)
    assert v["state"] == "blocked" and v["copying"] is None
    fix = v["films"][1]["fix"]
    assert fix["why"] == "" and 10_000 < fix["size"] < 3_000_000
    assert [f["fix"] for f in v["films"] if f["episode"] != "S01E02"] == [None] * 3

    url = f"/api/virtual/{v['id']}"
    assert client.post(f"{url}/copies", json={"films": [f"{SHOW}#S01E01"]}).status_code == 400
    assert client.post(f"{url}/copies", json={}).status_code == 202
    assert client.get(url).json()["copying"]["status"] == "queued"
    v = view(client, v)
    assert v["state"] == "ready" and v["copying"] is None and not v["problems"]
    assert [f["converted"] for f in v["films"]] == [False, True, False, False]
    assert any("copy made to fit" in n["text"] and n["film"] == 1 for n in v["notes"])
    # 8 seconds at 25 frames a second are 191.8 at the others' rate: FFmpeg 9 rounds that up
    assert len(frames(play_file(client, v, tmp_path))) - 3 * 192 in (191, 192)
    folder = client.core.virtual.converted.folder
    copy, note = sorted(folder.iterdir(), key=lambda p: p.suffix, reverse=True)
    assert copy.stat().st_size <= fix["size"] and v["extra"] == copy.stat().st_size
    info = probe(CFG, str(copy))
    assert (info["video"]["width"], info["video"]["height"]) == (160, 120)
    assert info["video"]["fps"] == pytest.approx(23.976, abs=0.001)
    assert [t["codec"] for t in info["audio_tracks"]] == ["ac3"] and info["subtitle_tracks"]
    assert area(source(copy)) == (0, 0, 160, 120)  # its bars are gone
    assert whole.read_bytes() == before

    # another movie finds the same copy; it goes with the last movie that has the episode
    other = make(client, title="Again", seasons=[1])
    assert other["state"] == "ready" and other["films"][1]["converted"]
    client.delete(url)
    assert copy.is_file()
    client.delete(f"/api/virtual/{other['id']}")
    assert not list(folder.iterdir()) and note.suffix == ".json"


def play_file(client, v: dict, tmp_path: Path) -> Path:
    play(client, v, tmp_path / "joined.mkv")
    return tmp_path / "joined.mkv"


def test_a_replaced_file_needs_a_new_copy(client, shows):
    whole = odd(path_of(shows, 1, 2))
    v = make(client)
    client.post(f"/api/virtual/{v['id']}/copies", json={})
    v = view(client, v)
    copy = Path(client.core.virtual.converted.of(str(whole))[0])
    os.utime(whole, (1, 1))  # another file under the same name
    assert client.core.virtual.converted.of(str(whole)) == []
    client.post(f"/api/virtual/{v['id']}/prepare")
    v = view(client, v)
    assert v["state"] == "blocked" and v["films"][1]["fix"]["size"]
    assert copy.is_file()  # the last good version still plays it
    film(whole, tone=450)
    client.post(f"/api/virtual/{v['id']}/prepare")
    assert view(client, v)["state"] == "ready" and not copy.exists()


def test_what_fits_already_is_not_encoded_again(client, shows, tmp_path):
    """An MP4 made for streaming, with the right picture and sound, only needs to be packed
    another way."""
    first = path_of(shows, 1, 1)
    mp4 = first.with_suffix(".mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(first), "-map", "0", "-c", "copy",
                    "-c:s", "mov_text", "-movflags", "frag_keyframe", str(mp4)], check=True)
    pictures, sound = packets(first, "0:v"), packets(first, "0:a")
    first.unlink()
    client.core.library.refresh()
    v = make(client)
    assert v["state"] == "blocked" and "MP4 in pieces" in v["problems"][0]["text"]
    assert v["films"][0]["fix"]["size"] == mp4.stat().st_size
    client.post(f"/api/virtual/{v['id']}/copies", json={"films": [f"{SHOW}#S01E01"]})
    v = view(client, v)
    assert v["state"] == "ready" and v["films"][0]["converted"]
    copy = Path(client.core.virtual.converted.of(str(mp4))[0])
    assert packets(copy, "0:v") == pictures and packets(copy, "0:a") == sound
    assert probe(CFG, str(copy))["subtitle_tracks"][0]["codec"] == "subrip"


def test_a_file_picked_by_hand_makes_way_for_its_copy(client, shows):
    whole = odd(path_of(shows, 1, 2))
    v = make(client)
    films = [{"key": SHOW, "episode": f["episode"], "file": whole.name if i == 1 else ""}
             for i, f in enumerate(v["films"])]
    client.put(f"/api/virtual/{v['id']}", json={"films": films})
    view(client, v)
    client.post(f"/api/virtual/{v['id']}/copies", json={})
    v = view(client, v)
    assert v["state"] == "ready" and "(copy 160x120" in v["films"][1]["file"]


def test_a_plan_says_what_a_copy_is_made_of(tmp_path):
    usual = source(film(tmp_path / "a.mkv"))
    small = source(odd(tmp_path / "b.mkv"))
    assert copies.usual([small, usual, usual]) is usual and copies.usual([small]) is small
    how = copies.plan(small, usual, area)
    assert how.picture and how.rate and [t for t, want in how.sound if want] == [0]
    # its languages: the same ones, and the first track whatever it speaks
    spanish = source(film(tmp_path / "c.mkv", audio=("ac3", "ac3"), langs=("spa", "eng")))
    assert copies.plan(spanish, usual, area) == copies.Plan(
        False, [(1, None), (0, None)], spanish.size)
    french = source(film(tmp_path / "d.mkv", audio=("ac3",), langs=("fra",)))
    assert copies.plan(french, usual, area).sound == [(0, None)]
    again = copies.plan(french, usual, area, again=True)
    assert again.picture and again.sound[0][1]["codec"] == "ac3"
    # bars that can be hidden don't need a copy of the picture
    barred = source(film(tmp_path / "e.mkv", size="160x100",
                         video=(*X264, "-vf", "pad=160:120:0:10:black")))
    flat = source(film(tmp_path / "f.mkv", size="160x100"))
    assert not copies.plan(barred, flat, area).picture
    assert copies.plan(flat, barred, area).picture

    def like(**video) -> copies.Source:
        return copies.Source("", "", 1, {**usual.info, "video": {**usual.video, **video}})
    for other, why in ((like(hdr="HDR10"), "HDR"), (like(pix_fmt="yuv444p"), "yuv444p"),
                       (like(codec="vp9"), "others")):
        with pytest.raises(copies.CopyError, match=why):
            copies.plan(small, other, area)
    lossless = copies.Source("", "", 1, {**usual.info, "audio_tracks": [
        {"codec": "truehd", "channels": 8, "sample_rate": 48000, "language": "eng"}]})
    with pytest.raises(copies.CopyError, match="TRUEHD"):
        copies.plan(small, lossless, area)


@pytest.mark.parametrize("own, to, lit", [
    ("320x180", "160x120", (0, 15, 160, 90)),  # wide into 4:3: bars above and below
    ("160x120", "320x180", (40, 0, 240, 180)),  # 4:3 into wide: bars at the sides
    ("192x108", "160x92", (0, 0, 160, 92)),  # nearly the same shape: it fills the frame
])
def test_the_picture_keeps_its_shape(tmp_path, own, to, lit):
    a = source(film(tmp_path / "a.mkv", size=own, seconds=2))
    b = source(film(tmp_path / "b.mkv", size=to, seconds=2, rate="25"))
    how = copies.plan(a, b, area)
    out = tmp_path / "copies" / "a.mkv"
    copies.make(CFG, out, a, b, how, area(a), lambda _: None)
    made = area(source(out))
    assert all(abs(x - y) <= 2 for x, y in zip(made, lit, strict=True)), made
    assert len(frames(out)) == 50


@pytest.mark.parametrize("codec", ["aac", "ac3"])
def test_the_sound_of_a_copy_is_on_time(tmp_path, codec):
    """Encoders start late and ffmpeg says by how much. A joined file can say it only once for
    all films, so in a copy the sound is simply where it belongs."""
    like = noisy(tmp_path / "like.mkv", 1, (codec, 2, "Main"))
    mkv.no_delay(str(like))  # as mkvmerge writes them
    whole = noisy(tmp_path / "odd.mkv", 2, ("flac", 2, "Main"))
    film, fits = source(whole), source(like)
    how = copies.plan(film, fits, area)
    out = tmp_path / "copy.mkv"
    copies.make(CFG, out, film, fits, how, None, lambda _: None)
    assert probe(CFG, str(out))["audio_tracks"][0]["codec"] == codec
    assert all(0x56AA not in {i: d for i, d, _ in mkv._inside(t.raw) if any(d)}
               for t in mkv.read_head(str(out)).tracks)

    def heard(p: Path):  # by its times alone
        return by_clock(p, 0, 1.0, 4.0)
    assert abs(late(heard(whole), heard(out))) <= 48  # a millisecond: an MKV's times are whole


def test_a_copy_that_did_not_work_is_not_kept(tmp_path, monkeypatch):
    a, b = source(odd(tmp_path / "a.mkv", seconds=2)), source(film(tmp_path / "b.mkv", seconds=2))
    how = copies.plan(a, b, area)
    out = tmp_path / "copies" / "a.mkv"
    a.info["duration"] = 9.0
    with pytest.raises(copies.CopyError, match="long instead of"):
        copies.make(CFG, out, a, b, how, None, lambda _: None)
    a.info["duration"] = 2.0
    monkeypatch.setattr(copies, "_picture", lambda *_: ["-c:v", "nothing"])
    with pytest.raises(copies.CopyError):
        copies.make(CFG, out, a, b, how, None, lambda _: None)
    assert not list(out.parent.iterdir())


def test_a_full_disk_and_a_damaged_note(client, shows, monkeypatch):
    odd(path_of(shows, 1, 2))
    v = make(client)
    usage = shutil.disk_usage(shows)
    monkeypatch.setattr(shutil, "disk_usage", lambda _: usage._replace(free=1000))
    client.post(f"/api/virtual/{v['id']}/copies", json={})
    v = view(client, v)
    assert v["copying"]["status"] == "failed" and "free space" in v["copying"]["message"]
    folder = client.core.virtual.converted.folder
    (folder / "broken.json").write_text("{", encoding="utf-8")
    (folder / "gone.json").write_text(json.dumps({"path": "x"}), encoding="utf-8")
    assert client.core.virtual.converted.of("x") == []
