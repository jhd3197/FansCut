"""FFmpeg, rclone and WinFsp with one button. Stand-ins take their place: small files that
come from a made-up address, and nothing is ever installed on the computer that runs this."""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
import responses
from marcarr.common.errors import AppError, JobCancelled
from marcarr.common.jobs import JobContext

from fanscut import doctor, programs
from fanscut.config import READ_ONLY_HTTP
from fanscut.render import ffmpeg
from fanscut.virtual import drive

FROM = "https://example.org/file"


@pytest.fixture
def bare(client, monkeypatch, tmp_path):
    """A computer with none of them."""
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    monkeypatch.setattr(drive, "find_rclone", lambda: shutil.which("rclone"))
    monkeypatch.setattr(drive, "has_fuse", lambda: False)
    return client


def seen(client) -> dict[str, dict]:
    return {p["id"]: p for p in client.get("/api/programs").json()["programs"]}


def packed(*names: str) -> bytes:
    """A download with programs in it that run: this Python, under their names."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name in names:
            z.writestr(f"v1/bin/{name}{programs.EXE}", "x")
    return out.getvalue()


def offered(monkeypatch, name: str, body: bytes, **more) -> None:
    """The program with this file in place of the real one."""
    real = programs.known

    def known(cfg):
        return [replace(p, offer=replace(p.offer, file=FROM, size=len(body), why="",
                                         sha256=hashlib.sha256(body).hexdigest()), **more)
                if p.offer.id == name else p for p in real(cfg)]
    monkeypatch.setattr(programs, "known", known)
    responses.get(FROM, body=body)


def ends(monkeypatch, code: int, asked: list | None = None) -> None:
    """The program that is started says nothing and ends with this."""
    def run(cmd, timeout, **kw):
        if asked is not None:
            asked.append(cmd)
        return subprocess.CompletedProcess(cmd, code, b"", b"")
    monkeypatch.setattr(programs.procs, "run", run)


def last(client) -> dict:
    return client.core.jobs.list(limit=1)[0]


@pytest.fixture(autouse=True)
def core_of(client):
    client.core = client.app_ref.state.core


@responses.activate
@pytest.mark.parametrize("name, files", [("ffmpeg", ("ffmpeg", "ffprobe")), ("rclone", ("rclone",))])
def test_one_that_is_missing_is_one_button_away(bare, monkeypatch, name, files):
    offered(monkeypatch, name, packed(*files))
    asked: list = []
    ends(monkeypatch, 0, asked)
    before = seen(bare)[name]
    assert (before["found"], before["auto"], before["at"], before["job"]) == (False, True, None, None)
    bare.post(f"/api/programs/{name}")
    assert seen(bare)[name]["job"]["status"] == "queued"
    again = bare.post(f"/api/programs/{name}").json()
    assert again["id"] == seen(bare)[name]["job"]["id"]  # pressed twice, got once
    bare.core.worker.run_pending()
    after = seen(bare)[name]
    here = bare.core.cfg.data_dir.resolve() / "programs" / name / "v1" / "bin"
    assert after["found"] and after["ours"] and after["job"] is None
    assert Path(after["at"]).parent == here and asked[0][0] == after["at"]
    assert shutil.which(name) == after["at"]  # what FansCut starts by its name finds it
    if sys.platform != "win32":
        assert all(os.access(here / f, os.X_OK) for f in files)
    assert bare.post(f"/api/programs/{name}").status_code == 400  # there already


@responses.activate
def test_one_that_does_not_run_here_is_not_kept(bare, monkeypatch):
    offered(monkeypatch, "rclone", packed("rclone"))
    ends(monkeypatch, 1)
    bare.post("/api/programs/rclone")
    bare.core.worker.run_pending()
    now = seen(bare)["rclone"]
    assert not now["found"] and "doesn't run on this computer" in now["job"]["message"]
    assert list((bare.core.cfg.data_dir / "programs").iterdir()) == []


@responses.activate
def test_another_file_is_never_used(bare, monkeypatch):
    offered(monkeypatch, "rclone", packed("rclone"))
    responses.replace(responses.GET, FROM, body=packed("rclone")[:-1] + b"!")
    ends(monkeypatch, 0)
    bare.post("/api/programs/rclone")
    bare.core.worker.run_pending()
    now = seen(bare)["rclone"]
    assert not now["found"] and "not the rclone that FansCut knows" in now["job"]["message"]
    assert list((bare.core.cfg.data_dir / "programs").iterdir()) == []


def put(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / (name + programs.EXE)).write_text("x", encoding="utf-8")
    (folder / (name + programs.EXE)).chmod(0o755)
    return folder / (name + programs.EXE)


def test_the_installed_one_comes_first(bare, monkeypatch, tmp_path):
    data = bare.core.cfg.data_dir
    put(data / "programs" / "rclone" / "v1", "rclone")
    programs.use(data)
    assert seen(bare)["rclone"]["ours"]
    mine = put(tmp_path / "mine", "rclone")
    monkeypatch.setenv("PATH", str(mine.parent))
    for _ in range(3):  # each start and each look adds it once
        programs.use(data)
    assert os.environ["PATH"].split(os.pathsep) == [
        str(mine.parent), str(data.resolve() / "programs" / "rclone" / "v1")]
    now = seen(bare)["rclone"]
    assert now["found"] and not now["ours"] and os.path.samefile(now["at"], mine)


def test_nothing_is_added_when_nothing_was_downloaded(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", f"/a{os.pathsep}{os.pathsep}/b")
    programs.use(tmp_path)
    assert os.environ["PATH"] == f"/a{os.pathsep}{os.pathsep}/b"


def test_the_doctor_finds_a_downloaded_ffmpeg(bare, monkeypatch):
    cfg = bare.core.cfg
    for name in ("ffmpeg", "ffprobe"):
        put(cfg.data_dir / "programs" / "ffmpeg" / "v1", name)
    found: list = []
    monkeypatch.setattr(doctor.ffmpeg, "version", lambda c: found.append(shutil.which("ffmpeg")))
    doctor.run(cfg)
    assert found[0] and "programs" in found[0]


def test_a_path_of_your_own_that_is_wrong_is_said(bare):
    bare.core.cfg.ffmpeg.binary = "/opt/mine/ffmpeg"
    now = seen(bare)["ffmpeg"]
    assert not now["found"] and "config.yaml" in now["why"] and not now["auto"] and not now["command"]
    r = bare.post("/api/programs/ffmpeg")
    assert r.status_code == 400 and "config.yaml" in r.text
    assert "ffmpeg.binary" in READ_ONLY_HTTP  # a page can't point it anywhere


@pytest.mark.parametrize("system, machine, names, auto", [
    ("win32", "AMD64", ["ffmpeg", "rclone", "winfsp"], ["ffmpeg", "rclone", "winfsp"]),
    ("win32", "ARM64", ["ffmpeg", "rclone", "winfsp"], ["ffmpeg", "rclone", "winfsp"]),
    ("darwin", "arm64", ["ffmpeg", "rclone", "fuse"], ["rclone"]),
    ("linux", "x86_64", ["ffmpeg", "rclone", "fuse"], ["rclone"]),
    ("linux", "aarch64", ["ffmpeg", "rclone", "fuse"], ["rclone"]),
    ("linux", "riscv64", ["ffmpeg", "rclone", "fuse"], [])])
def test_each_computer_gets_its_own_files(cfg, monkeypatch, system, machine, names, auto):
    monkeypatch.setattr(programs.sys, "platform", system)
    monkeypatch.setattr(programs.platform, "machine", lambda: machine)
    monkeypatch.setattr(programs.Path, "exists", lambda self: False)
    all_of = programs.known(cfg)
    assert [p.offer.id for p in all_of] == names
    assert [p.offer.id for p in all_of if p.offer.file] == auto
    for p in all_of:
        assert p.offer.home.startswith("https://")
        assert p.command or p.offer.id in ("rclone", "fuse")  # a way by hand, or the page of it
        if p.offer.file:
            assert p.offer.file.startswith("https://github.com/")
            assert p.offer.size > 1_000_000 and len(p.offer.sha256) == 64
    assert len({v for v in programs.RCLONE.values()}) == 6


def test_a_container_has_only_ffmpeg(cfg, monkeypatch):
    monkeypatch.setattr(programs.Path, "exists", lambda self: self.name == ".dockerenv")
    assert [p.offer.id for p in programs.known(cfg)] == ["ffmpeg"]


def test_there_is_no_other_program(bare):
    assert bare.post("/api/programs/calc").status_code == 404
    assert bare.core.jobs.list() == []


def test_the_viewer_key_can_look_and_not_download(client):
    server = client.core.cfg.server
    server.auth, server.api_key, server.viewer_key = "api_key", "all", "just-looking"
    head = {"X-Api-Key": "just-looking"}
    assert client.get("/api/programs", headers=head).status_code == 200
    r = client.post("/api/programs/rclone", headers=head)
    assert r.status_code in (401, 403) and client.core.jobs.list() == []


def test_another_ffmpeg_is_asked_again_what_it_can_do(monkeypatch):
    asked: list = []
    monkeypatch.setattr(ffmpeg, "_card_works", type("C", (), {
        "cache_clear": staticmethod(lambda: asked.append(1))}))
    ffmpeg.forget()
    assert asked == [1]


# -- WinFsp: Windows installs it, and asks --------------------------------------------------------
class Installer:
    """Windows' installer: it is asked for a while, then ends with a code."""

    def __init__(self, code: int, waits: int = 1, then=lambda: None):
        self.code, self.waits, self.then = code, waits, then
        self.cmds: list = []
        self.stopped = False
        self.proc = self

    def __call__(self, cmd, **kw):
        self.cmds.append(cmd)
        assert Path(cmd[2]).read_bytes() == b"the installer"
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def wait(self, timeout):
        if self.waits:
            self.waits -= 1
            raise subprocess.TimeoutExpired("msiexec", timeout)
        self.then()
        return self.code

    def stop(self):
        self.stopped = True


