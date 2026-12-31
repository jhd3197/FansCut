"""The drive that shows virtual movies to Plex, run by FansCut itself.

Plex plays files, not web addresses. `rclone mount` shows `/api/virtual/drive/` as a
read-only drive (Windows) or folder (Linux, macOS). FansCut starts it, keeps it running
and stops it when it stops itself."""

from __future__ import annotations

import contextlib
import csv
import errno
import io
import json
import logging
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import AppError

from .chapter_shows import IDENTIFIER, plan, recipe, store
from .renew import Renewer

if TYPE_CHECKING:
    from ..core import Core

log = logging.getLogger(__name__)
WINDOWS = os.name == "nt"
LETTERS = "VWXYZUTSRQPONMLKJIHG"  # tried in this order
STARTS_IN = 20.0  # seconds a new drive gets to show its folders
PAUSE = 2.0  # before it is started again; doubles each time it ends at once
FLAGS = ("--read-only", "--vfs-cache-mode", "off", "--dir-cache-time", "10s",
         "--vfs-read-chunk-size", "16M", "--buffer-size", "32M",
         "--config", "NUL" if WINDOWS else "/dev/null")  # os.devnull is "nul": refused
RCLONE = {"id": "rclone", "name": "rclone", "url": "https://rclone.org/downloads/",
          "winget": "Rclone.Rclone"}
WINFSP = {"id": "winfsp", "name": "WinFsp", "url": "https://winfsp.dev/rel/",
          "winget": "WinFsp.WinFsp"}
FUSE = {"id": "fuse", "name": "FUSE", "url": "https://rclone.org/commands/rclone_mount/",
        "winget": ""}
# where a program that is not on PATH may be: a Mac app gets only the system's own folders
BINS = ("/usr/local/bin", "~/.local/bin", "~/bin")
PROC, OPEN = Path("/proc"), Path("/var/tmp")
# what a folder answers whose drive crashed: Linux, macFUSE, FUSE-T
DEAD = {errno.ENOTCONN, errno.ENXIO, errno.EIO, errno.ESTALE}


def find_rclone() -> str | None:
    found = shutil.which("rclone")
    if found:
        return found
    if not WINDOWS:
        return shutil.which("rclone", path=os.pathsep.join(map(os.path.expanduser, BINS)))
    # installed with winget while FansCut was running: PATH is only read at the start
    home = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet"
    return next((str(p) for p in sorted(
        home.glob("Packages/Rclone.Rclone_*/*/rclone.exe"), reverse=True)), None)


def has_fuse() -> bool:
    """Whether a program may add a drive here."""
    if WINDOWS:
        roots = {os.environ.get("PROGRAMFILES(X86)", ""), os.environ.get("PROGRAMFILES", "")}
        return any(r and (Path(r) / "WinFsp" / "bin").is_dir() for r in roots)
    return bool(shutil.which("fusermount3") or shutil.which("fusermount")
                or Path("/Library/Filesystems/macfuse.fs").exists()
                or Path("/Library/Application Support/fuse-t").exists())


def _others_may_look() -> bool:
    """Linux: whether a FUSE folder may be shown to other users (Plex has its own)."""
    if sys.platform == "win32":
        return False
    if os.geteuid() == 0:
        return True
    try:
        lines = Path("/etc/fuse.conf").read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    return any(line.strip() == "user_allow_other" for line in lines)


def plex_user() -> int | None:
    """Linux: the id of the user Plex runs as here. None when that can't be seen."""
    for about in PROC.glob("[0-9]*/status"):
        with contextlib.suppress(OSError, ValueError, LookupError):  # it just ended
            lines = dict(line.split(":", 1) for line in about.read_text().splitlines())
            if lines["Name"].strip().startswith("Plex Media Serv"):  # Linux keeps 15 letters
                return int(lines["Uid"].split()[1])
    return None


def open_to_all(folder: Path) -> bool:
    """Whether every user may go through that folder and those above it. On Ubuntu a home
    folder is closed to the others, so Plex can't open a drive in it."""
    try:
        return all(p.stat().st_mode & 0o001 for p in (folder, *folder.parents))
    except OSError:
        return False


