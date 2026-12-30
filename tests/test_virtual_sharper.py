"""Better copies: the same film with a cleaner or larger picture, played once every film has
one. The tools that draw them need a graphics card, so stand-ins do it here: one takes the same
options and folders as Real-ESRGAN and only stretches the pictures, the other is a tool that
FansCut has never heard of."""

import hashlib
import io
import json
import shutil
import subprocess
import sys
import threading
import zipfile
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
import requests
import responses
from marcarr.common.errors import AppError
from marcarr.common.jobs import JobCancelled
from PIL import Image

from fanscut.config import SharpenCfg
from fanscut.render.ffmpeg import probe
from fanscut.virtual import mkv, sharpen, tools
from fanscut.virtual.copies import CopyError, Source
from fanscut.virtual.tools import fetch, nvidia, nvidia_worker, realesrgan
from fanscut.virtual.tools.base import Offer, Way
from tests.conftest import needs_ffmpeg
from tests.test_virtual import CFG, X264, X265, film, frames, packets
from tests.test_virtual_show import SHOW, client, episodes, make, path_of, play, shows, view

__all__ = ["client", "episodes", "pytestmark", "shows"]  # pytest looks for them by name
pytestmark = needs_ffmpeg

STAND_IN = '''
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image
said = dict(zip(sys.argv[1::2], sys.argv[2::2]))
if said["-n"] == "breaks":
    sys.exit("vkQueueSubmit failed")
def draw(path):
    im = Image.open(path).convert("RGB")
    im = im.resize([x * int(said["-s"]) for x in im.size], Image.BICUBIC)
    if said["-n"] == "black":
        im = Image.new("RGB", im.size)
    if said["-n"] == "warm":  # a model that shifts the colours
        im = im.point([min(255, x + 12) for x in range(256)] + [*range(256)] * 2)
    im.save(Path(said["-o"]) / f"{path.stem}.{said['-f']}", quality=95, subsampling=0)
with ThreadPoolExecutor(4) as ex:
    list(ex.map(draw, Path(said["-i"]).iterdir()))
'''


# HDR's numbers for white paper at twice the light: enough to see that it was asked
LIGHT = '''
import sys
import numpy as np
w, h = int(sys.argv[1]), int(sys.argv[2])
while len(raw := sys.stdin.buffer.read(3 * w * h)) == 3 * w * h:
    if "breaks" in sys.argv:
        sys.exit("no HDR on this card")
    g, b, r = np.frombuffer(raw, np.uint8).reshape(3, h, w).astype(np.uint32) * 2 + 60
    sys.stdout.buffer.write((r | g << 10 | b << 20).tobytes())
'''


class Other:
    """A tool for the other steps, as a file in fanscut/virtual/tools would have it."""

    def __init__(self, folder: Path):
        self.folder, self.asked, self.open = folder, [], 0
        (folder / "light.py").write_text(LIGHT, encoding="utf-8")
        self.ways = [Way("soft", "clean", "Soft", "", self, (1,)),
                     Way("light", "hdr", "Light", "", self, (1,)),
                     Way("breaks-hdr", "hdr", "Breaks", "", self, (1,))]

    def find(self, _cfg, _folder):
        return self

    def offer(self):
        return Offer("other", "Other", "", ("clean", "hdr"), "https://example.org", "Free")

    def pen(self, way, scale, work):
        self.open += 1
        return self

    def draw(self, before, after, kind, stop):
        self.asked.append((before.name, after.name, kind, len(list(before.iterdir()))))
        for path in before.iterdir():
            with Image.open(path) as im:
                im.convert("RGB").save(after / f"{path.stem}.{kind}", quality=97)
        return ""

    def close(self):
        self.open -= 1

    def passing(self, way, size):
        return [sys.executable, str(self.folder / "light.py"), *map(str, size), way.id[:6]]


@pytest.fixture(autouse=True)
def no_card(monkeypatch):
    """What this computer has doesn't matter."""
    monkeypatch.setattr(nvidia, "_card", lambda: None)
    monkeypatch.setattr(realesrgan.shutil, "which",
                        lambda name: None if name == realesrgan.PROGRAM else shutil_which(name))


shutil_which = shutil.which


@pytest.fixture
def other(tmp_path, monkeypatch):
    tool = Other(tmp_path)
    monkeypatch.setattr(tools, "MODULES", (realesrgan, tool))
    return tool


