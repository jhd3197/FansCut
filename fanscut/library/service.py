"""One view over Sonarr, Plex and the media folder.

Series keys are "<source>:<id>", so the three can be enabled together.
Durations missing from the source come from ffprobe, cached in SQLite.
"""

from __future__ import annotations

import copy
import os
import threading
from collections.abc import Callable, Collection
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import lru_cache, partial
from pathlib import Path
from typing import Any

from marcarr.common.clients import PlexClient, RadarrClient, SonarrClient
from marcarr.common.errors import ClientError, NotFoundError

from ..cache import SourceCache
from ..config import Config
from ..jellyfin import JellyfinClient
from ..models import Episode, Movie, Series
from . import scan
from .paths import map_path, tail

# Seconds a listing is fresh. Older ones are still served while a background
# refresh runs (see cache.SourceCache), so these only bound how stale a page can be.
TTLS = {"series": 300.0, "movies": 300.0, "eps": 120.0}


def _hms(text: str | None) -> float | None:
    if not text:
        return None
    try:
        h, m, s = (float(x) for x in text.split(":"))
    except ValueError:
        return None
    return h * 3600 + m * 60 + s


@lru_cache(maxsize=16384)
def _tmdb_by_title(title: str, year: int | None) -> int | None:
    from ..virtual.finder import tmdb_of as looked_up

    return looked_up(Movie(key="", source="", title=title, year=year))


def tmdb_of(m: Movie) -> int | None:
    """A film's TMDB id. A plain folder of films has none: then its title and year tell."""
    return m.tmdb_id or _tmdb_by_title(m.title, m.year)


