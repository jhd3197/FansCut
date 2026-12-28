"""Join clips: the end of one episode and the start of the next made into one short file."""

import json
import struct
import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fanscut.config import FFmpegCfg
from fanscut.render import ffmpeg
from fanscut.server import create_app
from fanscut.virtual import joins, mkv, sounds
from fanscut.virtual.check import Film
from fanscut.virtual.fit import Fit
from tests.conftest import needs_ffmpeg
from tests.test_virtual import frames

pytestmark = needs_ffmpeg
SHOW = "folder:Harbor Lights"
FPS = 24000 / 1001
SIZE = 160, 120
CFG = FFmpegCfg()
SRT = "1\n00:00:10,500 --> 00:00:12,500\nGood night, Mina.\n\n2\n00:00:05,000 --> 00:00:06,000\nMorning.\n"


def episode(path: Path, n: int, colour: str = "white", *, audio=("ac3", "ac3"), channels=2,
            video=("libx264", "-preset", "ultrafast"), pix="yuv420p", srt: str = "") -> Path:
    """16 s: an opening until 3 s, plain colour, a story that fades in from 4 to 4.5 s and
    out from 11 to 12 s, plain colour, a chord as the credits come up at 13 s."""
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = SIZE
    fade = (f"hue=h={70 * n},fade=t=in:st=1:d=0.5:color={colour},"
            f"fade=t=out:st=8:d=1:color={colour}")
    cmd = ["ffmpeg", "-v", "error", "-y",
           "-f", "lavfi", "-i", f"smptebars=size={w}x{h}:rate=24000/1001:duration=3",
           "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate=24000/1001:duration=10"]
    for i in range(len(audio)):
        tone = 300 + 170 * n + 60 * i
        cmd += ["-f", "lavfi", "-i", (
            f"aevalsrc='0.08*sin(2*PI*{tone}*t)+between(t,12.98,13.8)*0.2*(sin(2*PI*900*t)"
            f"+sin(2*PI*1500*t)+sin(2*PI*2300*t))*exp(-3*(t-12.98))':s=48000:d=16")]
    if srt:
        path.with_suffix(".srt").write_text(srt, encoding="utf-8")
        cmd += ["-i", str(path.with_suffix(".srt"))]
    cmd += ["-filter_complex", f"[0:v]split[a][b];[1:v]{fade}[s];[a][s][b]concat=n=3,"
            f"format={pix}[v]", "-map", "[v]"]
    for i, codec in enumerate(audio):
        cmd += ["-map", f"{i + 2}:a", f"-c:a:{i}", codec, f"-metadata:s:a:{i}",
                f"language={('eng', 'spa')[i]}"]
    if srt:
        cmd += ["-map", f"{len(audio) + 2}:s", "-c:s", "srt"]
    subprocess.run([*cmd, "-c:v", *video, "-g", "24", "-ac", str(channels), "-strict", "-2",
                    "-cluster_time_limit", "1000", str(path)], check=True)
    return path


def early_pictures(path: Path, ms: int = 40) -> None:
    """The same film, but its blocks play a little before the cluster they are in. ffmpeg
    writes that when a packet of sound comes first."""
    b = bytearray(path.read_bytes())
    for i, p, end in list(mkv._spans(b, 0, len(b))):  # noqa: SLF001
        for j, q, last in list(mkv._spans(b, p, end)) if i == 0x18538067 else []:  # noqa: SLF001
            for k, x, y in list(mkv._spans(b, q, last)) if j == mkv.CLUSTER else []:  # noqa: SLF001
                if k == mkv.TIMESTAMP:
                    b[x:y] = (int.from_bytes(b[x:y], "big") + ms).to_bytes(y - x, "big")
                elif k == mkv.SIMPLE_BLOCK:
                    at = mkv.vint(b, x)[1]
                    b[at:at + 2] = struct.pack(">h", struct.unpack(">h", b[at:at + 2])[0] - ms)
    path.write_bytes(b)


def side(path: Path) -> joins.Side:
    head = mkv.read_head(str(path))
    return joins.Side(Film(path.stem, head, ffmpeg.probe(CFG, str(path))), Fit(),
                      mkv.read_index(head))


def pictures(path: Path) -> np.ndarray:
    w, h = SIZE
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v", "-fps_mode",
                          "passthrough", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, w * h * 3 // 2)[:, :w * h].astype(np.float32)