@pytest.fixture(scope="session")
def program(tmp_path_factory) -> Path:
    """The stand-in, with models next to it as in the real one's zip."""
    folder = tmp_path_factory.mktemp("tool")
    script = folder / "draw.py"
    script.write_text(STAND_IN, encoding="utf-8")
    for name in ("realesr-animevideov3-x2", "realesr-animevideov3-x3", "realesr-animevideov3-x4",
                 "warm", "black", "breaks"):
        for end in ("param", "bin"):
            (folder / "models").mkdir(exist_ok=True)
            (folder / "models" / f"{name}.{end}").write_text(name, encoding="utf-8")
    if sys.platform == "win32":
        run = folder / "draw.cmd"
        run.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    else:
        run = folder / "draw"
        run.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        run.chmod(0o755)
    return run


@pytest.fixture
def ready(client, program):
    client.core.cfg.sharpen.binary = str(program)
    return client


def source(path: Path, title="It") -> Source:
    return Source(title, str(path), path.stat().st_size, probe(CFG, str(path)))


def pictures(path: Path, size=(40, 30), before="") -> np.ndarray:
    """Every picture, small, in colour."""
    w, h = size
    raw = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:v:0", "-fps_mode",
         "passthrough", "-vf", f"{before}scale={w}:{h}:flags=area+accurate_rnd,format=rgb24", "-f",
         "rawvideo", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3).astype(np.int16)


def times(path: Path) -> list[float]:
    raw = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "packet=pts_time", "-of", "csv=p=0", str(path)], capture_output=True,
                         text=True, check=True).stdout
    return sorted(float(x.strip(",")) for x in raw.split())


def found(program: Path) -> realesrgan.RealEsrgan:
    return realesrgan.find(SharpenCfg(binary=str(program)), Path("none"))


def way(program: Path, name: str) -> Way:
    return next(w for w in found(program).ways if w.id == name)


def draw(steps: list[Way], out: Path, path: Path, crop=None, detail=120) -> Source:
    it = source(path)
    want = sharpen.plan(it, steps, detail, crop)
    ticks: list[float] = []
    sharpen.make(CFG, out, it, want, ticks.append)
    assert ticks == sorted(ticks) and ticks[-1] == 1.0
    assert [p.name for p in out.parent.iterdir()] == [out.name]  # nothing is left over
    return source(out)


# -- the tools -----------------------------------------------------------------------------------
def test_the_models_are_the_files_that_are_there(program, tmp_path):
    cfg = SharpenCfg(binary=str(program))
    tool = realesrgan.find(cfg, tmp_path / "none")
    assert [(w.id, w.scales) for w in tool.ways] == [
        ("realesr-animevideov3", (2, 3, 4)), ("black", (4,)), ("breaks", (4,)), ("warm", (4,))]
    assert tool.ways[0].name == "Animation" and {w.step for w in tool.ways} == {"sharper"}
    # another one: put into FansCut's folder, with its size in its name
    own = tmp_path / "sharpen" / "mine"
    own.mkdir(parents=True)
    for name in ("2x_soft.param", "2x_soft.bin", "half.param"):  # one without its other half
        (own / name).write_text("x", encoding="utf-8")

    def soft() -> Way:
        return next(w for w in realesrgan.find(cfg, own.parent).ways if w.id == "2x_soft")
    more = soft()
    assert (more.name, more.scales, more.tool.folders["2x_soft"]) == ("2x_soft", (2,), str(own))
    (own / "2x_soft.bin").write_text("other", encoding="utf-8")
    assert soft().stamp != more.stamp  # another model under the same name
    assert realesrgan.find(SharpenCfg(binary=str(tmp_path / "gone.exe")), own.parent) is None


def test_the_program_is_found_where_it_was_unpacked(tmp_path):
    assert realesrgan.find(SharpenCfg(), tmp_path) is None
    exe = tmp_path / "some-zip" / realesrgan.PROGRAM
    (exe.parent / "models").mkdir(parents=True)
    exe.write_bytes(b"x")
    assert realesrgan.find(SharpenCfg(), tmp_path).binary == str(exe)


def test_nvidias_effects_are_for_this_python_and_an_rtx_card(tmp_path, monkeypatch):
    assert nvidia.find(SharpenCfg(), tmp_path) is None and nvidia.offer() is None
    lib = tmp_path / "nvidia" / "nvvfx"
    lib.mkdir(parents=True)
    (lib / "__init__.py").write_text("", encoding="utf-8")
    (lib / "_ext.cp27-win_amd64.pyd").write_bytes(b"")
    assert nvidia.find(SharpenCfg(), tmp_path) is None
    (lib / f"_ext{nvidia.EXTENSION_SUFFIXES[0]}").write_bytes(b"")
    tool = nvidia.find(SharpenCfg(), tmp_path)
    assert {w.step for w in tool.ways} == {"clean", "sharper", "hdr"}
    assert len({w.id for w in tool.ways}) == len(tool.ways) == len({w.stamp for w in tool.ways})
    monkeypatch.setattr(nvidia.sys, "platform", "win32")
    monkeypatch.setattr(nvidia.platform, "machine", lambda: "AMD64")
    for driver, why in (((610, 1), ""), ((560, 94), "Update your NVIDIA driver first")):
        monkeypatch.setattr(nvidia, "_card", lambda driver=driver: ("RTX 4060", driver))
        offer = nvidia.offer()
        assert offer.why == why and offer.file.endswith(".whl") and len(offer.sha256) == 64


