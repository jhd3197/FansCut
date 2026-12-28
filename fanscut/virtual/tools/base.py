"""What a tool for better pictures is.

A better copy goes through steps, in the order of STEPS; each is done by a `Way` of a tool.
A tool is one file in this folder with two functions, and nothing else knows how it works:

    find(cfg, folder)   the tool, if it is on this computer, with the ways it offers
    offer()             where to get it, None = it is of no use on this computer

Most ways draw: `pen()` turns a folder of pictures into another one. The last step works on the
finished pictures as they pass by: `passing()` is a program that reads and writes them.
"""

from __future__ import annotations

import contextlib
import re
import subprocess
import sys
import tempfile
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Literal, Protocol

from marcarr.common.errors import JobCancelled

from ... import procs
from ..errors import CopyError

StepId = Literal["clean", "sharper", "hdr"]
Kind = Literal["png", "jpg"]
# On Windows a program that draws goes first and ffmpeg last: it waits for the graphics card
# most of the time, and gets three times slower when others keep the processor from it.
FIRST_IN_LINE = IN_LINE = LAST_IN_LINE = 0
if sys.platform == "win32":
    FIRST_IN_LINE = subprocess.ABOVE_NORMAL_PRIORITY_CLASS
    LAST_IN_LINE = subprocess.BELOW_NORMAL_PRIORITY_CLASS


@dataclass(frozen=True)
class Step:
    id: StepId
    name: str
    about: str


STEPS = (
    Step("clean", "Clean up", "Takes away noise and the blocks and smudges of small files, "
                              "before anything else is drawn."),
    Step("sharper", "Sharper", "Draws the picture again, larger and with clear edges."),
    Step("hdr", "HDR colours", "Brighter lights and deeper colours, for a TV or screen that "
                               "shows HDR."),
)


@dataclass(frozen=True)
class Way:
    """One thing a tool can do for a step: a model, or a strength."""

    id: str
    step: StepId
    name: str
    about: str
    tool: Tool
    stamp: tuple[Any, ...]  # another one draws other pictures under the same name
    scales: tuple[int, ...] = (1,)  # how many times larger it can draw
    fast: bool = True  # about as long as the film, or less
    usual: bool = False  # what the step starts with; else the first one


class Pen(Protocol):
    """A tool at work, for all pictures of one film."""

    def draw(self, before: Path, after: Path, kind: Kind, stop: threading.Event | None) -> str:
        """Draw each picture of one folder (PNG) into the other, under the same name. What the
        program had to say, for when some did not come out."""

    def close(self) -> None:
        """End what it runs."""


class Tool(Protocol):
    @property
    def ways(self) -> Sequence[Way]:
        """What it can do here."""

    def pen(self, way: Way, scale: int, work: Path) -> Pen:
        """Get ready to draw in one way, so many times larger. `work` is for its own files."""

    def passing(self, way: Way, size: tuple[int, int]) -> list[str]:
        """A program that reads the pictures as `gbrp` and writes them as `x2bgr10le`."""


@dataclass(frozen=True)
class Offer:
    """Where a tool comes from. With `file`, FansCut can get it by itself: that very file, and
    no other."""

    id: str
    name: str
    about: str
    steps: tuple[StepId, ...]
    home: str
    terms: str  # whose it is
    file: str = ""
    size: int = 0
    sha256: str = ""
    why: str = ""  # it can't be used here yet


class Program:
    """A program that is read from or written to while others run, with its last words kept."""

    def __init__(self, cmd: list[str], work: Path, turn: int = LAST_IN_LINE, **pipes: Any):
        self._errors: IO[bytes] = tempfile.TemporaryFile(dir=work)  # noqa: SIM115 - see close
        try:
            self._run = procs.start(cmd, stderr=self._errors, creationflags=turn, **{
                "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, **pipes})
        except OSError as exc:
            self._errors.close()
            raise CopyError(f"{Path(cmd[0]).name} can't be started: {exc.strerror}") from exc
        self.name, self.p = Path(cmd[0]).name, self._run.proc

    def said(self) -> str:
        self._errors.seek(0)
        lines = self._errors.read().decode("utf-8", "replace").splitlines()
        # some count "12.50%" on their way
        return " | ".join(x for x in lines if x.strip() and not re.match(r"^[\d.,]+%$", x))[-300:]

    def done(self, stop: threading.Event | None = None) -> None:
        """Wait for its end; raise with its own words when it failed."""
        while True:
            try:
                code = self.p.wait(0.2 if stop else None)
                break
            except subprocess.TimeoutExpired:
                if stop is not None and stop.is_set():
                    raise JobCancelled("cancelled") from None
        if code:
            raise CopyError(f"{self.name} stopped with {code}: {self.said() or 'no reason given'}")

    def close(self) -> None:
        for s in (self.p.stdin, self.p.stdout):
            if s:
                with contextlib.suppress(OSError):
                    s.close()
        if self.p.poll() is None:
            self._run.stop()
        self.p.wait()
        self._run.close()
        self._errors.close()

    def __enter__(self) -> Program:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
