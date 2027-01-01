"""Add to Plex for a cut that was built: one button, like the joined movies have.

A build lands in the output folder, and most of the time no Plex library has that folder.
The film's own folder joins the library the joined movies are in (virtual/plex.py), or a
new one like it, so Plex shows one library with everything FansCut made. The rest of the
output folder stays out of it. It is a plain file: it plays without FansCut running.
A trailer, a song or a short goes under its film instead (teaser.py)."""

from __future__ import annotations

import contextlib
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import AppError, ClientError

from .. import replay
from ..categories.shelves import send_poster
from ..library.paths import remote_path, tail
from ..virtual.plex import below, folders
from . import teaser
from .render import shown_as

if TYPE_CHECKING:
    from marcarr.common.jobs import JobContext

    from ..core import Core

KIND = "cut_plex"
ITEM = "cut"  # its kind in the plex_items table
ASK_AGAIN = 60.0  # seconds until Plex is asked again whether it has a cut


class BuiltInPlex:
    def __init__(self, core: Core):
        self.core = core
        self.trailers = teaser.Trailers(core)
        self._ask: dict[str, float] = {}  # when to look for a cut in Plex again

    def built(self, tid: str) -> list[Path]:
        """The files of the cut's last build that are still there, or the film of it that was
        made some other way (made.py)."""
        job = next((j for j in self.core.jobs.list(limit=500)
                    if j["kind"] == "timeline_render" and j["status"] == "done"
                    and j["payload"].get("timeline_id") == tid), None)
        made = ((job or {}).get("result") or {}).get("outputs") or []
        there = [p for p in (Path(f).resolve() for f in made) if p.is_file()]
        if there:
            return there
        doc, key, _report = self.core._timeline_ctx(tid)
        film = self.core.made.find(doc, key)
        return [film] if film else []

    def _item(self, tid: str) -> dict[str, Any] | None:
        return next((i for i in self.core.plex_items(ITEM) if i["ref"] == tid), None)

    def there(self, tid: str) -> dict[str, Any] | None:
        """What is in Plex of this cut: also when somebody added its folder there by hand. That is
        asked now and then until it is found, and then it counts like one added here."""
        if (item := self._item(tid)) or not self.core.in_plex.set_up():
            return item
        doc, _key, _report = self.core._timeline_ctx(tid)
        now = time.monotonic()
        if now < self._ask.get(tid, 0.0) or teaser.goes_under(doc) is not None:
            return None
        files = self.built(tid)
        if len(doc["parts"]) != 1 or not files:
            return None
        if "plex" in self.core.library.list_movies()[1]:
            return None  # it didn't answer just now, and a page would wait for it again
        self._ask[tid] = now + ASK_AGAIN
        with contextlib.suppress(AppError, ClientError):
            folder, section = self.place(files[0].parent)
            found = section and self.core.in_plex.listed(section["key"], tail(str(files[0])))
            if section and found:  # its name there is up to whoever added it
                self._remember(tid, found, files[0], folder, section, {})
        return self._item(tid)

    def _remember(self, tid: str, item: str, film: Path, folder: str,
                  section: dict[str, Any], called: dict[str, str] | None) -> None:
        self.core._remember_plex(ITEM, tid, item, film.stem, {
            "section": section["key"], "library": section["title"], "file": str(film),
            "folder": folder, "called": called})

    def _call(self, tid: str, item: str, film: Path, section: str,
              gave: dict[str, str]) -> dict[str, str] | None:
        """Gives the cut its own title in Plex, and its tagline. None: Plex didn't take it."""
        with contextlib.suppress(ClientError):
            doc, key, _report = self.core._timeline_ctx(tid)
            want = {"title": shown_as(doc, self.core._timeline_name(key, doc), film.stem),
                    "summary": str(doc.get("tagline") or "")}
            path = remote_path(str(film), self.core.cfg.library.path_mappings)
            return self.core.in_plex.call(section, item, path, want, gave)
        return None

    def mend(self) -> None:
        """Retry an explicit Add to Plex only. Old records without 'called' can also
        belong to films discovered in a library somebody manages by hand."""
        if not self.core.in_plex.set_up():
            return
        for item in self.core.plex_items(ITEM):
            at = item["detail"]
            if at.get("called", {}) is not None or not at.get("section") or not at.get("file"):
                continue
            with contextlib.suppress(AppError):  # deleted cut or a reassigned Plex identifier
                called = self._call(item["ref"], item["rating_key"], Path(at["file"]),
                                    at["section"], {})
                if called is not None:
                    self.core._remember_plex(ITEM, item["ref"], item["rating_key"], item["title"],
                                             {**at, "called": called})

    def view(self, tid: str) -> dict[str, Any]:
        """Where the cut stands with Plex. Never waits for a Plex that is off."""
        doc, key, _report = self.core._timeline_ctx(tid)  # 404 for one that isn't there
        files = self.built(tid)
        review = replay.pending(self.core.cfg, files)
        item = self._item(tid) if review else self.there(tid)
        job = next((j for j in self.core.jobs.list(limit=200)
                    if j["kind"] == KIND and j["payload"].get("timeline_id") == tid), None)
        at = item["detail"] if item else {}
        file, under = at.get("file"), self.trailers.under(doc, key)
        there = item and at.get("seen", True) and bool(under) == bool(at.get("copy"))
        return {"set_up": self.core.in_plex.set_up(), "built": len(files),
                "replay_review": review,
                "folder": str(files[0].parent) if files else "",
                "under": under,  # the film a teaser goes under
                "waits": self.trailers.waits(doc),  # that one isn't in Plex yet
                "added": {"library": at.get("library", "")} if there else None,
                "old": bool(file and files and Path(file) != files[0]),  # another variant now
                "job": {k: job[k] for k in ("id", "status", "progress", "message")}
                if job else None}

    def submit(self, tid: str, approved: str = "") -> dict[str, Any]:
        doc, _key, _report = self.core._timeline_ctx(tid)
        film = self._film(tid)
        if approved and (replay.pending(self.core.cfg, [film]) or {}).get("id") != approved:
            raise AppError("This review is out of date. Check the current build again.")
        return self.core.worker.submit(KIND, f"Add {self._called(doc)} to Plex",
                                       {"timeline_id": tid, "approved": approved})

    @staticmethod
    def _called(doc: dict[str, Any]) -> str:
        return teaser.name(doc) if teaser.goes_under(doc) is not None else doc["title"]

    def allowed(self, doc: dict[str, Any]) -> None:
        """Refuses a build that is to go into Plex when it could not go there."""
        if not self.core.in_plex.set_up():
            raise AppError("Plex is not set up: add it in Settings")
        if len(doc["parts"]) > 1:
            raise AppError("A cut in several parts is a show to Plex. Build it, then add the "
                           "output folder to a library of TV shows in Plex")

    def ready(self, doc: dict[str, Any], key: str, at: Path) -> None:
        """Fails when Plex could not get what is built in that folder: a build asks before it
        starts, not hours later."""
        if teaser.goes_under(doc) is None:
            self.place(at)
        else:
            self.trailers.ready(doc, key)

    def after(self, tid: str, doc: dict[str, Any], job: str) -> None:
        """Adds the cut once that build is done: the build itself is still running."""
        self.core.worker.submit(KIND, f"Add {self._called(doc)} to Plex",
                                {"timeline_id": tid, "after": job})

    def follows(self, tid: str) -> bool:
        """Whether a new build has to go to Plex by itself: a teaser there is a copy."""
        item = self._item(tid)
        return bool(item and item["detail"].get("copy"))

    def _film(self, tid: str) -> Path:
        if not self.core.in_plex.set_up():
            raise AppError("Plex is not set up: add it in Settings")
        files = self.built(tid)
        if not files:
            raise AppError("Build the cut first")
        if len(files) > 1 or len(self.core._timeline_ctx(tid)[0]["parts"]) > 1:
            raise AppError("A cut in several parts is a show to Plex. In Plex, add "
                           f"{files[0].parent.parent.parent} to a library of TV shows")
        return files[0]

    def place(self, at: Path) -> tuple[str, dict[str, Any] | None]:
        """(the folder as Plex names it, the library that has it already). Fails when Plex
        can't open it. The folder needs a file in it by then: Plex says the same of an empty
        folder and of none."""
        plex = self.core.in_plex
        folder = remote_path(str(at.resolve()), self.core.cfg.library.path_mappings)
        section = next((s for s in plex.sections()
                        if any(below(root, folder) for root in folders(s))), None)
        if section is None and plex.sees(folder) is False:
            raise AppError(f"Plex can't open {folder}. Choose an output folder in Settings "
                           "that the computer with Plex has too, and build the cut again")
        return folder, section

    def add(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        tid = payload["timeline_id"]
        doc, key, _report = self.core._timeline_ctx(tid)
        film, plex, before = self._film(tid), self.core.in_plex, self._item(tid)
        approved = payload.get("approved", "")
        if held := replay.hold(self.core.cfg, [film], ctx, approved=approved):
            if held["replay_review"].get("error"):
                raise AppError(held["plex"] + " " + held["replay_review"]["error"])
            return {**held, "message": held["plex"]}
        if teaser.goes_under(doc) is not None:
            message = self.trailers.add(
                tid, doc, key, film, before["detail"] if before else {}, ctx, ITEM)
            replay.accept(self.core.cfg, [film], approved)
            return {"message": message}
        if before:  # it was a teaser until now
            self.trailers.remove(before)
        ctx.phase(1, 3, "Finding the Plex library")
        folder, section = self.place(film.parent)
        if section is None:
            section, _notes = plex.library(folder, tidy=False)
        ctx.phase(2, 3, "Plex is looking at the film")
        item = plex.find(section, folder, tail(str(film)), ctx)
        if item is None:
            raise AppError(f"Plex has not found {film.stem} yet. It may still be scanning: "
                           "choose Add to Plex again in a minute")
        ctx.phase(3, 3, "Sending the cover")
        old = before["detail"] if before and before["rating_key"] == item else {}
        same = old.get("file") == str(film) and old.get("section") == section["key"]
        gave = (old.get("called") or {}) if same else {}
        called = self._call(tid, item, film, section["key"], gave)
        if called is not None:
            self._cover(tid, film, item)
        self._remember(tid, item, film, folder, section, called)
        self._with_it(tid, film.parent)
        replay.accept(self.core.cfg, [film], approved)
        return {"message": f"{doc['title']} is in Plex, in {section['title']}"}

    def _with_it(self, tid: str, folder: Path) -> None:
        """The trailer and songs that came with this cut and were made before it was in Plex, or
        that are still in the folder it had before."""
        for extra, doc in self.core.extras_of(tid):
            copy = ((self._item(extra) or {}).get("detail") or {}).get("copy")
            if teaser.goes_under(doc) is None or (copy and Path(copy).parent.parent == folder):
                continue
            if self.built(extra):
                self.submit(extra)

    def _cover(self, tid: str, film: Path, item: str) -> None:
        # the cut's own first: the one next to the film may be of another cut it was built for
        picture = self.core.posters.shown(tid) or next(
            (p for p in sorted(film.parent.glob("poster.*"))
             if p.suffix.lower() in (".jpg", ".jpeg", ".png")), None)
        plex = self.core.library.plex()
        if picture is None or plex is None:
            return
        with contextlib.suppress(ClientError, OSError):  # then Plex shows a frame of it
            send_poster(plex, item, picture.read_bytes())

    def again(self, tid: str, outputs: list[str]) -> str:
        """After it was built again: has Plex look at the new file. The library it is in,
        or "" when this button did not put that file there."""
        item = self._item(tid)
        at = item["detail"] if item else {}
        if not at.get("folder") or [Path(f).resolve() for f in outputs] != [Path(at["file"])]:
            return ""
        self.core.in_plex.scan(at["section"], at["folder"])
        return str(at["library"])

    def forget(self, tid: str) -> None:
        """After a cut was deleted: a teaser leaves its film. A film stays, like its file."""
        item = self._item(tid)
        if item and item["detail"].get("copy"):
            self.trailers.remove(item)
            self.core.db.execute("DELETE FROM plex_items WHERE kind = ? AND ref = ?", (ITEM, tid))

    def files(self) -> set[str]:
        """tail() of what was added, so FansCut does not take its own cuts for films."""
        return {tail(i["detail"][k]) for i in self.core.plex_items(ITEM)
                for k in ("file", "copy") if i["detail"].get(k)}