def test_nvidias_worker_is_kept_for_a_whole_film(tmp_path, monkeypatch):
    worker = tmp_path / "worker.py"
    worker.write_text("""
import json, sys
for n, line in enumerate(sys.stdin):
    job = json.loads(line)
    if job["kind"] == "jpg":
        sys.exit("the driver is gone")
    print(json.dumps({"error": "out of memory"} if n else {}), flush=True)
""", encoding="utf-8")
    monkeypatch.setattr(nvidia, "WORKER", worker)
    tool = nvidia.Nvidia(str(tmp_path))
    pen = tool.pen(Way("nvidia-sharp", "sharper", "", "", tool, ()), 2, tmp_path)
    try:
        assert pen.draw(tmp_path, tmp_path, "png", None) == ""
        for kind, why in (("png", "out of memory"), ("jpg", "the driver is gone"),
                          ("png", "the driver is gone")):
            with pytest.raises(CopyError, match=why):
                pen.draw(tmp_path, tmp_path, kind, None)
    finally:
        pen.close()


def test_the_workers_numbers_go_there_and_back():
    picture = np.random.default_rng(1).integers(0, 256, (3, 130, 50), np.uint8)
    drawn = nvidia_worker.floats(list(picture))
    assert drawn.dtype == np.float32 and drawn.min() >= 0 and drawn.max() <= 1
    assert (nvidia_worker.levels(drawn) == picture).all()
    assert (nvidia_worker.levels(drawn * 3 - 1) >= 0).all()  # an effect can go over the edge


# -- getting one ---------------------------------------------------------------------------------
def zipped(**files: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in files.items():
            z.writestr(name.replace("__", "/"), text)
    return out.getvalue()


@responses.activate
def test_only_the_very_file_is_taken(tmp_path, monkeypatch):
    raw = zipped(models__a="new")
    offer = Offer("tool", "Tool", "", ("clean",), "", "", "https://example.org/a.zip", len(raw),
                  hashlib.sha256(raw).hexdigest())
    (tmp_path / "tool").mkdir()
    (tmp_path / "tool" / "old").write_text("old", encoding="utf-8")

    def get(body: bytes, stop: bool = False, status: int = 200) -> list[float]:
        responses.reset()
        responses.get(offer.file, body=body, status=status)
        ticks, cancel = [], threading.Event()
        if stop:
            cancel.set()
        fetch.get(requests.Session(), offer, tmp_path, ticks.append, cancel)
        return ticks
    for body, status, why in ((raw[:-1] + b"x", 200, "not the Tool"), (raw + b"x", 200, "not the"),
                              (raw[:-1], 200, "not the Tool"), (raw, 404, "could not be downloaded")):
        with pytest.raises(AppError, match=why):
            get(body, status=status)
        assert [p.name for p in tmp_path.rglob("*")] == ["tool", "old"]
    with pytest.raises(JobCancelled):
        get(raw, stop=True)
    assert [p.name for p in tmp_path.rglob("*")] == ["tool", "old"]
    rename = Path.rename
    for stuck, why in (("tool", "is in use"), (".tool.new", "could not be unpacked")):
        def held(self, to, stuck=stuck):
            if self.name == stuck:
                raise PermissionError(13, "in use")
            return rename(self, to)
        monkeypatch.setattr(Path, "rename", held)
        with pytest.raises(AppError, match=why):
            get(raw)
        monkeypatch.undo()
        assert [p.name for p in tmp_path.rglob("*")] == ["tool", "old"]  # as it was
    assert get(raw)[-1] == 1.0
    assert sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")) == [
        "tool", "tool/models", "tool/models/a"]


@responses.activate
def test_a_tool_is_one_button_away(client, monkeypatch):
    raw = zipped(**{f"x__{realesrgan.PROGRAM}": "x", "x__models__soft.param": "x",
                    "x__models__soft.bin": "x"})
    offer = Offer("realesrgan", "Real-ESRGAN", "", ("sharper",), "", "", "https://example.org/r",
                  len(raw), hashlib.sha256(raw).hexdigest())
    responses.get(offer.file, body=raw)
    v = make(client)
    monkeypatch.setattr(realesrgan, "offer", lambda: replace(offer, file=""))
    assert client.post("/api/picture-tools/realesrgan").status_code == 400
    assert client.post("/api/picture-tools/other").status_code == 404
    monkeypatch.setattr(realesrgan, "offer", lambda: offer)
    seen = client.get(url(v)).json()
    assert [(t["id"], t["found"], t["auto"], t["job"]) for t in seen["tools"]] == [
        ("realesrgan", False, True, None)]
    assert seen["ways"] == [] and not any(s["ways"] for s in seen["steps"])
    client.post("/api/picture-tools/realesrgan")
    seen = client.get(url(v)).json()
    assert seen["tools"][0]["job"]["status"] == "queued"
    client.core.worker.run_pending()
    seen = client.get(url(v)).json()
    assert seen["tools"][0]["found"] and seen["ways"] == ["soft"] and seen["detail"] == 120


