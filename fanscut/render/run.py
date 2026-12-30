"""Execute a RenderPlan: write its work files, run ffmpeg with progress, rename into place.

A plan whose picture is made in pieces runs ffmpeg for each, some at a time, with the sound
next to them, then once more to join them. Pieces that are in the film from before are
copied out of it, when the copy proves to be right. The pieces go when it ends, however it
ends.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from functools import partial
from pathlib import Path

from marcarr.common.errors import JobCancelled

from ..config import FFmpegCfg
from . import copying, ffmpeg, reuse
from .plan import Piece, RenderPlan, without_card

JOINING = 0.05  # how much of the progress the last step is, when the picture comes in pieces
# One piece leaves most of a graphics card idle. Three is what NVIDIA's older drivers allow.
ON_CARD = 3
THREADS = 16  # what a processor needs for a second piece to be worth its memory


def at_once(plan: RenderPlan) -> int:
    """How many pieces to make at the same time."""
    if plan.on_card:
        return ON_CARD
    return 2 if (os.cpu_count() or 1) >= THREADS else 1


def execute(
    plan: RenderPlan,
    workdir: Path,
    on_progress: Callable[[float], None],
    cancel: threading.Event | None = None,
) -> str:
    """Run a plan built for `workdir` (which must exist). Returns the output path."""
    Path(plan.output).parent.mkdir(parents=True, exist_ok=True)
    copying.settle(plan)
    for name, text in plan.files.items():
        (workdir / name).write_text(text, encoding="utf-8")
    ff = FFmpegCfg(binary=plan.command[0], probe_binary=plan.probe_binary)
    for name, (film, transfer) in plan.tables.items():
        (workdir / name).write_text(ffmpeg.sdr_table(ff, film, transfer), encoding="utf-8")
    if plan.pieces:  # what a run that was killed left behind
        _clear(plan.pieces_dir)
        Path(plan.pieces_dir).mkdir(parents=True, exist_ok=True)
    try:
        at = 0.0
        times = [p.copy_from for p in plan.pieces if p.copy]
        there = reuse.starts(plan.probe_binary, plan.old.path, times) if plan.old and times else {}
        for piece in plan.pieces:
            piece.copied = _copy(plan, piece, there.get(piece.copy_from, ""), cancel)
            if piece.copied:
                at += piece.seconds / plan.total_seconds * (1 - JOINING)
                on_progress(min(at, 1.0))
        most = 1 - JOINING if plan.pieces else 0.0
        _make([p for p in plan.pieces if not p.copied], plan.sound, at_once(plan),
              _part(on_progress, at, most - at), cancel)
        if not _alike(plan):
            wrong = [p for p in plan.pieces if p.copied]
            _make(wrong, None, at_once(plan), lambda _p: None, cancel)
            for piece in wrong:
                piece.copied = False
        _run(plan.command, without_card(plan.command), plan.total_seconds,
             _part(on_progress, most, 1 - most), cancel)
        os.replace(plan.output_tmp, plan.output)
    finally:
        if plan.pieces:
            _clear(plan.pieces_dir)
        with contextlib.suppress(OSError):
            Path(plan.output_tmp).unlink()
    return plan.output


def _make(pieces: list[Piece], sound: Piece | None, lanes: int,
          on_progress: Callable[[float], None], cancel: threading.Event | None) -> None:
    """Make these pieces, that many at the same time, and the sound next to them.

    One that fails may have been one too many for this PC, its memory or its graphics card.
    So the others that are running end first, and from then on it is one at a time: what
    fails on its own is really wrong. Only this thread reports the progress."""
    left = sorted(pieces, key=lambda p: -p.seconds)  # so that no long one is left for the end
    if sound:
        left.insert(0, sound)
    if not left:
        return
    done = dict.fromkeys(map(id, left), 0.0)
    total = sum(p.seconds for p in pieces) or 1.0
    stop = threading.Event()
    running: dict[Future[None], Piece] = {}
    alone: Piece | None = None  # the one that was started when nothing else ran

    def next_one() -> Piece | None:
        pictures = sum(p is not sound for p in running.values())
        for p in left:
            if not running or (lanes > 1 and (p is sound or pictures < lanes)):
                return p
        return None

    with ThreadPoolExecutor(lanes + 1) as pool:
        try:
            while left or running:
                while (piece := next_one()) is not None:
                    left.remove(piece)
                    alone = piece if lanes == 1 else None
                    running[pool.submit(_run, piece.command, piece.plain, piece.seconds,
                                        partial(done.__setitem__, id(piece)), stop)] = piece
                finished, _ = wait(running, timeout=0.5, return_when=FIRST_COMPLETED)
                if cancel is not None and cancel.is_set():
                    raise JobCancelled("render cancelled")
                for future in finished:
                    piece = running.pop(future)
                    error = future.exception()
                    if error is None:
                        done[id(piece)] = 1.0
                    elif piece is alone or not isinstance(error, ffmpeg.FFmpegError):
                        raise error
                    else:
                        lanes = 1
                        left.insert(0, piece)
                        done[id(piece)] = 0.0
                if pieces:
                    on_progress(sum(p.seconds * done[id(p)] for p in pieces) / total)
        except BaseException:  # cancelled, failed, or on_progress raised: end the others
            stop.set()
            raise


def _clear(folder: str) -> None:
    """Delete the pieces. Windows refuses while something still reads one, a virus scanner
    for instance, and they are as large as the film: so try again for a few seconds."""
    for pause in (0.0, 0.2, 1.0, 3.0):
        time.sleep(pause)
        shutil.rmtree(folder, ignore_errors=True)
        if not Path(folder).exists():
            return


def _copy(plan: RenderPlan, piece: Piece, first: str, cancel: threading.Event | None) -> bool:
    """Take the piece from the film that is there; False if it isn't there after all."""
    if not piece.copy or not first:
        return False
    try:
        ffmpeg.run_with_progress(piece.copy, piece.seconds, lambda _p: None, cancel)
    except ffmpeg.FFmpegError:
        return False
    return reuse.proven(plan.probe_binary, piece.path, first, piece.frames)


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


def _run(command: list[str], plain: list[str], seconds: float,
         on_progress: Callable[[float], None], cancel: threading.Event | None) -> None:
    """Run it; if the graphics card can't read the files, once more without the card."""
    try:
        ffmpeg.run_with_progress(command, seconds, on_progress, cancel)
    except ffmpeg.FFmpegError:
        if not plain or plain == command:
            raise
        ffmpeg.run_with_progress(plain, seconds, on_progress, cancel)
