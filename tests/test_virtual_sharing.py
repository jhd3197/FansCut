"""A virtual movie as a cut file, made again from someone else's copies of the episodes."""

import json
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest
import responses
from fastapi.testclient import TestClient
from marcarr.common.errors import NotFoundError

from fanscut import community
from fanscut.core import Core
from fanscut.server import create_app
from fanscut.timeline import recipe
from fanscut.virtual import finder, sharing
from fanscut.virtual.readymade import ReadyMade
from tests.conftest import needs_ffmpeg
from tests.test_virtual_show import path_of, view

pytestmark = needs_ffmpeg
SHOW = "folder:Harbor Lights"
FRAME = 0.045  # one of 24 in a second, and a bit


def sound(path: Path, n: int, seconds: int) -> Path:
    """Noise whose pitches change every quarter of a second, never twice the same, so that a
    fingerprint knows each moment of it again in any encoding."""
    rng, rate, step = np.random.default_rng(n), 48000, 12000
    pitch = np.fft.rfftfreq(step, 1 / rate)
    band = np.digitize(pitch, np.geomspace(200, 6000, 24))
    out = np.concatenate([np.fft.irfft(
        np.fft.rfft(rng.normal(size=step)) * (10 ** rng.uniform(-2, 0, 25))[band] * (pitch < 7000))
        for _ in range(seconds * 4)])
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes((out / abs(out).max() * 20000).astype("<i2").tobytes())
    return path


def episode(path: Path, n: int, late: float = 0, seconds: int = 40) -> Path:
    """An episode with a sound of its own at every moment. `late`: another release of it,
    with that many seconds of something else in front and another size of picture."""
    path.parent.mkdir(parents=True, exist_ok=True)
    heard = sound(path.with_suffix(".wav"), n, seconds)
    size = "192x108" if late else "160x90"
    video = f"testsrc2=size={size}:rate=24:duration={seconds}"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", video, "-i",
                    str(heard), "-f", "lavfi", "-i", f"color=size={size}:rate=24:duration={late or 1}",
                    "-f", "lavfi", "-i", f"anoisesrc=amplitude=0.1:seed=3:r=48000:d={late or 1}",
                    "-filter_complex", "[2:v][3:a][0:v][1:a]concat=n=2:v=1:a=1[v][a]" if late else
                    "[0:v]null[v];[1:a]anull[a]", "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
                    "-preset", "ultrafast", "-g", "24", "-c:a", "ac3", "-ac", "2",
                    "-metadata:s:a:0", "language=eng", str(path)], check=True)
    heard.unlink()
    return path


def client_of(cfg, root: Path, where: Path) -> TestClient:
    where.mkdir()
    cfg = cfg.model_copy(deep=True)
    cfg.paths.data_dir = str(where / "data")
    cfg.library.folder.path = str(root)
    cfg.catalogues.offline = True
    return TestClient(create_app(cfg, where / "config.yaml", start_worker=False))


@pytest.fixture(scope="module")
def files(tmp_path_factory) -> tuple[Path, Path]:
    """(one person's episodes, another release of them in someone else's library)."""
    mine, theirs = tmp_path_factory.mktemp("mine"), tmp_path_factory.mktemp("theirs")
    for n in (1, 2, 3, 4):
        episode(path_of(mine, 1, n), n)
        if n < 4:  # the last one is not there
            episode(path_of(theirs, 1, n), n, late=3 if n < 3 else 5.5)
    return mine, theirs


