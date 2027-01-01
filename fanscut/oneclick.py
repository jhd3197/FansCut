"""One button from a cut to a finished movie: what a cut takes from each film, and adding,
lining up and building it in one go. The page shows no scene names, so it gives nothing away."""

from __future__ import annotations

import contextlib
import json
import time
from pathlib import Path
from typing import Any

from marcarr.common.errors import AppError, ClientError, NotFoundError

from . import community, onelook, tvcollection
from .art import art_ref
from .core import Core, TimelineCtx
from .library import known
from .preview import Previews
from .render import ffmpeg
from .render.plan import Quality
from .timeline import effects, room
from .timeline import recipe as tl_recipe
from .virtual.check import LANGUAGES, language_code

LOOK_AGAIN = 900  # seconds a cut read from GitHub is kept
LONG_MOVIE = 3600.0  # seconds; a longer one can take hours to make, so it is asked for by itself
GOING = ("queued", "running")


def _recipe_poster(doc: dict[str, Any]) -> str:
    poster = str(doc.get("poster") or "")
    return poster if poster.startswith("https://") else ""


class OneClick:
    def __init__(self, core: Core):
        self.core = core
        self._read: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
        self.previews = Previews(core, self._newest)

    # -- before it is made ----------------------------------------------------------------
    @onelook.once()
    def look(self, url: str, extra: str = "") -> dict[str, Any]:
        """Browse a repository without installing anything or probing unchosen TV films."""
        repo, path = community.parse_repo(url), extra or community.MAIN
        listing = self._collection(repo) if tvcollection.PATH_RE.fullmatch(path) else None
        doc = self._document(repo, path, listing)
        if not extra and doc.get("collection"):
            return self._picker(repo, self._collection(repo))
        key = self._series_key(doc)
        row = self._added(repo, path)
        seen = self._view(doc, key)
        details = {}
        if listing:
            chosen = tvcollection.entry(listing, path)
            details["collection_entry"] = {**chosen, "title": listing["title"]}
        return {**seen, **self._how_long(doc, key, seen["runtime"]),
                "no_room": None if seen["made"] else self._no_room("", (doc, key, {})),
                "sound": self._sound(doc, key),
                "repo": repo.url, "installed": row, "updated": "",
                "extra_of": self._came_with(repo) if extra and not listing else None, **details,
                "waits": self.core.built_in_plex.trailers.waits(doc),
                "poster": _recipe_poster(doc)}

    def _picker(self, repo: community.Repo, listing: dict[str, Any]) -> dict[str, Any]:
        # Installs can change between two visits, even if the manifest is still cached.
        rows = self.core.db.query("SELECT path, timeline_id FROM installs WHERE repo = ?"
                                  " COLLATE NOCASE", (repo.slug,))
        added = {row["path"]: row["timeline_id"] for row in rows}
        episodes = [{**e, "installed": added.get(e["recipe"]),
                     "songs_installed": added.get(e.get("songs"))} for e in listing["episodes"]]
        return {"title": listing["title"], "repo": repo.url,
                "collection": {**listing, "episodes": episodes}}

    def _collection(self, repo: community.Repo) -> dict[str, Any]:
        if self._document(repo, community.MAIN).get("collection") != tvcollection.MANIFEST:
            raise community.CommunityError("This cut has no TV edition")
        return self._document(repo, tvcollection.MANIFEST)

    def _document(self, repo: community.Repo, path: str,
                  listing: dict[str, Any] | None = None) -> dict[str, Any]:
        if tvcollection.PATH_RE.fullmatch(path):
            listing = listing or self._collection(repo)
            tvcollection.entry(listing, path)  # before any request for the selected file
        kept = self._read.get((repo.slug, path))
        manifest = self._read.get((repo.slug, tvcollection.MANIFEST)) if listing else None
        if (kept and time.time() - kept[0] < LOOK_AGAIN
                and (not listing or (manifest and kept[0] >= manifest[0]))):
            return kept[1]
        raw = self.core._github().newest(repo, path)
        if path == tvcollection.MANIFEST:
            doc = tvcollection.read(raw, repo)
        else:
            doc = community.read_cut(raw, repo, path, self.core._fill_movie_durations,
                                     collection=listing)
        if len(self._read) >= 128:  # Don't retain thousands of visited episode timelines.
            self._read.pop(next(iter(self._read)), None)
        self._read[repo.slug, path] = (time.time(), doc)
        return doc

    def _newest(self, repo: community.Repo, path: str) -> tuple[dict[str, Any], str]:
        """(a cut file of the repo as it is now, the key of its show or film here)."""
        doc = self._document(repo, path)
        return doc, self._series_key(doc)

    def _series_key(self, doc: dict[str, Any]) -> str:
        try:
            return self.core._timeline_key(doc)  # episodes are found by their show's key
        except AppError:
            return ""  # nothing of it is here

    def _came_with(self, repo: community.Repo) -> dict[str, Any]:
        """The main cut of a repo, for the page of one of its extras. No id: it isn't added."""
        tid, title = self.core.main_cut(repo.slug)
        if not tid:
            with contextlib.suppress(AppError):
                title = self._newest(repo, community.MAIN)[0]["title"]
        return {"id": tid, "title": title}

    def _added(self, repo: community.Repo, path: str) -> str | None:
        row = self.core.db.one("SELECT timeline_id FROM installs WHERE repo = ? COLLATE NOCASE"
                               " AND path = ?", (repo.slug, path))
        return str(row["timeline_id"]) if row else None

    @onelook.once()
    def extras(self, url: str) -> list[dict[str, Any]]:
        """What else there is in the repo of a cut: its trailer, its songs. The ones in My cuts
        as they are there, the others as they are on GitHub."""
        repo = community.parse_repo(url)
        main = self._added(repo, community.MAIN)
        listed = (self.core._timeline_ctx(main)[0] if main
                  else self._newest(repo, community.MAIN)[0]).get("extras", [])
        out = []
        for path in listed:
            tid = self._added(repo, path)
            try:
                doc, key = (self.core._timeline_ctx(tid)[:2] if tid else self._newest(repo, path))
            except community.GitHubBusy:
                raise
            except AppError:
                continue  # it isn't there, or it is no cut: the others still are
            seen = self._view(doc, key)
            when = tid and self.core.db.one("SELECT updated_at FROM timelines WHERE id = ?", (tid,))
            out.append({**{k: seen[k] for k in ("title", "tagline", "type", "made", "runtime",
                                            "show")},
                        "file": path, "installed": tid,
                        "poster": "" if tid else _recipe_poster(doc),
                        "own_page": seen["type"] == "movie" and seen["runtime"] > LONG_MOVIE,
                        "updated": when["updated_at"] if when else "",
                        "seconds": self._how_long(doc, key, seen["runtime"])["seconds"],
                        "films": [{k: f[k] for k in ("src", "title", "have", "optional")}
                                  for f in seen["films"]]})
        return out

    @onelook.once()
    def of(self, tid: str) -> dict[str, Any]:
        """The same for a cut that is in My cuts."""
        doc, key, report = self.core._timeline_ctx(tid)
        row = self.core.db.one("SELECT repo, path FROM installs WHERE timeline_id = ?", (tid,))
        when = self.core.db.one("SELECT updated_at FROM timelines WHERE id = ?", (tid,))
        seen = self._view(doc, key)
        long, no_room = self._how_long(doc, key, seen["runtime"]), None
        going = self._going(tid).values()
        if any(p.get("quality") == "fast" for p in going):
            fast = self.core.timeline_estimate(tid, ctx=(doc, key, report))["fast"]
            long["seconds"] = fast["seconds"] if fast else long["seconds"]
        elif not going and not seen["made"]:
            no_room = self._no_room(tid, (doc, key, report))
        main = self.core.main_cut(doc["extra_of"]) if doc.get("extra_of") else None
        # My cuts must also know that Plex would add this TV film as a movie.
        path = row["path"] if row else ""
        film = tvcollection.PATH_RE.fullmatch(path)
        return {**seen, **long, "no_room": no_room, "sound": self._sound(doc, key),
                **({"collection_entry": {"path": path}} if film else {}),
                "installed": tid,
                "extra_of": {"id": main[0], "title": main[1]} if main else None,
                "waits": self.core.built_in_plex.trailers.waits(doc),
                "updated": when["updated_at"] if when else "",
                "repo": f"https://github.com/{row['repo']}" if row else None}

    def _view(self, doc: dict[str, Any], key: str) -> dict[str, Any]:
        """Each film with the stretches of it that stay: [from, to] in thousandths of the film,
        then where that stretch starts in the movie, in thousandths of the movie. Scenes that
        are off unless asked for are left out, as they are in the movie."""
        files, scenes = self.core.kept_scenes(doc, key)
        kept = [(g["src"], float(g["start"]), float(g["end"]),
                 effects.out_duration(float(g["start"]), float(g["end"]), g)) for g in scenes]
        runtime = sum(n for *_seg, n in kept) or 1.0
        stretches: dict[str, list[tuple[float, float, float]]] = {}
        at = 0.0
        for src, a, b, n in kept:
            stretches.setdefault(src, []).append((a, b, at))
            at += n
        films = []
        for src, segs in stretches.items():
            s = doc["sources"][src]
            path, length = files.get(src, (None, None))
            whole = float(s.get("duration") or length or max(b for _a, b, _at in segs))
            edition = s.get("edition") or ""
            movie = (self.core.library.find_movie(s.get("tmdb"), edition=edition)
                     if s.get("kind") == "movie" else None)
            films.append({
                "src": src, "title": known.called(
                    s, s.get("title") or s.get("note") or (movie.title if movie else ""))
                or self._listed(s.get("tmdb")) or src,
                "edition": edition, "have": bool(path), "optional": bool(s.get("optional")),
                "unsure": bool(path and movie and edition
                               and edition.lower() not in
                               f"{movie.title} {Path(path).stem}".lower()),
                "key": movie.key if movie else None, "tmdb": s.get("tmdb"),
                "art": art_ref(movie) if movie else None,
                "length": round(whole), "kept": round(sum(b - a for a, b, _at in segs)),
                "bands": [[round(a / whole * 1000, 1), round(min(b / whole, 1) * 1000, 1),
                           round(at / runtime * 1000, 1)] for a, b, at in segs]})
        credits = doc.get("credits") or {}
        made = self.core.made.find(doc, key)
        return {"title": doc["title"], "tagline": doc.get("tagline") or "",
                "type": tl_recipe.cut_type(doc), "extras": len(doc.get("extras", [])),
                "made": str(made.parent) if made else "",  # where a finished one is
                "by": credits.get("author") or "", "parts": len(doc["parts"]),
                "runtime": round(runtime) if kept else 0, "films": films,
                "show": self._show(doc, key)}

    def _show(self, doc: dict[str, Any], key: str) -> dict[str, Any] | None:
        """The show of a cut that is made from episodes only."""
        if any(s.get("kind") == "movie" for s in doc["sources"].values()):
            return None
        with contextlib.suppress(NotFoundError, ClientError):
            here = self.core.library.get_series(key)
            return {"title": here.title, "art": art_ref(here)}
        named = self.core.show_called(doc) or doc["series"]
        return {"title": str(named.get("title") or ""), "art": None}

    def _sound(self, doc: dict[str, Any], key: str) -> dict[str, Any] | None:
        """The languages every file here has sound in, and the one it gets as things are. None:
        there is nothing to choose."""
        spoken: list[list[str]] = []
        for f in (f for f, _d in self.core._source_files(key, doc).values() if f):
            try:
                tracks = self.core.prober(f).get("audio_tracks") or []
            except Exception:  # noqa: BLE001 - gone or unreadable: making it says so
                continue
            spoken.append([language_code(t.get("language") or "und") for t in tracks])
        first = spoken[0] if spoken else []
        both = [c for c in dict.fromkeys(first) if c != "und" and all(c in s for s in spoken)]
        if len(both) < 2:
            return None
        wanted = language_code(self.core.cfg.render.language)
        return {"now": wanted if wanted in both else first[0] if first[0] in both else "",
                "languages": [{"code": c, "name": LANGUAGES.get(c, c.upper())} for c in both]}

    def _listed(self, tmdb: int | None) -> str:
        """What the community list calls a film that isn't here. A cut's file may only have its
        number, and nobody can look for a film called FILM1."""
        return next((s["title"] for e in (self.core._index() if tmdb else [])
                     for s in e["sources"] if s.get("tmdb") == tmdb), "")

    def _how_long(self, doc: dict[str, Any], key: str, runtime: float) -> dict[str, Any]:
        """Seconds to make it, and on the graphics card when there is one that isn't used."""
        core = self.core
        videos = []
        for f in (f for f, _d in core._source_files(key, doc).values() if f):
            try:
                videos.append(core.prober(f).get("video") or {})
            except Exception:  # noqa: BLE001 - gone or unreadable: making it says so
                continue
        if not videos:
            return {"seconds": None, "card": None}
        res = core._res_class(max(int(v.get("height") or 0) for v in videos))
        heavy = (any(v.get("hdr") not in (None, "", "SDR") for v in videos)
                 or core.cfg.ffmpeg.video_codec == "hevc")
        on = core.cfg.ffmpeg.nvenc

        def takes(gpu: bool) -> int:
            return round(runtime / core.encode_speed(res, heavy, gpu)[0] + 10)

        card = None if on or not ffmpeg.card_works(core.cfg.ffmpeg, heavy) else takes(True)
        return {"seconds": takes(on), "card": card}

    def _no_room(self, tid: str, ctx: TimelineCtx) -> dict[str, Any] | None:
        """Why the movie doesn't fit on the disk, and how long the smaller one takes when that
        does: `card` is on the graphics card, as in _how_long. None: there is room, or nobody
        can tell."""
        why = self.core.timeline_no_room(tid, ctx)
        if not why:
            return None
        est = self.core.timeline_estimate(tid, ctx=ctx)
        fast, card = est["fast"], est["card"]
        return {"why": why, "fast": {"seconds": fast["seconds"], "bytes": fast["bytes"],
                                     "card": card["fast"] if card else None}
                if fast and not fast["no_room"] else None}

    # -- making it ------------------------------------------------------------------------
    def make(self, url: str | None, tid: str | None, to_plex: bool,
             quality: Quality = "best", extra: str = "") -> dict[str, Any]:
        """Add the cut when it isn't there yet, line its films up and build it. Both are jobs,
        so it goes on when the page is closed. One that is being made already is left alone,
        and one that is finished only goes into Plex."""
        core = self.core
        if url:
            tid = core.install_cut(url, extra=extra)["id"]
        if not tid:
            raise AppError("say which cut to make")
        row = core.db.one("SELECT title FROM timelines WHERE id = ?", (tid,))
        if row is None:
            raise NotFoundError(f"timeline {tid} not found")
        jobs = self.going(tid)
        if not jobs:
            into_plex = to_plex and self._fits_plex(tid)
            if self._is_made(tid):
                if into_plex and not core.built_in_plex.view(tid)["added"]:
                    core.built_in_plex.submit(tid)
                return {"id": tid, "title": row["title"], "jobs": [], "made": True}
            if why := core.timeline_no_room(tid, quality=quality):
                raise AppError(room.FULL + why)
            if not core.timeline_sync_report(tid):
                jobs.append(core.submit_timeline_sync(tid)["id"])
            jobs.append(core.submit_timeline_render(tid, require_sync=False, quality=quality,
                                                    to_plex=into_plex)["id"])
        return {"id": tid, "title": row["title"], "jobs": jobs, "made": False}

    def make_extras(self, url: str, to_plex: bool) -> dict[str, Any]:
        """The same for all the other cuts in the repo of a cut that aren't made yet, the shortest
        first. One that can't be made doesn't hold up the others. A long movie is only made from
        its own page."""
        core, repo = self.core, community.parse_repo(url)
        started: list[str] = []
        failed: list[dict[str, str]] = []
        branch = sha = ""
        for e in sorted(self.extras(url), key=lambda e: e["runtime"]):
            tid = e["installed"]
            if (e["own_page"] or (tid and (e["made"] or self.going(tid)))
                    or any(not f["have"] and not f["optional"] for f in e["films"])):
                continue
            try:
                if not tid:
                    if not sha:  # once: GitHub counts each question
                        branch, sha = core._github().head(repo)
                    tid = core._install(repo, branch, sha, e["file"])["id"]
                started.append(self.make(None, tid, to_plex)["id"])
            except community.GitHubBusy as exc:
                if not started:
                    raise
                failed.append({"title": e["title"], "why": str(exc)})
                break
            except AppError as exc:
                failed.append({"title": e["title"], "why": str(exc)})
        return {"started": started, "failed": failed}

    def _is_made(self, tid: str) -> bool:
        doc, key, _report = self.core._timeline_ctx(tid)
        return self.core.made.find(doc, key) is not None

    def _fits_plex(self, tid: str) -> bool:
        doc, _key, _report = self.core._timeline_ctx(tid)
        return (self.core.in_plex.set_up() and len(doc["parts"]) == 1
                and not self.core.built_in_plex.trailers.waits(doc))

    def going(self, tid: str) -> list[str]:
        """The jobs that are making this cut now."""
        return list(self._going(tid))

    def _going(self, tid: str) -> dict[str, dict[str, Any]]:
        """The same, each with what was asked for."""
        rows = self.core.db.query("SELECT id, payload FROM jobs WHERE kind IN "
                                  "('timeline_sync', 'timeline_render') AND status IN (?, ?)",
                                  GOING)
        asked = {r["id"]: json.loads(r["payload"]) for r in rows}
        return {i: p for i, p in asked.items() if p.get("timeline_id") == tid}