def heard(path: Path, track: int, at: float, seconds: float) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", f"0:a:{track}", "-ac",
                          "1", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32)
    return x[int(at * 48000):int((at + seconds) * 48000)]


def tone(x: np.ndarray) -> float:
    return float(np.fft.rfftfreq(len(x), 1 / 48000)[np.abs(np.fft.rfft(x)).argmax()])


def path_of(root: Path, number: int) -> Path:
    return root / "Harbor Lights" / "Season 01" / f"Harbor Lights - S01E{number:02d}.mkv"


@pytest.fixture
def client(cfg, tmp_path):
    def start(*colours, **how):
        for n, colour in enumerate(colours, 1):
            episode(path_of(tmp_path / "shows", n), n, colour, **how)
        c.post("/api/library/refresh")
        return c
    (tmp_path / "shows").mkdir()
    cfg.library.folder.path = str(tmp_path / "shows")
    cfg.catalogues.offline = True
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        c.core = c.app.state.core  # type: ignore[attr-defined]
        c.start = start  # type: ignore[attr-defined]
        yield c


def ready(client, vid: str) -> dict:
    client.core.worker.run_pending()
    return client.get(f"/api/virtual/{vid}").json()


def saved(client, vid: str, *films, **more) -> dict:
    """(episode, start, end, join) for each."""
    body = [{"key": SHOW, "episode": e, "start": s, "credits": c, "join": j} for e, s, c, j in films]
    r = client.put(f"/api/virtual/{vid}", json={"films": body, **more})
    assert r.status_code == 200, r.text
    return ready(client, vid)


def create(client) -> str:
    client.core.detect_season = lambda *a: {}
    v = client.post("/api/virtual", json={"series": SHOW}).json()
    client.core.worker.run_pending()
    return v["id"]


@pytest.mark.parametrize("colour", ["white", "black"])
def test_a_fade_between_two_episodes_becomes_a_blend(client, tmp_path, colour):
    c = client.start(colour, colour, channels=6)
    vid = create(c)
    v = ready(c, vid)
    assert v["films"][1]["joins"] == "straight"  # nothing is left out before it is said so
    v = saved(c, vid, ("S01E01", None, 12.0, ""), ("S01E02", 4.1, None, ""))
    join = v["films"][1]["joined"]
    assert v["state"] == "ready" and v["films"][1]["joins"] == "best"
    assert join["mode"] == "blend" and join["why"] == ""
    assert join["end"] == pytest.approx(11.5, abs=.1)  # the middle of the fade
    assert join["begin"] == pytest.approx(4.25, abs=.1)
    assert v["duration"] == pytest.approx(11.5 + 16 - 4.25, abs=.3) and v["extra"] > 0
    assert join["held"] == {"end": True, "begin": True}  # beyond them is only plain colour

    out = tmp_path / "joined.mkv"
    out.write_bytes(c.get(f"/api/virtual/drive/{v['file']}").content)
    chapters, keys = (json.loads(subprocess.run(
        ["ffprobe", "-v", "error", *what, "-of", "json", str(out)], capture_output=True,
        check=True).stdout) for what in (["-show_chapters"], [
            "-select_streams", "v:0", "-skip_frame", "nokey", "-show_entries",
            "frame=pts_time"]))
    second = float(chapters["chapters"][1]["start_time"])
    assert second == pytest.approx(join["at"], abs=.002)  # not after the clip, 5 s into the story
    # and players can begin there
    assert min(abs(float(k["pts_time"]) - second) for k in keys["frames"]) < .05
    one, two = (path_of(tmp_path / "shows", n) for n in (1, 2))
    got, a, b = frames(out), frames(one), frames(two)
    assert len(got) == pytest.approx(v["duration"] * FPS, abs=2)
    assert got[:220] == a[:220] and got[-150:] == b[-150:]  # played from their own files
    seen, at = pictures(out), round(join["at"] * FPS)
    around = seen[at - 40:at + 40]
    assert around.std(1).min() > 20  # no plain picture
    assert np.abs(np.diff(around, axis=0)).mean(1).max() < 25  # and no jump
    # a second before and after, the picture is the episode's own
    assert np.abs(seen[at - 24] - pictures(one)[round(join["end"] * FPS) - 24]).mean() < 4
    assert np.abs(seen[at + 24] - pictures(two)[round(join["begin"] * FPS) + 24]).mean() < 4

    for track in (0, 1):
        level = np.sqrt((heard(out, track, join["at"] - 3, 8).reshape(-1, 480) ** 2).mean(1))
        assert level.min() > 0.01  # no hole
        assert tone(heard(out, track, join["at"] - 2, 1)) == pytest.approx(470 + 60 * track, abs=3)
        assert tone(heard(out, track, join["at"] + 5, 1)) == pytest.approx(640 + 60 * track, abs=3)
    # the chord that came with the credits is heard as the scenes change
    loud = np.abs(np.fft.rfft(heard(out, 0, join["at"], .2)))
    assert loud[round(900 * .2)] > 3 * np.abs(np.fft.rfft(heard(out, 0, join["at"] - .6, .2))
                                              )[round(900 * .2)]

    r = c.get(f"/api/virtual/{vid}/joins/1/preview")
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4"
    assert r.content[4:8] == b"ftyp"
    assert c.get(f"/api/virtual/{vid}/joins/2/preview").status_code == 404


