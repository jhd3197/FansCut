"""The tools for better pictures. To add one: write its file (see base.py) and name it here."""

from __future__ import annotations

from pathlib import Path

from ...config import SharpenCfg
from . import nvidia, realesrgan
from .base import STEPS, Offer, Pen, Program, Step, Tool, Way

MODULES = (realesrgan, nvidia)


def ways(cfg: SharpenCfg, folder: Path) -> list[Way]:
    """All that can be done on this computer, step by step in the order they run."""
    found = [m.find(cfg, folder) for m in MODULES]
    order = [s.id for s in STEPS]
    return sorted((w for t in found if t for w in t.ways), key=lambda w: order.index(w.step))


def offers(cfg: SharpenCfg, folder: Path) -> list[tuple[Offer, bool]]:
    """The tools that work on this computer, and whether each is there."""
    return [(o, m.find(cfg, folder) is not None) for m in MODULES if (o := m.offer())]


__all__ = ["STEPS", "Offer", "Pen", "Program", "Step", "Tool", "Way", "offers", "ways"]
