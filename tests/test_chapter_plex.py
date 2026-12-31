"""Plex publication with local zero-byte files and a mocked scanner."""

import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import responses
from marcarr.common.errors import AppError

from fanscut.core import Core
from fanscut.virtual import chapter_plex as publish
from fanscut.virtual import plex
from tests.conftest import PLEX

NAME = "Harbor Lights"
LIST = "Harbor Lights in order"
SHELF = "Harbor Lights seasons"
HUBS = "/hubs/sections/1/manage"
TITLES = {0: "Full Volumes", 1: "North Pier"}


class Scanner:
    def __init__(self, folder):
        self.folder = folder
        self.sections = []
        self.calls = []
        self.photos = {}
        self.shows = [{"title": NAME, "ratingKey": "2"}]
        self.seasons = [{"index": i, "title": f"Season {i}", "ratingKey": str(3 + i)}
                        for i in TITLES]
        self.episodes = []
        self.lists = []
        self.ids = []
        self.collections = []
        self.order = []
        self.hubs = []
        for i, (season, number) in enumerate(((0, 3), (0, 1), (0, 2), (1, 1), (1, 2))):
            stem = f"{NAME} - S{season:02d}E{number:02d}"
            path = folder / f"Season {season:02d}" / (stem + (".mkv" if season else ".mp4"))
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
            path.with_suffix(".nfo").write_text(f"<episodedetails><title>Song {i}</title></episodedetails>")
            self.episodes.append({"parentIndex": season, "index": number, "title": "Unknown",
                                  "ratingKey": str(10 + i), "Media": [{"Part": [{"file": str(path)}]}]})
        (folder / "poster.jpg").write_bytes(b"cover")
        (folder / "background.jpg").write_bytes(b"landscape")
        (folder / "Season 01/Season01.jpg").write_bytes(b"season")
        Path(self.episodes[-1]["Media"][0]["Part"][0]["file"]).with_suffix(".jpg").write_bytes(b"frame")

    def __call__(self, request):
        url = urlsplit(request.url)
        args = {k: v[0] for k, v in parse_qs(url.query).items()}
        path = url.path
        assert request.headers["X-Plex-Token"] == "offline"
        if path in self.photos:
            return 200, {"Content-Type": "image/jpeg"}, self.photos[path]
        if request.method != "GET" or path.endswith("/refresh"):
            self.calls.append((request.method, path, args))
        result = self.answer(request.method, path, args, request.body)
        return 200, {}, json.dumps({"MediaContainer": result})

    def answer(self, method, path, args, body):
        if path == "/library/sections":
            if method == "POST":
                self.sections.append({"key": "1", "title": args["name"], "type": args["type"],
                                      "agent": args["agent"], "Location": [{"path": args["location"]}]})
            return {"Directory": self.sections}
        if path == "/library/sections/1/refresh":
            assert args["path"] == str(self.folder)
            return {}
        if path == "/":
            return {"machineIdentifier": "here"}
        if path == HUBS and method == "GET":
            return {"Hub": self.hubs}
        if path == HUBS or path == f"{HUBS}/custom.collection.1.7":
            if not self.hubs:
                assert method == "POST" and args["metadataItemId"] == "7"
                self.hubs = [{"identifier": "custom.collection.1.7"}]
            else:
                assert method == "PUT"
            self.hubs[0].update({k: int(v) for k, v in args.items() if k.startswith("promoted")})
            return {}
        if method == "GET":
            return {"Metadata": {"/library/sections/1/all": self.shows,
                                 "/library/metadata/2/children": self.seasons,
                                 "/library/metadata/2/allLeaves": self.episodes,
                                 "/library/sections/1/collections": self.collections,
                                 "/library/collections/7/children": [{"ratingKey": k} for k in self.order],
                                 "/playlists": self.lists,
                                 "/playlists/6/items": [{"ratingKey": k, "playlistItemID": "item" + k}
                                                        for k in self.ids]}[path]}
        if path == "/library/collections":
            assert args["type"] == "3" and args["smart"] == "0" and args["sectionId"] == "1"
            self.collections = [{"title": args["title"], "subtype": "season", "ratingKey": "7"}]
            self.order = args["uri"].split("/")[-1].split(",")
            return {}
        if path == "/library/collections/7/items":
            self.order.extend(args["uri"].split("/")[-1].split(","))
            return {}
        if path.startswith("/library/collections/7/items/") and path.endswith("/move"):
            key = path.split("/")[-2]
            self.order.remove(key)
            self.order.insert(0, key)
            return {}
        if path == "/playlists":
            self.lists = [{"title": args["title"], "ratingKey": "6", "playlistType": "video"}]
            self.ids = [args["uri"].split("/")[-1]]
            return {"Metadata": self.lists}
        if path == "/playlists/6/items":
            self.ids.append(args["uri"].split("/")[-1])
            return {}
        if path.endswith("/move"):
            key = path.split("/")[-2][4:]
            self.ids.remove(key)
            self.ids.insert(1 + self.ids.index(args["after"][4:]) if "after" in args else 0, key)
            return {}
        all_items = {e["ratingKey"]: e for e in self.shows + self.seasons + self.episodes}
        if path == "/library/sections/1/all":
            field = "summary" if "summary.value" in args else "title"
            assert args[f"{field}.locked"] == "1"
            all_items[args["id"]][field] = args[f"{field}.value"]
        else:
            _, _, _, key, kind = path.split("/")
            field = "art" if kind == "arts" else "thumb"
            photo = f"/library/metadata/{key}/{field}/7"
            all_items[key][field] = photo
            self.photos[photo] = body
        return {}