# -- how much is there, and how large it gets ----------------------------------------------------
@pytest.mark.parametrize("filters, lines", [
    ("gblur=sigma=0.7", 1080),
    ("scale=1280:720,gblur=sigma=0.6,scale=1920:1080:flags=lanczos", 720),
    ("scale=854:480,gblur=sigma=0.6,scale=1920:1080:flags=lanczos", 480)])
def test_real_detail_is_told_from_a_stretched_picture(tmp_path, filters, lines):
    path = film(tmp_path / "a.mkv", seconds=1, size="1920x1080", audio=(), subs=False,
                video=(*X264, "-vf", filters))
    it = source(path)
    assert sharpen.real(it.shape, sharpen.detail(CFG, it)) == lines


def test_a_plan_says_how_large_it_gets(program, other):
    fast, slow = found(program).ways[0], way(program, "warm")
    clean, light = other.ways[:2]

    def plan(size, lines, *steps, crop=None, pixels=Fraction(1), **video):
        v = {"codec": "h264", "pix_fmt": "yuv420p", "fps": 24, "width": size[0],
             "height": size[1], **video}
        return sharpen.plan(Source("It", "x", 1, {"video": v}), steps or (fast,), lines, crop,
                            pixels)
    how = plan((960, 720), 480, crop=(0, 14, 0, 2))
    assert (how.small, how.scale, how.size, how.codec) == ((632, 480), 3, (1896, 1440), mkv.AVC)
    how = plan((960, 720), 480, slow)  # it only knows 4: made smaller after
    assert (how.scale, how.size) == (4, (1920, 1440))
    how = plan((1920, 1080), 1080)
    assert (how.small, how.scale, how.size, how.codec) == ((1920, 1080), 2, (3840, 2160), mkv.HEVC)
    assert plan((720, 576), 576, pixels=Fraction(16, 15)).size == (1920, 1440)  # square ones
    assert plan((1920, 1080), 480, codec="hevc").codec == mkv.HEVC  # as the film
    assert plan((640, 480), 9999).detail == 480  # never more than it has
    # in the order they run; without one that draws larger, its own size
    how = plan((960, 720), 480, light, fast, clean)
    assert [w.step for w in how.steps] == ["clean", "sharper", "hdr"] and how.codec == mkv.HEVC
    assert [w.step for w in how.drawn] == ["clean", "sharper"] and how.hdr is light
    how = plan((960, 720), 480, clean, crop=(0, 14, 0, 2))
    assert (how.small, how.scale, how.size, how.codec) == ((946, 718), 1, (946, 718), mkv.AVC)
    assert plan((3840, 2160), 0, light).size == (3840, 2160)
    for wrong, why, steps in (({"hdr": "HDR10"}, "HDR", ()), ({"pix_fmt": "yuv444p"}, "444p", ()),
                              ({"width": 3840, "height": 2160}, "larger", ()),
                              ({"width": 7680, "height": 4320}, "larger", (clean,))):
        with pytest.raises(CopyError, match=why):
            plan((960, 720), 480, *steps, **wrong)


# -- a copy --------------------------------------------------------------------------------------
@pytest.mark.parametrize("video, crop", [
    ((*X264, "-bf", "2"), None),
    (X264, (8, 0, 4, 4)),  # what the movie hides at the edges goes
    ((*X264, "-vf", "fps=6,fps=24000/1001"), None),  # most pictures stand still
    (X265, None)])
