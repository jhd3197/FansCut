"""Movies with a replaced film, prepared again before anyone plays them.

Radarr and Sonarr swap a file for a better one whenever they find it. A movie is prepared
from the bytes of the old file, so it can't play until it is prepared again. FansCut looks
for that every few minutes; a player that comes first is told to try again."""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import AppError

from .episodes import ident
from .service import SAME_LENGTH, _hash, _stats

if TYPE_CHECKING:
    from ..core import Core

log = logging.getLogger("fanscut.virtual")

FIRST = 120.0  # seconds after FansCut started: files are replaced while it is off, too
EVERY = 600.0
RETRY = 60.0  # seconds a film that is gone stays gone, however often a player asks


class Renewer:
    def __init__(self, core: Core):
        self.core = core
        self._asked: dict[str, str] = {}  # movie -> the files it was last prepared again for
        self._listed: dict[str, float] = {}  # movie -> when the library was listed for it
        self._lock = threading.Lock()  # players open several requests at once
        self._stop: threading.Event | None = None

    # -- with FansCut -----------------------------------------------------------------
    def start(self) -> None:
        self.stop()
        self._stop = stop = threading.Event()

        def rounds() -> None:
            pause = FIRST
            while not stop.wait(pause):
                pause = EVERY
                try:
                    self.look()
                except Exception:  # noqa: BLE001 - the next round may work
                    log.exception("looking for replaced films failed")

        threading.Thread(target=rounds, daemon=True, name="fanscut-renew").start()

    def stop(self) -> None:
        if self._stop is not None:
            self._stop.set()

    # -- what was replaced ------------------------------------------------------------
    def look(self) -> list[str]:
        """Prepare every movie again that has a replaced file. Returns their ids. A disk is
        only asked when the library has another file than the one that plays: it may sleep."""
        out = []
        for row in self.core.db.query("SELECT id, title, doc, built FROM virtuals"):
            doc, built = json.loads(row["doc"]), json.loads(row["built"])
            if not built.get("parts"):
                continue
            try:
                found, _ = self.core.virtual._files(doc)
                if self._differs(doc, built, found) and self._again(row, doc, built, found):
                    out.append(str(row["id"]))
            except (AppError, OSError) as exc:  # the others may still need it
                log.warning("%s could not be looked at: %s", row["title"], exc)
        return out

    def asked(self, folder: str) -> bool:
        """A player wants the movie in this folder, which can't be opened. True = one of its
        films has another file now, and it is being prepared again. A show is seen to by the
        service itself."""
        row = next((r for r in self.core.db.query("SELECT id, title, doc, built FROM virtuals")
                    if self.core.virtual.name(r) == folder), None)
        doc, built = (json.loads(row["doc"]), json.loads(row["built"])) if row else ({}, {})
        if row is None or doc.get("series") or not built.get("parts"):
            return False
        with self._lock:
            if self._again(row, doc, built, self.core.virtual._files(doc)[0]):
                return True
            now = time.monotonic()
            if now - self._listed.get(row["id"], -RETRY) < RETRY:
                return False
            self._listed[row["id"]] = now
            self.core.library.refresh()  # the new file may have another name
            return self._again(row, doc, built, self.core.virtual._files(doc)[0])

    @staticmethod
    def _differs(doc: dict[str, Any], built: dict[str, Any], found: list[Any]) -> bool:
        """Whether the library has a file of a film that it didn't have when the movie was
        prepared."""
        using = {u["key"]: u for u in built.get("films", [])}
        for f, m in zip(doc["films"], found, strict=True):
            u = using.get(ident(f))
            if u and m is not None and m.file and m.file != u["path"] \
                    and Path(m.file).name not in {c["name"] for c in u.get("copies", [])}:
                return True
        return False

    def _again(self, row: Any, doc: dict[str, Any], built: dict[str, Any],
               found: list[Any]) -> bool:
        """Prepare it again if a file that plays is gone or another one, and every film has
        one. Once for each change; True while that is going on."""
        played = [*built["parts"], *(m for p in built["parts"] for m in p.get("made", []))]
        now = _stats([p["path"] for p in played])
        gone = {p["path"] for p, s in zip(played, now, strict=True) if s != (p["size"], p["mtime"])}
        files = [m.file if m is not None and m.file else "" for m in found]
        there = _stats(files) if gone else []
        if not gone or any(isinstance(s, OSError) for s in there) \
                or self._by_hand(doc, built, files, gone):
            return False
        vid = str(row["id"])
        version = _hash([files, there, [None if isinstance(s, OSError) else s for s in now]])
        if self._asked.get(vid) == version:
            return self.core.virtual.coming(vid)
        self._asked[vid] = version
        log.info("%s has a replaced file and is prepared again", row["title"])
        self.core.virtual.submit(vid)
        return True

    def _by_hand(self, doc: dict[str, Any], built: dict[str, Any], files: list[str],
                 gone: set[str]) -> bool:
        """Whether a film's start or end was picked in a file of another length: it would be
        cut in the wrong place, so that is for the user. An episode knows its length."""
        using = {u["key"]: u for u in built.get("films", [])}
        for f, file in zip(doc["films"], files, strict=True):
            u = using.get(ident(f), {})
            if f.get("episode") or (f.get("credits") is None and not f.get("start")) \
                    or not gone & {u.get("path"), u.get("sharp")}:
                continue
            length, was = self.core.virtual.length(file), u.get("duration")
            if not length or not was or abs(length - was) > SAME_LENGTH:
                return True
        return False
