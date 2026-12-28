"""The programs of others that FansCut runs: FFmpeg, and rclone and WinFsp for the drive that
Plex sees.

One that is installed is used. For one that is missing FansCut downloads the very file named
here into `<data>/programs` and puts its folder at the end of its own PATH, so it is found like
an installed one. WinFsp adds drives to Windows, so Windows installs it and asks first."""

from __future__ import annotations

import contextlib
import os
import platform
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import AppError, JobCancelled, NotFoundError
from marcarr.common.jobs import JobContext

from . import procs
from .config import Config
from .render import ffmpeg
from .virtual import drive
from .virtual.tools import fetch
from .virtual.tools.base import Offer

if TYPE_CHECKING:
    from .core import Core

KIND = "program"
EXE = ".exe" if sys.platform == "win32" else ""
ANSWER = 300.0  # seconds to answer Windows' question before FansCut stops waiting
DONE, CANCELLED, RESTART, BUSY = 0, 1602, 3010, 1618  # what Windows' installer ends with
GITHUB = "https://github.com"
RCLONE_IS = "1.76.1"
RCLONE = {  # (system, processor) as in the names of its files: size, sha256
    ("windows", "amd64"): (
        31_728_496, "dd427474e0cdb8bf1461c742340c893f153ec7bede92e5c1c80659248ec1dfa8"),
    ("windows", "arm64"): (
        28_584_004, "66b5f01604aa913284689a6b0c1111523c4d8317d47650232cf995a9fe50f805"),
    ("osx", "amd64"): (
        35_322_313, "e87e6578a46f1f4fc6c47f06cc998b738c6ef4499ead8409f1a85fef63386213"),
    ("osx", "arm64"): (
        32_753_681, "f8a11796fca19cf93e8f2ea9975c63ce976b48975af3f3ccf734441479eac292"),
    ("linux", "amd64"): (
        31_742_532, "76e009a1d5d9325eeec3f9e0f6140c48f7b06a8cc66cec4d8ce8f1024ffa6c31"),
    ("linux", "arm64"): (
        28_776_577, "3eef4b7ed3f71f9d8c37ab63939caafb35f61441819bb91c53b4ce5c1181c698"),
}


@dataclass(frozen=True)
class Program:
    offer: Offer
    find: Callable[[Config], str | None]  # where it is, None = not on this computer
    says: tuple[str, ...] = ()  # makes it say its version: whether it runs here
    command: str = ""  # installs it by hand
    asks: bool = False  # Windows installs it, and asks first


def _ffmpeg_at(cfg: Config) -> str | None:
    both = [shutil.which(x) for x in (cfg.ffmpeg.binary, cfg.ffmpeg.probe_binary)]
    return both[0] if all(both) else None


def _ffmpeg(cfg: Config) -> Program:
    about, terms = "Reads and makes every video", "Free and open"
    if (cfg.ffmpeg.binary, cfg.ffmpeg.probe_binary) != ("ffmpeg", "ffprobe"):
        why = "config.yaml says where FFmpeg is, and it isn't there"
        offer = Offer("ffmpeg", "FFmpeg", about, (), "https://ffmpeg.org/download.html", terms,
                      why=why)
    elif sys.platform == "win32":
        offer = Offer(
            "ffmpeg", "FFmpeg", about, (), "https://www.gyan.dev/ffmpeg/builds/", terms,
            f"{GITHUB}/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip",
            119_467_219, "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd")
    else:
        offer = Offer("ffmpeg", "FFmpeg", about, (), "https://ffmpeg.org/download.html", terms)
    command = {"win32": "winget install --exact --id Gyan.FFmpeg.Essentials",
               "darwin": "brew install ffmpeg"}.get(sys.platform, "sudo apt install ffmpeg")
    return Program(offer, _ffmpeg_at, ("-version",), "" if offer.why else command)