class Drive:
    def __init__(self, core: Core):
        self.core = core
        self.renewer = Renewer(core)  # what is on it stays playable
        self.listening: tuple[str, int] | None = None  # when it is not what the settings say
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._stop: threading.Event | None = None  # of the thread that keeps it running

    def chapters(self) -> ChapterDrive:
        """Give the TV mount the same server endpoint as this movie drive."""
        return ChapterDrive(self)

    # -- what is saved ----------------------------------------------------------------
    @property
    def _file(self) -> Path:
        return self.core.cfg.data_dir / "drive.json"

    def saved(self) -> dict[str, Any]:
        """{"on": start it with FansCut, "at": "V:" or a folder, "folder": where Plex on
        another computer sees it}."""
        try:
            found = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            found = {}
        return {"on": False, "at": "", "folder": "",
                **(found if isinstance(found, dict) else {})}

    def save(self, **changes: Any) -> None:
        with self._lock:
            now = {**self.saved(), **changes}
            self._file.parent.mkdir(parents=True, exist_ok=True)
            part = self._file.with_suffix(".part")
            part.write_text(json.dumps(now), encoding="utf-8")
            os.replace(part, self._file)

    # -- what is there ----------------------------------------------------------------
    @staticmethod
    def missing() -> list[dict[str, str]]:
        """The programs it needs that are not installed."""
        out = [] if find_rclone() else [RCLONE]
        if not has_fuse():
            out.append(WINFSP if WINDOWS else FUSE)
        return out

    @staticmethod
    def shut_out() -> bool:
        """Linux: whether Plex runs as another user, who may not open this one's drives."""
        if sys.platform != "linux" or _others_may_look():
            return False
        user = plex_user()
        return user is not None and user != os.geteuid()

    @staticmethod
    def root(at: str) -> str:
        """The folder a player opens: "V:" is "V:\\"."""
        return at + "\\" if at.endswith(":") else at

    def names(self, at: str) -> set[str]:
        """The folders on the drive, empty when it is not there."""
        try:
            return set(os.listdir(self.root(at)))
        except OSError:
            return set()

    def ours(self, at: str) -> bool:
        """Whether that drive shows this FansCut's movies."""
        return bool(at) and bool(self.names(at) & set(self.core.virtual.folders()))

    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def _mount_dir(self) -> Path:
        return self.core.cfg.data_dir / "drive"

    def _free_place(self) -> str:
        if not WINDOWS:
            place = self._mount_dir.resolve()
            self._tidy(str(place))
            if sys.platform == "linux" and _others_may_look() and not open_to_all(place):
                return str(self._open_place(place))
            return str(place)
        for letter in LETTERS:
            if not os.path.exists(f"{letter}:\\"):
                return f"{letter}:"
        raise AppError("Every drive letter is in use")

    def _open_place(self, instead_of: Path) -> Path:
        """A folder of ours that Plex's own user can reach, always the same one."""
        place = OPEN / f"fanscut-{zlib.crc32(str(instead_of).encode()):08x}"
        self._tidy(str(place))  # everyone can write there, so: is it really ours?
        try:
            about = place.lstat()
        except OSError as exc:
            raise AppError(f"The drive can't be in {place}: {exc.strerror}") from None
        if sys.platform != "win32" and (not stat.S_ISDIR(about.st_mode)
                                        or about.st_uid != os.geteuid()):
            raise AppError(f"{place} belongs to someone else, so the drive can't be there")
        return place

    @staticmethod
    def _tidy(at: str) -> None:
        """Linux, macOS: make the folder ready. A drive that crashed leaves one that nobody
        can open, nor put another drive on, until it is taken away."""
        if WINDOWS:
            return
        try:
            os.stat(at)
        except OSError as exc:
            if exc.errno in DEAD:
                away = next(([p, "-uz"] for name in ("fusermount3", "fusermount")
                             if (p := shutil.which(name))), ["/sbin/umount", "-f"])
                with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                    subprocess.run([*away, at], check=False, capture_output=True, timeout=10)
        with contextlib.suppress(OSError):  # then rclone says what is wrong with it
            os.makedirs(at, exist_ok=True)

    # -- on and off -------------------------------------------------------------------
    def start(self) -> str:
        """Turn it on and wait until it shows the movies. Returns the folder to open."""
        with self._lock:
            at = self.saved()["at"]
            if self.ours(at):  # also one that outlived an earlier run of FansCut
                self.save(on=True)
                return self.root(at)
            missing = self.missing()
            if missing:
                raise AppError(f"Install {' and '.join(m['name'] for m in missing)} first")
            if at and WINDOWS and not self.running() and os.path.exists(self.root(at)):
                raise AppError(f"Something else uses {at} now. Free it, or turn the drive "
                               "off here to get another letter")
            self._end()
            at = at or self._free_place()
            stop = self._keep(at)
            until = time.monotonic() + STARTS_IN
            while time.monotonic() < until:
                if self.ours(at):
                    self.save(on=True, at=at)
                    return self.root(at)
                if stop.wait(0.25) or (self._proc is not None and self._proc.poll() is not None):
                    break
            self._end()
            raise AppError(f"The drive did not start: {self._why()}")

    def revive(self) -> None:
        """With FansCut: turn it on again if it was on. Never waits, never fails."""
        self.renewer.start()  # also for a drive that someone else runs, and for links
        saved = self.saved()
        if saved["on"] and saved["at"] and self.core.virtual.folders() and not self.missing():
            threading.Thread(target=self._again, args=(saved["at"],), daemon=True,
                             name="fanscut-drive-start").start()

    def _again(self, at: str) -> None:
        try:
            self.start()
        except AppError as exc:
            log.warning("the drive %s for Plex is not on: %s", at, exc)

    def off(self) -> None:
        with self._lock:
            self._end()
            self.save(on=False, at="")

    def close(self) -> None:
        """With FansCut: stop it, and start it again next time."""
        self.renewer.stop()
        self._end()

    # -- the program ------------------------------------------------------------------
    @property
    def _log(self) -> Path:
        return self.core.cfg.data_dir / "drive.log"

    def _why(self) -> str:
        """rclone's last words."""
        try:
            lines = self._log.read_text(encoding="utf-8", errors="replace").split("\n")
        except OSError:
            lines = []
        said = [line.strip() for line in lines if line.strip()]
        last = said[-1] if said else "rclone said nothing"
        # "2026/12/26 05:00:00 CRITICAL: Fatal error: ..." -> what comes after
        return last.split(": ", 1)[-1][:300]

    def address(self) -> str:
        host, port = self.listening or (self.core.cfg.server.host, self.core.cfg.server.port)
        if host in ("", "0.0.0.0", "::", "localhost"):
            host = "127.0.0.1"  # "localhost" is tried over IPv6 first, which is slower
        return f"http://{f'[{host}]' if ':' in host else host}:{port}/api/virtual/drive/"

    def _command(self, at: str) -> list[str]:
        rclone = find_rclone()
        if not rclone:
            raise AppError("Install rclone first")
        extra = ["--volname", "FansCut"] if WINDOWS else (
            ["--allow-other"] if _others_may_look() else [])
        return [rclone, "mount", ":http:", at, "--http-url", self.address(), *FLAGS, *extra]

    def _environment(self) -> dict[str, str]:
        """The key goes in the environment: a command line can be read by every user."""
        env = dict(os.environ)
        server = self.core.cfg.server
        key = (server.viewer_key or server.api_key) if server.auth == "api_key" else ""
        if key:
            out = io.StringIO()
            csv.writer(out, lineterminator="").writerow(["X-Api-Key", key])
            env["RCLONE_HTTP_HEADERS"] = out.getvalue()
        return env

    def _launch(self, at: str) -> subprocess.Popen[bytes]:
        flags: dict[str, Any] = {"start_new_session": True}
        if sys.platform == "win32":  # no window, and Ctrl+C in FansCut's own is not for it
            flags = {"creationflags": subprocess.CREATE_NO_WINDOW
                     | subprocess.CREATE_NEW_PROCESS_GROUP}
        self._log.parent.mkdir(parents=True, exist_ok=True)
        self._tidy(at)
        with open(self._log, "wb") as out:
            return subprocess.Popen(self._command(at), stdin=subprocess.DEVNULL, stdout=out,
                                    stderr=subprocess.STDOUT, env=self._environment(), **flags)

    def _keep(self, at: str) -> threading.Event:
        """Run it, and again when it ends by itself (after sleep, or a crash)."""
        stop = threading.Event()
        self._stop = stop
        self._proc = self._launch(at)

        def watch(proc: subprocess.Popen[bytes]) -> None:
            pause = PAUSE
            while True:
                began = time.monotonic()
                proc.wait()
                if time.monotonic() - began > 300:
                    pause = PAUSE
                if stop.wait(pause):
                    return
                pause = min(60.0, pause * 2)
                with self._lock:
                    if stop.is_set():
                        return
                    log.warning("the drive %s for Plex stopped (%s); starting it again",
                                at, self._why())
                    try:
                        proc = self._proc = self._launch(at)
                    except (OSError, AppError) as exc:
                        log.warning("the drive %s could not start: %s", at, exc)
                        return

        threading.Thread(target=watch, args=(self._proc,), daemon=True,
                         name="fanscut-drive").start()
        return stop

    def _end(self) -> None:
        with self._lock:
            if self._stop is not None:
                self._stop.set()
            proc, self._proc, self._stop = self._proc, None, None
        if proc is None or proc.poll() is not None:
            return
        if WINDOWS:  # with its children: rclone may be a launcher (Chocolatey, Scoop)
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], check=False,
                           capture_output=True)
        else:
            proc.terminate()  # rclone takes the folder away itself
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()


