"""Plain media-folder mode: each subfolder is a series, episodes are found by filename."""

from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..models import Episode, Movie, Series

VIDEO_EXT = {".mkv", ".mp4", ".m4v", ".avi", ".webm", ".mov", ".ts"}
_SXXEXX = re.compile(r"[Ss](\d{1,2})[ ._-]?[Ee](\d{1,4})")
_NXNN = re.compile(r"(?<!\d)(\d{1,2})x(\d{2,3})(?!\d)")
_ABS = [
    re.compile(r"(?:^|[\s._\[(-])[Ee][Pp]?[ ._-]?(\d{1,4})(?!\d)"),
    re.compile(r"\s-\s(\d{1,4})(?!\d)"),
    re.compile(r"(?:^|[\s._-])(\d{1,4})$"),
]
_YEAR = re.compile(r"\s*\((\d{4})\)\s*$")
READERS = 8  # folders read at once: over a network almost all of the time is waiting


def parse_episode(name: str) -> tuple[int, int, bool] | None:
    """(season, number, is_absolute) from a filename, or None."""
    stem = Path(name).stem
    m = _SXXEXX.search(stem) or _NXNN.search(stem)
    if m:
        return int(m.group(1)), int(m.group(2)), False
    for rx in _ABS:
        m = rx.search(stem)
        if m:
            return 1, int(m.group(1)), True
    return None


def clean_title(folder: str) -> tuple[str, int | None]:
    m = _YEAR.search(folder)
    return (folder[: m.start()].strip(), int(m.group(1))) if m else (folder.strip(), None)


def _is_trailer(p: Path, folder: Path) -> bool:
    """A trailer the way media servers keep them next to a film: it is not the film."""
    return p.stem.lower().endswith("-trailer") or any(
        d.name.lower() == "trailers" for d in p.relative_to(folder).parents)


def _folders(root: Path) -> list[Path]:
    """The folders in it, one for each film or show. Listing a folder says what is one, so no
    disk is asked again for each of them."""
    with os.scandir(root) as entries:
        return sorted(Path(e.path) for e in entries
                      if not e.name.startswith(".") and e.is_dir())


def _videos(root: Path) -> list[Path]:
    found: list[Path] = []
    todo = [str(root)]
    while todo:
        at = todo.pop()
        try:
            with os.scandir(at) as entries:
                for e in entries:
                    if e.is_dir(follow_symlinks=False):
                        todo.append(e.path)
                    elif os.path.splitext(e.name)[1].lower() in VIDEO_EXT and e.is_file():
                        found.append(Path(e.path))
        except PermissionError:
            continue
        except (FileNotFoundError, NotADirectoryError):
            if at == str(root):  # removed a moment ago
                return []
            raise  # any other failure counts: half a list would hide films
    return sorted(p for p in found if not _is_trailer(p, root))


def list_folder_series(root: Path) -> list[Series]:
    """One subfolder per show; '{tvdb-555}' in the name sets the id."""
    if not root.is_dir():
        return []
    out = []
    folders = _folders(root)
    with ThreadPoolExecutor(READERS) as pool:
        episodes = list(pool.map(scan_series_dir, folders))
    for d, eps in zip(folders, episodes, strict=True):
        if eps:
            tvdb = _TVDB_TAG.search(d.name)
            title, year = clean_title(_ID_TAG.sub("", d.name).strip())
            out.append(
                Series(key=f"folder:{d.name}", source="folder", title=title, year=year,
                       tvdb_id=int(tvdb.group(1)) if tvdb else None,
                       episode_count=len(eps), episode_total=len(eps),
                       season_count=len({e.season for e in eps if e.season > 0}))
            )
    return out


def scan_series_dir(d: Path) -> list[Episode]:
    eps: dict[tuple[int, int], Episode] = {}
    for f in _videos(d):
        parsed = parse_episode(f.name)
        if not parsed:
            continue
        season, number, is_abs = parsed
        eps.setdefault(
            (season, number),
            Episode(season=season, number=number, absolute=number if is_abs else None,
                    file=str(f)),
        )
    return [eps[k] for k in sorted(eps)]


# A mux or a download that isn't finished. Only the end of a name counts: "Tide.Pool.Part.2.mkv"
# is a whole film.
TEMP_NAME = re.compile(r"^(muxing|~)|\.(tmp|part|partial)(\.\w+)?$|\.(crdownload|!qb)$",
                       re.IGNORECASE)
# Plex reads "{tmdb-555}", Jellyfin "[tmdbid-555]"
_TMDB_TAG = re.compile(r"[{\[]tmdb(?:id)?[=-](\d+)[}\]]", re.IGNORECASE)
_TVDB_TAG = re.compile(r"[{\[]tvdb(?:id)?[=-](\d+)[}\]]", re.IGNORECASE)
_ID_TAG = re.compile(r"\s*[{\[](?:tmdb|tvdb|imdb)(?:id)?[=-]\w+[}\]]", re.IGNORECASE)


_SAMPLE = re.compile(r"(^|[\W_])samples?$", re.IGNORECASE)


def _is_sample(p: Path, folder: Path) -> bool:
    """Half a minute that came with a download, and not the film. (A film can be called
    "The Sample": then its folder is too.)"""
    return not _SAMPLE.search(clean_title(folder.name)[0]) and any(
        _SAMPLE.search(n) for n in (p.stem, *(d.name for d in p.relative_to(folder).parents)))


def list_movies_folder(root: Path) -> list[Movie]:
    """One subfolder per movie; '{tmdb-27205}' or '[tmdbid-27205]' in the name sets the id."""
    if not root.is_dir():
        return []
    out = []
    folders = _folders(root)
    with ThreadPoolExecutor(READERS) as pool:
        files = list(pool.map(_videos, folders))
    for d, inside in zip(folders, files, strict=True):
        # a half-finished mux ("muxing.tmp.mkv") never wins over a finished file
        vids = sorted((p for p in inside if not _is_sample(p, d)),
                      key=lambda p: bool(TEMP_NAME.search(p.name)))
        if not vids:
            continue
        tmdb = _TMDB_TAG.search(d.name)
        title, year = clean_title(_ID_TAG.sub("", d.name).strip())
        out.append(Movie(key=f"foldermovie:{d.name}", source="folder", title=title, year=year,
                         tmdb_id=int(tmdb.group(1)) if tmdb else None, file=str(vids[0])))
    return out