def _rclone() -> Program:
    system = {"win32": "windows", "darwin": "osx"}.get(sys.platform, "linux")
    machine = platform.machine().lower()
    name = {"x86_64": "amd64", "aarch64": "arm64"}.get(machine, machine)
    size, sha256 = RCLONE.get((system, name), (0, ""))
    file = f"{GITHUB}/rclone/rclone/releases/download/v{RCLONE_IS}/" \
           f"rclone-v{RCLONE_IS}-{system}-{name}.zip" if size else ""
    return Program(Offer("rclone", "rclone", "Shows your virtual movies to Plex as a drive", (),
                         drive.RCLONE["url"], "Free and open", file, size, sha256),
                   lambda _cfg: drive.find_rclone(), ("version",),
                   f"winget install --exact --id {drive.RCLONE['winget']}"
                   if sys.platform == "win32" else "")


def _winfsp() -> Program:
    return Program(
        Offer("winfsp", "WinFsp", "Lets rclone add a drive to Windows", (),
              drive.WINFSP["url"], "Free and open",
              f"{GITHUB}/winfsp/winfsp/releases/download/v2.2/winfsp-2.2.26323.msi", 2_220_032,
              "36ce01f9eedbbe6842b7fb4bedc79d7d4f71983e8aceb6877b46a07b331c7e19"),
        lambda _cfg: "Windows" if drive.has_fuse() else None,
        command=f"winget install --exact --id {drive.WINFSP['winget']}", asks=True)


def _fuse() -> Program:
    return Program(Offer("fuse", "FUSE", "Lets rclone add a drive", (), drive.FUSE["url"],
                         "Free and open"),
                   lambda _cfg: "the system" if drive.has_fuse() else None,
                   command="sudo apt install fuse3" if sys.platform == "linux" else "")


def known(cfg: Config) -> list[Program]:
    """What FansCut can use on this computer. A container has its FFmpeg inside, and Plex sees
    no drive that is made there."""
    if Path("/.dockerenv").exists():
        return [_ffmpeg(cfg)]
    return [_ffmpeg(cfg), _rclone(), _winfsp() if sys.platform == "win32" else _fuse()]


def use(data_dir: Path) -> None:
    """Let this process and what it starts find the programs that were downloaded. One that is
    installed comes first."""
    path = os.environ.get("PATH", "").split(os.pathsep)
    new = [str(at.parent) for name in ("ffmpeg", "rclone")
           for at in sorted((data_dir / "programs" / name).resolve().rglob(name + EXE))
           if at.is_file() and str(at.parent) not in path]
    if new:
        os.environ["PATH"] = os.pathsep.join([*filter(None, path), *new])


