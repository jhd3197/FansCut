"""Get a tool: download it, see that it is the very file FansCut was tested with, unpack it."""

from __future__ import annotations

import contextlib
import hashlib
import shutil
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path

import requests
from marcarr.common.errors import AppError, JobCancelled

from .base import Offer

PIECE = 1 << 20
ROOM = 4  # times its size is free before it is unpacked


def get(session: requests.Session, offer: Offer, folder: Path, tick: Callable[[float], None],
        cancel: threading.Event) -> Path:
    """Put it into a folder of its own in `folder`, in place of the one that is there."""
    folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(folder).free < offer.size * ROOM:
        raise AppError(f"there is not enough free space in {folder}: it needs "
                       f"{offer.size * ROOM / 1e9:.1f} GB")
    part, new, old, there = (*(folder / f".{offer.id}.{x}" for x in ("part", "new", "old")),
                             folder / offer.id)
    try:
        _download(session, offer, part, tick, cancel)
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


def _download(session: requests.Session, offer: Offer, to: Path, tick: Callable[[float], None],
              cancel: threading.Event) -> None:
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
