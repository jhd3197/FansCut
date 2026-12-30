"""Get a tool: download it, see that it is the very file FansCut was tested with, unpack it."""

from __future__ import annotations

import contextlib
import hashlib
import shutil
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import requests
from marcarr.common.errors import AppError, JobCancelled
from marcarr.common.jobs import JobContext, JobStore

from .base import Offer

PIECE = 1 << 20
ROOM = 4  # times its size is free before it is unpacked


def going(jobs: JobStore, kind: str) -> dict[str, dict[str, Any]]:
    """The last download of each tool, by its id."""
    last: dict[str, dict[str, Any]] = {}
    for j in jobs.list(limit=200):
        if j["kind"] == kind:
            last.setdefault(j["payload"].get("tool", ""), j)
    return last


def told(job: dict[str, Any] | None) -> dict[str, Any] | None:
    """What a page shows of a download that is on its way or did not work out."""
    if job is None or job["status"] not in ("queued", "running", "failed"):
        return None
    return {k: job[k] for k in ("id", "status", "progress", "message")}


def ticker(ctx: JobContext, offer: Offer) -> Callable[[float], None]:
    """Says how far a download is, about a hundred times."""
    said = -1.0

    def tick(p: float) -> None:
        nonlocal said
        if p - said >= 0.01 or p >= 1:
            said = p
            ctx.progress(p * 0.95, "Unpacking it" if p >= 1 else
                         f"{p * offer.size / 1e6:.0f} of {offer.size / 1e6:.0f} MB")
    tick(0.0)
    return tick


def get(session: requests.Session, offer: Offer, folder: Path, tick: Callable[[float], None],
        cancel: threading.Event) -> Path:
    """Put it into a folder of its own in `folder`, in place of the one that is there."""
    folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(folder).free < offer.size * ROOM:
        raise AppError(f"there is not enough free space in {folder}: it needs "
                       f"{offer.size * ROOM / 1e9:.1f} GB")
    there, part = folder / offer.id, folder / f".{offer.id}.part"
    new, old = folder / f".{offer.id}.new", folder / f".{offer.id}.old"
    try:
        download(session, offer, part, tick, cancel)
        shutil.rmtree(new, ignore_errors=True)
        with zipfile.ZipFile(part) as z:  # it puts nothing outside of `new`
            z.extractall(new)
        shutil.rmtree(old, ignore_errors=True)
        if there.exists():
            try:
                there.rename(old)  # all of it or nothing
            except OSError as exc:
                raise AppError(f"{there} is in use. Try again when nothing is being made."
                               ) from exc
        try:
            new.rename(there)
        except OSError:
            if old.exists():
                old.rename(there)
            raise
        shutil.rmtree(old, ignore_errors=True)
    except (OSError, zipfile.BadZipFile) as exc:
        raise AppError(f"{offer.name} could not be unpacked: {exc}") from exc
    finally:
        shutil.rmtree(new, ignore_errors=True)
        with contextlib.suppress(OSError):
            part.unlink(missing_ok=True)
    return there


def download(session: requests.Session, offer: Offer, to: Path, tick: Callable[[float], None],
             cancel: threading.Event) -> None:
    """The file itself, once it is certain that it is the right one."""
    seen, had = hashlib.sha256(), 0
    try:
        with session.get(offer.file, stream=True, timeout=30) as r, to.open("wb") as f:
            r.raise_for_status()
            for piece in r.iter_content(PIECE):
                if cancel.is_set():
                    raise JobCancelled("cancelled")
                had += len(piece)
                if had > offer.size:
                    break
                f.write(piece)
                seen.update(piece)
                tick(had / offer.size)
    except requests.RequestException as exc:
        raise AppError(f"{offer.name} could not be downloaded: {type(exc).__name__}") from exc
    if (had, seen.hexdigest()) != (offer.size, offer.sha256):
        raise AppError(f"What came is not the {offer.name} that FansCut knows, so it was "
                       "deleted. Nothing was changed.")
