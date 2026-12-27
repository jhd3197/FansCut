"""Execute a RenderPlan: write its work files, run ffmpeg with progress, rename into place.

A plan whose picture is made in pieces runs ffmpeg once for each, then once more to join
them. Pieces that are in the film from before are copied out of it, when the copy proves
to be right. The pieces go when it ends, however it ends.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path

from . import ffmpeg, reuse
from .plan import Piece, RenderPlan, without_card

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
        _clear(plan.pieces_dir)
        Path(plan.pieces_dir).mkdir(parents=True, exist_ok=True)
    try:
        at = 0.0
        times = [p.copy_from for p in plan.pieces if p.copy]
        there = reuse.starts(plan.probe_binary, plan.old.path, times) if plan.old and times else {}
        for piece in plan.pieces:
            share = piece.seconds / plan.total_seconds * (1 - JOINING)
            progress = _part(on_progress, at, share)
            piece.copied = _copy(plan, piece, there.get(piece.copy_from, ""), progress, cancel)
            if not piece.copied:
                _run(piece.command, piece.seconds, progress, cancel)
            at += share
        if not _alike(plan):
            for piece in [p for p in plan.pieces if p.copied]:
                _run(piece.command, piece.seconds, lambda _p: None, cancel)
                piece.copied = False
        _run(plan.command, plan.total_seconds, _part(on_progress, at, 1 - at), cancel)
        os.replace(plan.output_tmp, plan.output)
    finally:
        if plan.pieces:
            _clear(plan.pieces_dir)
        with contextlib.suppress(OSError):
            Path(plan.output_tmp).unlink()
    return plan.output


def _clear(folder: str) -> None:
    """Delete the pieces. Windows refuses while something still reads one, a virus scanner
    for instance, and they are as large as the film: so try again for a few seconds."""
    for wait in (0.0, 0.2, 1.0, 3.0):
        time.sleep(wait)
        shutil.rmtree(folder, ignore_errors=True)
        if not Path(folder).exists():
            return


def _copy(plan: RenderPlan, piece: Piece, first: str, on_progress: Callable[[float], None],
          cancel: threading.Event | None) -> bool:
    """Take the piece from the film that is there; False if it isn't there after all."""
    if not piece.copy or not first:
        return False
    try:
        ffmpeg.run_with_progress(piece.copy, piece.seconds, lambda _p: None, cancel)
    except ffmpeg.FFmpegError:
        return False
    if not reuse.proven(plan.probe_binary, piece.path, first, piece.frames):
        return False
    on_progress(1.0)
    return True


def _alike(plan: RenderPlan) -> bool:
    """Whether the copied pieces and the new ones can be joined into one film."""
    copied = next((p for p in plan.pieces if p.copied), None)
    new = next((p for p in plan.pieces if not p.copied), None)
    if copied is None or new is None:
        return True
    ffmpeg_binary = plan.command[0]
    return (reuse.headers(ffmpeg_binary, copied.path, plan.codec)
            == reuse.headers(ffmpeg_binary, new.path, plan.codec))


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