@pytest.fixture
def winfsp(bare, monkeypatch):
    """Press the button on a Windows computer; the installer ends like this."""
    with responses.RequestsMock() as web:
        monkeypatch.setattr(programs, "known", lambda cfg: [replace(p, offer=replace(
            p.offer, file=FROM, size=13, sha256=hashlib.sha256(b"the installer").hexdigest()))
            for p in [programs._winfsp()]])
        web.get(FROM, body=b"the installer")

        def press(installer: Installer) -> dict:
            monkeypatch.setattr(programs.procs, "start", installer)
            bare.post("/api/programs/winfsp")
            bare.core.worker.run_pending()
            assert list((bare.core.cfg.data_dir / "programs").iterdir()) == []  # the file is gone
            return seen(bare)["winfsp"]
        yield press


def there(monkeypatch):
    return lambda: monkeypatch.setattr(drive, "has_fuse", lambda: True)


def test_windows_installs_winfsp(bare, winfsp, monkeypatch):
    run = Installer(0, then=there(monkeypatch))
    now = winfsp(run)
    assert now["found"] and now["asks"] and not now["restart"] and now["at"] is None
    [cmd] = run.cmds
    assert Path(cmd[0]).name == "msiexec.exe" and Path(cmd[0]).parent.name == "System32"
    assert cmd[1] == "/i" and cmd[3:] == ["/passive", "/norestart"]
    assert last(bare)["status"] == "done"