def test_a_copy_is_the_same_film_with_a_larger_picture(program, tmp_path, video, crop):
    path = film(tmp_path / "a.mkv", seconds=4, video=video)
    copy = draw([way(program, "warm")], tmp_path / "out" / "a.mkv", path, crop)
    w, h = 160 - (8 if crop else 0), 120 - (8 if crop else 0)
    assert copy.shape == (4 * w, 4 * h)
    assert copy.video["codec"] == ("hevc" if video is X265 else "h264")
    # picture for picture, at the same time, in the film's own colours: the model's are redder
    was = pictures(path, before=f"crop={w}:{h}:8:4," if crop else "")
    now = pictures(Path(copy.path))
    assert len(was) == len(now)
    assert np.abs(np.array(times(path)) - times(Path(copy.path))).max() < .002
    off = now - was
    assert np.abs(off).mean() < 5 and np.abs(off.mean((0, 1, 2))).max() < 1.5
    assert [packets(path, f"0:a:{i}") for i in (0, 1)] == [
        packets(Path(copy.path), f"0:a:{i}") for i in (0, 1)]
    assert len(copy.info["subtitle_tracks"]) == 1
    a, b = mkv.read_head(str(path)), mkv.read_head(copy.path)
    assert [(t.kind, t.codec) for t in a.tracks] == [(t.kind, t.codec) for t in b.tracks]


@pytest.mark.parametrize("names", ["soft", "light", "soft+light", "soft+warm+light"])
def test_steps_follow_each_other(program, other, tmp_path, names):
    ways = {w.id: w for w in [*other.ways, *found(program).ways]}
    steps = [ways[n] for n in names.split("+")]
    path = film(tmp_path / "a.mkv", seconds=3)
    copy = draw(steps, tmp_path / "out" / "a.mkv", path)
    larger, hdr = "warm" in names, "light" in names
    assert copy.shape == ((640, 480) if larger else (160, 120))
    assert (copy.video["hdr"], copy.video["codec"]) == (
        ("HDR10", "hevc") if hdr else ("SDR", "h264"))
    assert len(pictures(path)) == len(pictures(Path(copy.path)))
    assert packets(path, "0:a:0") == packets(Path(copy.path), "0:a:0")
    # each got what the one before it made, and none stays open
    if "soft" in names:
        assert {x[:3] for x in other.asked} == {("0", "1", "png" if larger else "jpg")}
    assert other.open == 0
    if not hdr:
        assert np.abs(pictures(Path(copy.path)) - pictures(path)).mean() < 5


def test_a_picture_that_starts_late_stays_late(program, tmp_path):
    whole = film(tmp_path / "whole.mkv", seconds=3)
    late = tmp_path / "late.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-itsoffset", "0.5", "-i", str(whole), "-i",
                    str(whole), "-map", "0:v", "-map", "1:a", "-c", "copy", str(late)], check=True)
    copy = Path(draw([way(program, "warm")], tmp_path / "out" / "a.mkv", late).path)
    was, now = pictures(late), pictures(copy)
    first = len(now) - len(was)
    assert first == pytest.approx(12, abs=1)  # half a second: the first picture stands there
    assert np.abs(now[first:] - was).mean() < 5
    assert times(copy)[first] == pytest.approx(times(late)[0], abs=.03)


def test_a_tool_that_does_not_work_leaves_nothing(program, other, tmp_path):
    path = film(tmp_path / "a.mkv", seconds=1)
    it, out = source(path), tmp_path / "o"
    ways = {w.id: w for w in [*other.ways, *found(program).ways]}

    def go(name: str, stop: threading.Event | None = None) -> None:
        sharpen.make(CFG, out / "a.mkv", it, sharpen.plan(it, [ways[name]], 120), lambda _: None,
                     stop)
    for name, why in (("breaks", "vkQueueSubmit failed"), ("black", "nothing like the film"),
                      ("breaks-hdr", "no HDR on this card")):
        with pytest.raises(CopyError, match=why):
            go(name)
        assert not list(out.iterdir())
    stop = threading.Event()
    stop.set()
    for name in ("warm", "soft", "light"):
        with pytest.raises(JobCancelled):
            go(name, stop)
        assert not list(out.iterdir())
    it.info["duration"] = 9.0
    with pytest.raises(CopyError, match="long instead of"):
        go("warm")
    assert not list(out.iterdir()) and other.open == 0


# -- in a virtual movie --------------------------------------------------------------------------
def url(v: dict, more: str = "") -> str:
    return f"/api/virtual/{v['id']}/sharper{more}"


def turn(client, v: dict, on: bool | None = True, **body) -> dict:
    r = client.put(url(v), json={"on": on, **body})
    assert r.status_code == 200, r.text
    return r.json()


def files(client) -> list[str]:
    folder = client.core.virtual.sharper.folder
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def shape(client, v: dict, tmp_path: Path) -> tuple[int, int]:
    play(client, v, out := tmp_path / "whole.mkv")
    video = probe(CFG, str(out))["video"]
    return video["width"], video["height"]