class Library:
    def __init__(self, cfg: Config, prober: Callable[[str], dict[str, Any]] | None = None):
        self.cfg = cfg
        self.prober = prober
        self.cache = SourceCache(TTLS, max_entries=400)
        self._clients: dict[tuple[str, str, str, float], Any] = {}
        # the films, each once, and the lists they were made of: see _once
        self._films: tuple[list[list[Movie]], set[str], set[str], list[Movie]] | None = None
        self._films_lock = threading.Lock()
        # Plex collections that are not film series: FansCut's own categories
        self.not_series: Callable[[], set[str]] = set
        # tail() of the virtual movies' files: Plex lists them, but they are not films
        self.own_files: Callable[[], set[str]] = set

    # -- plumbing -----------------------------------------------------------
    def _cached(self, key: str, fn: Callable[[], Any]) -> Any:
        return self.cache.get(key, partial(self._guarded, key, fn))

    def _guarded(self, key: str, fn: Callable[[], Any]) -> Any:
        """A source that listed things before and now lists nothing is more likely
        mid-scan or misconfigured than empty: count it as a failure, so the cache
        keeps serving the last list (and the error shows) instead of an empty library."""
        val = fn()
        if not val and key.startswith(("series:", "movies:")):
            before = self.cache.peek(key)
            if before:
                raise ClientError(f"{key.split(':', 1)[1]} listed nothing (it had "
                                  f"{len(before)}); keeping the last list")
        return val

    def refresh(self) -> None:
        self.cache.clear()

    def warm(self) -> dict[str, int]:
        """Re-list every source in place (the scheduled background refresh): pages keep
        serving the current lists until the new ones are in. Returns items per list."""
        out: dict[str, int] = {}
        for src in self.sources():
            key = f"series:{src}"
            self.cache.reload(key, partial(self._guarded, key, partial(self._series_of, src)))
            out[key] = len(self.cache.peek(key) or [])
        for src in self._movie_sources():
            key = f"movies:{src}"
            self.cache.reload(key, partial(self._guarded, key, partial(self._movies_of, src)))
            out[key] = len(self.cache.peek(key) or [])
        return out

    def _client(self, cls: type[Any], url: str, secret: str) -> Any:
        """One client (and so one pooled HTTP session) per server, reused across calls."""
        timeout = self.cfg.network.timeout
        k = (cls.__name__, url, secret, timeout)
        c = self._clients.get(k)
        if c is None:
            if len(self._clients) > 16:
                self._clients.clear()
            c = self._clients[k] = cls(url, secret, timeout=timeout, network=self.cfg.network)
        return c

    def sonarr(self) -> SonarrClient | None:
        c = self.cfg.library.sonarr
        return self._client(SonarrClient, c.url, c.api_key) if c.url else None

    def radarr(self) -> RadarrClient | None:
        c = self.cfg.library.radarr
        return self._client(RadarrClient, c.url, c.api_key) if c.url else None

    def plex(self) -> PlexClient | None:
        c = self.cfg.library.plex
        return self._client(PlexClient, c.url, c.token) if c.url else None

    def jellyfin(self) -> JellyfinClient | None:
        c = self.cfg.library.jellyfin
        return self._client(JellyfinClient, c.url, c.api_key) if c.url else None

    def sources(self) -> list[str]:
        lib = self.cfg.library
        return [n for n, on in (("sonarr", lib.sonarr.url), ("plex", lib.plex.url),
                                ("folder", lib.folder.path)) if on]

    def _map(self, path: str) -> str:
        return map_path(path, self.cfg.library.path_mappings)

    # -- series ---------------------------------------------------------------
    def list_series(self, merged: bool = True) -> tuple[list[Series], dict[str, str]]:
        """All series plus {source: error} for sources that failed (others still list).

        With Sonarr and Plex both on, a show they both have is listed once, as
        Sonarr's (it knows the series type and alternate titles); merged=False
        keeps every source's copy, for looking a series up by any of its keys.
        """
        out: list[Series] = []
        errors: dict[str, str] = {}
        for src in self.sources():
            try:
                # copies: merging fills ids and art in, and must not edit the cached list
                out.extend(copy.copy(x) for x in
                           self._cached(f"series:{src}", partial(self._series_of, src)))
            except ClientError as exc:
                errors[src] = str(exc)
        if merged:
            out = _merge_series(out)
        return sorted(out, key=lambda s: s.title.lower()), errors

    def _series_of(self, src: str) -> list[Series]:
        if src == "folder":
            return scan.list_folder_series(Path(self.cfg.library.folder.path))
        if src == "sonarr":
            sonarr = self.sonarr()
            assert sonarr is not None
            return [self._sonarr_series(s) for s in sonarr.list_series()]
        plex = self.plex()
        assert plex is not None
        want = set(self.cfg.library.plex.sections)
        found: list[Series] = []
        for sec in plex.sections():
            listed = not want or sec["key"] in want or sec["title"] in want
            if sec["type"] != "show" or not listed:
                continue
            found.extend(self._plex_series(m) for m in plex.shows(sec["key"]))
        return found

    @staticmethod
    def _sonarr_series(s: dict[str, Any]) -> Series:
        stats = s.get("statistics") or {}
        return Series(
            key=f"sonarr:{s['id']}", source="sonarr", title=s.get("title", ""),
            year=s.get("year") or None,
            alt_titles=[a.get("title", "") for a in s.get("alternateTitles", []) if a.get("title")],
            tvdb_id=s.get("tvdbId") or None, tmdb_id=s.get("tmdbId") or None,
            episode_count=stats.get("episodeFileCount", 0),
            episode_total=stats.get("episodeCount", 0),
            season_count=sum(1 for x in s.get("seasons") or [] if x.get("seasonNumber", 0) > 0)
            or max(stats.get("seasonCount", 0) - _has_specials(s), 0),
            is_anime=s.get("seriesType") == "anime",
            genres=[g for g in s.get("genres") or [] if isinstance(g, str)],
            poster=_remote_image(s.get("images"), "poster"),
            backdrop=_remote_image(s.get("images"), "fanart"),
        )

    @staticmethod
    def _plex_series(m: dict[str, Any]) -> Series:
        ids = {g["id"].split("://")[0]: g["id"].split("://")[1] for g in m.get("Guid", [])
               if "://" in g.get("id", "")}
        return Series(
            key=f"plex:{m['ratingKey']}", source="plex", title=m.get("title", ""),
            year=m.get("year"), episode_count=m.get("leafCount", 0),
            episode_total=m.get("leafCount", 0), season_count=m.get("childCount", 0),
            collections=[c.get("tag", "") for c in m.get("Collection", []) if c.get("tag")],
            genres=[g["tag"] for g in m.get("Genre", []) if g.get("tag")],
            tvdb_id=int(ids["tvdb"]) if ids.get("tvdb", "").isdigit() else None,
            tmdb_id=int(ids["tmdb"]) if ids.get("tmdb", "").isdigit() else None,
            poster=m.get("thumb") or None, backdrop=m.get("art") or None,
        )

    def get_series(self, key: str) -> Series:
        series, _ = self.list_series(merged=False)
        for s in series:
            if s.key == key:
                return s
        raise NotFoundError(f"series {key} not found")

    # -- movies ----------------------------------------------------------------
    def list_movies(self, merged: bool = True) -> tuple[list[Movie], dict[str, str]]:
        """All movies plus {source: error}; sources: radarr, plex movie sections, folder.

        The same file seen by Radarr and Plex is listed once (Radarr's entry,
        with Plex's collections added); a second edition is a second file and
        stays. merged=False keeps every copy, for lookups by any key.
        """
        lists: list[list[Movie]] = []
        errors: dict[str, str] = {}
        for src in self._movie_sources():
            try:
                lists.append(self._cached(f"movies:{src}", partial(self._movies_of, src)))
            except ClientError as exc:
                errors[src] = str(exc)
        own, hidden = self.own_files(), self.not_series()
        return (self._once(lists, own, hidden) if merged else
                sorted(_shown(lists, own, hidden), key=_by_title)), errors

    def _once(self, lists: list[list[Movie]], own: set[str], hidden: set[str]) -> list[Movie]:
        """The films of all sources, each once. Kept until a source is read again: merging looks
        on the disk for films that are there twice, and a page asks for the films many times. On
        a network drive that a build reads from, that adds up to half a minute."""
        with self._films_lock:  # the others wait for the one that looks
            had = self._films
            if not (had and had[1:3] == (own, hidden) and len(had[0]) == len(lists)
                    and all(a is b for a, b in zip(had[0], lists, strict=True))):
                had = self._films = (lists, own, hidden, sorted(
                    _merge_movies(_shown(lists, own, hidden)), key=_by_title))
        return [copy.copy(m) for m in had[3]]

    def get_movie(self, key: str) -> Movie:
        movies, _ = self.list_movies(merged=False)
        for m in movies:
            if m.key == key:
                return m
        raise NotFoundError(f"movie {key} not found")

    def _movie_sources(self) -> list[str]:
        lib = self.cfg.library
        return [n for n, on in (("radarr", lib.radarr.url), ("plex", lib.plex.url),
                                ("folder", lib.movies.path)) if on]

    def _movies_of(self, src: str) -> list[Movie]:
        if src == "folder":
            return scan.list_movies_folder(Path(self.cfg.library.movies.path))
        if src == "radarr":
            radarr = self.radarr()
            assert radarr is not None
            return [self._radarr_movie(m) for m in radarr.list_movies()]
        plex = self.plex()
        assert plex is not None
        want = set(self.cfg.library.plex.movie_sections)
        found: list[Movie] = []
        for sec in plex.sections():
            listed = not want or sec["key"] in want or sec["title"] in want
            if sec["type"] == "movie" and listed:
                found.extend(self._plex_movie(m) for m in plex.movies(sec["key"]))
        return found

    def _radarr_movie(self, m: dict[str, Any]) -> Movie:
        f = m.get("movieFile") or {}
        runtime = _hms(((f.get("mediaInfo") or {}).get("runTime")) or "")
        coll = m.get("collection") or {}
        return Movie(key=f"radarr:{m['id']}", source="radarr", title=m.get("title", ""),
                     year=m.get("year") or None, tmdb_id=m.get("tmdbId") or None,
                     tmdb_collection=coll.get("tmdbId") or None,
                     genres=[g for g in m.get("genres") or [] if isinstance(g, str)],
                     file=self._map(f["path"]) if f.get("path") else None, duration=runtime,
                     poster=_remote_image(m.get("images"), "poster"),
                     backdrop=_remote_image(m.get("images"), "fanart"))

    def _plex_movie(self, m: dict[str, Any]) -> Movie:
        ids = {g["id"].split("://")[0]: g["id"].split("://")[1] for g in m.get("Guid", [])
               if "://" in g.get("id", "")}
        media = (m.get("Media") or [{}])[0]
        part = (media.get("Part") or [{}])[0]
        ms = media.get("duration") or m.get("duration")
        tmdb = int(ids["tmdb"]) if ids.get("tmdb", "").isdigit() else None
        return Movie(key=f"plexmovie:{m['ratingKey']}", source="plex", title=m.get("title", ""),
                     year=m.get("year"), tmdb_id=tmdb, plex_key=str(m["ratingKey"]),
                     genres=[g["tag"] for g in m.get("Genre", []) if g.get("tag")],
                     file=self._map(part["file"]) if part.get("file") else None,
                     duration=ms / 1000 if ms else None,
                     collections=[c.get("tag", "") for c in m.get("Collection", [])
                                  if c.get("tag")],
                     poster=m.get("thumb") or None, backdrop=m.get("art") or None)

    def find_movie(self, tmdb_id: int | None, title: str = "", edition: str = "") -> Movie | None:
        """Resolve a movie source: by TMDB id, then title; edition prefers a matching name."""
        movies, _ = self.list_movies()
        cands = [m for m in movies if tmdb_id and m.tmdb_id == tmdb_id] or [
            m for m in movies if tmdb_id and not m.tmdb_id and tmdb_of(m) == tmdb_id]
        if not cands and title:
            cands = [m for m in movies if m.title.lower() == title.lower()]
        if edition and len(cands) > 1:
            pref = [m for m in cands
                    if edition.lower() in f"{m.title} {m.key}".lower()  # a folder is in its key
                    or (m.file and edition.lower() in Path(m.file).stem.lower())]
            if pref:
                cands = pref
        return cands[0] if cands else None

    # -- episodes -------------------------------------------------------------
    def episodes(self, key: str, only: Collection[str] | None = None) -> list[Episode]:
        """The episodes of a show. `only`: the ids of those a cut takes, when the length of no
        other is needed: measuring a file can take a second or more. An episode it calls by
        another number is there a second time, under that one."""
        src, _, ident = key.partition(":")
        if src not in ("sonarr", "plex", "folder") or not ident:
            raise NotFoundError(f"bad series key {key}")
        name, some = f"eps:{key}", None
        if only is not None and not self.cache.peek(name):
            some = frozenset(only)
            name = f"{name} {' '.join(sorted(some))}"
        eps: list[Episode] = self._cached(name, partial(self._episodes_of, src, ident, some))
        if only is None:
            return eps
        have = {e.id for e in eps}
        by = {i: e for e in eps for i in e.other_ids if i in only and i not in have}
        return [*eps, *(replace(e, season=int(i[1:3]), number=int(i[4:]))
                        for i, e in sorted(by.items()))]

    def _episodes_of(self, src: str, ident: str,
                     only: frozenset[str] | None = None) -> list[Episode]:
        if src == "folder":
            root = Path(self.cfg.library.folder.path) / ident
            base = Path(self.cfg.library.folder.path).resolve()
            if not root.is_dir() or root.resolve().parent != base:
                raise NotFoundError(f"series folder {ident} not found")
            eps = scan.scan_series_dir(root)
        elif src == "sonarr":
            eps = self._sonarr_episodes(ident)
        else:
            eps = self._plex_episodes(ident)
        if todo := [e for e in eps if e.file and e.duration is None and self.prober
                    and (only is None or e.id in only or e.other_ids & only)]:
            with ThreadPoolExecutor(scan.READERS) as pool:  # a second or more for each file
                list(pool.map(self._measure, todo))
        return sorted(eps, key=lambda e: (e.season, e.number))

    def _measure(self, e: Episode) -> None:
        """Fills in how long an episode is. One that can't be read must not hide the series."""
        try:
            if e.file and self.prober and Path(e.file).is_file():
                e.duration = self.prober(e.file).get("duration") or None
        except Exception:  # noqa: BLE001 - see above
            e.duration = None

    def _sonarr_episodes(self, ident: str) -> list[Episode]:
        client = self.sonarr()
        if client is None or not ident.isdigit():
            raise NotFoundError("Sonarr is not configured")
        sid = int(ident)
        files = {f["id"]: f for f in client.episode_files(sid)}
        out = []
        for e in client.episodes(sid):
            f = files.get(e.get("episodeFileId"))
            runtime = _hms(((f or {}).get("mediaInfo") or {}).get("runTime"))
            out.append(Episode(
                season=e["seasonNumber"], number=e["episodeNumber"], title=e.get("title", ""),
                absolute=e.get("absoluteEpisodeNumber"),
                file=self._map(f["path"]) if f and f.get("path") else None,
                duration=runtime, air_date=e.get("airDate"),
            ))
        return out

    def _plex_episodes(self, ident: str) -> list[Episode]:
        client = self.plex()
        if client is None:
            raise NotFoundError("Plex is not configured")
        out = []
        for m in client.episodes(ident):
            media = (m.get("Media") or [{}])[0]
            part = (media.get("Part") or [{}])[0]
            ms = media.get("duration") or m.get("duration")
            out.append(Episode(
                season=m.get("parentIndex", 0), number=m.get("index", 0), title=m.get("title", ""),
                file=self._map(part["file"]) if part.get("file") else None,
                duration=ms / 1000 if ms else None, air_date=m.get("originallyAvailableAt"),
            ))
        return out


