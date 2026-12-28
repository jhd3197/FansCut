"""Sharing with the community: send a cut to it, and add someone else's.

What is shared is a cut file (timeline/recipe.py): which films or episodes play, from where to
where, and fingerprints that find the same places in other releases. No video, no cover, no
file names. The service that keeps them is in `community/`; `community.share_url` says where
it runs. When it does not answer, nobody is asked to share anything."""

from __future__ import annotations

import contextlib
import datetime as _dt
import hashlib
import json
import re
import secrets
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import requests
from marcarr.common.clients import read_capped
from marcarr.common.errors import AppError, NotFoundError

from .library.service import same_show
from .schema import dumps
from .timeline import recipe, teaser
from .virtual import finder, sharing
from .virtual.plex import ITEM

if TYPE_CHECKING:
    from marcarr.common.jobs import JobContext

    from .core import Core

KIND = "share"
KINDS = {"virtual": "virtuals", "timeline": "timelines"}  # what can be shared, and its table
FRESH, AWAY = 600.0, 120.0  # seconds the list is good for; and until it is tried again
AGAIN = 10.0  # ... and when somebody opens a cut that is not in it
MAX_LIST = 8_000_000
MAX_NAME, MAX_NOTE, MAX_BY = 80, 300, 40
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
# The same as in community/cut.js, so that it is said before the cut is prepared
LINK_RE = re.compile(r"://|\bwww\.|\b[a-z0-9-]+\."
                     r"(com|net|org|io|xyz|info|ru|cn|top|shop|site|online|link|gg|tv|app)\b", re.I)
KEPT = ("schema", "kind", "title", "series", "sources", "parts", "toggles", "variants")
WORDS = ("desc", "note")  # what a scene's maker wrote on it: stays here
GONE = "The community can't be reached right now. Try again later"


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def _said(v: str, what: str, most: int, empty: bool = False) -> str:
    v = " ".join(v.split())
    if not v and not empty:
        raise AppError(f"Give it a {what}")
    if len(v) > most:
        raise AppError(f"The {what} is over {most} characters")
    if LINK_RE.search(v):
        raise AppError(f"The {what} can't have a link in it")
    return v


def _text(v: Any, most: int, empty: bool = False) -> str:
    if not isinstance(v, str) or len(v) > most or any(ord(c) < 32 for c in v) \
            or not (v.strip() or empty):
        raise ValueError("bad text")
    return v.strip()


def _whole(v: Any) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 0 < v < 10 ** 10:
        raise ValueError("bad number")
    return v


def _source(raw: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"title": _text(raw["title"], 200)}
    if "episodes" in raw:  # a show, by its TVDB id when that is known, or by title and year
        return out | {k: _whole(raw[k]) for k in ("episodes", "year", "tvdb") if k in raw}
    out["tmdb"] = _whole(raw["tmdb"])
    if raw.get("edition"):
        out["edition"] = _text(raw["edition"], 50)
    return out | ({"optional": True} if raw.get("optional") is True else {})


def read_list(doc: Any) -> list[dict[str, Any]]:
    """The entries of the community's list, checked. A bad one is left out."""
    if not isinstance(doc, dict) or doc.get("schema") != 1 or not isinstance(doc.get("cuts"), list):
        raise ValueError("not a list of cuts")
    out = []
    for raw in doc["cuts"][:2000]:
        try:
            if not ID_RE.match(raw["id"]) or raw["made"] not in ("joined", "scenes"):
                continue
            out.append({"id": raw["id"], "made": raw["made"], "name": _text(raw["name"], MAX_NAME),
                        "teaser": raw.get("type") == "teaser",
                        "by": _text(raw.get("by", ""), MAX_BY, True),
                        "note": _text(raw.get("note", ""), MAX_NOTE, True),
                        "count": _whole(raw["count"]), "seconds": _whole(raw["seconds"]),
                        "at": _text(raw.get("at", ""), 10, True),
                        "sources": [_source(s) for s in raw["sources"][:200]]})
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return out