def test_pictures_a_little_before_their_cluster_can_be_blended(client, tmp_path):
    c = client.start("white", "white")
    one, two = (path_of(tmp_path / "shows", n) for n in (1, 2))
    before = frames(one), frames(two)
    for path in (one, two):
        early_pictures(path)
    assert (frames(one), frames(two)) == before
    c.post("/api/library/refresh")
    vid = create(c)
    v = saved(c, vid, ("S01E01", None, 12.0, ""), ("S01E02", 4.1, None, ""))
    join = v["films"][1]["joined"]
    assert v["state"] == "ready" and join["mode"] == "blend" and join["why"] == ""
    out = tmp_path / "joined.mkv"
    out.write_bytes(c.get(f"/api/virtual/drive/{v['file']}").content)
    got = frames(out)
    assert len(got) == pytest.approx(v["duration"] * FPS, abs=2)
    assert got[:220] == before[0][:220] and got[-150:] == before[1][-150:]
    times = [float(x) for x in subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "frame=pts_time",
         "-of", "csv=p=0", str(out)], capture_output=True, check=True, text=True
    ).stdout.replace(",", " ").split()]
    assert np.abs(np.diff(times) - 1 / FPS).max() < .003  # no picture is missing or twice


def test_a_movie_that_begins_partway_in_begins_with_its_first_picture(client, tmp_path):
    """Also when that picture plays a little before its cluster: no time is before 0:00."""
    c = client.start("white", "white")
    one, two = (path_of(tmp_path / "shows", n) for n in (1, 2))
    before = frames(one), frames(two)
    for path in (one, two):
        early_pictures(path)
    c.post("/api/library/refresh")
    v = saved(c, create(c), ("S01E01", 5, 12.0, ""), ("S01E02", 4.1, None, ""))
    assert v["state"] == "ready" and v["films"][1]["joined"]["mode"] == "blend", v
    out = tmp_path / "joined.mkv"
    out.write_bytes(c.get(f"/api/virtual/drive/{v['file']}").content)
    times = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
         "-of", "csv=p=0", str(out)], capture_output=True, check=True, text=True
    ).stdout.replace(",", " ").split()
    assert "N/A" not in times  # ffmpeg's word for a picture before 0:00
    shown = sorted(float(x) for x in times)
    assert shown[0] == 0 and np.abs(np.diff(shown) - 1 / FPS).max() < .003
    got = frames(out)
    assert got[:50] in [before[0][i:i + 50] for i in range(len(before[0]))]
    assert got[-150:] == before[1][-150:]
    at = v["films"][1]["joined"]["at"]  # the sound is still in time with the pictures
    assert tone(heard(out, 0, at - 2, 1)) == pytest.approx(470, abs=3)
    assert tone(heard(out, 0, at + 3, 1)) == pytest.approx(640, abs=3)


def test_an_episode_that_opens_cold_is_joined_from_its_first_picture(client):
    """Many shows start with the story: there is no start to save."""
    c = client.start("black", "black")
    vid = create(c)
    v = saved(c, vid, ("S01E01", None, 12.0, ""), ("S01E02", None, None, ""))
    join = v["films"][1]["joined"]
    assert v["films"][1]["joins"] == "best" and join["mode"] == "blend" and not join["why"]
    assert join["end"] == pytest.approx(11.5, abs=.1) and join["begin"] == pytest.approx(0, abs=.6)
    assert v["duration"] == pytest.approx(11.5 + 16, abs=.7)


