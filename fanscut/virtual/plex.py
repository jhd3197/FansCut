"""Add to Plex: a virtual movie in the user's own Plex, with one button.

The steps are the ones a person would do: turn on the drive (drive.py), add a library of
type Other Videos for it, scan, and give the movie its cover. Every step looks first, so
running it again brings Plex up to date and never makes a second library: one that is there
already gets the drive's folder too, also when the drive has another letter now."""

from __future__ import annotations

import contextlib
import ipaddress
import math
import re
import socket
import sys
import threading
import time
from base64 import b64encode
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from marcarr.common.clients import PlexClient
from marcarr.common.errors import AppError, ClientError

from ..categories.shelves import send_poster
from ..library.paths import tail
from .drive import WINDOWS, ChapterDrive, Drive
from .service import KIND as PREPARE
from .service import POINTS

if TYPE_CHECKING:
    from marcarr.common.jobs import JobContext

    from ..core import Core

KIND = "virtual_plex"
ITEM = "virtual"  # its kind in the plex_items table
ORDER = ("running", "queued", "failed", "done")  # of the jobs, in asked()
LIBRARY = "FansCut movies"
# (agent, scanner, language) of an "Other Videos" library, newest first: Plex renamed them
# over the years and refuses the names it no longer has
MAKERS = (("tv.plex.agents.none", "Plex Video Files", "xn"),
          ("com.plexapp.agents.none", "Plex Video Files", "xn"),
          ("com.plexapp.agents.none", "Plex Video Files Scanner", "xn"))
# settings that make Plex read every film from start to end
READS_ALL = ("enableBIFGeneration", "enableCreditsMarkerGeneration",
             "enableIntroMarkerGeneration", "enableAdMarkerGeneration",
             "enableVoiceActivityGeneration", "enableLoudnessAnalysis")
FOUND_IN = 150.0  # seconds Plex gets to find the movie
ASK_AGAIN = 30.0  # ...and how often it is asked to scan meanwhile


def same_folder(a: str, b: str) -> bool:
    return a.rstrip("\\/").casefold() == b.rstrip("\\/").casefold()


def folders(section: dict[str, Any]) -> list[str]:
    """The folders of a Plex library."""
    return [str(at.get("path", "")) for at in section.get("Location") or []]


def with_folder(found: list[dict[str, Any]], root: str) -> dict[str, Any] | None:
    return next((s for s in found if any(same_folder(at, root) for at in folders(s))), None)


def below(root: str, folder: str) -> bool:
    """Whether `folder` is `root` or somewhere in it."""
    top, at = (re.sub(r"[\\/]+", "/", p).rstrip("/").casefold() for p in (root, folder))
    return at == top or at.startswith(f"{top}/")


def inside(root: str, *names: str) -> str:
    """A path below `root`, written the way the computer that has it writes paths."""
    sep = "\\" if "\\" in root or re.match(r"^[A-Za-z]:", root) else "/"
    return sep.join([root.rstrip("\\/"), *names])


def is_here(url: str) -> bool:
    """Whether that address is this computer (a container is a computer of its own)."""
    if Path("/.dockerenv").exists():
        return False
    host = urlsplit(url).hostname or ""
    if host == "localhost":
        return True
    try:
        found = {str(info[4][0]) for info in socket.getaddrinfo(host, None)}
    except (OSError, UnicodeError):
        return False
    for ip in found:
        if ipaddress.ip_address(ip.split("%")[0]).is_loopback:
            return True
        kind = socket.AF_INET6 if ":" in ip else socket.AF_INET
        with socket.socket(kind, socket.SOCK_DGRAM) as s:
            try:
                s.bind((ip, 0))  # only works with an address of this computer
                return True
            except OSError:
                continue
    return False


