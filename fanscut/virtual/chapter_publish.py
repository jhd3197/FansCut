"""Materialize the small TV sidecars, link full volumes and mount their chapters."""

from __future__ import annotations

import json
import logging
import os
import secrets
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import AppError

from . import chapter_plex
from .chapter_shows import (
    Choice,
    Show,
    active,
    directory,
    nfo,
    plan,
    recipe,
    save,
    store,
)

if TYPE_CHECKING:
    from ..core import Core

log = logging.getLogger(__name__)
FULL = "Full Volumes"


def _write(p: Path, b: bytes) -> None:
    if p.is_file() and p.read_bytes() == b:
        return
    if p.suffix not in {".jpg", ".nfo"}:
        save(p, b)
        return
    # Artwork and NFOs belong to the media library. Inherit its normal file
    # permissions, then remove all other access and any group write permission.
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{secrets.token_hex(16)}.tmp")
    stream = tmp.open("xb")
    try:
        with stream:
            if sys.platform != "win32":
                fd = stream.fileno()
                os.fchmod(fd, os.fstat(fd).st_mode & 0o640)
            stream.write(b)
        tmp.replace(p)
    finally:
        tmp.unlink(missing_ok=True)


def _cover(source: Path | None, dest: Path) -> None:
    if source and source.is_file():
        _write(dest, source.read_bytes())


def _targets(root: Path, show: Show, choices: list[Choice]) -> list[tuple[Choice, Path]]:
    """Check all destinations before taking ownership or linking the first volume."""
    folder = root / "Season 00"
    if root.resolve() != root or folder.resolve() != folder:
        raise AppError("Full volumes need a local folder")
    parent = next((p for p in (folder, *folder.parents) if p.exists()), None)
    if parent is None or not parent.is_dir():
        raise AppError("Full volumes need a local folder")
    device = parent.stat().st_dev
    targets = []
    for item in choices:
        if item.mode == "missing":
            continue
        v, i = item.volume, item.number
        stem = f"{show.title} - S00E{i:02d}"
        dest = folder / (stem + v.file.suffix.lower())
        if os.path.lexists(dest) and (dest.is_symlink() or not dest.samefile(v.file)):
            raise AppError(f"A different file already occupies {dest.name}")
        if v.file.stat().st_dev != device:
            raise AppError(f"Cannot link {v.title}. Full volumes and the output folder "
                           "need to be on the same file system with hard links.")
        targets.append((item, dest))
    return targets


def full_volumes(root: Path, show: Show, choices: list[Choice]) -> None:
    """Whole files remain playable offline. Never replace or copy a video."""
    # Recheck after Plex library setup, which can create the output folder.
    targets = _targets(root, show, choices)
    folder = root / "Season 00"
    folder.mkdir(exist_ok=True, parents=True)
    for item, dest in targets:
        v, i, stem = item.volume, item.number, dest.stem
        if not dest.exists():
            try:
                os.link(v.file, dest)
            except OSError as exc:
                raise AppError(f"Cannot link {v.title}. Full volumes and the output folder "
                               "need to be on the same file system with hard links.") from exc
        _write(folder / (stem + ".nfo"), nfo("episodedetails", title=v.title, season=0,
                                             episode=i, showtitle=show.title).encode())
        _cover(v.still, folder / (stem + ".jpg"))
    _write(folder / "season.nfo", nfo("season", title=FULL, seasonnumber=0).encode())
    _write(root / "tvshow.nfo", nfo("tvshow", title=show.title, plot=show.summary).encode())
    _cover(show.poster, root / "poster.jpg")
    _cover(show.background, root / "background.jpg")
    _cover(show.full_poster or show.poster, folder / "Season00.jpg")


def _linked(source: Path, dest: Path) -> bool:
    if os.path.lexists(dest):
        # WinFsp supports reading a mount but can reject GetFinalPathNameByHandle.
        # Check the exact junction target without resolving the mounted volume.
        try:
            target = Path(os.readlink(dest).removeprefix("\\\\?\\"))
        except OSError:
            target = None
        if target != source:
            raise AppError(f"{dest.name} already exists. It was left alone")
        return True
    return False


