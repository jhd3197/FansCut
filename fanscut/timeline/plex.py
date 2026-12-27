"""Add to Plex for a cut that was built: one button, like the joined movies have.

A build lands in the output folder, and most of the time no Plex library has that folder.
The film's own folder joins the library the joined movies are in (virtual/plex.py), or a
new one like it, so Plex shows one library with everything FansCut made. The rest of the
output folder stays out of it. It is a plain file: it plays without FansCut running."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marcarr.common.errors import AppError, ClientError

from ..categories.shelves import send_poster
from ..library.paths import remote_path, tail
from ..virtual.plex import below, folders

if TYPE_CHECKING:
    from marcarr.common.jobs import JobContext

    from ..core import Core

KIND = "cut_plex"
ITEM = "cut"  # its kind in the plex_items table


class BuiltInPlex:
    def __init__(self, core: Core):
        self.core = core

    def built(self, tid: str) -> list[Path]:
        """The files of the cut's last build that are still there."""
        job = next((j for j in self.core.jobs.list(limit=500)
                    if j["kind"] == "timeline_render" and j["status"] == "done"
                    and j["payload"].get("timeline_id") == tid), None)
        made = ((job or {}).get("result") or {}).get("outputs") or []
        return [p for p in (Path(f).resolve() for f in made) if p.is_file()]

    def _item(self, tid: str) -> dict[str, Any] | None:
        return next((i for i in self.core.plex_items(ITEM) if i["ref"] == tid), None)

    def view(self, tid: str) -> dict[str, Any]:
        """Where the cut stands with Plex. Asks nothing of Plex, which may be off."""
        self.core._timeline_ctx(tid)  # 404 for one that isn't there
        files, item = self.built(tid), self._item(tid)
        job = next((j for j in self.core.jobs.list(limit=200)
                    if j["kind"] == KIND and j["payload"].get("timeline_id") == tid), None)
        file = (item or {"detail": {}})["detail"].get("file")
        return {"set_up": self.core.in_plex.set_up(), "built": len(files),
                "folder": str(files[0].parent) if files else "",
                "added": {"library": item["detail"].get("library", "")} if item else None,
                "old": bool(file and files and Path(file) != files[0]),  # another variant now
                "job": {k: job[k] for k in ("id", "status", "progress", "message")}
                if job else None}

    def submit(self, tid: str) -> dict[str, Any]:
        doc, _key, _report = self.core._timeline_ctx(tid)
        self._film(tid)
        return self.core.worker.submit(KIND, f"Add {doc['title']} to Plex", {"timeline_id": tid})

    def allowed(self, doc: dict[str, Any]) -> None:
        """Refuses a build that is to go into Plex when it could not go there."""
        if not self.core.in_plex.set_up():
            raise AppError("Plex is not set up: add it in Settings")
        if len(doc["parts"]) > 1:
            raise AppError("A cut in several parts is a show to Plex. Build it, then add the "
                           "output folder to a library of TV shows in Plex")

    def after(self, tid: str, title: str, job: str) -> None:
        """Adds the cut once that build is done: the build itself is still running."""
        self.core.worker.submit(KIND, f"Add {title} to Plex", {"timeline_id": tid, "after": job})

    def _film(self, tid: str) -> Path:
        if not self.core.in_plex.set_up():
            raise AppError("Plex is not set up: add it in Settings")
        files = self.built(tid)
        if not files:
            raise AppError("Build the cut first")
        if len(files) > 1:
            raise AppError("A cut in several parts is a show to Plex. In Plex, add "
                           f"{files[0].parent.parent.parent} to a library of TV shows")
        return files[0]

    def place(self, at: Path) -> tuple[str, dict[str, Any] | None]:
        """(the folder as Plex names it, the library that has it already). Fails when Plex
        can't open it; a build asks before it starts, not hours later. The folder needs a
        file in it by then: Plex says the same of an empty folder and of none."""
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
        doc, _key, _report = self.core._timeline_ctx(tid)
        film, plex = self._film(tid), self.core.in_plex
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
        self._cover(film, item)
        self.core._remember_plex(ITEM, tid, item, film.stem, {
            "section": section["key"], "library": section["title"], "file": str(film),
            "folder": folder})
        return {"message": f"{doc['title']} is in Plex, in {section['title']}"}

    def _cover(self, film: Path, item: str) -> None:
        picture = next((p for p in sorted(film.parent.glob("poster.*"))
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
        if not at.get("section") or [Path(f).resolve() for f in outputs] != [Path(at["file"])]:
            return ""
        self.core.in_plex.scan(at["section"], at["folder"])
        return str(at["library"])

    def files(self) -> set[str]:
        """tail() of what was added, so FansCut does not take its own cuts for films."""
        return {tail(i["detail"]["file"]) for i in self.core.plex_items(ITEM)
                if i["detail"].get("file")}
