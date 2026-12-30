"""Is there a newer FansCut? GitHub is asked once a day at most, and told nothing."""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import requests

from . import __version__

REPO = "jhd3197/FansCut"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DAY = 86400.0
RETRY = 3600.0  # after GitHub did not answer
_VERSION = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(\.dev\d+)?")


def order(version: str) -> tuple[int, int, int, int] | None:
    """Something to compare versions by: 0.1.9 < 0.1.10.dev0 < 0.1.10. None if it isn't one."""
    m = _VERSION.fullmatch(version.strip())
    return (int(m[1]), int(m[2]), int(m[3]), 0 if m[4] else 1) if m else None


class Updates:
    def __init__(self, session: requests.Session, on: Callable[[], bool],
                 clock: Callable[[], float] = time.monotonic):
        self.session, self._on, self._clock = session, on, clock
        self._lock = threading.Lock()
        self._latest = ""
        self._error = ""
        self._next = float("-inf")

    def look(self, now: bool = False) -> dict[str, Any]:
        """The newest release next to this one. `now` asks GitHub even if it was asked today, and
        even with the daily look turned off."""
        with self._lock:
            if now or (self._on() and self._clock() >= self._next):
                self._ask()
            latest, error = self._latest, self._error
        mine, theirs = order(__version__), order(latest)
        return {"version": __version__, "latest": latest, "error": error,
                "newer": bool(mine and theirs and theirs > mine),
                "url": f"https://github.com/{REPO}/releases/tag/v{latest}" if latest else "",
                "docker": Path("/.dockerenv").exists()}

    def _ask(self) -> None:
        try:
            r = self.session.get(LATEST, timeout=8, headers={"User-Agent": "FansCut"})
            r.raise_for_status()
            tag = str(r.json()["tag_name"])
            if not order(tag):
                raise ValueError(tag)
        except (requests.RequestException, ValueError, KeyError, TypeError):
            self._error = "GitHub didn't answer. Try again later."
            self._next = self._clock() + RETRY
            return
        self._latest, self._error = tag.removeprefix("v"), ""
        self._next = self._clock() + DAY