# -- one entry per show / file across sources -------------------------------------
def _title_key(title: str, year: int | None) -> tuple[str, int | None]:
    return ("".join(ch for ch in title.lower() if ch.isalnum()), year)


def same_show(shows: list[Series], about: dict[str, Any]) -> Series | None:
    """The show a cut file is about ({title, year?, tvdb_id?}), or None. Sources write one
    title in many ways ("Harbor: Lights", "Harbor - Lights"), and two shows can share it."""
    tvdb, year = about.get("tvdb_id"), about.get("year")
    if tvdb and (known := next((s for s in shows if s.tvdb_id == tvdb), None)):
        return known
    name = _title_key(about.get("title") or "", None)
    found = [s for s in shows if not (tvdb and s.tvdb_id) and any(
        _title_key(t, None) == name for t in (s.title, *s.alt_titles))]
    if year:  # sources can be a year apart about the same show
        found = [s for s in found if not s.year or abs(s.year - year) <= 1]
        found.sort(key=lambda s: abs(s.year - year) if s.year else 2)
    return found[0] if found and name[0] else None


def _has_specials(s: dict[str, Any]) -> int:
    return int(any(x.get("seasonNumber") == 0 for x in s.get("seasons") or []))


def _merge_series(items: list[Series]) -> list[Series]:
    """Drop later sources' copies of a show already listed (same TVDB id, else title + year).

    Sources come in priority order (Sonarr, Plex, folder); the kept entry
    picks up ids it lacked from the dropped copy.
    """
    kept: list[Series] = []
    by_tvdb: dict[int, Series] = {}
    by_title: dict[tuple[str, int | None], Series] = {}
    for s in items:
        tk = _title_key(s.title, s.year)
        hit = (by_tvdb.get(s.tvdb_id) if s.tvdb_id else None) or by_title.get(tk)
        if hit is not None and (not hit.tvdb_id or not s.tvdb_id or hit.tvdb_id == s.tvdb_id):
            hit.tvdb_id = hit.tvdb_id or s.tvdb_id
            hit.tmdb_id = hit.tmdb_id or s.tmdb_id
            hit.episode_count = hit.episode_count or s.episode_count
            hit.episode_total = hit.episode_total or s.episode_total
            hit.season_count = hit.season_count or s.season_count
            hit.collections = list(dict.fromkeys([*hit.collections, *s.collections]))
            hit.genres = hit.genres or s.genres
            hit.poster = hit.poster or s.poster
            hit.backdrop = hit.backdrop or s.backdrop
            if hit.tvdb_id:
                by_tvdb.setdefault(hit.tvdb_id, hit)
            continue
        kept.append(s)
        if s.tvdb_id:
            by_tvdb.setdefault(s.tvdb_id, s)
        by_title.setdefault(tk, s)
    return kept