def test_an_extra_track_that_cannot_be_made_is_silent_for_the_clip(client, tmp_path):
    """A commentary in another format is no reason to leave the fade in."""
    c = client.start("white", "white", audio=("aac", "libopus"))
    vid = create(c)
    v = saved(c, vid, ("S01E01", None, 12.0, ""), ("S01E02", 4.1, None, ""))
    assert v["films"][1]["joined"]["mode"] == "blend", v["films"][1]["joined"]
    out = tmp_path / "joined.mkv"
    out.write_bytes(c.get(f"/api/virtual/drive/{v['file']}").content)
    # both tracks play again after the clip, in time with each other
    for track, freq in ((0, 640), (1, 700)):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "18", "-t", "1", "-i", str(out),
                              "-map", f"0:a:{track}", "-ac", "1", "-ar", "48000", "-f", "f32le",
                              "-"], capture_output=True, check=True).stdout
        x = np.frombuffer(raw, np.float32)
        assert len(x) > 40_000 and tone(x) == pytest.approx(freq, abs=3)


def test_a_cut_switches_at_the_last_clean_picture(client, tmp_path):
    c = client.start("white", "white", audio=("aac",), srt=SRT)
    vid = create(c)
    v = saved(c, vid, ("S01E01", None, 12.0, ""), ("S01E02", 4.1, None, "cut"))
    join = v["films"][1]["joined"]
    assert join["mode"] == "cut"
    assert join["end"] == pytest.approx(11, abs=.09) and join["begin"] == pytest.approx(4.5, abs=.09)
    out = tmp_path / "joined.mkv"
    out.write_bytes(c.get(f"/api/virtual/drive/{v['file']}").content)
    seen, at = pictures(out), round(join["at"] * FPS)
    one, two = (pictures(path_of(tmp_path / "shows", n)) for n in (1, 2))
    assert np.abs(seen[at - 1] - one[round(join["end"] * FPS) - 1]).mean() < 3
    assert np.abs(seen[at] - two[round(join["begin"] * FPS)]).mean() < 3
    # its words, up to the change; the next episode's from there on
    lines = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries",
                            "packet=pts_time,duration_time", "-of", "csv=p=0", str(out)],
                           capture_output=True, text=True, check=True).stdout.split()
    times = sorted(tuple(map(float, x.split(","))) for x in lines)
    assert times[0][0] == pytest.approx(5, abs=.05)
    assert times[1] == pytest.approx((10.5, join["at"] - 10.5), abs=.1)
    assert times[2][0] == pytest.approx(join["at"] + 5 - join["begin"], abs=.1)


def test_changing_one_join_makes_one_clip(client, tmp_path):
    c = client.start("white", "black", "white")
    vid = create(c)
    films = [("S01E01", None, 12.0, ""), ("S01E02", 4.1, 12.0, "blend"), ("S01E03", 4.1, None, "")]
    v = saved(c, vid, *films)
    folder = c.core.virtual._folder(vid) / "joins"
    assert [f["joined"]["mode"] for f in v["films"][1:]] == ["blend", "blend"]
    before = {p.name: p.stat().st_mtime_ns for p in folder.glob("*.mkv")}
    assert len(before) == 2
    assert c.get(f"/api/virtual/{vid}/joins/2/preview").status_code == 200
    films[2] = ("S01E03", 4.1, None, "cut")
    v = saved(c, vid, *films)
    after = {p.name: p.stat().st_mtime_ns for p in folder.glob("*.mkv")}
    assert v["films"][2]["joined"]["mode"] == "cut" and v["films"][2]["join"] == "cut"
    assert len(after) == 2 and len(before.items() & after.items()) == 1
    assert not list(folder.glob("*.mp4"))  # the old join's preview

    # one place can have an intermission, another nothing at all
    films[1] = ("S01E02", 4.1, 12.0, "intermission")
    films[2] = ("S01E03", 4.1, None, "straight")
    v = saved(c, vid, *films, intermission_seconds=3)
    assert [f["joined"]["mode"] for f in v["films"][1:]] == ["intermission", "straight"]
    assert not list(folder.glob("*.mkv")) and v["state"] == "ready"
    built = c.core.virtual._row(vid)["built"]
    assert [p["kind"] for p in built["parts"]] == ["film", "card", "film", "film"]
    assert v["films"][1]["joined"]["at"] == pytest.approx(12.2, abs=.3)


