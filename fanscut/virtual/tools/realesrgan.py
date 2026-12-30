"""Real-ESRGAN: sharper pictures on any graphics card (Vulkan).

Its program turns a folder of pictures into a folder of larger ones. Every model found next to
it can be picked, so a newer one is a matter of putting its two files there."""

from __future__ import annotations

import re
import shutil
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ...config import SharpenCfg
from .base import FIRST_IN_LINE, Kind, Offer, Program, Way

PROGRAM = "realesrgan-ncnn-vulkan" + (".exe" if sys.platform == "win32" else "")
HOME = "https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0"
VIDEO_MODEL = "realesr-animevideov3"  # one file for each size: the program picks it
# (name, what it is for) of the models that come with the program
KNOWN = {
    VIDEO_MODEL: ("Animation", "Clean lines, fast"),
    "realesrgan-x4plus-anime": ("Animation, bolder", "Stronger lines, slower"),
    "realesrgan-x4plus": ("Real people", "Most detail, much slower"),
}


@dataclass(frozen=True)
class RealEsrgan:
    binary: str
    ways: list[Way] = field(default_factory=list, hash=False, compare=False)
    folders: dict[str, str] = field(default_factory=dict, hash=False, compare=False)

    def pen(self, way: Way, scale: int, work: Path) -> Pen:
        return Pen([self.binary, "-m", self.folders[way.id], "-n", way.id, "-s", str(scale)], work)

    def passing(self, way: Way, size: tuple[int, int]) -> list[str]:
        raise NotImplementedError  # it has no such way


@dataclass(frozen=True)
class Pen:
    cmd: list[str]
    work: Path

    def draw(self, before: Path, after: Path, kind: Kind, stop: threading.Event | None) -> str:
        with Program([*self.cmd, "-i", str(before), "-o", str(after), "-j", "4:2:4", "-f", kind],
                     self.work, FIRST_IN_LINE) as program:
            program.done(stop)
            return program.said()

    def close(self) -> None:
        """It ends by itself after each folder."""


def find(cfg: SharpenCfg, folder: Path) -> RealEsrgan | None:
    """The program: as set in config.yaml, anywhere in FansCut's folder for it, or installed."""
    inside = sorted(folder.rglob(PROGRAM)) if folder.is_dir() else []
    found = (shutil.which(cfg.binary) if cfg.binary else str(inside[0]) if inside
             else shutil.which(PROGRAM))
    if not found:
        return None
    tool = RealEsrgan(found)
    files = [*(folder.rglob("*.param") if folder.is_dir() else []),
             *(Path(found).resolve().parent / "models").glob("*.param")]
    scales: dict[str, set[int]] = {}
    for path in sorted(files):
        name = path.stem
        if name.startswith("-") or not path.with_suffix(".bin").is_file():
            continue
        if name.startswith(f"{VIDEO_MODEL}-x"):
            name, scale = VIDEO_MODEL, int(path.stem[-1])
        else:
            said = re.search(r"(?:^|[^a-z0-9])(?:x([234])|([234])x)", name.lower())
            scale = int(said[1] or said[2]) if said else 4
        scales.setdefault(name, set()).add(scale)
        tool.folders[name] = str(path.parent)
    order = [*KNOWN]
    for name in sorted(scales, key=lambda n: (order.index(n) if n in order else len(order),
                                              n.lower())):
        title, about = KNOWN.get(name, (name, "Added by you"))
        sizes = sorted(p.stat().st_size for p in Path(tool.folders[name]).glob(f"{name}*.bin"))
        tool.ways.append(Way(name, "sharper", title, about, tool, tuple(sizes),
                             tuple(sorted(scales[name])), name == VIDEO_MODEL))
    return tool


def offer() -> Offer:
    out = Offer("realesrgan", "Real-ESRGAN", "Sharper pictures, on any graphics card",
                ("sharper",), HOME, "Free and open")
    if sys.platform != "win32":  # nobody has checked those files yet: by hand
        return out
    return Offer(**{**vars(out), "size": 45_474_481,
                    "file": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
                            "realesrgan-ncnn-vulkan-20220424-windows.zip",
                    "sha256": "abc02804e17982a3be33675e4d471e91ea374e65b70167abc09e31acb412802d"})
