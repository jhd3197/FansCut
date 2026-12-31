"""A teaser goes under its film in Plex: a copy in the film's own folder, and never a film of
its own. Small films, and a Plex that finds trailers the way the real one does."""

import json
import os
import re
from pathlib import Path

import pytest
import responses
from fastapi.testclient import TestClient
from marcarr.common.errors import FFmpegError

from fanscut.library.scan import list_folder_series, list_movies_folder
from fanscut.server import create_app
from fanscut.timeline import teaser
from fanscut.virtual import plex as plexes
from tests.conftest import PLEX, needs_ffmpeg
from tests.test_built_plex import FolderPlex, add, build
from tests.test_virtual import film

POOL = "Tide Pool (2001) {tmdb-901}"
TWO = "Tide Pool Two (2003) {tmdb-902}"
SHOW = "Harbor Lights (2005) {tvdb-555}"


def is_trailer(f: Path) -> bool:
    return f.stem.endswith(("-trailer", "-short")) or f.parent.name.lower() in ("trailers", "shorts")


class TrailerPlex(FolderPlex):
    """Trailers are no films to it, and it sees them only when it looks at the film again.
    It knows one by the name of its file: another video under that name it does not read.
    But a folder Trailers right in the folder of a library is a folder of films."""

    def __init__(self, films: Path, shows: Path):
        super().__init__()
        self.sections[0]["Location"] = [{"path": str(films)}]
        self.sections.append({"key": "2", "type": "show", "title": "TV Shows", "scanner": "",
                              "agent": "tv.plex.agents.series", "Location": [{"path": str(shows)}]})
        self.extras: dict[str, dict[str, int]] = {}  # of a film: the files, as big as they were
        self.sleeps = False
        self.items = {str(films / n / f"{n}.mkv"): str(100 + i) for i, n in enumerate((POOL, TWO))}
        self.show = {"ratingKey": "300", "title": "Harbor Lights", "year": 2005,
                     "Guid": [{"id": "tvdb://555"}], "Location": [{"path": str(shows / SHOW)}]}

    def no_film(self, f: Path) -> bool:
        box = f.parent
        if box.name not in teaser.FOLDERS or not any(
                Path(at["path"]) == box.parent for s in self.sections for at in s["Location"]):
            return is_trailer(f)
        said = box.parent / ".plexignore"
        return said.is_file() and f"{box.name}/*" in said.read_text("utf-8").splitlines()

    def films(self, client, key) -> list[str]:
        """What is in that library after a scan."""
        client.core.in_plex.scan(key, "")
        return sorted(m["title"] for m in client.core.in_plex.client.movies(key))

    def answer(self, method, path, q, body):
        if path == "/library/sections/2/all":
            return {"Metadata": [{k: v for k, v in self.show.items() if k != "Location"}]}
        if path == "/library/metadata/300/allLeaves":
            at = sorted(Path(self.show["Location"][0]["path"]).glob("Season*/*.mkv"))
            return {"Metadata": [{"ratingKey": str(301 + i), "parentIndex": 1, "index": i + 1,
                                  "title": f.stem, "duration": 6000, "Media": [
                                      {"duration": 6000, "Part": [{"file": str(f)}]}]}
                                 for i, f in enumerate(at)]}
        if path == "/library/metadata/300" and method == "GET":
            return {"Metadata": [self.show]}
        if m := re.fullmatch(r"/library/metadata/(\d+)/refresh", path):
            at = (self.show["Location"][0]["path"] if m[1] == "300" else
                  os.path.dirname(next(f for f, k in self.items.items() if k == m[1])))
            if not self.sleeps:
                known = self.extras.get(m[1], {})
                self.extras[m[1]] = {str(f): known.get(str(f), f.stat().st_size)
                                     for f in sorted(Path(at).glob("*/*.mkv")) if is_trailer(f)}
            return {}
        if m := re.fullmatch(r"/library/metadata/(\d+)/extras", path):
            return {"Metadata": [{"ratingKey": "9", "type": "clip", "Media": [
                {"Part": [{"file": f, "size": size}]}]}
                for f, size in self.extras.get(m[1], {}).items()]}
        out = super().answer(method, path, q, body)
        if path.endswith(("/all", "/refresh")) and out and "Metadata" in out:
            self.items = {f: k for f, k in self.items.items() if not self.no_film(Path(f))}
            out["Metadata"] = [{**x, "title": re.sub(r" [({].*", "", x["title"])}
                               for x in out["Metadata"] if not self.no_film(
                Path(x["Media"][0]["Part"][0]["file"]))]
        return out