def test_what_cannot_be_made_follows_straight_on_and_says_why(client):
    c = client.start("white", "white", audio=("libopus",))
    v = saved(c, create(c), ("S01E01", None, 12.0, ""), ("S01E02", 4.1, None, "blend"))
    join = v["films"][1]["joined"]
    assert v["state"] == "ready" and join["mode"] == "straight" and "Opus" in join["why"]
    assert v["extra"] == 0
    r = c.put(f"/api/virtual/{v['id']}", json={"films": [
        {"key": SHOW, "episode": "S01E01"}, {"key": SHOW, "episode": "S01E02", "join": "wipe"}]})
    assert r.status_code == 422


# -- one clip by itself --------------------------------------------------------------------
@pytest.mark.parametrize(("audio", "channels", "video", "pix"), [
    ("eac3", 6, ("libx264", "-preset", "ultrafast"), "yuv420p"),
    ("dca", 2, ("libx265", "-preset", "ultrafast", "-x265-params", "log-level=error"),
     "yuv420p10le"),
    ("libmp3lame", 2, ("libx264", "-preset", "ultrafast", "-bf", "2"), "yuv420p"),
    ("aac", 6, ("libx265", "-preset", "ultrafast", "-x265-params", "log-level=error"), "yuv420p")])
def test_every_kind_of_file_gets_its_own_kind_of_clip(tmp_path, audio, channels, video, pix):
    """The clip checks itself: pictures, and sound that carries on to the sample."""
    a, b = (side(episode(tmp_path / f"{n}.mkv", n, audio=(audio,), channels=channels, video=video,
                         pix=pix)) for n in (1, 2))
    out = tmp_path / "joins" / "clip.mkv"
    made = joins.make(CFG, out, a, b, 12_000, 4100, "best")
    assert made["mode"] == "blend" and made["why"] == "", made
    video_, sound = mkv.read_head(str(out)).tracks
    assert video_.codec == a.film.head.video.codec and sound.raw == a.film.head.tracks[1].raw
    assert ffmpeg.probe(CFG, str(out))["video"]["pix_fmt"] == pix
    out.unlink()
    assert joins.make(CFG, out, a, b, 12_000, 4100, "best") == made and out.is_file()
    again = out.stat().st_mtime_ns
    assert joins.make(CFG, out, a, b, 12_000, 4100, "best") == made
    assert out.stat().st_mtime_ns == again  # what is there is not made again


def test_points_in_the_middle_of_a_scene_are_kept(tmp_path):
    a, b = (side(episode(tmp_path / f"{n}.mkv", n)) for n in (1, 2))
    made = joins.make(CFG, tmp_path / "one.mkv", a, b, 8000, 7000, "cut")
    assert (made["end"], made["begin"]) == (pytest.approx(8000, abs=50), pytest.approx(7000, abs=50))
    made = joins.make(CFG, tmp_path / "two.mkv", a, b, 8000, 7000, "best")
    assert made["mode"] == "cut"  # nothing fades there
    made = joins.make(CFG, tmp_path / "three.mkv", a, b, 8000, 7000, "blend")
    assert (made["mode"], made["end"]) == ("blend", pytest.approx(8000, abs=50))
    # to the file's end, and from the next one's beginning
    made = joins.make(CFG, tmp_path / "four.mkv", a, b, None, 0, "blend")
    assert made["mode"] == "blend" and made["begin"] < 600