def test_a_shared_movie_finds_the_same_places_in_other_files(cfg, files, tmp_path):
    mine, theirs = files
    with client_of(cfg, mine, tmp_path / "a") as a:
        a.core = a.app.state.core
        v = view(a, a.post("/api/virtual", json={"series": SHOW}).json())
        films = [{"key": SHOW, "episode": f"S01E0{n}", "start": start, "credits": end, "join": join}
                 for n, start, end, join in ((1, None, 30, ""), (2, 8, 31.5, "cut"),
                                             (3, 9.25, 29, "straight"), (4, 7, None, ""))]
        a.put(f"/api/virtual/{v['id']}", json={"films": films, "title": "One long night"})
        cut = a.get(f"/api/virtual/{v['id']}/cut").json()
        assert a.get("/api/virtual/nope/cut").status_code == 404
    segments = cut["parts"][0]["segments"]
    assert cut["title"] == "One long night" and cut["series"]["title"] == "Harbor Lights"
    assert [(s["src"], s["start"], s["end"]) for s in segments[1:3]] == [
        ("S01E02", 8, 31.5), ("S01E03", 9.25, 29)]
    assert [s.get("transition", {}).get("style") for s in segments] == [None, "cut", None, "best"]
    # fingerprints only where something is cut
    assert [sorted(s.get("anchors", {})) for s in segments] == [
        ["end"], ["end", "start"], ["end", "start"], ["start"]]
    assert "path" not in str(cut) and str(mine) not in str(cut)
    assert recipe.validate(cut) == cut

    with client_of(cfg, theirs, tmp_path / "b") as b:
        b.core = b.app.state.core
        r = b.post("/api/virtual/from-cut", json={"cut": cut})
        assert r.status_code == 201, r.text
        assert r.json()["missing"] == ["S01E04"] and r.json()["state"] == "preparing"
        # asked to prepare before the places are found: they are found first
        b.post(f"/api/virtual/{r.json()['id']}/prepare")
        v = view(b, r.json())
        assert v["state"] == "ready", v["problems"]
        assert v["title"] == "One long night" and v["series"] == SHOW
        found = [(f.get("start"), f["credits"]) for f in v["films"]]
        assert found[0] == (None, pytest.approx(33, abs=FRAME))
        assert found[1] == (pytest.approx(11, abs=FRAME), pytest.approx(34.5, abs=FRAME))
        assert found[2][0] == pytest.approx(14.75, abs=FRAME)
        assert [f["join"] for f in v["films"]] == ["", "cut", "straight"]
        assert not any(f["suggested"]["look"] for f in v["films"])
        # the same file with the same places again: exactly where they were
        same = b.get(f"/api/virtual/{v['id']}/cut").json()
        again = view(b, b.post("/api/virtual/from-cut", json={"cut": same, "series": SHOW}).json())
        assert again["title"] == "One long night (2)"
        assert [f["credits"] for f in again["films"][:2]] == [f["credits"] for f in v["films"][:2]]
        assert [f.get("start") for f in again["films"]] == [f.get("start") for f in v["films"]]


def test_an_episode_without_sound_is_found_by_its_picture(cfg, files, tmp_path):
    root = tmp_path / "quiet"
    for n in (1, 2):
        path_of(root, 1, n).parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(path_of(files[0], 1, n)), "-an", "-c",
                        "copy", str(path_of(root, 1, n))], check=True)
    with client_of(cfg, root, tmp_path / "a") as a:
        a.core = a.app.state.core
        v = view(a, a.post("/api/virtual/from-cut", json={"cut": cut_of()}).json())
        cut = a.get(f"/api/virtual/{v['id']}/cut").json()
    assert [list(m) for s in cut["parts"][0]["segments"] for m in s["anchors"].values()] == [
        ["v"], ["v"], ["v"]]


def cut_of(**changes) -> dict:
    segments = [{"src": f"S01E0{n}", "start": 5, "end": 30} for n in (1, 2)]
    return {"schema": 2, "kind": "timeline", "title": "A cut", "series": {"title": "Harbor Lights"},
            "sources": {s["src"]: {"duration": 40} for s in segments},
            "parts": [{"title": "All", "segments": segments}], **changes}


def test_places_that_are_not_found_ask_to_be_checked(cfg, files, tmp_path):
    with client_of(cfg, files[1], tmp_path / "b") as b:
        b.core = b.app.state.core
        # no fingerprints, and these files are longer: the times can't be right
        v = view(b, b.post("/api/virtual/from-cut", json={"cut": cut_of()}).json())
        assert v["state"] == "ready" and v["films"][1]["start"] == 5
        assert "not sure" in b.core.virtual._row(v["id"])["points"][f"{SHOW}#S01E02"]["look"]
    with client_of(cfg, files[0], tmp_path / "a") as a:
        a.core = a.app.state.core
        # here they are as long as the cut file says
        v = view(a, a.post("/api/virtual/from-cut", json={"cut": cut_of()}).json())
        assert not a.core.virtual._row(v["id"])["points"][f"{SHOW}#S01E02"]["look"]
        # every join an intermission: one setting, not one for each
        cut = cut_of()
        cut["parts"][0]["segments"][1]["transition"] = {"type": "join", "style": "intermission"}
        v = a.post("/api/virtual/from-cut", json={"cut": cut}).json()
        assert v["intermission"] and [f["join"] for f in v["films"]] == ["", ""]


