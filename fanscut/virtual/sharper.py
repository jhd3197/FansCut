"""Better copies of the films in a virtual movie (sharpen.py makes them with tools/).

A joined file has one picture size, so they play once every film has one; until then the films'
own files do. Making them takes about as long as the movie, on a fast graphics card. The job
makes one after the other, in a lane of its own, and goes on where it was after a restart."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import shutil
import statistics
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import AppError, NotFoundError
from marcarr.common.jobs import JobCancelled, JobContext

from ..schema import dumps
from . import mkv, sharpen
from .check import Film
from .copies import Copies, Source
from .episodes import ident
from .errors import CopyError
from .fit import Fit, Trim
from .tools import STEPS, Way, fetch, offers
from .tools import ways as ways_of

if TYPE_CHECKING:
    from ..core import Core

log = logging.getLogger("fanscut.virtual")

KIND, FETCH = "virtual_sharpen", "picture_tool"
LOOKED = 5  # films looked at, all through a movie, to find how much detail they have
GIVE_UP = 2  # films in a row without a copy: the next ones will not get one either
WORKING = 3_000_000_000  # bytes that pictures on their way to a copy can take
KEPT_LOOKS = 40  # pictures shown before and after, on disk
RESTS = 60  # seconds after the last picture that the tools stay ready for the next one


@dataclass(frozen=True)
class Choice:
    """What a movie wants."""

    on: bool = False  # make what is missing, and play them once there is one of each
    ways: tuple[str, ...] = ()  # what is done to the picture, in that order (tools/base.py)
    detail: int = 0  # lines of real detail in its films, when they get larger; or 0

    def said(self) -> dict[str, Any]:
        return {"on": self.on, "ways": list(self.ways), "detail": self.detail}


@dataclass(frozen=True)
class Own:
    """A film as it plays without better copies."""

    key: str
    title: str
    path: str
    trim: Trim | None  # hidden at its edges
    seconds: float


def choice(doc: dict[str, Any]) -> Choice:
    x = doc.get("sharper") or {}
    ways = tuple(x.get("ways") or ())
    return Choice(bool(x.get("on") and ways), ways, x.get("detail", 0))


def own(row: dict[str, Any]) -> list[Own]:
    """The films as they were last prepared; none when they don't fit together."""
    built = row["built"]
    parts = [p for p in built.get("parts", []) if p["chapter"]]
    titles = {ident(f): f["title"] for f in row["doc"]["films"]}
    if not parts:
        return []
    out = []
    for i, f in enumerate(built["films"]):
        # those prepared before there were better copies have it with their parts
        trim = f["trim"] if "trim" in f else parts[i].get("trim") if i < len(parts) else None
        if f["key"] in titles:
            out.append(Own(f["key"], titles[f["key"]], f["path"],
                           (trim[0], trim[1], trim[2], trim[3]) if trim else None,
                           f.get("duration") or 0))
    return out


def _left(seconds: float) -> str:
    """ "about 9 h left"."""
    if seconds < 90:
        return "about a minute left"
    if seconds < 5400:
        return f"about {seconds / 60:.0f} min left"
    return f"about {seconds / 3600:.0f} h left"


