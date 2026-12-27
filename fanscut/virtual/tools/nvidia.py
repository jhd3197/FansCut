"""NVIDIA's video effects: clean up, sharper and HDR colours, on RTX cards. They look at each
picture for a moment only, so they are many times faster than the film plays.

They come as a Python package that belongs to NVIDIA. FansCut doesn't contain it: it is put into
the folder for tools, and nvidia_worker.py uses it from there."""

from __future__ import annotations

import functools
import json
import platform
import queue
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from importlib.machinery import EXTENSION_SUFFIXES
from pathlib import Path

from marcarr.common.errors import JobCancelled

from ... import procs
from ...config import SharpenCfg
from ..copies import CopyError
from .base import IN_LINE, Kind, Offer, Program, Way

WORKER = Path(__file__).with_name("nvidia_worker.py")
VERSION = "0.2.1.0"
DRIVER = (570, 65)  # the oldest that has what the effects need
FILES = "https://pypi.nvidia.com/nvidia-vfx/"
# (end of the file's name, its size, its sha256) for each Python; the last one fits newer ones too
WHEELS = {
    (3, 11): ("cp311-cp311-win_amd64", 436_609_157,
              "d3102e859dd21b164f5d82a3daba75ac702e5b1819d7a7aa6b4410b4075f1579"),
    (3, 12): ("cp312-abi3-win_amd64", 436_607_092,
              "2170cb0ae71e6bfe8524b7945dd21c6a81dbb3cb9292daa803cda2cb38b2f69d"),
}
SCALES = (2, 3, 4)
# id -> step, name, about, what the effect calls it (for HDR: how bright it may get, in nits)
WAYS = {
    "nvidia-clean-light": ("clean", "Light", "Keeps the most texture", "DENOISE_LOW"),
    "nvidia-clean": ("clean", "Normal", "Blocks and noise go", "DENOISE_HIGH"),
    "nvidia-clean-strong": ("clean", "Strong", "Very smooth, for bad files", "DENOISE_ULTRA"),
    "nvidia-sharp": ("sharper", "Real people, fast", "Natural, a little sharper", "ULTRA"),
    "nvidia-crisp": ("sharper", "Real people, crisp", "Hard edges, fast", "STREAMING_ULTRA"),
    "nvidia-hdr": ("hdr", "Natural", "For most TVs", "600"),
    "nvidia-hdr-bright": ("hdr", "Bright", "For TVs that get very bright", "1000"),
}


@dataclass(frozen=True)
class Nvidia:
    folder: str  # the one with nvvfx in it
    ways: list[Way] = field(default_factory=list, hash=False, compare=False)

    def _cmd(self, what: str, *more: object) -> list[str]:
        return [sys.executable, "-I", str(WORKER), what, self.folder, *map(str, more)]

    def pen(self, way: Way, scale: int, work: Path) -> Pen:
        return Pen(self._cmd("draw", WAYS[way.id][3], scale), work)

    def passing(self, way: Way, size: tuple[int, int]) -> list[str]:
        return self._cmd("hdr", *size, WAYS[way.id][3])


class Pen:
    """The worker, kept for all of a film: it takes seconds to get ready."""

    def __init__(self, cmd: list[str], work: Path):
        self._answers: queue.Queue[bytes] = queue.Queue()
        self._program = Program(cmd, work, IN_LINE, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self) -> None:
        assert self._program.p.stdout is not None
        try:
            for line in self._program.p.stdout:
                self._answers.put(line)
        except (OSError, ValueError):  # closed while it was read
            pass
        self._answers.put(b"")

    def draw(self, before: Path, after: Path, kind: Kind, stop: threading.Event | None) -> str:
        assert self._program.p.stdin is not None
        job = json.dumps({"before": str(before), "after": str(after), "kind": kind})
        try:
            self._program.p.stdin.write(job.encode() + b"\n")
            self._program.p.stdin.flush()
        except OSError:
            pass  # it ended: that comes out below
        while True:
            try:
                line = self._answers.get(timeout=0.2)
                break
            except queue.Empty:
                if stop is not None and stop.is_set():
                    raise JobCancelled("cancelled") from None
        if not line:
            self._answers.put(line)  # for whoever asks again
            self._program.done()
            raise CopyError(f"NVIDIA's tools stopped: {self._program.said() or 'no reason given'}")
        wrong = json.loads(line).get("error")
        if wrong:
            raise CopyError(f"NVIDIA's tools: {wrong}")
        return self._program.said()

    def close(self) -> None:
        self._program.close()


def find(_cfg: SharpenCfg, folder: Path) -> Nvidia | None:
    """Where it was unpacked, when it is for this Python."""
    for init in sorted(folder.rglob("nvvfx/__init__.py")) if folder.is_dir() else []:
        if not any((init.parent / f"_ext{end}").is_file() for end in EXTENSION_SUFFIXES):
            continue
        tool = Nvidia(str(init.parent.parent))
        about = sorted(p.name for p in init.parent.parent.glob("nvidia_vfx-*.dist-info"))
        for id_, (step, name, what, setting) in WAYS.items():
            tool.ways.append(Way(id_, step, name, what, tool,  # type: ignore[arg-type]
                                 (*about, setting), SCALES if step == "sharper" else (1,),
                                 usual=id_ == "nvidia-clean"))
        return tool
    return None


@functools.cache
def _card() -> tuple[str, tuple[int, ...]] | None:
    """The computer's RTX card and its driver's version."""
    try:
        said = procs.run(["nvidia-smi", "--query-gpu=name,driver_version",
                          "--format=csv,noheader"], 10).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return None
    for line in said.splitlines():
        name, _, driver = line.rpartition(",")
        if "RTX" in name:
            return name.strip(), tuple(int(x) for x in driver.split(".") if x.strip().isdigit())
    return None


def offer() -> Offer | None:
    card = _card() if sys.platform == "win32" and platform.machine() == "AMD64" else None
    if card is None:
        return None
    end, size, sha256 = WHEELS[min(sys.version_info[:2], max(WHEELS))]
    return Offer("nvidia", "NVIDIA's video effects", f"All three steps, on your {card[0]}",
                 ("clean", "sharper", "hdr"), "https://pypi.org/project/nvidia-vfx/",
                 "Belongs to NVIDIA, free to use under its licence",
                 f"{FILES}nvidia_vfx-{VERSION}-{end}.whl", size, sha256,
                 "" if card[1] >= DRIVER else "Update your NVIDIA driver first")