def test_a_show_plays_sharper_once_all_of_it_is_made(ready, shows, tmp_path):
    before = {p: p.read_bytes() for p in shows.rglob("*.mkv")}
    v = make(ready)
    assert v["sharper"] == {"on": False, "ways": [], "detail": 0, "of": 4, "made": 0,
                            "playing": False, "job": None}
    seen = ready.get(url(v)).json()
    assert [s["id"] for s in seen["steps"]] == ["clean", "sharper", "hdr"]
    assert seen["steps"][1]["ways"][0]["name"] == "Animation" and not seen["steps"][0]["ways"]
    assert (seen["ways"], seen["detail"], seen["measured"]) == (["realesr-animevideov3"], 120, 120)
    assert (seen["from"], seen["details"]) == ([160, 120], [{"lines": 120, "size": [640, 480]}])
    assert seen["size"] > 100_000 and seen["free"] > 0 and not seen["why"]

    now = turn(ready, v, ways=["warm"])
    assert (now["on"], now["made"], now["job"]["status"]) == (True, 0, "queued")
    assert ready.get(f"/api/virtual/{v['id']}").json()["state"] == "ready"  # the originals play
    was = v
    v = view(ready, v)
    assert v["state"] == "ready" and not v["warnings"] and v["sharper"] == {
        "on": True, "ways": ["warm"], "detail": 120, "of": 4, "made": 4, "playing": True,
        "job": None}
    assert len(files(ready)) == 8 and all("(better 640x480 " in n for n in files(ready))
    assert v["extra"] == sum((ready.core.virtual.sharper.folder / n).stat().st_size
                             for n in files(ready) if n.endswith(".mkv"))
    assert shape(ready, v, tmp_path) == (640, 480)
    assert len(frames(tmp_path / "whole.mkv")) == 4 * 192
    assert v["duration"] == pytest.approx(was["duration"], abs=.1)
    # what is saved goes on being about the films' own files
    assert [f["playing"] for f in v["films"]] == [f["playing"] for f in was["films"]]
    assert {p: p.read_bytes() for p in shows.rglob("*.mkv")} == before

    # off: the originals at once, and the copies stay; on again: nothing to make
    turn(ready, v, on=False)
    v = view(ready, v)
    assert v["state"] == "ready" and not v["sharper"]["playing"] and v["extra"] == 0
    assert shape(ready, v, tmp_path) == (160, 120) and len(files(ready)) == 8
    ready.core.cfg.sharpen.binary = str(tmp_path / "gone")  # they play without the program
    assert turn(ready, v)["job"] is None
    v = view(ready, v)
    assert v["sharper"]["playing"] and shape(ready, v, tmp_path) == (640, 480)

    # they go with the last movie that has the films
    ready.delete(f"/api/virtual/{v['id']}")
    assert files(ready) == []


def test_only_what_is_missing_is_made(ready, shows, monkeypatch):
    drawn: list[str] = []
    real = sharpen.make
    monkeypatch.setattr(sharpen, "make", lambda cfg, out, it, *a: (
        drawn.append(it.title), real(cfg, out, it, *a)))
    first = make(ready, seasons=[1])
    turn(ready, first)
    v = view(ready, first)
    assert v["sharper"]["playing"] and drawn == [f["title"] for f in v["films"]]
    # another movie with the same episodes and one more finds them; it plays its originals
    # until that one is made
    other = make(ready, title="Again")
    drawn.clear()
    assert turn(ready, other)["made"] == 3
    assert view(ready, other)["sharper"]["playing"]
    assert drawn == [other["films"][3]["title"]]

    # a replaced file: prepared again, its copy is made again by itself
    drawn.clear()
    film(path_of(shows, 1, 2), tone=900, seconds=8)
    ready.post(f"/api/virtual/{other['id']}/prepare")
    v = view(ready, other)
    assert v["sharper"]["playing"] and drawn == [v["films"][1]["title"]]
    assert len(files(ready)) == 10  # the first movie still plays the old one
    ready.post(f"/api/virtual/{first['id']}/prepare")
    assert view(ready, first)["sharper"]["playing"] and len(files(ready)) == 8


def test_another_model_makes_other_copies(ready, tmp_path):
    v = make(ready, seasons=[1])
    turn(ready, v)
    v = view(ready, v)
    first = files(ready)
    now = turn(ready, v, on=None, ways=["warm"])
    assert now["made"] == 0 and now["on"] and now["playing"]  # the ones before play meanwhile
    assert now["unused"]["count"] == 0  # and so they stay
    gone = ready.delete(url(v)).json()
    assert gone["deleted"] == 0
    v = view(ready, v)
    assert (v["sharper"]["ways"], v["sharper"]["made"], v["sharper"]["playing"]) == (
        ["warm"], 3, True)
    seen = ready.get(url(v)).json()
    assert seen["unused"]["count"] == 3 and len(files(ready)) == 12
    gone = ready.delete(url(v)).json()
    assert gone == {"deleted": 3, "size": seen["unused"]["size"]}
    assert not set(files(ready)) & set(first) and len(files(ready)) == 6
    assert view(ready, v)["state"] == "ready"