@pytest.fixture
def films(tmp_path, small) -> Path:
    root = tmp_path / "films"
    for name in (POOL, TWO):
        (root / name).mkdir(parents=True)
        os.link(small, root / name / f"{name}.mkv")
    season = tmp_path / "shows" / SHOW / "Season 01"
    season.mkdir(parents=True)
    for n in (1, 2):
        os.link(small, season / f"Harbor Lights - S01E0{n}.mkv")
    return root


@pytest.fixture(scope="module")
def small(tmp_path_factory) -> Path:
    return Path(film(tmp_path_factory.mktemp("small") / "film.mkv", seconds=6, tone=300))


@pytest.fixture
def plex(cfg, films, tmp_path):
    fake = TrailerPlex(films, tmp_path / "shows")
    cfg.library.plex.url, cfg.library.plex.token = PLEX, "tok"
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rs:
        for method in ("GET", "POST", "PUT", "DELETE"):
            rs.add_callback(method, re.compile(re.escape(PLEX) + "/.*"), fake)
        yield fake


@pytest.fixture
def client(cfg, tmp_path, films, plex, monkeypatch):
    cfg.library.movies.path = str(films)
    cfg.library.folder.path = str(tmp_path / "shows")
    cfg.catalogues.offline = True
    cfg.paths.output_dir = str(tmp_path / "output")
    monkeypatch.setattr(plexes, "ASK_AGAIN", 0.0)
    monkeypatch.setattr(plexes, "FOUND_IN", 0.5)
    monkeypatch.setattr(teaser, "GONE_IN", 0.5, raising=False)
    monkeypatch.setattr(plexes.time, "sleep", lambda s: None)
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        c.core = c.app.state.core  # type: ignore[attr-defined]
        yield c


def cut(client, title="Tide Pool", films=(901,), show=False, category="Teaser", **more) -> str:
    """A cut of two scenes, matched but not built."""
    if show:
        key = client.get("/api/library/series").json()["series"][0]["key"]
        sources = {"S01E01": {"duration": 6}, "S01E02": {"duration": 6}}
    else:
        key = f"movie:{films[0]}"
        sources = {f"M{t}": {"kind": "movie", "tmdb": t, "duration": 6} for t in films}
    used = list(sources)
    segs = [{"src": used[0], "start": 1, "end": 2}, {"src": used[-1], "start": 3, "end": 4}]
    doc = {"schema": 2, "kind": "timeline", "title": title, "series": {"title": title},
           "category": category, "sources": sources,
           "parts": [{"title": "Teaser", "segments": segs}], **more}
    made = client.post(f"/api/series/{key}/timelines", json=doc)
    assert made.status_code == 201, made.text
    tid: str = made.json()["id"]
    client.post(f"/api/timelines/{tid}/sync")
    client.core.worker.run_pending()
    return tid


def there(folder: Path) -> list[str]:
    return sorted(str(f.relative_to(folder)).replace("\\", "/") for f in folder.rglob("*")
                  if f.is_file())