def _remote_image(images: list[dict[str, Any]] | None, cover: str) -> str | None:
    """Radarr/Sonarr's TMDB/TVDB URL for a cover type. Their local `url` is a
    /MediaCover path only the *arr can serve; the remote one the browser can load."""
    for img in images or []:
        if img.get("coverType") == cover and str(img.get("remoteUrl", "")).startswith("https://"):
            return str(img["remoteUrl"])
    return None


def _by_title(m: Movie) -> str:
    return m.title.lower()


def _shown(lists: list[list[Movie]], own: set[str], hidden: set[str]) -> list[Movie]:
    """Copies of every source's films, without the virtual movies' files (`own`) and without
    the collections that are categories (`hidden`)."""
    out = [copy.copy(m) for films in lists for m in films
           if not (own and m.source == "plex" and m.file and tail(m.file) in own)]
    if hidden:
        for m in out:
            m.collections = [c for c in m.collections if c not in hidden]
    return out


def _file_key(path: str) -> str:
    # Radarr and Plex may spell one file with different separators (a Windows
    # server, a path mapping); on Linux normpath leaves backslashes alone.
    return os.path.normcase(os.path.normpath(path.replace("\\", "/")))


def _merge_movies(items: list[Movie]) -> list[Movie]:
    """One entry per file: Radarr's, with Plex's collections, tmdb id and runtime added.

    Two files of one film (Theatrical and Extended) stay two entries. An
    entry with no file (Radarr still wanting it) is dropped when another
    source has the film on disk, and replaced by that copy.
    """
    kept: dict[int, Movie] = {}  # id(movie) -> movie, in insertion order
    by_file: dict[str, Movie] = {}
    fileless: dict[object, Movie] = {}
    # tmdb / title-year id -> kept movies with a file: lookups stay O(1) per movie
    # (scanning every kept movie per new file took seconds on a 1,400-film library)
    on_disk_by_id: dict[object, list[Movie]] = {}

    def ids(m: Movie) -> list[object]:
        return ([("tmdb", m.tmdb_id)] if m.tmdb_id else []) + [_title_key(m.title, m.year)]

    def with_file(m: Movie) -> list[Movie]:
        seen: dict[int, Movie] = {}
        for i in ids(m):
            for k in on_disk_by_id.get(i, []):
                if id(k) in kept:
                    seen[id(k)] = k
        return list(seen.values())

    def absorb(into: Movie, other: Movie) -> None:
        into.tmdb_id = into.tmdb_id or other.tmdb_id
        into.duration = into.duration or other.duration
        into.collections = list(dict.fromkeys([*into.collections, *other.collections]))
        into.poster = into.poster or other.poster
        into.backdrop = into.backdrop or other.backdrop
        into.plex_key = into.plex_key or other.plex_key
        into.tmdb_collection = into.tmdb_collection or other.tmdb_collection
        into.genres = into.genres or other.genres

    for m in items:
        if m.file:
            fk = _file_key(m.file)
            if fk in by_file:
                absorb(by_file[fk], m)
                continue
            stale = next((fileless.pop(i) for i in ids(m) if i in fileless), None)
            if stale is None:
                # a file renamed since Radarr last looked: its path is gone, this one is real
                stale = next((k for k in with_file(m)
                              if not os.path.exists(k.file or "") and os.path.exists(m.file)), None)
                if stale is not None:
                    by_file.pop(_file_key(stale.file or ""), None)
            if stale is not None:
                kept.pop(id(stale), None)
                for i in ids(stale):
                    fileless.pop(i, None)
                absorb(m, stale)
            kept[id(m)] = m
            by_file[fk] = m
            for i in ids(m):
                on_disk_by_id.setdefault(i, []).append(m)
            continue
        if with_file(m) or any(i in fileless for i in ids(m)):
            continue
        kept[id(m)] = m
        for i in ids(m):
            fileless[i] = m
    return list(kept.values())