def test_what_goes_wrong_is_said_and_can_be_tried_again(ready, monkeypatch):
    v = make(ready)
    turn(ready, v, ways=["breaks"])
    v = view(ready, v)
    job = v["sharper"]["job"]
    assert job["status"] == "failed" and "vkQueueSubmit failed" in job["message"]
    assert job["message"].count("stopped with") == 2  # and not all four
    assert v["state"] == "ready" and not v["sharper"]["playing"] and files(ready) == []
    # preparing it again does not try again by itself
    ready.post(f"/api/virtual/{v['id']}/prepare")
    assert view(ready, v)["sharper"]["job"]["id"] == job["id"]

    usage = shutil.disk_usage(".")
    with monkeypatch.context() as full:
        full.setattr(shutil, "disk_usage", lambda _: usage._replace(free=1_000_000_000))
        turn(ready, v, ways=["warm"])
        assert "not enough free space" in view(ready, v)["sharper"]["job"]["message"]
    turn(ready, v)
    assert view(ready, v)["sharper"]["playing"]


def test_it_can_be_stopped_and_goes_on_later(ready, monkeypatch):
    v = make(ready)
    sharper, real, stop = ready.core.virtual.sharper, sharpen.make, []

    def second(cfg, out, it, how, tick, cancel):
        if len(files(ready)) == 2 and stop:
            stop.pop()()
            (out.parent / "work-old").mkdir()  # as when the computer went off
            raise JobCancelled("cancelled")
        real(cfg, out, it, how, tick, cancel)
    monkeypatch.setattr(sharpen, "make", second)

    # with the button: it is off, and what is made stays
    stop.append(lambda: turn(ready, v, on=False))
    turn(ready, v)
    v = view(ready, v)
    assert not v["sharper"]["on"] and v["sharper"]["made"] == 1 and not v["sharper"]["playing"]
    # on the Jobs page: the same
    stop.append(lambda: None)
    turn(ready, v)
    v = view(ready, v)
    assert not v["sharper"]["on"] and v["sharper"]["made"] == 1
    # FansCut was closed: it goes on at the next start
    stop.append(lambda: setattr(sharper, "closing", True))
    turn(ready, v)
    v = view(ready, v)
    assert v["sharper"]["on"] and v["sharper"]["made"] == 1 and "work-old" in files(ready)
    sharper.closing = False
    sharper.resume()
    v = view(ready, v)
    assert v["sharper"]["playing"] and len(files(ready)) == 8
    sharper.resume()  # nothing is left to do
    assert not ready.core.virtual._busy(v["id"], "virtual_sharpen")


def test_one_that_is_cancelled_while_it_waits_stays_away(ready):
    v = make(ready)
    r = ready.put(url(v), json={"on": True, "ways": ["warm"]})
    assert r.json()["job"]["status"] == "queued"
    ready.core.worker.cancel(r.json()["job"]["id"])
    ready.core.virtual.sharper.resume()
    now = ready.get(f"/api/virtual/{v['id']}").json()["sharper"]
    assert now["job"] is None and now["made"] == 0 and not now["playing"]


def test_it_says_why_it_can_not(ready, shows, tmp_path):
    ready.core.cfg.sharpen.binary = str(tmp_path / "gone")
    v = make(ready)
    seen = ready.get(url(v)).json()
    assert not seen["tools"][0]["found"] and seen["tools_folder"].endswith("sharpen")
    r = ready.put(url(v), json={"on": True})
    assert r.status_code == 400 and "there is no tool" in r.json()["detail"]
    assert ready.get(url(v, "/look?stage=1&way=warm")).status_code == 404


def test_what_is_picked_has_to_make_sense(ready, other):
    v = make(ready)
    seen = ready.get(url(v, "?way=")).json()  # nothing: there is nothing to make
    assert (seen["ways"], seen["size"], seen["why"]) == ([], 0, "")
    for ways, code, why in (([], 200, ""), (["no"], 404, "nothing called 'no'"),
                            (["warm", "black"], 400, "only one of each kind")):
        r = ready.put(url(v), json={"on": True, "ways": ways})
        assert r.status_code == code and why in r.text
        if code == 200:  # what FansCut suggests
            assert r.json()["ways"] == ["realesr-animevideov3"]
            turn(ready, v, on=False)
            ready.core.worker.run_pending()
    seen = ready.get(url(v, "?way=light&way=soft")).json()
    assert (seen["ways"], seen["detail"], seen["details"]) == (["soft", "light"], 0, [])