class ChapterDrive(Drive):
    """A second read-only mount keeps TV episodes out of the movie scanner."""

    def __init__(self, movies: Drive):
        super().__init__(movies.core)
        self.movies = movies
        self.publish_lock = threading.Lock()

    @property
    def _file(self) -> Path:
        return store(self.core.cfg) / "mount" / "drive.json"

    @property
    def _log(self) -> Path:
        return self._file.with_suffix(".log")

    @property
    def _mount_dir(self) -> Path:
        return store(self.core.cfg) / "drive"

    def address(self) -> str:
        self.listening = self.movies.listening
        return super().address().removesuffix("virtual/drive/") + "chapter-files/"

    def available(self) -> list[str]:
        return sorted(p.stem for p in (store(self.core.cfg) / "active").glob("*.json")
                      if IDENTIFIER.fullmatch(p.stem))

    def ours(self, at: str) -> bool:
        return self.running() and bool(at) and bool(self.names(at) & set(self.available()))

    def revive(self) -> None:
        saved = self.saved()
        if saved["on"] and saved["at"] and self.available() and not self.missing():
            threading.Thread(target=self._again, args=(saved["at"],), daemon=True,
                             name="fanscut-chapter-drive").start()

    def problem(self) -> str:
        missing = self.missing()
        if missing:
            return "Missing " + " and ".join(m["name"] for m in missing)
        if self.shut_out():
            return "Plex cannot read this virtual drive"
        return ""

    def overview(self) -> dict[str, Any]:
        cfg, plex = self.core.cfg, self.core.in_plex
        shows = []
        for path in sorted(store(cfg).glob("*.json")):
            show = recipe(cfg, path.stem)
            choices = plan(cfg, show, self.problem())
            shows.append({"id": show.id, "title": show.title,
                          "volumes": [c.view() for c in choices],
                          "published": (store(cfg) / "published" / path.name).is_file()})
        return {"shows": shows, "drive": self.running(),
                "plex": plex.set_up() and plex.here()}