@needs_ffmpeg
def test_a_teaser_goes_under_its_film(client, plex, films):
    tid = cut(client)
    made = build(client, tid, to_plex=True)
    out = Path(made["outputs"][0])
    assert out.parent.name == "Tide Pool teaser" and out.name == "Tide Pool teaser-trailer.mkv"
    assert not list(out.parent.glob("*.nfo"))  # it would make a film of it

    seen = client.get(f"/api/cuts/{tid}/in-plex").json()
    assert seen["job"]["message"] == "It is in Plex, under Tide Pool"
    assert seen["under"] == "Tide Pool" and seen["added"] == {"library": "Movies"}
    assert there(films / POOL) == ["Tide Pool (2001) {tmdb-901}.mkv", "Trailers/Teaser.mkv"]
    copy = films / POOL / "Trailers" / "Teaser.mkv"
    assert tracks(client, copy) == [("subrip", "und", False)] and not tracks(client, out)
    # no library of its own, not in the collection of cuts, and the button opens the film
    assert [s["title"] for s in plex.sections] == ["Movies", "TV Shows"]
    assert not [c for c in plex.calls if "collections" in c[1]]
    assert client.get(f"/api/cuts/{tid}/plex").json()["url"].endswith("%2Fmetadata%2F100")

    # built again it is one teaser, not two; FansCut takes it for no film either
    build(client, tid)
    assert client.get(f"/api/cuts/{tid}/in-plex").json()["job"]["status"] == "done"
    assert there(films / POOL)[1:] == ["Trailers/Teaser.mkv"]
    movies = client.get("/api/library/movies?refresh=true").json()["movies"]
    assert sorted(m["title"] for m in movies) == ["Tide Pool", "Tide Pool Two"]

    # the cut goes, and its teaser with it; the film stays
    client.delete(f"/api/timelines/{tid}")
    assert there(films / POOL) == ["Tide Pool (2001) {tmdb-901}.mkv"]
    assert not (films / POOL / "Trailers").exists() and plex.extras["100"] == {}
    assert out.is_file() and not client.core.plex_items("cut")


@needs_ffmpeg
def test_what_was_in_the_folder_stays(client, films):
    box = films / POOL / "trailers"
    box.mkdir()
    (box / "teaser.mp4").write_bytes(b"theirs")
    tid = cut(client)
    build(client, tid)
    assert add(client, tid)["added"]
    assert there(films / POOL / "trailers") == ["Teaser 2.mkv", "teaser.mp4"]

    # another file under our name is not ours to touch either
    (box / "Teaser 2.mkv").write_bytes(b"theirs too")
    build(client, tid)
    assert there(box) == ["Teaser 2.mkv", "Teaser 3.mkv", "teaser.mp4"]
    client.delete(f"/api/timelines/{tid}")
    assert there(box) == ["Teaser 2.mkv", "teaser.mp4"]
    assert (box / "teaser.mp4").read_bytes() == b"theirs"


@needs_ffmpeg
def test_a_teaser_of_a_show_goes_in_the_shows_folder(client, plex, tmp_path):
    tid = cut(client, "The Lamp", show=True)
    build(client, tid)
    seen = add(client, tid)
    assert seen["job"]["message"] == "It is in Plex, under Harbor Lights"
    assert seen["added"] == {"library": "TV Shows"} and seen["under"] == "Harbor Lights"
    assert "Trailers/The Lamp.mkv" in there(tmp_path / "shows" / SHOW)
    assert plex.extras["300"]
    shows = list_folder_series(tmp_path / "shows")
    assert [s.episode_count for s in shows] == [2]


@needs_ffmpeg
def test_it_says_what_is_in_the_way(client, plex, films, monkeypatch):
    plex.sleeps = True  # Plex takes its time
    tid = cut(client)
    build(client, tid)
    seen = add(client, tid)
    assert seen["job"]["status"] == "failed" and "does not show it yet" in seen["job"]["message"]
    assert seen["added"] is None
    plex.sleeps = False
    assert add(client, tid)["added"] and there(films / POOL)[1:] == ["Trailers/Teaser.mkv"]
    client.delete(f"/api/timelines/{tid}")

    # a library FansCut can only read: said before the build, not after it
    def no(*a, **k):
        raise PermissionError(13, "Permission denied")
    tid = cut(client)
    with monkeypatch.context() as m:
        m.setattr(teaser.tempfile, "TemporaryFile", no)
        job = client.post(f"/api/timelines/{tid}/render", json={"to_plex": True}).json()
        client.core.worker.run_pending()
    done = client.get(f"/api/jobs/{job['id']}").json()
    assert done["status"] == "failed" and "can't write in" in done["message"]
    build(client, tid)
    with monkeypatch.context() as m:
        m.setattr(teaser.subs, "copy_with", no)
        said = add(client, tid)["job"]
    assert said["status"] == "failed" and "Put " in said["message"]
    assert there(films / POOL) == ["Tide Pool (2001) {tmdb-901}.mkv"]

    plex.items = {f: k for f, k in plex.items.items() if k != "100"}
    monkeypatch.setattr(TrailerPlex, "answer", lambda self, method, path, q, body: (
        {"Metadata": []} if path.endswith("/all") else FolderPlex.answer(
            self, method, path, q, body)))
    assert "Tide Pool is not in Plex" in add(client, tid)["job"]["message"]