def test_what_a_virtual_movie_cannot_play_is_refused(cfg, files, tmp_path):
    def with_(**changes) -> dict:
        cut = cut_of()
        cut["parts"][0]["segments"][1] |= changes
        return cut
    with client_of(cfg, files[0], tmp_path / "a") as a:
        for cut, why in ((with_(src="S01E01"), "in pieces"), (with_(speed=1.5), "changes the pic"),
                         (with_(transition={"type": "fade"}), "changes the picture"),
                         (cut_of(series={"title": "Nope"}), "in the library"),
                         (cut_of(schema=1), "not a schema"),
                         (cut_of(sources={"S01E01": {"duration": 40}, "S01E02": {"duration": 40},
                                          "S01E09": {"duration": 40}},
                                 parts=[{"title": "x", "segments": [
                                     {"src": s, "start": 1, "end": 9}
                                     for s in ("S01E01", "S01E09")]}]), "has 1 of the 2"),
                         (cut_of(credits={"author": "x" * 400, **{
                             f"k{i}": "y" * 500 for i in range(5000)}}), "2 MB")):
            r = a.post("/api/virtual/from-cut", json={"cut": cut})
            assert r.status_code == 400 and why in r.text, r.text
        assert a.get("/api/virtual").json()["virtual"] == []


def test_each_place_is_looked_at_again_for_the_frame(monkeypatch):
    """A match is a tenth of a second coarse. The film can also be longer in between, so a start
    says nothing about the end, unless the end was not found."""
    cut = sharing.read(cut_of())
    seg = cut["parts"][0]["segments"][1] | {"anchors": {"start": {"a": "s"}, "end": {"a": "e"}}}
    frame = {5: 2.04, 30: 7.96}
    looked = []

    def settle(_c, _f, _p, rec, marks):
        looked.append(marks)
        by = frame[rec["boundaries"][0]["t"]]
        return {"boundaries": [b | {"corrected": b["t"] + by} for b in rec["boundaries"]]}, None

    def found(start, end):
        offs = {5: start, 30: end}
        monkeypatch.setattr(sharing.anchors, "find_in_file", lambda _c, _f, _p, t, _a: {
            "offset": offs[t], "confidence": 0.9, "method": "audio"})
        looked.clear()
        return sharing.find(None, None, cut, seg, "x", 50)
    monkeypatch.setattr(sharing.anchors, "settle", settle)
    assert found(2.1, 7.9) == ({"start": 7.04, "end": 37.96}, True)
    assert looked == [[{"a": "s"}], [{"a": "e"}]]
    assert found(2.1, None) == ({"start": 7.04, "end": 32.04}, False)
    assert looked == [[{"a": "s"}, {"a": "e"}]]


def test_films_are_named_by_their_tmdb_id():
    entry = sharing.Entry("Tide Pool", "x.mkv", 100, None, 90, "best", tmdb=862)
    cut = sharing.to_cut("Both", {"title": "Both"}, [entry, sharing.Entry(
        "Tide Pool Two", "y.mkv", 120, 3, None, "intermission", tmdb=863)])
    assert cut["sources"]["M862"] == {"duration": 100, "kind": "movie", "tmdb": 862,
                                      "note": "Tide Pool"}
    first, second = cut["parts"][0]["segments"]
    assert sharing.cuts(cut, first) == {"end": 90} and "transition" not in first
    assert sharing.cuts(cut, second) == {"start": 3} and sharing.join_of(second) == "intermission"
    entry.tmdb = None
    with pytest.raises(Exception, match="TMDB"):
        sharing.to_cut("Both", {"title": "Both"}, [entry])


def test_films_in_a_plain_folder_are_known_by_title_and_year(cfg, tmp_path, monkeypatch):
    """A folder gives no TMDB ids: they come from the list of film series."""
    monkeypatch.setattr(finder, "_titles", lambda: {
        "tide pool": [(2001, 862)], "tide pool two": [(2004, 863)]})
    for n, name in enumerate(("Tide Pool (2001)", "Tide Pool Two (2004)")):
        episode(tmp_path / "films" / name / f"{name}.mkv", n + 1)
    other = tmp_path / "films" / "Tide Pool (2001) [Copy]" / "Tide Pool (2001) [Copy].mp4"
    other.parent.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-i",
                    str(tmp_path / "films" / "Tide Pool (2001)" / "Tide Pool (2001).mkv"),
                    "-c", "copy", str(other)], check=True)
    cfg.library.movies.path = str(tmp_path / "films")
    with client_of(cfg, tmp_path / "no shows", tmp_path / "a") as a:
        a.core = a.app.state.core
        keys = [m.key for m in a.core.library.list_movies(merged=False)[0]
                if (m.file or "").endswith(".mkv")]
        r = a.post("/api/virtual", json={"title": "The pool", "movies": sorted(keys)})
        assert r.status_code == 201, (keys, r.text)
        v = view(a, r.json())
        assert [f["tmdb"] for f in v["films"]] == [862, 863]
        films = [{"key": f["key"], "credits": c} for f, c in zip(v["films"], (30, None),
                                                                 strict=True)]
        r = a.put(f"/api/virtual/{v['id']}", json={"films": films, "credits_seconds": 0})
        assert r.status_code == 200, r.text
        # one that was made before the ids were looked up
        old = a.core.virtual._row(v["id"])["doc"]
        a.core.db.execute("UPDATE virtuals SET doc = ? WHERE id = ?", (json.dumps(
            old | {"films": [f | {"tmdb": None} for f in old["films"]]}), v["id"]))
        cut = a.get(f"/api/virtual/{v['id']}/cut")
        assert cut.status_code == 200, cut.text
        assert sorted(cut.json()["sources"]) == ["M862", "M863"]
        r = a.post("/api/virtual/from-cut", json={"cut": cut.json()})
        assert r.status_code == 201, r.text
        again = view(a, r.json())
        assert r.json()["missing"] == [] and again["state"] == "ready"
        assert [f["key"] for f in again["films"]] == [f["key"] for f in v["films"]]  # the MKVs
        assert [f["credits"] for f in again["films"]] == [30, None]


