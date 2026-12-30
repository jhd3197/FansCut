from pathlib import Path

import pytest

from fanscut.config import PathMapping
from fanscut.library import scan
from fanscut.library.paths import map_path
from fanscut.library.service import Library
from fanscut.models import Episode

MAPS = [PathMapping(remote="/tv", local="/media/tv"),
        PathMapping(remote="/tv/anime", local="/media/anime"),
        PathMapping(remote="D:\\Shows", local="/media/shows")]


@pytest.mark.parametrize(("src", "want"), [
    ("/tv/Harbor Lights/S01E01.mkv", "/media/tv/Harbor Lights/S01E01.mkv"),
    ("/tv/anime/Harbor Lights/e1.mkv", "/media/anime/Harbor Lights/e1.mkv"),  # longest prefix wins
    ("/tvx/other.mkv", "/tvx/other.mkv"),  # prefix must end at a path boundary
    ("D:\\Shows\\Harbor Lights\\e1.mkv", "/media/shows/Harbor Lights/e1.mkv"),
    ("/elsewhere/a.mkv", "/elsewhere/a.mkv"),
])
def test_map_path(src, want):
    assert map_path(src, MAPS) == want


def test_map_path_exact_prefix_and_no_mappings():
    assert map_path("/tv", MAPS) == "/media/tv"
    assert map_path("/tv/a.mkv", []) == "/tv/a.mkv"


@pytest.mark.parametrize(("name", "want"), [
    ("Harbor Lights - S01E05 - Storm.mkv", (1, 5, False)),
    ("harbor.lights.s02e11.1080p.mkv", (2, 11, False)),
    ("Harbor Lights 1x07.mp4", (1, 7, False)),
    ("[Grp] Harbor Lights - 012 [1080p].mkv", (1, 12, True)),
    ("Harbor Lights E104.mkv", (1, 104, True)),
    ("Harbor Lights ep03.mkv", (1, 3, True)),
    ("notes.mkv", None),
    ("036 - Low Tide.mkv", (1, 36, True)),
    ("36. Low Tide.mkv", (1, 36, True)),
    ("Harbor Lights Episode 36 Low Tide.mkv", (1, 36, True)),
    ("Harbor Lights 036 [1080p].mkv", (1, 36, True)),
    ("Harbor_Lights_-_036v2_(BD)_[ABCD1234].mkv", (1, 36, True)),
    ("Harbor Lights (2010) [1080p].mkv", None),
    ("1999 - Making of.mkv", None),
    ("[Grp] Harbor Lights S2 - 01 [1080p].mkv", (2, 1, True)),
    ("Harbor Lights 2nd Season - 01.mkv", (2, 1, True)),
    ("Harbor_Lights_Season_2_-_01.mkv", (2, 1, True)),
])
def test_parse_episode(name, want):
    assert scan.parse_episode(name) == want


@pytest.mark.parametrize(("folder", "want"), [
    ("Season 02", 2), ("Harbor Lights S2 1080p", 2), ("Staffel 3", 3), ("2nd Season", 2),
    ("Book 2: Low Tide", 2),
    ("Specials", 0), ("Season 0", 0), ("Extras", None), ("Seasons 1-3", None), ("Tides 2", None),
])
def test_the_season_a_folder_says(folder, want):
    assert scan.season_in(folder) == want


def test_clean_title():
    assert scan.clean_title("Harbor Lights (2020)") == ("Harbor Lights", 2020)
    assert scan.clean_title("Harbor Lights") == ("Harbor Lights", None)


def make_tree(root: Path) -> None:
    (root / "Harbor Lights (2020)" / "Season 1").mkdir(parents=True)
    for n in (1, 2, 3):
        (root / "Harbor Lights (2020)" / "Season 1" / f"Harbor Lights - S01E{n:02d}.mkv").touch()
    (root / "Harbor Lights (2020)" / "readme.txt").touch()
    (root / "Tide Pool").mkdir()
    for n in (1, 2):
        (root / "Tide Pool" / f"Tide Pool - {n:03d}.mkv").touch()
    (root / "Empty").mkdir()
    (root / ".hidden").mkdir()


def test_scan_folder(tmp_path):
    make_tree(tmp_path)
    series = scan.list_folder_series(tmp_path)
    assert [(s.key, s.title, s.year, s.episode_count) for s in series] == [
        ("folder:Harbor Lights (2020)", "Harbor Lights", 2020, 3),
        ("folder:Tide Pool", "Tide Pool", None, 2),
    ]
    eps = scan.scan_series_dir(tmp_path / "Tide Pool")
    assert [(e.season, e.number, e.absolute) for e in eps] == [(1, 1, 1), (1, 2, 2)]
    assert eps[0].file.endswith("Tide Pool - 001.mkv")


