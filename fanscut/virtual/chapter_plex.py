"""Publish a chapter show in the local NFO library, keeping its full-volume playlist."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from xml.etree import ElementTree

from marcarr.common.clients import PlexClient
from marcarr.common.errors import AppError

from .plex import folders

if TYPE_CHECKING:
    from ..core import Core

LIBRARY = "FansCut shows"
AGENT = "tv.plex.agents.nfo.series"
SECTIONS = "/library/sections"
WAIT = 25.0
Item = dict[str, Any]
Episodes = dict[tuple[int, int], Path]


def library(core: Core) -> str:
    """Only reuse a library dedicated to this output folder."""
    if not core.in_plex.set_up() or not core.in_plex.here():
        raise AppError("Connect FansCut to a local Plex server first")
    client = core.in_plex.client
    root = core.cfg.output_dir.resolve() / LIBRARY
    if root.resolve() != root:
        raise AppError(f"{root} must be a local folder")

    def find() -> str:
        found = client.request("GET", SECTIONS)["MediaContainer"].get("Directory", [])
        matches = [s for s in found if s["title"].casefold() == LIBRARY.casefold()
                   or root in map(Path, folders(s))]
        if not matches:
            return ""
        hit = matches[0]
        if (len(matches) != 1 or hit["title"] != LIBRARY or hit["type"] != "show"
                or hit.get("agent") != AGENT or list(map(Path, folders(hit))) != [root]):
            raise AppError(f"{LIBRARY} needs a dedicated TV library with the NFO agent at {root}")
        return str(hit["key"])

    if key := find():
        return key
    root.mkdir(parents=True, exist_ok=True)
    client.request("POST", SECTIONS, expect="none", params={
        "name": LIBRARY, "location": str(root), "type": "show", "scanner": "Plex TV Series",
        "agent": AGENT, "language": "en-US", "prefs[useLocalAssets]": 1,
        "prefs[flattenSeasons]": 0, "prefs[enableBIFGeneration]": 0})
    if key := find():
        return key
    raise AppError(f"Plex did not create {LIBRARY}. Check that it can read {root}")


def _items(client: PlexClient, path: str) -> list[Item]:
    return client.request("GET", path)["MediaContainer"].get("Metadata") or []


def _files(folder: Path, titles: dict[int, str]) -> Episodes:
    files: Episodes = {}
    for season in titles:
        for path in (folder / f"Season {season:02d}").iterdir():
            if path.suffix.lower() not in (".mp4", ".mov", ".m4v", ".mkv"):
                continue
            code = re.findall(r"S(\d+)E(\d+)", path.stem, re.I)
            if not code or int(code[-1][0]) != season:
                raise AppError(f"Unexpected episode file: {path.name}")
            number = season, int(code[-1][1])
            if number in files:
                raise AppError(f"Duplicate episode: {path.name}")
            files[number] = path
    if 0 not in titles or {s for s, _ in files} != set(titles):
        raise AppError("A season has no files. Check the chapter drive and the full volumes")
    return files


def _matches(ep: Item, path: Path) -> bool:
    parts = [p for m in ep.get("Media", []) for p in m.get("Part", [])]
    if (len(parts) != 1 or not parts[0].get("file") or ep.get("deletedAt")
            or parts[0].get("exists") is False or parts[0].get("accessible") is False):
        return False
    found = Path(parts[0]["file"])
    if found == path:
        return True
    try:
        return found.name == path.name and found.samefile(path)
    except OSError:
        return False


def _scan(core: Core, section: str, folder: Path, files: Episodes
          ) -> tuple[Item, dict[int, Item], dict[tuple[int, int], Item]]:
    client = core.in_plex.client
    core.in_plex.scan(section, str(folder))
    until = time.monotonic() + WAIT
    while True:
        shows = [m for m in client.shows(section) if m["title"] == folder.name]
        if len(shows) == 1:
            key = shows[0]["ratingKey"]
            leaves = client.leaves(key)
            eps = {(m["parentIndex"], m["index"]): m for m in leaves}
            if (len(leaves) == len(files) and eps.keys() == files.keys()
                    and all(_matches(eps[n], f) for n, f in files.items())):
                seasons = _items(client, f"/library/metadata/{key}/children")
                by_number = {m["index"]: m for m in seasons}
                if len(seasons) == len(by_number) and by_number.keys() == {s for s, _ in eps}:
                    return shows[0], by_number, eps
        if time.monotonic() >= until:
            raise AppError(f"Plex has not found all the episodes of {folder.name}. Check that "
                           "the drive is visible to Plex, then publish again")
        time.sleep(0.5)


def _picture(client: PlexClient, item: Item, path: Path, field: str = "thumb") -> None:
    if not path.is_file():
        return
    data = path.read_bytes()
    old = item.get(field) or ""
    if (re.fullmatch(r"/library/metadata/\d+/(?:thumb|art)(?:/\d+)?", old)
            and client.get_image(old) == data):
        return
    kind = "posters" if field == "thumb" else "arts"
    client.request("POST", f"/library/metadata/{item['ratingKey']}/{kind}", data=data,
                   headers={"Content-Type": "image/jpeg"}, expect="none")


def _playlist(client: PlexClient, title: str, wanted: list[str]) -> None:
    """Only extend a list that already contains these volumes in their original order."""
    named = [m for m in _items(client, "/playlists") if m["title"] == title]
    if not named:
        pid = client.create_playlist(title, wanted)
    else:
        if len(named) != 1 or named[0].get("smart") or named[0].get("playlistType") != "video":
            raise AppError(f"Choose another name for the playlist {title!r}")
        pid = named[0]["ratingKey"]
    path = f"/playlists/{pid}/items"
    rows = _items(client, path)
    current = [str(m["ratingKey"]) for m in rows]
    if current != [k for k in wanted if k in current]:
        raise AppError(f"Playlist {title!r} has different items or order. It was left alone")
    if current == wanted:
        return
    machine = client.identity()["machineIdentifier"]
    for n, key in enumerate(wanted):
        if key in current:
            continue
        uri = f"server://{machine}/com.plexapp.plugins.library/library/metadata/{key}"
        client.request("PUT", path, params={"uri": uri}, expect="none", retry=False)
        rows = _items(client, path)
        if n < len(rows) - 1 and str(rows[-1]["ratingKey"]) == key:
            after = {"after": rows[n - 1]["playlistItemID"]} if n else {}
            client.request("PUT", f"{path}/{rows[-1]['playlistItemID']}/move",
                           params=after, expect="none")
    if [str(m["ratingKey"]) for m in _items(client, path)] != wanted:
        raise AppError(f"Plex did not save all the volumes in {title!r} in order")


def _shelf(client: PlexClient, section: str, title: str, wanted: list[str]) -> None:
    """A row in this library only, with the full volumes after the chapter seasons."""
    def named() -> list[Item]:
        found = _items(client, f"{SECTIONS}/{section}/collections")
        return [m for m in found if m["title"] == title]

    def uri(keys: list[str]) -> str:
        machine = client.identity()["machineIdentifier"]
        return f"server://{machine}/com.plexapp.plugins.library/library/metadata/" + ",".join(keys)

    rows = named()
    if not rows:
        client.request("POST", "/library/collections", expect="none", params={
            "sectionId": section, "type": 3, "title": title, "smart": 0, "uri": uri(wanted)})
        rows = named()
    if len(rows) != 1 or rows[0].get("subtype") != "season" or rows[0].get("smart"):
        raise AppError(f"Choose another name for the season collection {title!r}")
    key = rows[0]["ratingKey"]
    path = f"/library/collections/{key}"

    def order() -> list[str]:
        return [str(m["ratingKey"]) for m in _items(client, f"{path}/children")]

    present = order()
    if len(set(present)) != len(present) or not set(present) <= set(wanted):
        raise AppError(f"The collection {title!r} has other items. It was left alone")
    manage = f"/hubs/sections/{section}/manage"
    name = f"custom.collection.{section}.{key}"
    hubs = client.request("GET", manage)["MediaContainer"].get("Hub") or []
    row = next((h for h in hubs if h["identifier"] == name), None)
    if row and (row.get("promotedToOwnHome") or row.get("promotedToSharedHome")):
        raise AppError(f"The collection {title!r} is on a home screen. It was left alone")
    missing = [k for k in wanted if k not in present]
    if missing:
        client.request("PUT", f"{path}/items", expect="none", params={"uri": uri(missing)})
        present = order()
    if present != wanted and sorted(present) == sorted(wanted):
        for item in reversed(wanted):
            client.request("PUT", f"{path}/items/{item}/move", expect="none")
        present = order()
    if present != wanted:
        raise AppError(f"Plex did not save the seasons of {title!r} in order")
    visibility = {"promotedToRecommended": 1, "promotedToOwnHome": 0, "promotedToSharedHome": 0}
    if not row:
        client.request("POST", manage, expect="none", params={"metadataItemId": key, **visibility})
    elif not row.get("promotedToRecommended"):
        client.request("PUT", f"{manage}/{name}", expect="none", params=visibility)


def sync(core: Core, section: str, folder: Path, titles: dict[int, str], playlist: str,
         shelf: str = "", summary: str = "") -> None:
    """Wait for the exact files before changing metadata, even when a title already exists."""
    if folder.parent != core.cfg.output_dir.resolve() / LIBRARY or folder.resolve() != folder:
        raise AppError("The show needs its own folder in FansCut shows")
    files = _files(folder, titles)
    show, seasons, eps = _scan(core, section, folder, files)
    client = core.in_plex.client

    def name(item: Item, kind: int, title: str | None) -> None:
        if title and title != item.get("title"):
            client.request("PUT", f"{SECTIONS}/{section}/all", expect="none", params={
                "type": kind, "id": item["ratingKey"], "title.value": title, "title.locked": 1})

    if shelf:
        order = [n for n in sorted(seasons) if n] + [0]
        _shelf(client, section, shelf, [str(seasons[n]["ratingKey"]) for n in order])
    if summary and show.get("summary") != summary:
        client.request("PUT", f"{SECTIONS}/{section}/all", expect="none", params={
            "type": 2, "id": show["ratingKey"], "summary.value": summary, "summary.locked": 1})
    _picture(client, show, folder / "poster.jpg")
    _picture(client, show, folder / "background.jpg", "art")
    for i, season in seasons.items():
        name(season, 3, titles[i])
        _picture(client, season, folder / f"Season {i:02d}" / f"Season{i:02d}.jpg")
    for number, ep in eps.items():
        path = files[number]
        if (nfo := path.with_suffix(".nfo")).is_file():
            name(ep, 4, ElementTree.parse(nfo).findtext("title"))
        _picture(client, ep, path.with_suffix(".jpg"))
    _playlist(client, playlist, [str(eps[n]["ratingKey"]) for n in sorted(eps) if n[0] == 0])
