"""Execute a RenderPlan: write its work files, run ffmpeg with progress, rename into place.

A plan whose picture is made in pieces runs ffmpeg once for each, then once more to join
them. The pieces go when it ends, however it ends.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import threading
from collections.abc import Callable
from pathlib import Path

from . import ffmpeg
from .plan import RenderPlan, without_card

JOINING = 0.05  # how much of the progress the last step is, when the picture comes in pieces


def execute(
    plan: RenderPlan,
    workdir: Path,
    on_progress: Callable[[float], None],
    cancel: threading.Event | None = None,
) -> str:
    """Run a plan built for `workdir` (which must exist). Returns the output path."""
    Path(plan.output).parent.mkdir(parents=True, exist_ok=True)
    for name, text in plan.files.items():
        (workdir / name).write_text(text, encoding="utf-8")
    if plan.pieces:  # what a run that was killed left behind
        shutil.rmtree(plan.pieces_dir, ignore_errors=True)
        Path(plan.pieces_dir).mkdir(parents=True, exist_ok=True)
    try:
        at = 0.0
        for piece in plan.pieces:
            share = piece.seconds / plan.total_seconds * (1 - JOINING)
            _run(piece.command, piece.seconds, _part(on_progress, at, share), cancel)
            at += share
        _run(plan.command, plan.total_seconds, _part(on_progress, at, 1 - at), cancel)
        os.replace(plan.output_tmp, plan.output)
    finally:
        if plan.pieces:
            shutil.rmtree(plan.pieces_dir, ignore_errors=True)
        with contextlib.suppress(OSError):
            Path(plan.output_tmp).unlink()
    return plan.output


def _part(on_progress: Callable[[float], None], at: float, share: float
          ) -> Callable[[float], None]:
    return lambda p: on_progress(min(at + p * share, 1.0))


def _run(command: list[str], seconds: float, on_progress: Callable[[float], None],
         cancel: threading.Event | None) -> None:
    """Run it; if the graphics card can't read the files, once more without the card."""
    try:
        ffmpeg.run_with_progress(command, seconds, on_progress, cancel)
    except ffmpeg.FFmpegError:
        if (plain := without_card(command)) == command:
            raise
        ffmpeg.run_with_progress(plain, seconds, on_progress, cancel)