def test_a_join_is_a_plain_cut_when_a_cut_file_is_built():
    from fanscut.timeline.render import part_segments
    cut = cut_of()
    cut["parts"][0]["segments"][1]["transition"] = {"type": "join"}
    clean = recipe.validate(cut)
    assert clean["parts"][0]["segments"][1]["transition"] == {"type": "join", "style": "best"}
    segments, _ = part_segments(clean, 0, {s: (f"{s}.mkv", 40.0) for s in clean["sources"]}, {})
    assert [s.fx for s in segments] == [{}, {}]
    for bad in ({"type": "join", "style": "wipe"}, {"type": "fade", "style": "best"}):
        cut["parts"][0]["segments"][1]["transition"] = bad
        with pytest.raises(recipe.TimelineError, match="style"):
            recipe.validate(cut)


def joined_list(folder: Path, **cuts: dict) -> str:
    """A community list on disk with these joined movies. Returns where it is."""
    (folder / "joined").mkdir(parents=True, exist_ok=True)
    for rid, cut in cuts.items():
        (folder / "joined" / f"{rid}.json").write_text(json.dumps(cut), "utf-8")
    (folder / "index.json").write_text(json.dumps({"schema": 1, "cuts": [], "joined": [
        {"file": f"joined/{rid}.json", "about": f"All of {rid}."} for rid in cuts]}), "utf-8")
    return str(folder / "index.json")


def test_ready_made_cuts_come_from_the_community_list(cfg, db, tmp_path):
    """FansCut has none of its own. A file that can't be read hides none of the others."""
    assert Core(cfg, db).virtual.readymade.known() == {}  # no list
    cfg.community.index_url = joined_list(tmp_path / "list", tides=cut_of(), broken={"no": "cut"})
    core = Core(cfg, db)
    known = core.virtual.readymade.known()
    assert list(known) == ["tides"] and known["tides"]["about"] == "All of tides."
    assert core.virtual.readymade.known() is known  # not read again for every page
    assert core.virtual.readymade.cut("tides")["title"] == cut_of()["title"]
    with pytest.raises(NotFoundError):
        core.virtual.readymade.cut("broken")
    core.cfg.community.offline = True
    assert core.virtual.readymade.known() == {}


def test_ready_made_cuts_stay_when_nobody_answers(cfg, db):
    """The list and its files are kept in the database, so they are there after a restart."""
    cfg.community.index_url = "https://list.test/main/index.json"
    listed = {"schema": 1, "cuts": [], "joined": [{"file": "joined/tides.json", "about": "All."}]}
    with responses.RequestsMock() as web:
        web.add(responses.GET, "https://list.test/main/index.json", json=listed)
        web.add(responses.GET, "https://list.test/main/joined/tides.json", json=cut_of())
        assert list(Core(cfg, db).virtual.readymade.known()) == ["tides"]
    db.execute("UPDATE http_cache SET fetched_at = 0")
    with responses.RequestsMock() as web:
        web.add(responses.GET, "https://list.test/main/index.json", status=500)
        web.add(responses.GET, "https://list.test/main/joined/tides.json", status=500)
        assert list(Core(cfg, db).virtual.readymade.known()) == ["tides"]