class Programs:
    def __init__(self, core: Core):
        self.core = core
        self._asked: set[str] = set()  # since FansCut started
        self._restart: set[str] = set()  # work once this computer was restarted

    @property
    def folder(self) -> Path:
        return self.core.cfg.data_dir / "programs"

    def all(self) -> list[dict[str, Any]]:
        """Each program: whether it is there, and how far it is when it is on its way."""
        going = fetch.going(self.core.jobs, KIND)
        out = []
        for p in known(self.core.cfg):
            o, at = p.offer, p.find(self.core.cfg)
            ours = bool(at) and Path(at or "").is_relative_to(self.folder.resolve())
            out.append({"id": o.id, "name": o.name, "about": o.about, "home": o.home,
                        "terms": o.terms, "size": o.size, "auto": bool(o.file), "why": o.why,
                        "asks": p.asks, "command": p.command, "found": bool(at),
                        "at": at if p.says else None, "ours": ours,
                        "restart": o.id in self._restart,
                        "job": None if at else fetch.told(going.get(o.id))})
        return out

    def _one(self, name: str) -> Program:
        found = next((p for p in known(self.core.cfg) if p.offer.id == name), None)
        if found is None:
            raise NotFoundError(f"there is no program called {name!r} for this computer")
        return found

    def get(self, name: str) -> dict[str, Any]:
        """Download one in the background, and install it when Windows has to."""
        p = self._one(name)
        if p.find(self.core.cfg):
            raise AppError(f"{p.offer.name} is there already")
        if p.offer.why or not p.offer.file:
            raise AppError(p.offer.why or f"FansCut can't get {p.offer.name} by itself here")
        self._asked.add(name)
        now = fetch.going(self.core.jobs, KIND).get(name)
        if now and now["status"] in ("queued", "running"):
            return now  # pressed twice: Windows should not ask twice
        return self.core.worker.submit(KIND, f"Get {p.offer.name}", {"tool": name})

    def run(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        p = self._one(payload["tool"])
        name = p.offer.name
        if p.asks and p.offer.id not in self._asked:
            # a job goes on after a restart, but Windows' question should come from a button
            raise AppError(f"FansCut was restarted before {name} was installed. "
                           "Get it again in Settings, under Programs.")
        if not p.find(self.core.cfg):
            tick = fetch.ticker(ctx, p.offer)
            if p.asks:
                self._install(p, ctx, tick)
            else:
                there = fetch.get(self.core.session, p.offer, self.folder, tick, ctx.cancel)
                self._ready(p, there)
        ffmpeg.forget()  # what a missing FFmpeg could not do
        return {"message": f"{name} is installed. Restart this computer to use it."
                if p.offer.id in self._restart else f"{name} is ready"}

    def _ready(self, p: Program, there: Path) -> None:
        """See that it runs here."""
        for name in ("ffmpeg", "ffprobe", "rclone"):
            for file in there.rglob(name + EXE):
                file.chmod(0o755)  # unpacking loses that it is a program
        use(self.core.cfg.data_dir)
        at = p.find(self.core.cfg)
        try:
            works = bool(at) and procs.run([at or "", *p.says], 30).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            works = False
        if not works:
            shutil.rmtree(there, ignore_errors=True)
            raise AppError(f"{p.offer.name} came, but it doesn't run on this computer")

    def _install(self, p: Program, ctx: JobContext, tick: Callable[[float], None]) -> None:
        """Windows' own installer: it asks, puts the files in place and shows how far it is."""
        self.folder.mkdir(parents=True, exist_ok=True)
        file, name = (self.folder / f"{p.offer.id}.msi").resolve(), p.offer.name
        try:
            fetch.download(self.core.session, p.offer, file, tick, ctx.cancel)
            ctx.progress(0.97, "Windows asks for your permission. If you don't see that, look in "
                               "the taskbar.")
            code = self._ask(file, ctx)
        except OSError as exc:
            raise AppError(f"{name} could not be installed: {exc}") from exc
        finally:
            with contextlib.suppress(OSError):
                file.unlink(missing_ok=True)
        if code == CANCELLED:
            raise AppError(f"Windows did not get your permission, so {name} was not installed")
        if code == BUSY:
            raise AppError("Windows is installing something else. Try again when that is done.")
        if code == RESTART:
            self._restart.add(p.offer.id)
        if code not in (DONE, RESTART) or not p.find(self.core.cfg):
            raise AppError(f"Windows could not install {name} (code {code})")

    @staticmethod
    def _ask(file: Path, ctx: JobContext) -> int:
        installer = Path(os.environ.get("SYSTEMROOT", "C:\\Windows")) / "System32" / "msiexec.exe"
        until = time.monotonic() + ANSWER
        with procs.start([str(installer), "/i", str(file), "/passive", "/norestart"]) as run:
            while True:
                try:
                    return int(run.proc.wait(0.3))
                except subprocess.TimeoutExpired:
                    if not ctx.cancel.is_set() and time.monotonic() < until:
                        continue
                run.stop()
                if ctx.cancel.is_set():
                    raise JobCancelled("cancelled")
                raise AppError("Nobody answered Windows' question, so nothing was installed. It "
                               "comes up on the computer that runs FansCut.")