def test_it_may_need_a_restart(bare, winfsp, monkeypatch):
    now = winfsp(Installer(programs.RESTART, then=there(monkeypatch)))
    assert now["found"] and now["restart"]
    assert "Restart this computer" in json.dumps(last(bare))


@pytest.mark.parametrize("code, says", [
    (programs.CANCELLED, "did not get your permission"), (programs.BUSY, "something else"),
    (1603, "code 1603"), (0, "code 0")])
def test_what_went_wrong_is_said(winfsp, code, says):
    now = winfsp(Installer(code))
    assert not now["found"] and now["job"]["status"] == "failed" and says in now["job"]["message"]


def test_a_question_nobody_answers_ends(winfsp, monkeypatch):
    monkeypatch.setattr(programs, "ANSWER", -1.0)
    run = Installer(0, waits=99)
    now = winfsp(run)
    assert run.stopped and "Nobody answered" in now["job"]["message"]


def test_it_can_be_cancelled_while_windows_asks(bare, monkeypatch, tmp_path):
    run, cancel = Installer(0, waits=99), threading.Event()
    file = tmp_path / "a.msi"
    file.write_bytes(b"the installer")
    monkeypatch.setattr(programs.procs, "start", run)
    cancel.set()
    with pytest.raises(JobCancelled):
        programs.Programs._ask(file, JobContext(bare.core.jobs, "x", cancel))
    assert run.stopped


def test_no_question_comes_up_after_a_restart(bare, monkeypatch):
    """A job that was on its way goes on when FansCut starts again."""
    monkeypatch.setattr(programs, "known", lambda cfg: [programs._winfsp()])
    monkeypatch.setattr(programs.procs, "start", lambda *a, **k: pytest.fail("Windows asked"))
    job = bare.core.worker.submit(programs.KIND, "Get WinFsp", {"tool": "winfsp"})
    with pytest.raises(AppError, match="was restarted"):
        bare.core.programs.run({"tool": "winfsp"}, JobContext(bare.core.jobs, job["id"],
                                                              threading.Event()))