class Sharper(Copies):
    """The better copies that were made, and the job that makes them."""

    NAME = "sharper"

    def __init__(self, core: Core):
        super().__init__(core)
        self.closing = False  # FansCut stops: a job that ends now goes on at the next start
        self._looking = threading.Lock()
        self._open: sharpen.Open | None = None  # the tools, while somebody looks at pictures
        self._later: threading.Timer | None = None

    @property
    def folder(self) -> Path:
        """Always one of its own: what is left over in it gets deleted."""
        chosen = self.core.cfg.sharpen.folder
        return Path(chosen) / "fanscut-sharper" if chosen else super().folder

    @property
    def tools(self) -> Path:
        """Where the programs go, and other models for them."""
        return self.core.cfg.data_dir / "sharpen"

    def ways(self) -> list[Way]:
        return ways_of(self.core.cfg.sharpen, self.tools)

    def _picked(self, names: Sequence[str], there: list[Way]) -> list[Way]:
        """The ways called this, in the order they run. Raises NotFoundError."""
        for name in names:
            if name not in {w.id for w in there}:
                raise NotFoundError(f"there is nothing called {name!r} in {self.tools}")
        out = [w for w in there if w.id in names]
        if len({w.step for w in out}) < len(out):
            raise AppError("only one of each kind can be picked")
        return out

    # -- which ones there are --------------------------------------------------------------------
    def made(self, films: list[Own], want: Choice, sure: bool = True) -> dict[str, Path]:
        """The copy of each film that has one, by its key. `sure`: not of a file that was
        replaced since, which its drive has to be asked about."""
        have: dict[tuple[str, tuple[int, ...]], list[tuple[Path, dict[str, Any]]]] = {}
        for path, about in self.all():
            if (about.get("ways"), about.get("detail")) == ([*want.ways], want.detail):
                have.setdefault((about["path"], tuple(about["crop"] or ())), []).append(
                    (path, about))
        out = {}
        for f in films:
            for path, about in have.get((f.path, tuple(f.trim or ())), []):
                if path.is_file() and (not sure or self._fresh(about)):
                    out[f.key] = path
        return out

    def instead(self, doc: dict[str, Any], films: list[Film], fits: list[Fit]
                ) -> tuple[list[Film], str]:
        """(the copies to play in place of `films`, or none when the movie doesn't want them
        or one is still missing; why they can't be read)."""
        want = choice(doc)
        if not want.on:
            return [], ""
        now = [Own(ident(f), f["title"], film.head.path, fit.trim, 0)
               for f, film, fit in zip(doc["films"], films, fits, strict=True)]
        made = self.made(now, want)
        if len(made) < len(now):
            return [], ""
        out = []
        for f in now:
            path = str(made[f.key])
            try:
                out.append(Film(f.title, mkv.read_head(path), self.core.prober(path), True))
            except (mkv.MkvError, OSError, AppError) as exc:
                return [], f"{Path(path).name}: {exc}"
        return out, ""

    def _unused(self, keys: set[str]) -> list[Path]:
        """Copies of these films that no movie plays or is going to."""
        kept: set[str] = set()
        for r in self.core.db.query("SELECT doc, built FROM virtuals"):
            row = {"doc": json.loads(r["doc"]), "built": json.loads(r["built"])}
            kept |= {p["path"] for p in row["built"].get("parts", [])}
            want = choice(row["doc"])
            if want.on:
                kept |= {str(p) for p in self.made(own(row), want).values()}
        return [p for p, about in self.all() if about.get("film") in keys and str(p) not in kept]

    def tidy(self, vid: str) -> dict[str, Any]:
        """Delete the copies of its films that nothing uses."""
        gone = size = 0
        for path in self._unused({ident(f) for f in self.core.virtual._row(vid)["doc"]["films"]}):
            try:
                much = path.stat().st_size
                path.unlink()
            except OSError:  # being played: the next time
                continue
            path.with_suffix(".json").unlink(missing_ok=True)
            self.core.db.execute("DELETE FROM mkv_facts WHERE path = ?", (str(path),))
            gone, size = gone + 1, size + much
        return {"deleted": gone, "size": size}

    # -- what comes out ----------------------------------------------------------------------
    def _look(self, film: Own) -> tuple[int, Fraction]:
        """(lines of real detail in a film, how wide its pixels are)."""
        source = self.core.virtual._source(film.title, film.path)
        found = json.loads(self.core.virtual._known(film.path, "detail-1", lambda: json.dumps({
            "seen": sharpen.detail(self.core.cfg.ffmpeg, source),
            "pixels": str(sharpen.pixels(self.core.cfg.ffmpeg, source))}).encode()))
        return sharpen.real(source.shape, found["seen"]), Fraction(found["pixels"])

    def _measured(self, films: list[Own]) -> int:
        """The lines of real detail in most of a movie's films."""
        n = min(LOOKED, len(films))
        some = [films[round(i * (len(films) - 1) / max(1, n - 1))] for i in range(n)]
        with ThreadPoolExecutor(3) as ex:
            return statistics.median_low([lines for lines, _ in ex.map(self._look, some)])

    def _plan(self, films: list[Own], film: Own, ways: Sequence[Way], detail: int
              ) -> tuple[Source, sharpen.Plan]:
        # they fit together, so the first one's pixels are the others' too
        source = self.core.virtual._source(film.title, film.path)
        return source, sharpen.plan(source, ways, detail, film.trim, self._look(films[0])[1])

    @staticmethod
    def _room(source: Source, how: sharpen.Plan, seconds: float) -> int:
        return how.room(seconds, len(source.info.get("audio_tracks") or []),
                        source.video.get("fps") or 24)

    # -- what the pages show --------------------------------------------------------------------
    def brief(self, row: dict[str, Any]) -> dict[str, Any]:
        """For the movie's own page, which asks often."""
        want, films = choice(row["doc"]), own(row)
        return {**want.said(), "of": len(films),
                "made": len(self.made(films, want, False)) if want.ways else 0,
                "playing": self.playing(row),
                "job": self.core.virtual._going(row["id"], KIND) if want.on else None}

    @staticmethod
    def playing(row: dict[str, Any]) -> bool:
        films = row["built"].get("films", [])
        return bool(row["built"].get("parts") and films and all(f.get("sharp") for f in films))

    def view(self, vid: str, ways: Sequence[str] | None = None, detail: int = 0
             ) -> dict[str, Any]:
        """All there is to choose, and what it comes to. `ways` and `detail`: with these, in
        place of the ones that are saved."""
        row = self.core.virtual._row(vid)
        want, films, there = choice(row["doc"]), own(row), self.ways()
        names = want.ways if ways is None else tuple(ways)
        if ways is None and not {w.id for w in there} >= {*names}:
            names = ()  # what was picked is gone
        if ways is None and not names:  # what most came for
            names = tuple(w.id for w in there if w.step == "sharper")[:1]
        picked = self._picked(names, there)
        out: dict[str, Any] = {
            **self.brief(row), "title": row["title"], "series": row["doc"].get("series", ""),
            "preparing": self.core.virtual.coming(vid), "why": "", "measured": 0,
            "details": [], "from": None, "size": 0, "ways": [w.id for w in picked],
            "steps": [{"id": s.id, "name": s.name, "about": s.about, "ways": [
                {"id": w.id, "name": w.name, "about": w.about, "fast": w.fast,
                 "usual": w.usual}
                for w in there if w.step == s.id]} for s in STEPS],
            "tools": self._offered(), "tools_folder": str(self.tools),
            "folder": str(self.folder), "free": self._free(),
            "films": [{"id": f.key, "title": f.title, "duration": f.seconds} for f in films]}
        unused = self._unused({ident(f) for f in row["doc"]["films"]})
        out["unused"] = {"count": len(unused), "size": sum(
            p.stat().st_size for p in unused if p.is_file())}
        if not films:
            out["why"] = "Its films have to fit together first." if not out["preparing"] else ""
            return out
        if not there:
            return out
        larger = any(w.step == "sharper" for w in picked)
        try:
            source = self.core.virtual._source(films[0].title, films[0].path)
            out["from"] = source.shape
            sharpen.plan(source, picked, 0, films[0].trim)  # can it be done at all?
            lines, measured, asked = [0], 0, 0
            if larger:
                measured = self._measured(films)
                most = self._plan(films, films[0], picked, 10_000)[1].detail
                measured = min(measured, most)
                lines = sorted({s for s in sharpen.SIZES if s < most * .95} | {most, measured})
                asked = detail or want.detail
                asked = asked if asked in lines else measured
            sizes = {n: self._plan(films, films[0], picked, n) for n in lines}
        except (CopyError, mkv.MkvError, OSError, AppError) as exc:
            out["why"] = f"{films[0].title}: {exc}"
            return out
        done = self.made(films, Choice(True, tuple(w.id for w in picked), asked), False)
        return out | {
            "made": len(done), "measured": measured, "detail": asked,
            "details": [{"lines": n, "size": how.size} for n, (_, how) in sizes.items() if n],
            "size": self._room(*sizes[asked], sum(f.seconds for f in films
                                                  if f.key not in done)) if picked else 0}

    # -- getting the tools -------------------------------------------------------------------
    def _offered(self) -> list[dict[str, Any]]:
        """The tools that work here, and how far one is that is on its way."""
        going: dict[str, dict[str, Any]] = {}
        for j in self.core.jobs.list(limit=200):
            if j["kind"] == FETCH:
                going.setdefault(j["payload"].get("tool", ""), j)
        out = []
        for o, found in offers(self.core.cfg.sharpen, self.tools):
            job = going.get(o.id)
            out.append({
                "id": o.id, "name": o.name, "about": o.about, "steps": o.steps, "home": o.home,
                "terms": o.terms, "size": o.size, "auto": bool(o.file), "why": o.why,
                "found": found, "job": {
                    k: job[k] for k in ("id", "status", "progress", "message")}
                if job and not found and job["status"] in ("queued", "running", "failed")
                else None})
        return out

    def get_tool(self, name: str) -> dict[str, Any]:
        """Download a tool in the background."""
        offer = next((o for o, _ in offers(self.core.cfg.sharpen, self.tools)
                      if o.id == name), None)
        if offer is None:
            raise NotFoundError(f"there is no tool called {name!r} for this computer")
        if offer.why or not offer.file:
            raise AppError(offer.why or "FansCut can't get this one by itself")
        return self.core.worker.submit(FETCH, f"Get {offer.name}", {"tool": name})

    def fetch(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        offer = next(o for o, _ in offers(self.core.cfg.sharpen, self.tools)
                     if o.id == payload["tool"])
        said = 0.0

        def tick(p: float) -> None:
            nonlocal said
            if p - said >= 0.01 or p >= 1:
                said = p
                ctx.progress(p * 0.95, "Unpacking it" if p >= 1 else
                             f"{p * offer.size / 1e6:.0f} of {offer.size / 1e6:.0f} MB")
        self.rest()
        fetch.get(self.core.session, offer, self.tools, tick, ctx.cancel)
        if not any(found for o, found in offers(self.core.cfg.sharpen, self.tools)
                   if o.id == offer.id):
            raise AppError(f"{offer.name} came, but FansCut can't use it here")
        return {"message": f"{offer.name} is ready"}

    def _free(self) -> int:
        at = self.folder
        while not at.exists() and at != at.parent:
            at = at.parent
        try:
            return shutil.disk_usage(at).free
        except OSError:
            return 0

    def look(self, vid: str, n: int, at: float, ways: Sequence[str], detail: int, stage: int
             ) -> Path:
        """A picture of film `n`: `stage` 0 is the film's own, 1 is after the first step."""
        films = own(self.core.virtual._row(vid))
        if not 0 <= n < len(films):
            raise NotFoundError("this movie has no such film")
        picked = self._picked(ways, self.ways())
        if not 0 <= stage <= len(picked):
            raise NotFoundError("there is no such step")
        folder = self.core.cfg.data_dir / "virtual" / "looks"
        try:
            film = films[n]
            larger = any(w.step == "sharper" for w in picked)
            source, how = self._plan(films, film, picked,
                                     (detail or self._measured(films)) if larger else 0)
            at = max(0.0, min(at, film.seconds - 1))
            mark = hashlib.sha256(json.dumps(
                [film.path, os.stat(film.path).st_mtime, *how.facts(), round(at, 1)]
            ).encode()).hexdigest()[:16]
            # HDR needs more than a JPEG can hold
            all_ = [folder / f"{mark}-0.jpg", *(
                folder / f"{mark}-{k}.{'png' if w.step == 'hdr' else 'jpg'}"
                for k, w in enumerate(how.steps, 1))]
            with self._looking:  # two are asked for at once
                if not all(p.is_file() for p in all_):
                    folder.mkdir(parents=True, exist_ok=True)
                    self._open = self._open or sharpen.Open(folder.parent)
                    self._rest(RESTS)
                    try:
                        sharpen.sample(self.core.cfg.ffmpeg, self._open, source, how, at, all_)
                    except BaseException:
                        self._rest()  # the next picture starts with new ones
                        raise
                    for old in sorted(folder.glob("*-*.*"), key=lambda p: p.stat().st_mtime
                                      )[:-KEPT_LOOKS]:
                        old.unlink(missing_ok=True)
        except (CopyError, mkv.MkvError, OSError) as exc:
            raise AppError(f"there is no picture to show: {exc}") from exc
        return all_[stage]

    def _rest(self, later: float = 0) -> None:
        """Close the tools that pictures are looked at with, now or when nobody asked for so
        many seconds. `_looking` is held."""
        if self._later is not None:
            self._later.cancel()
            self._later = None
        if later:
            self._later = threading.Timer(later, self.rest)
            self._later.daemon = True
            self._later.start()
        elif self._open is not None:
            self._open.close()
            self._open = None

    def rest(self) -> None:
        with self._looking:
            self._rest()

    # -- turning it on and off ---------------------------------------------------------------
    def change(self, vid: str, on: bool | None = None, ways: Sequence[str] | None = None,
               detail: int = 0) -> dict[str, Any]:
        """Make and play them, or not. Copies that were made stay when it is turned off."""
        row = self.core.virtual._row(vid)
        was = choice(row["doc"])
        now = Choice(was.on if on is None else on, was.ways if ways is None else tuple(ways),
                     detail or was.detail)
        if now.on and now != was:
            now = self._possible(vid, row, now)
        if now == was and not now.on:
            return self.view(vid)
        self._save(vid, now)
        if was.on and now != was:  # what it makes now is of no use any more
            for j in self.core.jobs.list(limit=200):
                if j["kind"] == KIND and j["status"] in ("queued", "running") \
                        and j["payload"].get("virtual_id") == vid:
                    self.core.worker.cancel(j["id"])
        if now.on:
            row, films = self.core.virtual._row(vid), own(row)
            if len(self.made(films, now)) < len(films):
                self._submit(row, now)
            elif now != was or not self.playing(row):
                self.core.virtual.submit(vid)
        elif self.playing(row):
            self.core.virtual.submit(vid)
        return self.view(vid)

    def _possible(self, vid: str, row: dict[str, Any], want: Choice) -> Choice:
        """What was asked for with all of it filled in, or why it can't be."""
        films, there = own(row), self.ways()
        if not films:
            raise AppError("its films have to fit together first")
        if want.ways and len(self.made(films, want)) == len(films):
            return want  # they are there: it takes no program to play them
        if not there:
            raise AppError(f"there is no tool that makes them in {self.tools} yet")
        seen = self.view(vid, want.ways or None, want.detail)
        if seen["why"]:
            raise AppError(seen["why"])
        if not seen["ways"]:
            raise AppError("nothing is picked that makes the picture better")
        return Choice(True, tuple(seen["ways"]), seen["detail"])

    def _save(self, vid: str, want: Choice) -> None:
        with self.core.db.transaction():
            doc = self.core.virtual._row(vid)["doc"]
            self.core.db.execute("UPDATE virtuals SET doc = ? WHERE id = ?",
                                 (dumps({**doc, "sharper": want.said()}), vid))

    # -- making them -------------------------------------------------------------------------
    def _submit(self, row: dict[str, Any], want: Choice) -> None:
        self.core.worker.submit(KIND, f"Better picture for {row['title']}", {
            "virtual_id": row["id"], "ways": list(want.ways), "detail": want.detail})

    def carry_on(self, vid: str) -> None:
        """After its films were prepared: one of them may be new. Not after a job that failed
        or was stopped: that is for the user to start again."""
        row = self.core.virtual._row(vid)
        want, films = choice(row["doc"]), own(row)
        if not want.on or len(self.made(films, want)) == len(films) or not self.ways():
            return
        job = self.core.virtual._job(vid, KIND)
        if job is None or job["status"] == "done":
            self._submit(row, want)

    def resume(self) -> None:
        """At FansCut's start: go on with what it was making when it stopped. A job without a
        phase never began: it was cancelled while it waited."""
        for r in self.core.db.query("SELECT id FROM virtuals"):
            row = self.core.virtual._row(r["id"])
            want, films = choice(row["doc"]), own(row)
            job = self.core.virtual._job(r["id"], KIND) if want.on else None
            if job and job["status"] == "cancelled" and job.get("phase") \
                    and len(self.made(films, want, False)) < len(films):
                self._submit(row, want)

    def run(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        """Make the copies that are missing, then have the movie prepared with them."""
        vid = payload["virtual_id"]
        mine = Choice(True, tuple(payload.get("ways") or ()), payload.get("detail", 0))
        with self.core.virtual._cleaned(vid):
            try:
                return self._run(vid, mine, ctx)
            except JobCancelled:
                self._stopped(vid, mine)
                raise

    def _stopped(self, vid: str, mine: Choice) -> None:
        """Cancelled on the Jobs page: that turns it off, as on its own."""
        if self.closing or self.core.db.one("SELECT id FROM virtuals WHERE id = ?",
                                            (vid,)) is None:
            return
        want = choice(self.core.virtual._row(vid)["doc"])
        next_ = self.core.virtual._job(vid, KIND)
        if want == mine and not (next_ and next_["status"] == "queued"):
            self._save(vid, replace(mine, on=False))

    def _run(self, vid: str, mine: Choice, ctx: JobContext) -> dict[str, Any]:
        self._clean()
        tried: dict[str, str] = {}  # film -> why it has no copy, "" = it was made
        bad = 0  # in a row
        began, drawn = time.monotonic(), 0.0  # seconds of film
        while True:
            ctx.check()
            row = self.core.virtual._row(vid)  # it can change while this takes hours
            want, films = choice(row["doc"]), own(row)
            if want != mine:
                return {"message": "It was changed meanwhile"}
            if not films:  # prepared again, they go on
                return {"message": "Its films don't fit together any more"}
            made = self.made(films, want)
            todo = [f for f in films if f.key not in made and f.key not in tried]
            if not todo or bad >= GIVE_UP:
                break
            film, total = todo[0], sum(f.seconds for f in films) or 1
            before = sum(f.seconds for f in films if f.key in made)
            what = f"{film.title} · {len(made) + 1} of {len(films)}"
            ctx.phase(len(made) + 1, len(films), "Making a better copy", film.title)

            def tick(p: float, film: Own = film, todo: list[Own] = todo, before: float = before,
                     total: float = total, what: str = what, had: float = drawn) -> None:
                now, spent = had + p * film.seconds, time.monotonic() - began
                left = sum(f.seconds for f in todo) - p * film.seconds
                ctx.progress(min(1.0, (before + p * film.seconds) / total), what + (
                    f" · {_left(left * spent / now)}" if now > 60 or p >= 1 else ""))
            try:
                self._make(films, film, want, tick, ctx.cancel)
                tried[film.key], bad = "", 0
                drawn += film.seconds
            except JobCancelled:
                raise
            except (CopyError, mkv.MkvError, OSError, AppError) as exc:
                log.warning("no better copy of %s: %s", film.path, exc)
                tried[film.key], bad = str(exc), bad + 1
        wrong = [f"{f.title}: {tried[f.key]}" for f in films if tried.get(f.key)]
        if wrong:
            raise AppError("; ".join(wrong[:3]))
        if len(made) < len(films):  # they were made, and don't count: a file changed meanwhile
            raise AppError("a film's file changed while its copy was made")
        if not self.playing(row) or any(tried):
            self.core.virtual.submit(vid)
        return {"message": f"All {len(films)} have a better picture now", "made": len(tried)}

    def _make(self, films: list[Own], film: Own, want: Choice, tick: Callable[[float], None],
              cancel: threading.Event) -> None:
        source, how = self._plan(films, film, self._picked(want.ways, self.ways()), want.detail)
        st = os.stat(film.path)
        self.folder.mkdir(parents=True, exist_ok=True)
        need = self._room(source, how, film.seconds) * 1.3 + WORKING
        if shutil.disk_usage(self.folder).free < need:
            raise CopyError(f"there is not enough free space in {self.folder}: it needs up to "
                            f"{need / 1e9:.0f} GB while it is made")
        w, h = how.size
        mark = hashlib.sha256(json.dumps([film.path, st.st_size, st.st_mtime, *how.facts()]
                                         ).encode()).hexdigest()[:6]
        # the stem is cut short: Windows has a limit for the whole path
        out = self.folder / f"{Path(film.path).stem[:100].strip()} (better {w}x{h} {mark}).mkv"
        sharpen.make(self.core.cfg.ffmpeg, out, source, how, tick, cancel)
        # last: a copy without its note is not finished
        out.with_suffix(".json").write_text(json.dumps({
            "path": film.path, "size": st.st_size, "mtime": st.st_mtime, "film": film.key,
            "ways": list(want.ways), "detail": want.detail, "crop": film.trim}), "utf-8")

    def _clean(self) -> None:
        """Delete what a copy that was interrupted left."""
        for old in [*self.folder.glob("*.part"), *self.folder.glob("work-*")]:
            if old.is_dir():
                shutil.rmtree(old, ignore_errors=True)
            else:
                with contextlib.suppress(OSError):
                    old.unlink()
        for copy in self.folder.glob("* (better *).mkv"):
            if not copy.with_suffix(".json").is_file():
                with contextlib.suppress(OSError):
                    copy.unlink()