@needs_ffmpeg
def test_films_in_one_folder_get_no_trailers(client, plex, films):
    core = client.core
    two = films / POOL / f"{TWO}.mkv"
    os.link(films / TWO / f"{TWO}.mkv", two)
    doc = {"category": "Teaser", "title": "Tide Pool", "sources": {
        "M901": {"kind": "movie", "tmdb": 901}}, "parts": [{"segments": [{"src": "M901"}]}]}
    real = core.library.list_movies

    def flat(merged=True):
        found, errors = real(merged)
        for m in found:
            m.file = str(films / POOL / f"{TWO if m.tmdb_id == 902 else POOL}.mkv")
        return found, errors
    core.library.list_movies = flat
    with pytest.raises(Exception, match="a folder of its own"):
        core.built_in_plex.trailers.place(doc, "movie:901")


@needs_ffmpeg
def test_other_cuts_are_films_as_before(client, plex, tmp_path):
    tid = cut(client, "Both Tides", films=(901, 902))  # a teaser of two films has none to go under
    made = build(client, tid, to_plex=True)
    assert Path(made["outputs"][0]).name == "Both Tides.mkv"
    seen = client.get(f"/api/cuts/{tid}/in-plex").json()
    assert seen["under"] == "" and seen["added"] == {"library": "FansCut movies"}


@needs_ffmpeg
def test_a_trailer_that_was_a_film_there_moves_under_its_film(client, plex, tmp_path):
    tid = cut(client, "Tide Pool trailer", category="Trailer")
    build(client, tid)
    old = str(tmp_path / "output" / "Tide Pool trailer")
    plex.library("FansCut movies")
    plex.sections[2]["Location"] = [{"path": "X:\\"}, {"path": old}]
    client.core._remember_plex("cut", tid, "9", "Tide Pool trailer", {
        "section": "3", "library": "FansCut movies", "file": "x", "folder": old})
    assert client.get(f"/api/cuts/{tid}/in-plex").json()["added"] is None
    assert add(client, tid)["added"] == {"library": "Movies"}
    assert plex.sections[2]["Location"] == [{"path": "X:\\"}]


def test_what_a_teaser_goes_under():
    def doc(*srcs, category="Teaser", parts=1):
        have = {"M1": {"kind": "movie", "tmdb": 1}, "M1x": {"kind": "movie", "tmdb": 1,
                "edition": "Extended"}, "M2": {"kind": "movie", "tmdb": 2}, "S01E01": {}}
        part = {"segments": [{"src": s} for s in srcs]}
        return {"category": category, "sources": have, "parts": [part] * parts}
    assert teaser.goes_under(doc("M1", "M1x"))["tmdb"] == 1
    assert teaser.goes_under(doc("S01E01")) == {}
    assert teaser.goes_under(doc("M1", category="A trailer")) is not None
    for no in (doc("M1", "M2"), doc("M1", "S01E01"), doc("M1", category="Short"), doc(),
               doc("M1", parts=2), {"parts": [], "title": "x"}):
        assert teaser.goes_under(no) is None
    assert teaser.name({"title": "Tide Pool: Two", "type": "trailer"}) == "Tide Pool Two teaser"
    assert teaser.name({"title": "The Tide Teaser", "type": "trailer"}) == "The Tide Teaser"
    assert teaser.name({"title": "Tide Pool", "type": "song"}) == "Tide Pool song"
    assert teaser.name({"title": "Where the tide went", "type": "short"}) == "Where the tide went"
    assert [teaser.in_stereo({"type": t}) for t in ("song", "trailer", "short", "movie")] == [
        True, True, False, False]


