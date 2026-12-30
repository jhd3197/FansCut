"""Plain media-folder mode: each subfolder is a series, episodes are found by filename."""

from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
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
# The same, for names with tags or a title around the number: "036 - Low Tide", "Episode 36 Low
# Tide", "Harbor Lights 036 [1080p]". The tags are gone by then, and a year is no episode.
_TAGS = re.compile(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}")
_LOOSE = [
    re.compile(r"(?i)(?:^|[\s.-])(?:episode|ep)[\s.-]*(\d{1,4})(?!\d)"),
    re.compile(r"\s-\s(\d{1,4})(?!\d)"),
    re.compile(r"^(?!(?:19|20)\d\d\b)(\d{1,4})(?=\s-\s|\.\s)"),
    re.compile(r"(?:^|[\s.-])(?!(?:19|20)\d\d$)(\d{1,4})(?:v\d)?$"),
]
_SEASON = re.compile(
    r"(?i)(?:^|[\s.\[(-])(?:(?:season|series|book|staffel|saison|temporada|stagione)[\s.-]*|s)"
    r"(\d{1,2})(?=[\s.\]):-]|$)|(?:^|[\s.\[(-])(\d{1,2})(?:st|nd|rd|th)[\s.-]+season\b")
_EXTRAS = {"behind the scenes", "deleted scenes", "extras", "featurettes", "interviews", "sample",
           "samples", "scenes", "shorts"}
_YEAR = re.compile(r"\s*\((\d{4})\)\s*$")
# "Tide Pool (2001) Extended", else the last year in "Tide.Pool.2001.EXTENDED.1080p"
_RELEASED = [re.compile(r"^(.+?)[\s._]*\(((?:19|20)\d\d)\)"),
             re.compile(r"^(.+)[\s._]((?:19|20)\d\d)(?=[\s._]|$)")]
_YEARS = re.compile(r"\d{4}\)?[\s._]*-[\s._]*\(?\d{4}")  # of a box set
_PLACE = re.compile(r"^\d{1,2}(?:[.)]|\s*-)\s+")  # "1. " in a box set
READERS = 8  # folders read at once: over a network almost all of the time is waiting


def season_in(name: str) -> int | None:
    """The season a file or folder name says: "Season 2", "Harbor Lights S2", "2nd Season"."""
    if name.lower() == "specials":
        return 0
    m = _SEASON.search(name.replace("_", " "))
    return int(m.group(1) or m.group(2)) if m else None


def parse_episode(name: str, folder: int | None = None) -> tuple[int, int, bool] | None:
    """(season, number, counted) from a filename, or None. Counted: the name has a number but not
    which season it is from. That comes from its words, else from its `folder`, else it is 1."""
    stem = Path(name).stem
    m = _SXXEXX.search(stem) or _NXNN.search(stem)
    if m:
        return int(m.group(1)), int(m.group(2)), False
    plain = " ".join(_TAGS.sub(" ", stem.replace("_", " ")).split())
    m = next((m for rx in _ABS if (m := rx.search(stem))), None) or next(
        (m for rx in _LOOSE if (m := rx.search(plain))), None)
    if m is None:
        return None
    said = season_in(stem)
    season = said if said is not None else folder if folder is not None else 1
    return season, int(m.group(1)), True


def clean_title(folder: str) -> tuple[str, int | None]:
    m = _YEAR.search(folder)
    return (folder[: m.start()].strip(), int(m.group(1))) if m else (folder.strip(), None)


def released(name: str) -> tuple[str, int] | None:
    """The title and year in a file or folder name, or None without a year."""
    m = next((m for rx in _RELEASED if (m := rx.search(name))), None)
    if m is None or _YEARS.search(name) or int(m.group(2)) > date.today().year + 1:
        return None
    title = m.group(1) if " " in m.group(1) else re.sub(r"[._]+", " ", m.group(1))
    return title.strip(" -"), int(m.group(2))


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


def _counted_on(seasons: dict[int, set[int]]) -> dict[int, int | None]:
    """The seasons whose numbers go on from the one before, as in 35 and then 36, and how many
    episodes came before each; None when files are missing there, so nobody can tell."""
    out: dict[int, int | None] = {}
    before: set[int] = set()
    sure = True
    for season, numbers in sorted((s, n) for s, n in seasons.items() if s > 0):
        first, last = min(numbers), max(before, default=0)
        if season > 1 and first > 1 and not numbers & before:
            sure = sure and season - 1 in seasons and first == last + 1
            out[season] = last if sure else None
        elif season > 1:
            sure = False  # it starts again at 1
        before |= numbers
    return out