def test_a_failed_blend_is_cut_and_a_failed_cut_goes_straight_on(tmp_path, monkeypatch):
    a, b = (side(episode(tmp_path / f"{n}.mkv", n)) for n in (1, 2))
    real, tried = joins._make, []

    def fail(*args):
        tried.append(args[-1])
        if args[-1] != "cut":
            raise joins.JoinError("a plain picture is left between the scenes")
        return real(*args)
    monkeypatch.setattr(joins, "_make", fail)
    made = joins.make(CFG, tmp_path / "one.mkv", a, b, 12_000, 4100, "best")
    assert tried == ["best", "cut"] and made["mode"] == "cut" and "plain picture" in made["why"]

    def never(*args):
        raise ffmpeg.FFmpegError("ffmpeg not found")
    monkeypatch.setattr(joins, "_make", never)
    made = joins.make(CFG, tmp_path / "two.mkv", a, b, 12_000, 4100, "best")
    assert made["mode"] == "straight" and "ffmpeg not found" in made["why"]
    assert not (tmp_path / "two.json").exists()  # it is tried again when ffmpeg is there

    def hopeless(*args):
        raise joins.JoinError("there is no picture there")
    monkeypatch.setattr(joins, "_make", hopeless)
    made = joins.make(CFG, tmp_path / "two.mkv", a, b, 12_000, 4100, "best")
    assert json.loads((tmp_path / "two.json").read_text()) == made  # not tried every time


def test_a_clip_that_came_out_wrong_is_noticed(tmp_path):
    a, b = (side(episode(tmp_path / f"{n}.mkv", n)) for n in (1, 2))
    out = tmp_path / "clip.mkv"
    assert joins.make(CFG, out, a, b, 12_000, 4100, "cut")["mode"] == "cut"
    track = a.film.head.tracks[1]
    n = len(mkv.read_frames(h := mkv.read_head(str(out)), mkv.read_index(h), 0, 1e9, set())[2])
    codec = sounds.CODECS["A_AC3"]
    seen = [joins._small(x.astype(np.uint8).tobytes(), *SIZE, 1) for x in pictures(out)]
    silent = np.zeros(((n + 20) * codec.packet, 2), np.float32)
    other = silent + np.sin(np.arange(len(silent)) / 9)[:, None].astype(np.float32)
    joins._check(CFG, out, seen, [(2, track, silent, n, 0, b"")], SIZE, False, 0)
    for sent, sound, what in ((seen[1:], silent, "pictures are missing"),
                              ([x + 20 for x in seen], silent, "pictures came out wrong"),
                              (seen, other, "sound came out wrong")):
        with pytest.raises(joins.JoinError, match=what):
            joins._check(CFG, out, sent, [(2, track, sound, n, 0, b"")], SIZE, False, 0)


# -- the parts it is made of ---------------------------------------------------------------
def test_frames_that_share_a_block_are_told_apart():
    data = [b"a" * 300, b"b" * 10, b"c" * 7]
    xiph = bytes((2, 255, 45, 10)) + b"".join(data)
    ebml = bytes((2,)) + (0x4000 | 300).to_bytes(2, "big") + (
        0x4000 | (10 - 300 + 8191)).to_bytes(2, "big") + b"".join(data)
    assert mkv._laced(xiph, 0x02) == mkv._laced(ebml, 0x06) == data
    assert mkv._laced(bytes((2,)) + b"aabbcc", 0x04) == [b"aa", b"bb", b"cc"]
    assert mkv._laced(b"whole", 0) == [b"whole"]


@pytest.mark.parametrize(("encoder", "codec", "channels"), [
    ("ac3", "A_AC3", 6), ("ac3", "A_AC3", 2), ("ac3", "A_AC3", 1), ("eac3", "A_EAC3", 6)])
def test_the_dialogue_level_of_a_stream_is_read(encoder, codec, channels):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=0.2:r=48000",
                          "-ac", str(channels), "-c:a", encoder, "-dialnorm", "-24", "-f", encoder,
                          "-"], capture_output=True, check=True).stdout
    assert sounds.level(codec, raw) == -24
    assert sounds.level(codec, b"nothing") is None


def test_the_last_chord_is_found():
    rate, rng = 48000, np.random.default_rng(1)
    t = np.arange(rate * 4) / rate
    x = 0.05 * np.sin(2 * np.pi * 200 * t) + rng.normal(0, .001, len(t))
    x[rate * 3:] += 0.2 * sum(np.sin(2 * np.pi * f * t[:rate]) for f in (500, 900, 1700, 2600))
    where, force = sounds.hit(x.astype(np.float32), rate, rate * 2, rate * 4)
    assert where / rate == pytest.approx(3, abs=.02) and force > 0.1
    assert sounds.hit(x.astype(np.float32), rate, rate, rate * 2)[1] < 0.1
    assert sounds.hit(x[:100].astype(np.float32), rate, 0, 100) == (0, 0.0)