def test_the_shows_folder_is_the_one_plex_names(cfg):
    class Here:
        core = type("Core", (), {"cfg": cfg})
    find = teaser.Trailers._show_folder
    one = Path("/shows/Harbor Lights/Book One/a.mkv")
    assert find(Here, one, ["/other/Harbor Lights", "/shows/Harbor Lights"]) == (
        Path("/shows/Harbor Lights"), "/shows/Harbor Lights")
    assert find(Here, one, ["D:\\TV\\Harbor Lights"])[1] == "D:\\TV\\Harbor Lights"
    two = Path("/shows/Harbor Lights/Season 01/a.mkv")
    assert find(Here, two, [])[0] == Path("/shows/Harbor Lights")


def test_a_trailer_is_never_the_film(tmp_path):
    at = tmp_path / "Waves (2001)"
    (at / "Trailers").mkdir(parents=True)
    for f in ("Waves (2001).mkv", "Trailers/Teaser.mkv", "A-trailer.mp4"):
        (at / f).write_bytes(b"x")
    assert [Path(m.file).name for m in list_movies_folder(tmp_path)] == ["Waves (2001).mkv"]
    show = tmp_path / "shows" / "Harbor Lights"
    (show / "Trailers").mkdir(parents=True)
    (show / "Trailers" / "Teaser 2.mkv").write_bytes(b"x")
    assert list_folder_series(tmp_path / "shows") == []


@needs_ffmpeg
def test_the_mark_is_kept_on_the_cut(client):
    tid = cut(client, category="")
    client.core.shares._mark(tid, True)
    row = client.core.db.one("SELECT doc FROM timelines WHERE id = ?", (tid,))
    assert teaser.is_teaser(json.loads(row["doc"]))
    client.core.shares._mark(tid, False)
    assert client.get(f"/api/cuts/{tid}/in-plex").json()["under"] == ""


def extra(client, title, kind) -> str:
    at = {"short": 0.5, "song": 1.5, "trailer": 2.5}[kind]
    parts = [{"title": title, "segments": [{"src": s, "start": at, "end": at + 1}
                                           for s in ("M902", "M901")]}]
    return cut(client, title, films=(901, 902), category="", type=kind,
               extra_of="harbor/both-tides", parts=parts)


@needs_ffmpeg
def test_an_extra_goes_under_its_cut(client, plex, tmp_path):
    song = extra(client, "Both Tides song", "song")
    made = build(client, song)
    assert Path(made["outputs"][0]).name == "Both Tides song-short.mkv"
    seen = client.get(f"/api/cuts/{song}/in-plex").json()
    assert seen["waits"] and seen["added"] is None
    assert "is not in Plex yet" in add(client, song)["job"]["message"]

    # the cut goes into Plex, and what was made before goes with it
    main = cut(client, "Both Tides", films=(901, 902), category="", id="harbor/both-tides")
    movie = Path(build(client, main, to_plex=True)["outputs"][0])
    seen = client.get(f"/api/cuts/{song}/in-plex").json()
    assert seen["job"]["message"] == "It is in Plex, under Both Tides", seen
    assert not seen["waits"] and seen["added"] == {"library": "FansCut movies"}
    assert "Shorts/Both Tides song.mkv" in there(movie.parent)

    # and one made after it goes there by itself
    trailer = extra(client, "Both Tides trailer", "trailer")
    build(client, trailer, to_plex=True)
    seen = client.get(f"/api/cuts/{trailer}/in-plex").json()
    assert seen["under"] == "Both Tides" and seen["added"]
    assert "Trailers/Both Tides trailer.mkv" in there(movie.parent)

    # a short is next to the song
    build(client, extra(client, "Where the tide went", "short"), to_plex=True)
    assert "Shorts/Where the tide went.mkv" in there(movie.parent)

    # the copy is not taken for the movie, nor for a film
    assert client.get(f"/api/cuts/{main}/films").json()["made"] == str(movie.parent)
    films = client.get("/api/library/movies?refresh=true").json()["movies"]
    assert sorted(m["title"] for m in films) == ["Tide Pool", "Tide Pool Two"]
    client.delete(f"/api/timelines/{trailer}")
    assert not (movie.parent / "Trailers").exists() and movie.is_file()