def test_hdr_copies_keep_their_joins(ready, other, tmp_path):
    v = make(ready, intermission=True)
    was = [p["kind"] for p in ready.core.virtual._row(v["id"])["built"]["parts"]]
    turn(ready, v, ways=["light"])
    v = view(ready, v)
    assert v["sharper"]["playing"] and not v["warnings"]
    assert [p["kind"] for p in ready.core.virtual._row(v["id"])["built"]["parts"]] == was
    assert "card" in was
    play(ready, v, out := tmp_path / "whole.mkv")
    video = probe(CFG, str(out))["video"]
    assert (video["hdr"], video["width"], video["height"]) == ("HDR10", 160, 120)


def test_films_that_do_not_fit_have_to_first(ready, shows):
    path = path_of(shows, 1, 2)
    path.unlink()
    film(path, size="240x180", rate="25")
    v = make(ready)
    assert v["state"] == "blocked" and "fit together" in ready.get(url(v)).json()["why"]
    assert ready.put(url(v), json={"on": True}).status_code == 400
    # with a copy that fits, it is that one that gets sharper
    ready.post(f"/api/virtual/{v['id']}/copies", json={})
    v = view(ready, v)
    turn(ready, v)
    v = view(ready, v)
    assert v["sharper"]["playing"] and v["films"][1]["converted"]
    notes = [json.loads(p.read_text("utf-8"))["path"]
             for p in ready.core.virtual.sharper.folder.glob("*.json")]
    assert sum("(copy " in p for p in notes) == 1


def test_a_look_at_one_picture_after_each_step(ready, other):
    v = make(ready)
    asked = "/look?way=light&way=warm&way=soft&film=1&t=4"
    seen = []
    for stage, kind in enumerate(("jpeg", "jpeg", "jpeg", "png")):
        r = ready.get(url(v, f"{asked}&stage={stage}"))
        assert r.status_code == 200 and r.headers["content-type"] == f"image/{kind}"
        with Image.open(io.BytesIO(r.content)) as im:
            assert im.size == (640, 480)
            seen.append(np.asarray(im.convert("RGB").resize((40, 30)), np.int16))
        if stage == 3:
            assert b"cICP" in r.content[:200]  # which says that it is HDR
    for one in seen[1:3]:
        assert np.abs(seen[0] - one).mean() < 5
    assert len(list((ready.core.cfg.data_dir / "virtual" / "looks").iterdir())) == 4
    for wrong in ("way=no&stage=1", "way=warm&film=9", "way=warm&stage=2", "stage=1"):
        assert ready.get(url(v, f"/look?{wrong}")).status_code == 404
    assert ready.get(url(v, "/look?way=breaks&stage=1")).status_code == 400
    with Image.open(io.BytesIO(ready.get(url(v, "/look?way=&film=1&t=4&stage=0")).content)) as im:
        plain = np.asarray(im.convert("RGB").resize((40, 30)), np.int16)
    # nothing is picked: just the film. FFmpeg 9 enlarges its colours a quarter of a pixel off
    assert np.abs(seen[0] - plain).mean() < 3


def test_the_tools_stay_ready_while_somebody_looks(ready, other):
    v, sharper = make(ready), ready.core.virtual.sharper
    for t in (3, 5):
        assert ready.get(url(v, f"/look?way=soft&film=1&t={t}&stage=1")).status_code == 200
    assert other.open == 1 and len(other.asked) == 2  # opened once for both
    assert sharper._later.is_alive()
    sharper.rest()
    assert other.open == 0 and sharper._later is None
    assert ready.get(url(v, "/look?way=soft&film=1&t=7&stage=1")).status_code == 200
    # one that fails leaves none of them open
    assert ready.get(url(v, "/look?way=soft&way=breaks&film=1&t=7&stage=1")).status_code == 400
    assert other.open == 0 and sharper._open is None


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_reading_ahead_never_waits_for_ever():
    def items(end):
        yield 1
        raise end

    for end, seen in ((ValueError("said"), ValueError), (SystemExit(), CopyError)):
        got = sharpen._ahead(items(end), threading.Event())
        assert next(got) == 1
        with pytest.raises(seen):
            next(got)


def test_the_folder_can_be_on_another_drive(ready, tmp_path):
    ready.core.cfg.sharpen.folder = str(tmp_path / "big")
    (tmp_path / "big").mkdir()
    (tmp_path / "big" / "mine.part").write_text("mine", encoding="utf-8")
    v = make(ready, seasons=[1])
    turn(ready, v)
    assert view(ready, v)["sharper"]["playing"]
    assert sorted(p.name for p in (tmp_path / "big").iterdir()) == ["fanscut-sharper", "mine.part"]
    assert len(files(ready)) == 6 and SHOW in (
        (tmp_path / "big" / "fanscut-sharper" / files(ready)[0]).read_text("utf-8"))
    r = ready.put("/api/settings", json={"sharpen": {"binary": "evil.exe"}})
    assert r.status_code >= 400