def scan_series_dir(d: Path) -> list[Episode]:
    found = []
    seasons: dict[int, set[int]] = {}
    for f in _videos(d):
        folders = [p.name for p in f.relative_to(d).parents if p.name]  # the closest one first
        said = next((s for name in folders if (s := season_in(name)) is not None), None)
        parsed = parse_episode(f.name, said)
        if not parsed or parsed[2] and any(name.lower() in _EXTRAS for name in folders):
            continue
        found.append((*parsed, f))
        if parsed[2]:
            seasons.setdefault(parsed[0], set()).add(parsed[1])
    on = _counted_on(seasons)
    eps: dict[tuple[int, int], Episode] = {}
    for season, number, counted, f in sorted(found, key=lambda x: x[2]):  # S01E01 beats "01"
        e = Episode(season=season, number=number, file=str(f))
        if counted and season in on:  # all of the show is one long season then
            before = on[season]
            e.also = f"S{season:02d}E{number - before:02d}" if before is not None else ""
            e.season = 1
        if counted and e.season == 1:
            e.absolute = number
        eps.setdefault((e.season, number), e)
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


def _film(key: str, name: str, file: Path, alone: bool = True) -> Movie:
    """'{tmdb-27205}' or '[tmdbid-27205]' in the name sets the id."""
    tmdb = _TMDB_TAG.search(name)
    title, year = clean_title(_ID_TAG.sub("", name).strip())
    said = None if tmdb or year else released(title)
    # "Low Tide 1984" can be the whole title of a film in a folder of its own
    if said and not (alone and title.endswith(str(said[1]))):
        title, year = said
    return Movie(key=f"foldermovie:{key}", source="folder", title=title, year=year,
                 tmdb_id=int(tmdb.group(1)) if tmdb else None, file=str(file), alone=alone)


def _loose(root: Path) -> list[Movie]:
    """The films that lie in the folder itself. Without a year in its name a file could be
    anything."""
    with os.scandir(root) as entries:
        files = sorted(Path(e.path) for e in entries if not e.name.startswith(".")
                       and os.path.splitext(e.name)[1].lower() in VIDEO_EXT and e.is_file())
    return [_film(p.name, p.stem, p, alone=False) for p in files
            if released(p.stem) and not _SXXEXX.search(p.stem) and not _is_trailer(p, root)
            and not _SAMPLE.search(p.stem) and not TEMP_NAME.search(p.name)]


def _box_set(d: Path, vids: list[Path]) -> list[Movie]:
    """The films of a folder that has several: their names, or the ones of the folders they are
    in, say so. Empty for one film, which may have other versions and extras next to it."""
    if _TMDB_TAG.search(d.name) or released(d.name):
        return []
    films: dict[tuple[str, int], Movie] = {}
    for p in vids:
        folders = [q.name for q in p.relative_to(d).parents if q.name]
        if any(n.lower() in _EXTRAS for n in folders) or _SXXEXX.search(p.stem):
            continue
        name = next((n for n in (p.stem, *folders) if released(n)), "")
        if said := released(name):
            key = ("".join(c for c in said[0].lower() if c.isalnum()), said[1])
            # the one the folder stood for before keeps that key: what was saved goes by it
            films.setdefault(key, _film(d.name if p == vids[0] else f"{d.name} - {name}",
                                        _PLACE.sub("", name), p, alone=False))
    return list(films.values()) if len(films) > 1 else []


def list_movies_folder(root: Path) -> list[Movie]:
    """One subfolder per movie. Films that lie loose or share a folder count when their names say
    the year."""
    if not root.is_dir():
        return []
    out = _loose(root)
    folders = _folders(root)
    with ThreadPoolExecutor(READERS) as pool:
        files = list(pool.map(_videos, folders))
    for d, inside in zip(folders, files, strict=True):
        # a half-finished mux ("muxing.tmp.mkv") never wins over a finished file
        vids = sorted((p for p in inside if not _is_sample(p, d)),
                      key=lambda p: bool(TEMP_NAME.search(p.name)))
        if vids:
            out += _box_set(d, vids) or [_film(d.name, d.name, vids[0])]
    return out