def tracks(client, f: Path) -> list[tuple[str, str, bool]]:
    return [(t["codec"], t["language"] or "und", t["forced"])
            for t in client.core.prober(str(f))["subtitle_tracks"]]


@needs_ffmpeg
def test_the_subtitles_of_a_trailer_are_in_the_copy(client, plex, films):
    """Plex reads none that lie next to it."""
    for n, said in (("en", "Low tide."), ("en.forced", "(a sign)"), ("de", "Ebbe.")):
        (films / POOL / f"{POOL}.{n}.srt").write_text(
            f"1\n00:00:01,200 --> 00:00:01,900\n{said}\n", encoding="utf-8")
    tid = cut(client)
    out = Path(build(client, tid, to_plex=True)["outputs"][0])
    assert len(list(out.parent.glob("*.srt"))) == 4  # the film has one inside, too
    copy = films / POOL / "Trailers" / "Teaser.mkv"
    want = sorted([("subrip", "eng", False), ("subrip", "eng", True), ("subrip", "deu", False),
                   ("subrip", "und", False)])
    assert sorted(tracks(client, copy)) == want and not tracks(client, out)
    assert not list(copy.parent.glob("*.srt"))
    item = client.core.plex_items("cut")[0]
    assert item["detail"]["subtitles"] == 4

    # one that went there with 0.1.17 has none: FansCut makes that copy again, once
    copy.write_bytes(out.read_bytes())
    now = copy.stat()
    old = {**item["detail"], "size": now.st_size, "mtime": now.st_mtime_ns}
    del old["subtitles"]
    client.core._remember_plex("cut", tid, item["rating_key"], item["title"], old)
    trailers = client.core.built_in_plex.trailers
    plex.extras["100"] = {str(copy): now.st_size}
    trailers.mend()
    client.core.worker.run_pending()
    assert sorted(tracks(client, copy)) == want
    assert plex.extras["100"] == {str(copy): copy.stat().st_size} != {str(copy): now.st_size}
    jobs = len(client.core.jobs.list(limit=200))
    trailers.mend()
    assert len(client.core.jobs.list(limit=200)) == jobs


@needs_ffmpeg
def test_plex_reads_a_trailer_that_was_made_again(client, plex, films, monkeypatch):
    """It knows a trailer by the name of its file, and would play the old one."""
    tid = cut(client)
    build(client, tid, to_plex=True)
    copy = films / POOL / "Trailers" / "Teaser.mkv"
    was = copy.stat().st_size

    def longer(*_a):
        """What FansCut makes of it now."""
        _a[2].write_bytes(b"x" * (was + 1000))
        return 0

    monkeypatch.setattr(teaser.subs, "copy_with", longer)
    assert add(client, tid)["job"]["message"] == "It is in Plex, under Tide Pool"
    assert plex.extras["100"] == {str(copy): was + 1000}
    assert there(films / POOL)[1:] == ["Trailers/Teaser.mkv"]

    # 0.1.18 left Plex with the old one: FansCut sees that, and puts it there once more
    trailers = client.core.built_in_plex.trailers
    trailers.mend()
    assert not client.core.worker.run_pending()
    plex.extras["100"] = {str(copy): was}
    trailers.mend()
    client.core.worker.run_pending()
    assert plex.extras["100"] == {str(copy): was + 1000}


