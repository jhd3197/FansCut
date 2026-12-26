"""Where a category is kept: a collection in each Plex film library, a box set in Jellyfin.

Both are used the same way by service.py. Only collections FansCut made are ever changed;
that is decided there.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from marcarr.common.clients import PlexClient
from marcarr.common.errors import ClientError

if TYPE_CHECKING:
    from ..core import Core
    from ..jellyfin import JellyfinClient

LABEL = "FansCut"  # on every Plex collection FansCut makes
MANY = 100  # the most items to name in one call: they all go in the address
COLLECTION = 18  # Plex's number for one


def tail(path: str) -> str:
    """A file by its folder and name: what stays the same between two computers."""
    return "/".join(re.split(r"[\\/]+", path)[-2:]).lower()


def _parts(items: list[str]) -> Iterable[list[str]]:
    return (items[i:i + MANY] for i in range(0, len(items), MANY))


@dataclass
class Place:
    """One library that can hold collections, and what is in it."""

    id: str
    name: str
    films: dict[int, list[str]] = field(default_factory=dict)  # TMDB id -> items
    files: dict[str, str] = field(default_factory=dict)  # tail() of a file -> item
    boxes: dict[str, str] = field(default_factory=dict)  # id -> name of each collection

    def named(self, name: str) -> str | None:
        want = name.strip().casefold()
        return next((k for k, v in self.boxes.items() if v.strip().casefold() == want), None)


class Shelf(Protocol):
    key: str
    name: str

    def ready(self) -> bool: ...
    def places(self) -> list[Place]: ...
    def ours(self, box: str) -> bool: ...
    def items(self, box: str) -> list[str]: ...
    def create(self, place: Place, name: str, items: list[str]) -> str: ...
    def mark(self, place: Place, box: str) -> None: ...
    def add(self, box: str, items: list[str]) -> None: ...
    def remove(self, box: str, items: list[str]) -> None: ...
    def rename(self, place: Place, box: str, name: str) -> None: ...
    def cover(self, place: Place, box: str, jpeg: bytes) -> None: ...
    def home(self, place: Place, box: str, on: bool, first: bool) -> None: ...
    def delete(self, box: str) -> None: ...


def _metadata(plex: PlexClient, path: str, **params: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = (plex.request("GET", path, params=params).get(
        "MediaContainer") or {}).get("Metadata") or []
    return found


def send_poster(plex: PlexClient, item: str, jpeg: bytes) -> None:
    """Give a Plex item this picture and make it the one that shows."""
    path = f"/library/metadata/{item}/posters"
    before = {str(p.get("ratingKey")) for p in _metadata(plex, path)}
    plex.request("POST", path, data=jpeg, headers={"Content-Type": "image/jpeg"}, expect="none")
    mine = [p for p in _metadata(plex, path)
            if str(p.get("ratingKey", "")).startswith("upload://")]
    new = [p for p in mine if str(p["ratingKey"]) not in before]
    # the same picture sent again is not a new one: then the one that is there already
    pick = next(iter(new or [p for p in mine if p.get("selected")] or mine[-1:]), None)
    if pick and not pick.get("selected"):
        plex.request("PUT", f"/library/metadata/{item}/poster", expect="none",
                     params={"url": pick["ratingKey"]})


class PlexShelf:
    key, name = "plex", "Plex"

    def __init__(self, core: Core):
        self.core = core
        self._machine = ""

    def ready(self) -> bool:
        return bool(self.core.cfg.library.plex.url and self.core.cfg.library.plex.token)

    @property
    def plex(self) -> PlexClient:
        client = self.core.library.plex()
        assert client is not None
        return client

    def places(self) -> list[Place]:
        self._machine = str(self.plex.identity()["machineIdentifier"])
        out = []
        for s in self.core._plex_sections():
            if s["type"] != "movie":
                continue
            place = Place(s["key"], s["title"])
            for m in self.plex.movies(s["key"]):
                key = str(m["ratingKey"])
                tmdb = PlexClient.external_ids(m).get("tmdb")
                if tmdb:
                    place.films.setdefault(tmdb, []).append(key)
                for media in m.get("Media") or []:
                    for part in media.get("Part") or []:
                        if part.get("file"):
                            place.files[tail(part["file"])] = key
            for c in self._list(f"/library/sections/{s['key']}/all", type=COLLECTION):
                place.boxes[str(c["ratingKey"])] = str(c.get("title", ""))
            out.append(place)
        return out

    def _list(self, path: str, **params: Any) -> list[dict[str, Any]]:
        return _metadata(self.plex, path, **params)

    def _uri(self, items: list[str]) -> str:
        return (f"server://{self._machine}/com.plexapp.plugins.library/library/metadata/"
                + ",".join(items))

    def _edit(self, place: Place, box: str, **params: Any) -> None:
        self.plex.request("PUT", f"/library/sections/{place.id}/all", expect="none", params={
            "type": COLLECTION, "id": box, **params})

    def ours(self, box: str) -> bool:
        return LABEL in PlexClient.labels_of(self.plex.metadata(box))

    def items(self, box: str) -> list[str]:
        return [str(m["ratingKey"]) for m in self._list(f"/library/collections/{box}/children")]

    def create(self, place: Place, name: str, items: list[str]) -> str:
        made = self.plex.request("POST", "/library/collections", expect="json", params={
            "type": 1, "title": name, "smart": 0, "sectionId": place.id,
            "uri": self._uri(items)})
        found = (made.get("MediaContainer") or {}).get("Metadata") or []
        if not found:
            raise ClientError("Plex did not say which collection it made")
        return str(found[0]["ratingKey"])

    def mark(self, place: Place, box: str) -> None:
        self._edit(place, box, **{"label[0].tag.tag": LABEL, "label.locked": 1})

    def add(self, box: str, items: list[str]) -> None:
        for some in _parts(items):
            self.plex.request("PUT", f"/library/collections/{box}/items", expect="none",
                              params={"uri": self._uri(some)})

    def remove(self, box: str, items: list[str]) -> None:
        for item in items:
            self.plex.request("DELETE", f"/library/collections/{box}/items/{item}",
                              expect="none")

    def rename(self, place: Place, box: str, name: str) -> None:
        self._edit(place, box, **{"title.value": name, "title.locked": 1})

    def cover(self, place: Place, box: str, jpeg: bytes) -> None:
        send_poster(self.plex, box, jpeg)
        self._edit(place, box, **{"thumb.locked": 1})

    def home(self, place: Place, box: str, on: bool, first: bool) -> None:
        shown = {"promotedToRecommended": int(on), "promotedToOwnHome": int(on),
                 "promotedToSharedHome": 0}
        path = f"/hubs/sections/{place.id}/manage"
        if first:
            self.plex.request("POST", path, expect="none",
                              params={"metadataItemId": box, **shown})
        else:
            self.plex.request("PUT", f"{path}/custom.collection.{place.id}.{box}",
                              expect="none", params=shown)

    def delete(self, box: str) -> None:
        self.plex.request("DELETE", f"/library/collections/{box}", expect="none")


class JellyfinShelf:
    key, name = "jellyfin", "Jellyfin"

    def __init__(self, core: Core):
        self.core = core

    def ready(self) -> bool:
        c = self.core.cfg.library.jellyfin
        return bool(c.url and c.api_key)

    @property
    def jellyfin(self) -> JellyfinClient:
        client = self.core.library.jellyfin()
        assert client is not None
        return client

    def places(self) -> list[Place]:
        place = Place("all", "Jellyfin")
        for m in self.jellyfin.movies():
            tmdb = str((m.get("ProviderIds") or {}).get("Tmdb") or "")
            if tmdb.isdigit():
                place.films.setdefault(int(tmdb), []).append(str(m["Id"]))
            if m.get("Path"):
                place.files[tail(m["Path"])] = str(m["Id"])
        place.boxes = {str(b["Id"]): str(b.get("Name", "")) for b in self.jellyfin.box_sets()}
        return [place]

    def ours(self, box: str) -> bool:
        return False  # it has no mark of FansCut's: only the remembered ones are

    def items(self, box: str) -> list[str]:
        return self.jellyfin.box_items(box)

    def create(self, place: Place, name: str, items: list[str]) -> str:
        return self.jellyfin.create_box(name, items)

    def mark(self, place: Place, box: str) -> None:
        """Nothing to do: see ours()."""

    def add(self, box: str, items: list[str]) -> None:
        for some in _parts(items):
            self.jellyfin.change_box("POST", box, some)

    def remove(self, box: str, items: list[str]) -> None:
        for some in _parts(items):
            self.jellyfin.change_box("DELETE", box, some)

    def rename(self, place: Place, box: str, name: str) -> None:
        self.jellyfin.rename(box, name)

    def cover(self, place: Place, box: str, jpeg: bytes) -> None:
        self.jellyfin.set_poster(box, jpeg)

    def home(self, place: Place, box: str, on: bool, first: bool) -> None:
        """Jellyfin has no such thing."""

    def delete(self, box: str) -> None:
        self.jellyfin.delete_box(box)