class InPlex:
    def __init__(self, core: Core):
        self.core = core
        self.drive = Drive(core)
        self.chapter_drive = ChapterDrive(core)
        self._here: tuple[str, bool] = ("", False)
        self._adding = threading.Lock()

    # -- what the page shows ----------------------------------------------------------
    @property
    def client(self) -> PlexClient:
        client = self.core.library.plex()
        assert client is not None
        return client

    _plex = client

    def set_up(self) -> bool:
        return bool(self.core.cfg.library.plex.url and self.core.cfg.library.plex.token)

    def here(self) -> bool:
        """Whether Plex runs on this computer, so FansCut's own drive is there for it."""
        url = self.core.cfg.library.plex.url
        if self._here[0] != url:
            self._here = (url, is_here(url))
        return self._here[1]

    def status(self) -> dict[str, Any]:
        """What Add to Plex needs, the same for every movie."""
        saved = self.drive.saved()
        here = self.set_up() and self.here()
        missing = self.drive.missing() if here else []
        shut_out = here and self.drive.shut_out()
        return {"set_up": self.set_up(), "here": here, "windows": WINDOWS, "missing": missing,
                "shut_out": shut_out,
                "ready": self.set_up() and not missing and not shut_out
                and bool(here or saved["folder"]),
                "drive": {"on": bool(saved["on"]), "at": saved["at"],
                          "running": self.drive.running()},
                "folder": saved["folder"]}

    def _item(self, vid: str) -> dict[str, Any] | None:
        return next((i for i in self.core.plex_items(ITEM) if i["ref"] == vid), None)

    def view(self, vid: str) -> dict[str, Any]:
        row = self.core.virtual._row(vid)
        job = next((j for j in self.core.jobs.list(limit=200)
                    if j["kind"] == KIND and j["payload"].get("virtual_id") == vid), None)
        item = self._item(vid)
        return {**self.status(),
                "added": {k: item["detail"].get(k) for k in ("url", "library", "notes")}
                if item else None,
                "old": item is not None and item["detail"].get("version") != self._version(row),
                "job": {k: job[k] for k in ("id", "status", "progress", "message")}
                if job else None}

    def asked(self) -> list[dict[str, Any]]:
        """The movies that Plex was to get, the one FansCut is at first, and how that went.
        While one waits for being prepared, that is how far it is."""
        newest: dict[str, dict[str, Any]] = {}
        for j in self.core.jobs.list(limit=200):
            if j["kind"] == KIND:
                newest.setdefault(str(j["payload"].get("virtual_id")), j)
        titles = {r["id"]: r["title"] for r in self.core.db.query("SELECT id, title FROM virtuals")}
        out = []
        for vid, job in reversed(newest.items()):
            if vid not in titles or job["status"] not in ORDER:
                continue
            if job["status"] == "failed" and self._item(vid):
                continue  # Plex has it, only not the newest version: its page says so
            if job["status"] == "queued":
                before = [self.core.virtual._job(vid, kind) for kind in (PREPARE, POINTS)]
                job = next((j for j in before if j and j["status"] == "running"), job)
            out.append({"id": vid, "title": titles[vid],
                        **{k: job[k] for k in ("status", "progress", "message")}})
        return sorted(out, key=lambda m: ORDER.index(m["status"]))

    def _version(self, row: dict[str, Any]) -> str:
        """Changes when Plex has something new to show: other films, another cover."""
        cover = self.core.virtual._cover_name(row["title"], row["doc"])
        return f"{row['built'].get('signature', '')} {cover}"

    # -- asking for it ----------------------------------------------------------------
    def submit(self, vid: str, folder: str = "") -> dict[str, Any]:
        """Queue it. It waits its turn after the job that prepares the movie."""
        row = self.core.virtual._row(vid)
        self._check(folder)
        if not self.core.virtual.coming(vid):
            self.core.virtual.mend(vid)  # a ready-made one that still needs copies
        return self.core.worker.submit(KIND, f"Add {row['title']} to Plex", {"virtual_id": vid},
                                       lane="heavy" if self.core.virtual.copying(vid) else None)

    def submit_ready(self, folder: str = "") -> dict[str, Any]:
        """Make every ready-made movie that the library has all of, and queue each for Plex.
        One that needs no copies goes first: converting the others can take hours."""
        self._check(folder)
        added, failed = [], []
        with self._adding:  # pressed twice: the second time they are made already
            todo = [r for r in self.core.virtual.ready_made()
                    if not r["joined"] and r["have"] == r["count"]]
            for r in sorted(todo, key=lambda r: (r["copies"] or {"size": 0})["size"]
                            if r["checked"] else math.inf):
                try:
                    vid = self.core.virtual.create_from_cut(None, ready=r["id"])["id"]
                    self.submit(vid)
                except AppError as exc:  # the others can still be added
                    failed.append({"title": r["title"], "why": str(exc)})
                else:
                    added.append({"id": vid, "title": r["title"]})
        return {"added": added, "failed": failed}

    def _check(self, folder: str) -> None:
        """Keeps the folder of a drive elsewhere, and says what Add to Plex still needs."""
        if folder.strip():
            self.drive.save(folder=folder.strip())
        now = self.status()
        if not now["set_up"]:
            raise AppError("Plex is not set up: add it in Settings")
        if now["missing"]:
            names = " and ".join(m["name"] for m in now["missing"])
            raise AppError(f"Install {names} first")
        if now["shut_out"]:
            raise AppError("Plex has a user of its own, who can't open the drive yet: add the "
                           "line user_allow_other to /etc/fuse.conf")
        if not now["ready"]:
            raise AppError("Say which folder the drive is on the computer that runs Plex")

    def changed(self, vid: str) -> None:
        """After a movie was prepared again: Plex should see the new version."""
        if self._item(vid) and self.status()["ready"]:
            self.submit(vid)

    def files(self) -> set[str]:
        """tail() of every file on the drive, so FansCut does not take them for films."""
        return {tail(f"{n}/{n}.mkv") for n in self.core.virtual.folders()}

    def forget(self, vid: str) -> None:
        """After a movie was deleted: Plex drops it at its next scan."""
        item = self._item(vid)
        if item is None:
            return
        self.core.db.execute("DELETE FROM plex_items WHERE kind = ? AND ref = ?", (ITEM, vid))
        section = item["detail"].get("section")
        if section and self.set_up():
            with contextlib.suppress(ClientError):  # Plex is off: it finds out later
                self.scan(section)

    # -- the job ----------------------------------------------------------------------
    def add(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        vid = payload["virtual_id"]
        if self.core.virtual.coming(vid):  # a ready-made one is prepared in two steps
            self.submit(vid)  # behind the one that is waiting or on
            return {"message": "Waits until the movie is prepared"}
        row = self.core.virtual._row(vid)
        if not row["built"].get("parts"):
            raise AppError(f"{row['title']} can't play yet. Its page says why.")
        name = self.core.virtual.name(row)
        self.core.virtual.open(name)  # says which file is gone or changed; Plex would not
        ctx.phase(1, 4, "Turning on the drive")
        root = self._root(name, ctx)
        ctx.phase(2, 4, "Finding the Plex library")
        before = {i["ref"] for i in self.core.plex_items(ITEM) if i["ref"] != vid
                  and not same_folder(i["detail"].get("root") or root, root)}
        section, notes = self.library(root)
        ctx.phase(3, 4, "Plex is looking at the movie")
        item = self._find(section, root, name, ctx)
        ctx.phase(4, 4, "Sending the cover")
        self._cover(vid, item)
        self.core._remember_plex(ITEM, vid, item, row["title"], {
            "section": section["key"], "library": section["title"], "notes": notes,
            "root": root, "url": self.core._plex_web(item), "version": self._version(row)})
        for other in before:  # the drive moved: Plex has the other movies as new ones too
            with contextlib.suppress(AppError):  # deleted meanwhile
                self.submit(other)
        return {"message": f"{row['title']} is in Plex, in {section['title']}"}

    def _root(self, name: str, ctx: JobContext) -> str:
        """The folder with the movies, as Plex opens it."""
        if not self.here():
            return str(self.drive.saved()["folder"])
        root = self.drive.start()
        until = time.monotonic() + 30
        while name not in self.drive.names(self.drive.saved()["at"]):  # it keeps a list
            ctx.check()
            if time.monotonic() > until:
                raise AppError(f"{name} does not show up on the drive {root}")
            time.sleep(0.5)
        return root

    def sections(self, kind: str = "movie") -> list[dict[str, Any]]:
        """The libraries for films, or for shows ("show")."""
        found: list[dict[str, Any]] = (self._plex.request("GET", "/library/sections").get(
            "MediaContainer") or {}).get("Directory") or []
        return [{**s, "key": str(s["key"])} for s in found if s.get("type") == kind]

    def library(self, root: str, tidy: bool = True) -> tuple[dict[str, Any], list[str]]:
        """(the library for that folder, what the user should know about it). With `tidy`,
        FansCut's library loses the folders the drive had before and has no more."""
        found = self.sections()
        section = with_folder(found, root) or self._joined(found, root, tidy)
        if section:
            on = [s for s in self._settings(section["key"]) if s in READS_ALL]
            return section, [f"In Plex, turn off video previews, credits detection and loudness "
                             f"analysis for {section['title']}. Each reads every film from "
                             "start to end."
                             ] if on else []
        # as on this server first: a library of the same kind that the user made
        own = [(str(s["agent"]), str(s["scanner"]), str(s.get("language") or "xn"))
               for s in found if str(s.get("agent", "")).endswith(".agents.none")
               and s.get("scanner")]
        said = ""
        for agent, scanner, language in dict.fromkeys([*own, *MAKERS]):
            try:
                self._plex.request("POST", "/library/sections", expect="none", params={
                    "name": LIBRARY, "type": "movie", "agent": agent, "scanner": scanner,
                    "language": language, "location": root, "prefs[enableBIFGeneration]": 0})
            except ClientError as exc:
                said = str(exc)
                if getattr(exc, "status", None) in (401, 403):
                    raise
            section = with_folder(self.sections(), root)
            if section:
                self._quiet(section)
                return section, []
        if self.sees(root) is False:
            raise AppError(self._blind(root))
        raise AppError(f"Plex did not take a new library for {root} ({said}). Add it in Plex: "
                       "type Other Videos, that folder. Then choose Add to Plex again")

    def _joined(self, found: list[dict[str, Any]], root: str,
                tidy: bool) -> dict[str, Any] | None:
        """FansCut's library with this folder added: the drive has another letter than last
        time, or another FansCut made the library. None = there is none, or Plex refused."""
        was = [i["detail"]["root"] for i in self.core.plex_items(ITEM) if i["detail"].get("root")]
        cuts = [i["detail"].get("folder", "") for i in self.core.plex_items("cut")]
        section = next((s for at in [*was, *cuts] if (s := with_folder(found, at))), None) or next(
            (s for s in found if s.get("title") == LIBRARY
             and str(s.get("agent", "")).endswith(".agents.none")), None)
        if section is None:
            return None
        # its own old folder goes, unless something is there again; another FansCut's stays
        gone = [at for at in dict.fromkeys(was) if self.sees(at) is False] if tidy else []
        keep = [at for at in folders(section) if not any(same_folder(at, g) for g in gone)]
        with contextlib.suppress(ClientError):
            self._plex.request("PUT", f"/library/sections/{section['key']}", expect="none",
                               params={"agent": section.get("agent", ""),
                                       "location": [*keep, root]})  # all it has from now on
        return with_folder(self.sections(), root)

    def leave(self, key: str, folder: str) -> None:
        """Takes a folder out of a library again. Its last one stays: a library needs one."""
        with contextlib.suppress(ClientError):
            section = next((s for s in self.sections() if s["key"] == key), {})
            keep = [at for at in folders(section) if not same_folder(at, folder)]
            if keep and len(keep) < len(folders(section)):
                self._plex.request("PUT", f"/library/sections/{key}", expect="none",
                                   params={"agent": section.get("agent", ""), "location": keep})

    def _settings(self, section: str) -> dict[str, Any]:
        """A library's settings that are on."""
        try:
            found = (self._plex.request("GET", f"/library/sections/{section}/prefs").get(
                "MediaContainer") or {}).get("Setting") or []
        except ClientError:
            return {}
        return {str(s.get("id")): s.get("value") for s in found
                if str(s.get("value", "")).lower() not in ("", "0", "false", "none", "never")}

    def _quiet(self, section: dict[str, Any]) -> None:
        on = self._settings(section["key"])
        for name in (n for n in READS_ALL if n in on):
            with contextlib.suppress(ClientError):  # not a switch of one library here
                self._plex.request("PUT", f"/library/sections/{section['key']}", expect="none",
                                   params={"agent": section.get("agent", ""),
                                           f"prefs[{name}]": 0})

    def _find(self, section: dict[str, Any], root: str, name: str, ctx: JobContext) -> str:
        """Its item in Plex, once Plex has scanned it."""
        item = self.find(section, inside(root, name), tail(f"{name}/{name}.mkv"), ctx)
        if item is None:
            raise AppError(self._blind(root) if self.sees(root) is False else
                           f"Plex has not found {name} yet. It may still be scanning: "
                           "choose Add to Plex again in a minute")
        return item

    def scan(self, section: str, folder: str = "") -> None:
        """Has Plex look for new files, in one folder or the whole library. It takes only GET for
        this: marcarr's refresh_section() sends PUT, and Plex 1.43 answers that with a 404."""
        self._plex.request("GET", f"/library/sections/{section}/refresh",
                           params={"path": folder} if folder else None, expect="none")

    def find(self, section: dict[str, Any], folder: str, want: str,
             ctx: JobContext) -> str | None:
        """Has Plex scan that folder and waits for the file (by its tail()): its item."""
        until, scan = time.monotonic() + FOUND_IN, 0.0
        while True:
            now = time.monotonic()
            if now >= scan:
                self.scan(section["key"], folder)
                scan = now + ASK_AGAIN
            if item := self.listed(section["key"], want):
                return item
            if now > until:
                return None
            ctx.check()
            time.sleep(2)

    def listed(self, section: str, want: str) -> str | None:
        """The item of that file (by its tail()) in a library, as Plex has it now."""
        return next((str(m["ratingKey"]) for m in self._plex.movies(section)
                     for media in m.get("Media") or [] for p in media.get("Part") or []
                     if tail(str(p.get("file", ""))) == want), None)

    def call(self, section: str, item: str, path: str, want: dict[str, str],
             gave: dict[str, str]) -> dict[str, str]:
        """Gives a film in Plex its title and the line about it (`summary`). Plex has only the
        name of the file. What somebody wrote there stays: `gave` is what this wrote before.
        Answers what is from here now."""
        now = self._plex.metadata(item)
        parts = [p for m in now.get("Media") or [] for p in m.get("Part") or []]
        if (str(now.get("ratingKey")) != str(item)
                or str(now.get("librarySectionID", section)) != str(section)
                or len(parts) != 1
                or str(parts[0].get("file") or "").replace("\\", "/") != path.replace("\\", "/")):
            raise AppError("Plex did not return this cut's file. Check the library and try again")
        locked = {f.get("name") for f in now.get("Field") or [] if f.get("locked")}
        ours = {k: v for k, v in gave.items() if now.get(k) == v}
        new: dict[str, str] = {}

        def change(key: str, value: str, *defaults: str) -> None:
            current = str(now.get(key) or "")
            untouched = key not in locked and key not in gave and current in ("", *defaults)
            if value and value != current and (key in ours or untouched):
                new[key] = value

        def sort_title(title: str) -> str:
            return re.sub(r"^(the|an?)\s+", "", title, flags=re.I)

        change("title", want["title"], Path(path.replace("\\", "/")).stem)
        change("summary", want["summary"])
        if "title" in new:
            title = str(now.get("title") or "")
            change("titleSort", sort_title(new["title"]), title, sort_title(title))
        if new:
            fields = {f"{k}.{at}": x for k, v in new.items()
                      for at, x in (("value", v), ("locked", 1))}
            self._plex.request("PUT", f"/library/sections/{section}/all", expect="none",
                               params={"type": 1, "id": item, **fields})
        return {**ours, **new}

    def sees(self, root: str) -> bool | None:
        """Whether Plex can open that folder and something is in it (None: it does not say).
        Files count too: a film's own folder has no folders in it."""
        coded = b64encode(root.encode()).decode()
        if "/" in coded:
            return None
        try:
            found = self._plex.request("GET", f"/services/browse/{coded}",
                                       params={"includeFiles": 1}).get("MediaContainer") or {}
        except ClientError:
            return False
        return bool(found.get("Path") or found.get("File") or found.get("size"))

    def _blind(self, root: str) -> str:
        if not self.here():
            return f"Plex can't open {root}. Check that the drive is on, on the computer with Plex"
        if WINDOWS:
            return (f"Plex can't open {root}. A drive is only there for the Windows user who "
                    "started it: run FansCut and Plex as the same user, neither as administrator")
        if sys.platform == "darwin":
            return (f"Plex can't open {root}. It may need Full Disk Access: turn that on for Plex "
                    "Media Server under Privacy & Security in System Settings, and try again")
        return (f"Plex can't open {root}. Plex has a user of its own: check that /etc/fuse.conf "
                "has the line user_allow_other, turn the drive off here and try again. If Plex "
                "runs in a container, that needs the folder too")

    def _cover(self, vid: str, item: str) -> None:
        picture = self.core.virtual.cover(vid)
        if picture is None:
            return
        with contextlib.suppress(ClientError, OSError):  # then Plex shows a frame of it
            send_poster(self._plex, item, picture.read_bytes())