@needs_ffmpeg
def test_a_trailer_is_there_even_when_plex_does_not_let_go(client, plex, films, monkeypatch):
    tid = cut(client)
    build(client, tid, to_plex=True)
    copy = films / POOL / "Trailers" / "Teaser.mkv"
    plex.sleeps = True
    monkeypatch.setattr(teaser.subs, "copy_with", lambda _c, _f, to: to.write_bytes(b"new") and 0)
    said = add(client, tid)["job"]
    assert said["status"] == "failed" and "does not show it yet" in said["message"]
    assert copy.read_bytes() == b"new"
    plex.sleeps = False
    assert add(client, tid)["added"] and plex.extras["100"] == {str(copy): 3}


@needs_ffmpeg
def test_a_copy_without_subtitles_is_better_than_none(client, plex, films, monkeypatch):
    (films / POOL / f"{POOL}.en.srt").write_text(
        "1\n00:00:01,200 --> 00:00:01,900\nLow tide.\n", encoding="utf-8")

    def no(*_a, **_k):
        raise FFmpegError("no space for that")

    monkeypatch.setattr(teaser.subs, "run_capture", no)
    out = Path(build(client, cut(client), to_plex=True)["outputs"][0])
    assert (films / POOL / "Trailers" / "Teaser.mkv").read_bytes() == out.read_bytes()


@needs_ffmpeg
def test_an_extra_is_not_a_film_of_its_own_too(client, plex):
    main = cut(client, "Both Tides", films=(901, 902), category="", id="harbor/both-tides")
    movie = Path(build(client, main, to_plex=True)["outputs"][0])
    build(client, extra(client, "Both Tides trailer", "trailer"), to_plex=True)
    build(client, extra(client, "Both Tides song", "song"), to_plex=True)
    key = client.core.plex_items("cut")[0]["detail"]["section"]
    assert plex.films(client, key) == ["Both Tides"]
    said = movie.parent / ".plexignore"
    assert said.read_bytes() == b"Shorts/*\nTrailers/*\n"

    # added by 0.1.17: they are there twice until FansCut lists the library the next time
    said.unlink()
    assert len(plex.films(client, key)) == 3
    plex.scanned.clear()
    client.core.built_in_plex.trailers.mend()
    assert plex.scanned == [(key, str(movie.parent))]
    assert plex.films(client, key) == ["Both Tides"]
    plex.scanned.clear()
    client.core.built_in_plex.trailers.mend()
    assert plex.scanned == []


@needs_ffmpeg
def test_a_library_that_was_there_gets_no_such_file(client, plex, films):
    build(client, cut(client), to_plex=True)
    client.core.built_in_plex.trailers.mend()
    assert not list(films.rglob(".plexignore"))


def test_what_somebody_told_plex_stays(tmp_path):
    at = tmp_path / ".plexignore"
    at.write_bytes(b"# mine\r\nTrailers/*\r\n*.avi")
    assert teaser.set_aside(tmp_path)
    assert at.read_bytes() == b"# mine\r\nTrailers/*\r\n*.avi\nShorts/*\n"
    assert not teaser.set_aside(tmp_path)


@needs_ffmpeg
def test_an_extra_goes_under_a_cut_that_was_added_by_hand(client, plex):
    main = cut(client, "Both Tides", films=(901, 902), category="", id="harbor/both-tides")
    movie = Path(build(client, main)["outputs"][0])
    song = extra(client, "Both Tides song", "song")
    assert client.get(f"/api/cuts/{song}/in-plex").json()["waits"]
    plex.sections[0]["Location"].append({"path": str(movie.parent)})
    plex.items[str(movie)] = "777"
    client.core.built_in_plex._ask.clear()  # it looks again only after a while
    assert not client.get(f"/api/cuts/{song}/in-plex").json()["waits"]
    build(client, song, to_plex=True)
    assert "Shorts/Both Tides song.mkv" in there(movie.parent) and plex.extras["777"]


@needs_ffmpeg
def test_a_song_of_one_film_goes_under_it(client, plex, films):
    tid = cut(client, category="", type="song")
    build(client, tid)
    plex.extras.clear()
    client.post(f"/api/cuts/{tid}/plex")
    client.core.worker.run_pending()
    assert "Shorts/Song.mkv" in there(films / POOL)