def _link(source: Path, dest: Path) -> None:
    if _linked(source, dest):
        return
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(source), str(dest))
    else:
        dest.symlink_to(source, target_is_directory=True)


def _connect(core: Core, show: Show, root: Path, files: dict[str, dict[str, Any]]) -> None:
    manifest = active(core.cfg, show.id)
    original = manifest.read_bytes() if manifest.exists() else None
    _write(manifest, json.dumps(files).encode())
    try:
        mount = Path(core.in_plex.chapter_drive.start()) / show.id
        # A conflict in a later season must not leave earlier junctions dangling.
        for name in files:
            _linked(mount / name, root / name)
        until = time.monotonic() + 20
        for name, entries in files.items():
            season = mount / name
            # rclone can still have the previous folder listing cached.
            while not season.is_dir() or set(os.listdir(season)) != entries.keys():
                if time.monotonic() > until:
                    raise AppError(f"The chapter drive has not listed {name} yet. Try again")
                time.sleep(0.5)
            sample = next(f for f in entries if f.endswith(".mkv"))
            with (season / sample).open("rb") as f:
                if f.read(4) != b"\x1aE\xdf\xa3":
                    raise AppError("An episode could not be read through the chapter drive")
        for name in files:
            _link(mount / name, root / name)
    except (OSError, AppError):
        if original is None:
            manifest.unlink(missing_ok=True)
        else:
            save(manifest, original)
        raise


def _publish(core: Core, show: Show) -> str:
    cfg = core.cfg
    root = cfg.output_dir.resolve() / chapter_plex.LIBRARY / show.title
    if root.resolve() != root:
        raise AppError("The show needs a local folder under FansCut shows")
    record = store(cfg) / "managed" / f"{show.id}.json"
    saved = store(cfg) / "published" / f"{show.id}.json"
    if record.is_file():
        if json.loads(record.read_bytes()) != str(root):
            raise AppError("The chapter show's output folder changed")
    elif root.exists() and any(root.iterdir()):
        raise AppError("A show already uses this folder. Choose a different show title")
    choices = plan(cfg, show, core.in_plex.chapter_drive.problem())
    available = [c for c in choices if c.mode != "missing"]
    if not available:
        raise AppError("There are no volumes available to publish")
    mapping = directory(show, available)
    previous = active(cfg, show.id)
    if previous.exists() and not set(json.loads(previous.read_bytes())) <= mapping.keys():
        raise AppError("A previously published season is unavailable. Restore its volume or "
                       "drive before updating. The existing show was left alone")
    _targets(root, show, available)
    section = chapter_plex.library(core)
    _write(record, json.dumps(str(root)).encode())
    full_volumes(root, show, available)
    warning = ""
    if mapping:
        try:
            _connect(core, show, root, mapping)
        except (AppError, OSError):
            if previous.exists():
                raise
            log.exception("Unable to mount chapters for %s", show.id)
            warning = " Chapters are unavailable. Check the chapter drive and try again."
            mapping = {}
    titles = {0: FULL}
    if mapping:
        titles.update({c.number: c.volume.title for c in available if c.episodes})
    chapter_plex.sync(core, section, root, titles, show.playlist or f"{show.title} · {FULL}",
                      show.shelf, show.summary)
    _write(saved, json.dumps(titles).encode())
    count = sum(len(c.episodes) for c in available) if mapping else 0
    whole = "full volume" if len(available) == 1 else "full volumes"
    return (f"{show.title} now has {len(available)} {whole} and {count} chapter episodes "
            f"in Plex. {len(choices) - len(available)} missing.{warning}")


def publish(core: Core, name: str) -> str:
    if not core.in_plex.chapter_drive.publish_lock.acquire(blocking=False):
        raise AppError("A chapter show is already being published")
    try:
        return _publish(core, recipe(core.cfg, name))
    except OSError as exc:
        raise AppError("Could not publish this show. Check file access and free space.") from exc
    finally:
        core.in_plex.chapter_drive.publish_lock.release()