@pytest.fixture
def server(cfg, db, monkeypatch):
    cfg.library.plex.url, cfg.library.plex.token = PLEX, "offline"
    monkeypatch.setattr(plex, "is_here", lambda url: True)
    monkeypatch.setattr(publish, "WAIT", 0)
    scanner = Scanner(cfg.output_dir.resolve() / publish.LIBRARY / NAME)
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rs:
        for method in ("GET", "POST", "PUT"):
            rs.add_callback(method, re.compile(re.escape(PLEX) + "/.*"), scanner)
        yield Core(cfg, db), scanner


def test_show_scan_is_scoped_and_republishing_is_idempotent(server):
    core, scanner = server
    section = publish.library(core)
    assert section == "1"
    assert scanner.sections[0]["agent"] == "tv.plex.agents.nfo.series"
    publish.sync(core, section, scanner.folder, TITLES, LIST)
    assert [m["title"] for m in scanner.seasons] == list(TITLES.values())
    assert [m["title"] for m in scanner.episodes] == [f"Song {i}" for i in range(5)]
    assert scanner.ids == ["11", "12", "10"]
    assert set(scanner.photos.values()) == {b"landscape", b"cover", b"season", b"frame"}
    scanner.calls.clear()
    publish.sync(core, publish.library(core), scanner.folder, TITLES, LIST)
    assert scanner.calls == [("GET", "/library/sections/1/refresh", {"path": str(scanner.folder)})]


def test_library_does_not_adopt_or_replace_a_different_folder(server):
    core, scanner = server
    publish.library(core)
    scanner.sections[0]["Location"].append({"path": "other"})
    scanner.calls.clear()
    with pytest.raises(AppError, match="dedicated"):
        publish.library(core)
    assert not scanner.calls


def test_volumes_can_publish_without_chapter_seasons(server):
    core, scanner = server
    scanner.seasons = scanner.seasons[:1]
    scanner.episodes = scanner.episodes[:3]
    publish.sync(core, publish.library(core), scanner.folder, {0: TITLES[0]}, LIST)
    assert scanner.seasons[0]["title"] == TITLES[0]
    assert scanner.ids == ["11", "12", "10"]


def test_an_empty_chapter_season_blocks_a_misleading_scan(server):
    core, scanner = server
    section = publish.library(core)
    scanner.calls.clear()
    (scanner.folder / "Season 02").mkdir()
    with pytest.raises(AppError, match="season has no files"):
        publish.sync(core, section, scanner.folder, {**TITLES, 2: "South Pier"}, LIST)
    assert not scanner.calls


def test_wait_for_matching_files_before_editing_metadata(server):
    core, scanner = server
    section = publish.library(core)
    scanner.calls.clear()
    scanner.episodes[0]["Media"][0]["Part"][0]["file"] = str(scanner.folder / "other.mp4")
    with pytest.raises(AppError, match="has not found"):
        publish.sync(core, section, scanner.folder, TITLES, LIST)
    assert not any(method != "GET" for method, _, _ in scanner.calls)


def test_recovered_volume_goes_back_in_sequence_and_manual_lists_are_kept(server):
    core, scanner = server
    section = publish.library(core)
    scanner.lists = [{"title": LIST, "ratingKey": "6", "playlistType": "video"}]
    scanner.ids = ["11", "10"]
    publish.sync(core, section, scanner.folder, TITLES, LIST)
    assert scanner.ids == ["11", "12", "10"]
    scanner.ids.reverse()
    with pytest.raises(AppError, match="left alone"):
        publish.sync(core, section, scanner.folder, TITLES, LIST)
    assert scanner.ids == ["10", "12", "11"]


def test_shelf_and_summary_are_optional_and_idempotent(server):
    core, scanner = server
    section = publish.library(core)
    publish.sync(core, section, scanner.folder, TITLES, LIST, SHELF, "A ferry at dusk.")
    assert scanner.shows[0]["summary"] == "A ferry at dusk."
    assert scanner.order == ["4", "3"]
    assert scanner.hubs == [{"identifier": "custom.collection.1.7", "promotedToRecommended": 1,
                             "promotedToOwnHome": 0, "promotedToSharedHome": 0}]
    scanner.calls.clear()
    publish.sync(core, section, scanner.folder, TITLES, LIST, SHELF, "A ferry at dusk.")
    assert scanner.calls == [("GET", "/library/sections/1/refresh", {"path": str(scanner.folder)})]
    scanner.order = ["3"]
    scanner.hubs[0]["promotedToRecommended"] = 0
    publish.sync(core, section, scanner.folder, TITLES, LIST, shelf=SHELF)
    assert scanner.order == ["4", "3"] and scanner.hubs[0]["promotedToRecommended"]
    assert scanner.shows[0]["summary"] == "A ferry at dusk."
    assert len(scanner.collections) == 1


@pytest.mark.parametrize("unsafe", ["smart", "other", "type", "duplicate", "home", "shared"])
def test_shelf_never_repurposes_other_content_or_shares_new_items(server, unsafe):
    core, scanner = server
    section = publish.library(core)
    scanner.collections = [{"title": SHELF, "subtype": "season", "ratingKey": "7"}]
    if unsafe == "smart":
        scanner.collections[0]["smart"] = True
    elif unsafe == "type":
        scanner.collections[0]["subtype"] = "episode"
    elif unsafe == "duplicate":
        scanner.collections *= 2
    elif unsafe == "other":
        scanner.order = ["8"]
    else:
        field = "promotedToOwnHome" if unsafe == "home" else "promotedToSharedHome"
        scanner.hubs = [{"identifier": "custom.collection.1.7", field: True}]
    scanner.calls.clear()
    with pytest.raises(AppError, match="collection"):
        publish.sync(core, section, scanner.folder, TITLES, LIST, shelf=SHELF)
    assert not any(method != "GET" for method, _, _ in scanner.calls)