@pytest.mark.parametrize("raw", [
    None, "joined", [None], [{}], [{"file": 3}], [{"file": "joined/../../x.json"}],
    [{"file": "https://other.test/x.json"}], [{"file": "joined/a.json", "about": ["x"]}],
])
def test_a_bad_entry_of_the_list_is_left_out(raw):
    good = {"file": "joined/both-tides.json", "about": "Both."}
    assert community.validate_joined({"joined": raw}) == []
    if isinstance(raw, list):
        assert community.validate_joined({"joined": [*raw, good]}) == [{"id": "both-tides", **good}]


def test_a_movie_made_before_a_ready_made_cut_was_renamed_still_belongs_to_it():
    films = {f"M{n}": {"kind": "movie", "tmdb": n, "duration": 40} for n in (901, 902)}
    lights = {f"S01E0{n}": {"duration": 40} for n in (1, 2)}
    files = {rid: cut_of(sources=s, parts=[{"title": "All", "segments": [
        {"src": k, "start": 0, "end": 40} for k in s]}]) for rid, s in (
            ("lights", lights), ("tides", films), ("other", {"M903": films["M901"] | {"tmdb": 903},
                                                             "M901": films["M901"]}))}
    ready = ReadyMade(lambda: listed, lambda name: files[name])
    listed = [{"id": rid, "file": rid, "about": ""} for rid in files]

    def of(doc: dict) -> list[str]:
        return [rid for rid, show in (("lights", "plex:9"), ("tides", ""), ("other", ""))
                if ready.made(doc, rid, show)]
    two = [{"key": f"plex:{n}", "tmdb": n} for n in (901, 902)]
    episodes = [{"key": "plex:9", "tmdb": None, "episode": f"S01E0{n}"} for n in (1, 2)]
    assert of({"ready": "old", "films": two}) == ["tides"]
    assert of({"ready": "old", "series": "plex:9", "films": episodes}) == ["lights"]
    assert of({"ready": "old", "series": "plex:8", "films": episodes}) == []  # another show
    assert of({"ready": "other", "films": two}) == ["other"]
    assert of({"films": two}) == []  # joined by hand


def test_a_ready_made_cut_is_offered_and_made(cfg, files, tmp_path, monkeypatch):
    def cut(name: str, *episodes: int) -> dict:
        return cut_of(title=name, series={"title": name}, sources={
            f"S01E0{n}": {"duration": 40, "note": f"No. {n}"} for n in episodes}, parts=[
                {"title": "All", "segments": [{"src": f"S01E0{n}", "start": 5, "end": 30}
                                              for n in episodes]}])
    cuts = {"harbor": cut("Harbor Lights", 1, 2, 4), "other": cut("Not Here", 1, 2),
            "one": cut("Harbor Lights", 1, 9)}
    monkeypatch.setattr(ReadyMade, "known", lambda self: {
        k: {"about": "All of it.", "cut": sharing.read(c)} for k, c in cuts.items()})
    with client_of(cfg, files[1], tmp_path / "b") as b:
        b.core = b.app.state.core
        [row] = b.get("/api/virtual/ready").json()["ready"]  # not a show that isn't here
        assert (row["id"], row["count"], row["have"], row["missing"]) == (
            "harbor", 3, 2, ["No. 4"])
        assert row["of"] == ["Harbor Lights"]
        assert row["episodes"] and row["art"] and row["duration"] == 25 + 35 and not row["joined"]
        r = b.post("/api/virtual/from-cut", json={"ready": "harbor"})
        assert r.status_code == 201 and r.json()["missing"] == ["No. 4"]
        assert len(view(b, r.json())["films"]) == 2
        [row] = b.get("/api/virtual/ready").json()["ready"]
        assert row["joined"] == {"id": r.json()["id"], "title": "Harbor Lights"}
        cuts["lamp"] = cuts.pop("harbor")  # the cut gets another name
        [row] = b.get("/api/virtual/ready").json()["ready"]
        assert (row["id"], row["joined"]["id"]) == ("lamp", r.json()["id"])
        assert b.post("/api/virtual/from-cut", json={"ready": "nope"}).status_code == 404
        # a cut that only says which show it is by id, for a folder without ids
        cuts.clear()
        cuts["lamp"] = cut("Lamp", 1, 2) | {"series": {"title": "Lamp", "tvdb_id": 7}}
        assert b.get("/api/virtual/ready").json()["ready"] == []
        monkeypatch.setattr(b.core, "show_called", lambda doc: {"title": "Harbor Lights"})
        [row] = b.get("/api/virtual/ready").json()["ready"]
        assert (row["title"], row["of"], row["have"]) == ("Lamp", ["Harbor Lights"], 2)
        r = b.post("/api/virtual/from-cut", json={"ready": "lamp"})
        assert r.status_code == 201 and r.json()["missing"] == [], r.text