def _needs(sources: list[dict[str, Any]], made: str) -> str:
    """What the user lacks for a cut, in a sentence. "" = nothing."""
    need = [s for s in sources if not s.get("optional")]
    show = next((s for s in need if "episodes" in s), None)
    if show and show["have"] < show["episodes"]:
        return (f"You have {show['have']} of its {show['episodes']} episodes" if show["have"]
                else f"You don't have {show['title']}")
    films = [s for s in need if "tmdb" in s]
    gone = [s["title"] for s in films if not s["have"]]
    if not gone:
        return ""
    if len(gone) == 1:
        return f"You don't have {gone[0]}"
    return (f"You have {len(films) - len(gone)} of its {len(films)} films" if len(gone) < len(films)
            else f"You have none of its {len(films)} films")


def _signature(cut: dict[str, Any]) -> str:
    """Changes when what would be sent does. Without the fingerprints: they take long to make,
    and follow from the rest."""
    parts = [[{k: v for k, v in s.items() if k not in ("anchors", *WORDS)} for s in p["segments"]]
             for p in cut["parts"]]
    facts = dumps([parts, cut.get("toggles"), cut.get("variants")])
    return hashlib.sha256(facts.encode()).hexdigest()[:24]


class Shares:
    def __init__(self, core: Core):
        self.core = core
        # (where from, when, its entries, did it answer?)
        self._seen: tuple[str, float, list[dict[str, Any]], bool] = ("", 0.0, [], False)

    # -- talking to the service ---------------------------------------------------------
    @property
    def _url(self) -> str:
        cfg = self.core.cfg.community
        return "" if cfg.offline else cfg.share_url.rstrip("/")

    def _ask(self, method: str, path: str, key: str = "", body: Any = None,
             most: int = recipe.MAX_BYTES) -> Any:
        """The service's answer, or an AppError in words for the user."""
        if not self._url:
            raise AppError("Sharing is turned off in FansCut's settings")
        headers = {"User-Agent": "FansCut", "Accept": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = dumps(body).encode()
        try:
            with (self.core.session or requests).request(
                    method, f"{self._url}{path}", data=data, headers=headers, stream=True,
                    timeout=(8, 30), allow_redirects=False) as r:
                sent = read_capped(r, most)
                doc = json.loads(sent) if sent else None
                status = r.status_code
        except (requests.RequestException, ValueError) as exc:
            raise AppError(GONE) from exc
        if status == 404:
            raise NotFoundError("This cut is not in the community any more")
        if status >= 400 or doc is None:
            said = doc.get("detail") if isinstance(doc, dict) else None
            if status >= 500 or not isinstance(said, str):
                raise AppError(GONE)
            raise AppError(f"The community didn't take it: {said[:200]}")
        return doc

    def listed(self, most: float = 0) -> tuple[list[dict[str, Any]], bool]:
        """(the shared cuts, does the service answer?). The last list stays while it is away.
        `most`: how many seconds old it may be at most."""
        url, (was, at, entries, up) = self._url, self._seen
        if not url:
            return [], False
        if was == url and time.monotonic() - at < (most or (FRESH if up else AWAY)):
            return entries, up
        try:
            entries, up = read_list(self._ask("GET", "/index.json", most=MAX_LIST)), True
        except (AppError, ValueError):
            entries, up = (entries if was == url else []), False
        self._seen = (url, time.monotonic(), entries, up)
        return entries, up

    def _relist(self, cid: str, entry: dict[str, Any] | None) -> None:
        """Show what was just sent or taken down at once, whatever the list still says."""
        url, at, entries, up = self._seen
        self._seen = (url, at, [*([entry] if entry else []),
                                *(e for e in entries if e["id"] != cid)], up)

    # -- what the user has to do with it --------------------------------------------------
    def _row(self, ref: str) -> dict[str, Any]:
        row = self.core.db.one("SELECT * FROM shares WHERE ref = ?", (ref,))
        return {**dict(row), "doc": json.loads(row["doc"])} if row else {
            "ref": ref, "cut": "", "key": "", "doc": {}}

    def _save(self, ref: str, **new: Any) -> None:
        row = {**self._row(ref), **new}
        self.core.db.execute(
            "INSERT OR REPLACE INTO shares (ref, cut, key, doc, updated_at) VALUES (?,?,?,?,?)",
            (ref, row["cut"], row["key"], dumps(row["doc"]), _now()))

    def _there(self) -> dict[str, dict[str, str]]:
        """{ref: {kind, id, title}} of every cut the user has that could be shared."""
        return {f"{kind}:{r['id']}": {"kind": kind, "id": r["id"], "title": r["title"]}
                for kind, table in KINDS.items()
                for r in self.core.db.query(f"SELECT id, title FROM {table}")}  # noqa: S608

    def refs(self) -> dict[str, str]:
        """{ref: id in the community} of the cuts the user shared, for My cuts."""
        return {r["ref"]: r["cut"] for r in self.core.db.query(
            "SELECT ref, cut FROM shares WHERE cut != '' AND key != ''")}

    def asks(self) -> list[dict[str, Any]]:
        """The cuts to ask about, "Want to share it?": they play in Plex or are built, the user
        made them, and was not asked before."""
        entries, up = self.listed()
        if not up or not self.core.cfg.community.ask:
            return []
        there = self._there()
        known = {r["ref"] for r in self.core.db.query("SELECT ref FROM shares")}
        out = []
        for item in self.core.plex_items(ITEM):
            ref = f"virtual:{item['ref']}"
            if ref not in there or ref in known:
                continue
            doc = self._doc("virtual", item["ref"])
            films = {f.get("tmdb") for f in doc["films"]}
            if doc.get("cut") or not doc.get("series") and (None in films or any(
                    {s.get("tmdb") for s in e["sources"]} == films
                    for e in entries if e["made"] == "joined")):
                continue  # from someone's cut file, with an unknown film, or shared already
            out.append({**there[ref], "count": len(doc["films"]),
                        "noun": "episode" if doc.get("series") else "film", "plays": True})
        installed = {r["timeline_id"] for r in self.core.db.query(
            "SELECT timeline_id FROM installs")}
        for job in self.core.jobs.list(limit=200):
            tid = str(job["payload"].get("timeline_id", ""))
            ref = f"timeline:{tid}"
            if job["kind"] != "timeline_render" or job["status"] != "done" or ref in known \
                    or ref not in there or tid in installed:
                continue
            known.add(ref)
            out.append({**there[ref], "count": self._scenes(tid), "noun": "scene",
                        "plays": False})
        return out

    def _doc(self, kind: str, xid: str) -> dict[str, Any]:
        row = self.core.db.one(f"SELECT doc FROM {KINDS[kind]} WHERE id = ?", (xid,))  # noqa: S608
        if row is None:
            raise NotFoundError("That cut is not here any more")
        doc: dict[str, Any] = json.loads(row["doc"])
        return doc

    def _scenes(self, tid: str) -> int:
        return sum(len(p["segments"]) for p in self._doc("timeline", tid)["parts"])

    def later(self, kind: str, xid: str) -> None:
        """"Not now": it is not asked again. The share page stays there for it."""
        ref = self._ref(kind, xid)
        if not self._row(ref)["key"]:
            self._save(ref)

    # -- the community page ---------------------------------------------------------------
    def view_all(self) -> dict[str, Any]:
        """The shared cuts, each with what this library has for it, and the cuts to ask about."""
        entries, up = self.listed()
        return {"up": up, "on": bool(self._url), "cuts": self._cuts(entries), "asks": self.asks()}

    def view_one(self, cid: str) -> dict[str, Any]:
        """One shared cut. Someone may have been sent a link to a cut that is newer than the
        list here, so one that is not in it is looked for again."""
        for most in (0, AGAIN):
            entries, up = self.listed(most)
            entry = next((e for e in entries if e["id"] == cid), None)
            if entry:
                return self._cuts([entry])[0]
        raise NotFoundError("This cut isn't shared, or not any more" if up else GONE)

    def _cuts(self, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        from .browse import art_ref

        shows = self.core.library.list_series()[0] if entries else []
        movies = self.core.library.list_movies()[0] if entries else []
        # the same films each kind finds when it is made: joining also goes by title and year
        films = {"joined": finder.by_tmdb(movies),
                 "scenes": {m.tmdb_id: m for m in movies if m.tmdb_id and m.file}}
        there = self._there()
        mine, added = {}, {}
        for r in self.core.db.query("SELECT ref, cut, key FROM shares WHERE cut != ''"):
            if r["key"]:
                mine[r["cut"]] = there.get(r["ref"])
            elif r["ref"] in there:
                added[r["cut"]] = there[r["ref"]]
        seen: dict[Any, Any] = {}

        def show_of(s: dict[str, Any]) -> Any:
            about = {"title": s["title"], "year": s.get("year"), "tvdb_id": s.get("tvdb")}
            key = tuple(about.values())
            if key not in seen:
                seen[key] = same_show(shows, about)
            return seen[key]
        out = []
        for e in entries:
            sources, art = [], []
            for s in e["sources"]:
                hit: Any = (show_of(s) if "episodes" in s
                            else films[e["made"]].get(s["tmdb"]))
                have = int(hit is not None)  # films; or how many of the episodes
                if hit and "episodes" in s:
                    have = min(hit.episode_count, s["episodes"])
                sources.append({**s, "have": have, "key": hit.key if hit else None})
                if hit:
                    art.append(art_ref(hit))
            needs = _needs(sources, e["made"])
            out.append({**e, "sources": sources, "art": art, "needs": needs,
                        "status": "ready" if not needs else
                        "partly" if any(s["have"] for s in sources) else "missing",
                        "mine": e["id"] in mine, "here": mine.get(e["id"]) or added.get(e["id"]),
                        "url": f"{self._url}/{e['id']}"})
        return out

    # -- sharing one ----------------------------------------------------------------------
    def _ref(self, kind: str, xid: str) -> str:
        if kind not in KINDS or not self.core.db.one(
                f"SELECT 1 FROM {KINDS[kind]} WHERE id = ?", (xid,)):  # noqa: S608
            raise NotFoundError("That cut is not here any more")
        return f"{kind}:{xid}"

    def _plan(self, kind: str, xid: str) -> dict[str, Any]:
        """What would be sent, without the fingerprints."""
        if kind == "virtual":
            return self.core.virtual.cut_plan(xid)[0]
        return self._clean(self._doc(kind, xid), self._series(xid))

    def _series(self, tid: str) -> str:
        row = self.core.db.one("SELECT series_key FROM timelines WHERE id = ?", (tid,))
        return str(row["series_key"]) if row else ""

    def _clean(self, doc: dict[str, Any], key: str) -> dict[str, Any]:
        """A scene cut as it is shared: with its films by name, and without the notes, links
        and credits its maker kept in it."""
        doc = {k: doc[k] for k in KEPT if k in doc}
        if not any(p["segments"] for p in doc["parts"]):
            raise AppError("There is no scene in it yet")
        files = self.core._source_files(key, doc)
        used = {s for p in doc["parts"] for seg in p["segments"]
                for s in (seg["src"], (seg.get("audio") or {}).get("src")) if s}
        used |= {s for t in doc.get("toggles", []) for s in t["needs"]}
        sources = {}
        for src, about in doc["sources"].items():
            if src not in used:
                continue
            film = self.core.library.find_movie(
                about["tmdb"], edition=about.get("edition", "")) \
                if about.get("kind") == "movie" else None
            name = film.title if film else about.get("note") or src
            if not files.get(src, (None, None))[0] and not about.get("optional"):
                raise AppError(f"{name} is not in your library, so its places can't be "
                               "written down")
            sources[src] = {**about, "note": name[:200]}
        series = dict(doc["series"])
        if any(s.get("kind") != "movie" for s in sources.values()):
            show = self.core.library.get_series(key)
            series = {"title": show.title} | {
                k: v for k, v in (("year", show.year), ("tvdb_id", show.tvdb_id)) if v}
        parts = [{**p, "segments": [{k: v for k, v in seg.items() if k not in WORDS}
                                    for seg in p["segments"]]}
                 for p in doc["parts"] if p["segments"]]
        return {**doc, "series": series, "sources": sources, "parts": parts}

    @staticmethod
    def _rows(cut: dict[str, Any], joined: bool) -> list[dict[str, Any]]:
        """What people get, for the share page: where each film starts and stops, or how many
        scenes come from it."""
        names = {src: s.get("note") or src for src, s in cut["sources"].items()}
        segments = [seg for p in cut["parts"] for seg in p["segments"]]
        if joined:
            return [{"title": names[seg["src"]], "scenes": None, "start": None, "end": None}
                    | sharing.cuts(cut, seg) for seg in segments]
        count: dict[str, int] = {}
        for seg in segments:
            count[seg["src"]] = count.get(seg["src"], 0) + 1
        return [{"title": names[src], "scenes": n, "start": None, "end": None}
                for src, n in count.items()]

    def view(self, kind: str, xid: str) -> dict[str, Any]:
        """Everything the share page shows."""
        ref = self._ref(kind, xid)
        row = self._row(ref)
        came = bool(row["cut"] and not row["key"])
        plan, wrong = None, "This cut came from the community" if came else ""
        try:
            plan = self._plan(kind, xid)
        except AppError as exc:  # a film without an id, say, or one that is gone
            wrong = wrong or str(exc)
        entries, up = self.listed()
        job = next((j for j in self.core.jobs.list(limit=200)
                    if j["kind"] == KIND and j["payload"].get("ref") == ref), None)
        doc = row["doc"]
        last = self.core.db.one("SELECT doc FROM shares WHERE key != '' ORDER BY updated_at DESC")
        title = self._there()[ref]["title"]
        shared = None
        if row["cut"] and row["key"]:
            shared = {"id": row["cut"], "url": f"{self._url}/{row['cut']}", "size": doc["size"],
                      # one that waits for a look is not in the list yet
                      "live": doc["live"] or any(e["id"] == row["cut"] for e in entries),
                      "changed": plan is not None and _signature(plan) != doc["sig"]}
        return {"up": up, "on": bool(self._url), "kind": kind, "id": xid, "title": title,
                "name": doc.get("name") or title[:MAX_NAME], "note": doc.get("note", ""),
                "by": doc.get("by", json.loads(last["doc"]).get("by", "") if last else ""),
                "teaser": bool(doc.get("teaser", self._is_teaser(kind, xid))),
                "wrong": wrong, "rows": self._rows(plan, kind == "virtual") if plan else [],
                "episodes": plan is not None and any(
                    s.get("kind") != "movie" for s in plan["sources"].values()),
                "shared": shared,
                "job": {k: job[k] for k in ("id", "status", "progress", "message")}
                if job else None}

    def _is_teaser(self, kind: str, xid: str) -> bool:
        """What the cut says it is, until its maker says it on the share page."""
        return kind == "timeline" and teaser.is_teaser(self._doc(kind, xid))

    def _mark(self, xid: str, on: bool) -> None:
        """What its maker says on the share page counts for the cut here too: in Plex a teaser
        goes under its film."""
        doc = self._doc("timeline", xid)
        if teaser.is_teaser(doc) != on:
            doc["category"] = teaser.CATEGORY if on else ""
            self.core.db.execute("UPDATE timelines SET doc = ? WHERE id = ?", (dumps(doc), xid))

    def submit(self, kind: str, xid: str, name: str, by: str, note: str,
               is_teaser: bool | None = None) -> None:
        """Queue sending it, or sending its changes. `is_teaser`: None = as it was."""
        ref = self._ref(kind, xid)
        words = {"name": _said(name, "name", MAX_NAME), "by": _said(by, "name to share under",
                                                                   MAX_BY, True),
                 "note": _said(note, "note", MAX_NOTE, True)}
        now = self.view(kind, xid)
        if now["wrong"]:
            raise AppError(now["wrong"])
        row = self._row(ref)
        if kind == "timeline" and is_teaser is not None:
            self._mark(xid, is_teaser)
        is_teaser = kind == "timeline" and (now["teaser"] if is_teaser is None else is_teaser)
        self._save(ref, key=row["key"] or secrets.token_urlsafe(32),
                   doc={**row["doc"], **words, "teaser": is_teaser})
        self.core.worker.submit(KIND, f"Share {words['name']}", {"ref": ref})

    def send(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        """The job: read the fingerprints, then send the cut."""
        ref = payload["ref"]
        kind, _, xid = ref.partition(":")
        self._ref(kind, xid)
        row = self._row(ref)
        ctx.phase(1, 2, "Reading the places where it is cut")
        cut, plan = self._made(kind, xid, ctx.part(0, 2))
        doc = row["doc"]
        cut["title"] = doc["name"]
        size = len(dumps(cut).encode())
        ctx.phase(2, 2, "Sending it to the community")
        got = self._ask("POST", "/cuts", row["key"], {
            "cut": cut, "made": "joined" if kind == "virtual" else "scenes",
            "by": doc["by"], "note": doc["note"],
            # only then: a service from before teasers refuses a field it doesn't know
            **({"type": "teaser"} if doc.get("teaser") else {})})
        try:
            entry = read_list({"schema": 1, "cuts": [got]})[0]
        except (ValueError, IndexError) as exc:
            raise AppError(GONE) from exc
        live = got.get("live") is not False
        self._save(ref, cut=entry["id"], doc={**doc, "sig": _signature(plan), "size": size,
                                              "live": live})
        self._relist(entry["id"], entry if live else None)
        return {"message": f"{doc['name']} is shared" if live
                else f"{doc['name']} was sent, and shows up once it was looked at"}

    def _made(self, kind: str, xid: str, tick: Callable[[float], None]
              ) -> tuple[dict[str, Any], dict[str, Any]]:
        """(the whole cut file, the same without its fingerprints)."""
        plan = self._plan(kind, xid)
        if kind == "virtual":
            return self.core.virtual.cut_file(xid, tick), plan
        doc = self.core.export_timeline(xid, tick=tick)
        return recipe.validate(self._clean(doc, self._series(xid))), plan

    def take_down(self, cid: str) -> None:
        """Delete it from the community. The user's own cut stays."""
        row = self.core.db.one("SELECT * FROM shares WHERE cut = ? AND key != ''", (cid,))
        if row is None:
            raise NotFoundError("You didn't share that one")
        with contextlib.suppress(NotFoundError):  # gone already
            self._ask("DELETE", f"/cuts/{cid}", row["key"])
        self._save(row["ref"], cut="")  # the row stays, so that it is not asked about again
        self._relist(cid, None)

    # -- adding someone else's ------------------------------------------------------------
    def add(self, cid: str) -> dict[str, Any]:
        """Make a shared cut from the user's own files: {kind, id, missing}."""
        entry = self.view_one(cid)
        if entry["here"]:
            return {"kind": entry["here"]["kind"], "id": entry["here"]["id"], "missing": []}
        doc = self._ask("GET", f"/cuts/{cid}.json")
        if entry["made"] == "joined":
            made = self.core.virtual.create_from_cut(doc)
            kind, xid, missing = "virtual", made["id"], made["missing"]
        else:
            cut = recipe.validate(self.core._fill_movie_durations(doc))
            if entry["teaser"]:
                cut["category"] = teaser.CATEGORY
            tl = self.core.create_timeline(self.core._timeline_key(cut), cut)
            kind, xid = "timeline", tl["id"]
            missing = [m["note"] or m["src"] for m in tl["missing"]
                       if not cut["sources"][m["src"]].get("optional")]
            self.core.submit_timeline_sync(xid)
        self._save(f"{kind}:{xid}", cut=cid, key="")
        return {"kind": kind, "id": xid, "missing": missing}


__all__ = ["Shares", "read_list"]