def shelf(root: Path, **folders: tuple[str, list[int]]) -> Path:
    for folder, (name, numbers) in folders.items():
        at = root / "Harbor Lights" / folder.replace("_", " ")
        at.mkdir(parents=True)
        for n in numbers:
            (at / name.format(n)).touch()
    return root / "Harbor Lights"


def found(show: Path) -> list[tuple[str, int | None, str]]:
    return [(e.id, e.absolute, Path(e.file).parent.name) for e in scan.scan_series_dir(show)]


def test_a_season_that_starts_again_at_1_is_that_season(tmp_path):
    show = shelf(tmp_path, Season_1=("Harbor Lights - {:02d}.mkv", [1, 2]),
                 Season_2=("{:02d} - Tide.mkv", [1, 2]), Specials=("Special {:02d}.mkv", [1]))
    assert found(show) == [("S00E01", None, "Specials"), ("S01E01", 1, "Season 1"),
                           ("S01E02", 2, "Season 1"), ("S02E01", None, "Season 2"),
                           ("S02E02", None, "Season 2")]
    assert scan.list_folder_series(tmp_path)[0].season_count == 2


def test_numbers_that_go_on_are_one_season_and_know_the_other_number(tmp_path):
    name = "Harbor Lights - {:03d}.mkv"
    show = shelf(tmp_path, Season_1=(name, [1, 2, 3]), Season_2=(name, [4, 5]),
                 Season_3=(name, [6]))
    eps = scan.scan_series_dir(show)
    assert [e.id for e in eps] == [f"S01E{n:02d}" for n in range(1, 7)]  # what is saved is by these
    assert [e.also for e in eps] == ["", "", "", "S02E01", "S02E02", "S03E01"]


def test_with_files_missing_nobody_knows_where_a_season_starts(tmp_path):
    name = "Harbor Lights - {:03d}.mkv"
    show = shelf(tmp_path, Season_1=(name, [1, 2]), Season_2=(name, [5, 6]), Season_3=(name, [7]))
    assert [(e.id, e.also) for e in scan.scan_series_dir(show)] == [
        ("S01E01", ""), ("S01E02", ""), ("S01E05", ""), ("S01E06", ""), ("S01E07", "")]


def test_an_extra_is_no_episode(tmp_path):
    show = shelf(tmp_path, Extras=("Making of - {:02d}.mkv", [1, 2]),
                 Bonus=("Talk - {:02d}.mkv", [1]), Season_1=("Harbor Lights S01E{:02d}.mkv", [1]))
    assert found(show) == [("S01E01", None, "Season 1")]


def test_a_cut_finds_an_episode_by_its_other_number(tmp_path, cfg, monkeypatch):
    name = "Harbor Lights - {:03d}.mkv"
    shelf(tmp_path, Season_1=(name, [1, 2]), Season_2=(name, [3, 4]))
    cfg.library.folder.path = str(tmp_path)
    measured = []
    lib = Library(cfg, prober=lambda f: measured.append(Path(f).name) or {"duration": 1400.0})
    asked = {"S01E02": {}, "S02E02": {}, "S02E03": {}, "M901": {}}
    for _ in range(2):  # the second time from the list that is kept
        got = {e.id: e for e in lib.episodes("folder:Harbor Lights", only=asked) if e.id in asked}
        assert {i: (Path(e.file).name, e.duration) for i, e in got.items()} == {
            "S01E02": (name.format(2), 1400.0), "S02E02": (name.format(4), 1400.0)}
    assert sorted(measured) == [name.format(2), name.format(4)]
    assert [e.id for e in lib.episodes("folder:Harbor Lights")] == [
        "S01E01", "S01E02", "S01E03", "S01E04"]

    # the other way round: a cut from files counted straight through, and a library with seasons
    monkeypatch.setattr(lib, "_sonarr_episodes", lambda ident: [
        Episode(season=1, number=1, absolute=1, file="a.mkv", duration=1.0),
        Episode(season=2, number=1, absolute=2, file="b.mkv", duration=1.0)])
    got = {e.id: e.file for e in lib.episodes("sonarr:7", only={"S01E02": {}})}
    assert got == {"S01E01": "a.mkv", "S02E01": "b.mkv", "S01E02": "b.mkv"}


def test_scan_missing_folder(tmp_path):
    assert scan.list_folder_series(tmp_path / "nope") == []


def test_a_show_folder_can_say_which_show_it_is(tmp_path):
    for name in ("Harbor Lights (2005) {tvdb-555}", "Night Boat"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "S01E01.mkv").write_bytes(b"x")
    assert [(s.title, s.year, s.tvdb_id) for s in scan.list_folder_series(tmp_path)] == [
        ("Harbor Lights", 2005, 555), ("Night Boat", None, None)]
