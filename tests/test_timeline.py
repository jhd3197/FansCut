"""Timeline recipes (schema 2, kind=timeline): validation, import, missing sources."""

import copy

import pytest

from fanscut.timeline import recipe as tl
from tests.test_api import E

TWO_PART = {
    "schema": 2,
    "kind": "timeline",
    "title": "Harbor Lights — Chronological",
    "series": {"title": "Harbor Lights", "tvdb_id": 111},
    "sources": {
        "S01E01": {"duration": 1440.0},
        "S01E04": {"duration": 1440.0, "note": "the dock fight"},
        "S00E01": {"duration": 1450.0, "note": "OVA"},
    },
    "parts": [
        {"title": "Before the storm", "segments": [
            {"src": "S01E04", "start": 312.4, "end": 498.0},
            {"src": "S00E01", "start": 10.0, "end": 100.0},
        ]},
        {"title": "The storm", "segments": [
            {"src": "S01E01", "start": 0.0, "end": 1440.0},
        ]},
    ],
    "credits": {"author": "someone", "license": "CC-BY-4.0"},
}


def test_validate_round_trip():
    clean = tl.validate(TWO_PART)
    assert clean["title"] == "Harbor Lights — Chronological"
    assert clean["parts"][0]["segments"][0] == {"src": "S01E04", "start": 312.4, "end": 498.0}
    assert clean["credits"] == {"author": "someone", "license": "CC-BY-4.0"}


def test_validate_anchors():
    import base64

    doc = {**TWO_PART, "parts": [{"title": "p", "segments": [
        {"src": "S01E01", "start": 1, "end": 2,
         "anchors": {"start": {"a": "a1:" + base64.b64encode(b"x" * 390).decode(),
                               "v": "v1:" + base64.b64encode(b"y" * 256).decode()}}}]}]}
    clean = tl.validate(doc)
    assert clean["parts"][0]["segments"][0]["anchors"]["start"]["a"].startswith("a1:")


def noted() -> dict:
    """TWO_PART with a note on the cut and one on its first scene."""
    doc = copy.deepcopy(TWO_PART)
    doc["notes"] = ["The songs stay in.", "Extended editions only."]
    doc["parts"][0]["segments"][0] |= {"desc": "The dock fight", "note": "Starts later: no shout"}
    return doc


def test_notes_on_a_cut_and_on_a_scene():
    out = tl.validate(noted())
    assert out["notes"] == ["The songs stay in.", "Extended editions only."]
    first, second = out["parts"][0]["segments"]
    assert (first["desc"], first["note"]) == ("The dock fight", "Starts later: no shout")
    assert "note" not in second and tl.validate(out) == out
    plain = tl.validate({**TWO_PART, "notes": []})
    assert plain == tl.validate(TWO_PART) and "notes" not in plain


@pytest.mark.parametrize(("notes", "said"), [
    ("one text", "expected a list"), (["a"] * 51, "at most 50"), ([3], "note 1"),
    (["fine", ""], "note 2"), (["x" * 501], "over 500"), (["two\nlines"], "plain text")])
def test_bad_notes_are_named(notes, said):
    with pytest.raises(tl.TimelineError, match=said):
        tl.validate({**TWO_PART, "notes": notes})


def test_a_bad_note_on_a_scene_is_named():
    doc = noted()
    doc["parts"][0]["segments"][0]["note"] = ["a list"]
    with pytest.raises(tl.TimelineError, match="part 1 segment 1.note"):
        tl.validate(doc)


def _bad(**over):
    doc = {**TWO_PART, **over}
    return doc


@pytest.mark.parametrize("doc", [
    [], {"schema": 1, "kind": "timeline"}, _bad(schema=3), _bad(kind="series"),
    _bad(title=""), _bad(title="x" * 300), _bad(title="a\nb"),
    _bad(series={}), _bad(series={"title": "x", "tvdb_id": -1}),
    _bad(series={}), _bad(series={"title": "x", "tvdb_id": -1}),
    _bad(sources=[]), _bad(sources={"E4": {"duration": 10}}),
    _bad(sources={"S01E01": {"duration": -5}}),
    _bad(parts={}), _bad(parts=[{"title": "p", "segments": "soon"}]),
    _bad(parts=[{"title": "p", "segments": [{"src": "S09E99", "start": 0, "end": 5}]}]),
    _bad(parts=[{"title": "p", "segments": [{"src": "S01E01", "start": -1, "end": 5}]}]),
    _bad(parts=[{"title": "p", "segments": [{"src": "S01E01", "start": 5, "end": 5}]}]),
    _bad(parts=[{"title": "p", "segments": [{"src": "S01E01", "start": 0, "end": 99999}]}]),
    _bad(parts=[{"title": "p", "segments": [{"src": "S01E01", "start": 0, "end": float("nan")}]}]),
    _bad(parts=[{"title": "p", "segments": [{"src": "S01E01", "start": 0, "end": 5,
                                             "anchors": {"start": {"a": "a2:nope"}}}]}]),
    _bad(credits={"x": ["list"]}),
])
def test_invalid_timelines_rejected(doc):
    with pytest.raises(tl.TimelineError):
        tl.validate(doc)


def test_caps():
    many_parts = [dict(p, title=f"p{i}") for i, p in enumerate(TWO_PART["parts"] * 150)]
    with pytest.raises(tl.TimelineError, match="parts"):
        tl.validate(_bad(parts=many_parts))
    huge = {"title": "p", "segments": [{"src": "S01E01", "start": i * 0.2, "end": i * 0.2 + 0.1}
                                       for i in range(6000)]}
    with pytest.raises(tl.TimelineError, match="segments"):
        tl.validate(_bad(parts=[huge]))


def test_missing_sources_report_parts():
    clean = tl.validate(TWO_PART)
    missing = tl.missing_sources(clean, {"S01E01", "S01E04"})
    assert missing == [{"src": "S00E01", "parts": [1], "note": "OVA"}]
    assert tl.missing_sources(clean, {"S01E01", "S01E04", "S00E01"}) == []


def test_timeline_api_crud_and_missing(client):
    r = client.post(f"{E}/timelines", json=TWO_PART)
    assert r.status_code == 201
    tid = r.json()["id"]
    # the mocked library has S01E01-S01E06; S00E01 is missing and reported with its part
    assert r.json()["missing"] == [{"src": "S00E01", "parts": [1], "note": "OVA"}]
    assert r.json()["parts"] == 2 and r.json()["synced"] is False

    got = client.get(f"/api/timelines/{tid}").json()
    assert got["doc"]["title"] == TWO_PART["title"]
    listed = client.get(f"{E}/timelines").json()["timelines"]
    assert [t["id"] for t in listed] == [tid]
    assert listed[0]["category"] == TWO_PART.get("category", "")

    smaller = {**TWO_PART, "title": "Renamed", "sources": {"S01E01": {"duration": 1440.0}},
               "parts": [TWO_PART["parts"][1]]}
    r = client.put(f"/api/timelines/{tid}", json=smaller)
    assert r.json()["title"] == "Renamed" and r.json()["missing"] == []
    assert client.delete(f"/api/timelines/{tid}").json() == {"ok": True}
    assert client.get(f"/api/timelines/{tid}").status_code == 404


def test_timeline_api_rejects_garbage_and_oversize(client):
    assert client.post(f"{E}/timelines", json={"schema": 2, "kind": "nope"}).status_code == 400
    assert client.post(f"{E}/timelines", json={"schema": 1}).status_code == 400
    big = dict(TWO_PART)
    big["credits"] = {"padding": "x" * 2_000_000}
    assert client.post(f"{E}/timelines", json=big).status_code == 400


def test_series_recipe_endpoint_points_timelines_away(client):
    r = client.post(f"{E}/recipe", json=TWO_PART)
    assert r.status_code == 400 and "timelines" in r.json()["detail"]


def test_cli_recipe_validate(tmp_path, capsys):
    from fanscut import cli
    from fanscut.config import Config

    f = tmp_path / "t.json"
    f.write_text(__import__("json").dumps(TWO_PART))
    assert cli.main(["recipe", "validate", "--file", str(f)]) == 0
    assert "2 part(s), 3 segment(s), 3 source(s)" in capsys.readouterr().out
    f.write_text("{broken")
    assert cli.main(["recipe", "validate", "--file", str(f)]) == 1
    assert "invalid JSON" in capsys.readouterr().err
    assert Config()  # keep import honest


def test_timeline_sync_job_and_report(client, monkeypatch):
    """Sync matches every boundary and stores a per-source report."""
    import fanscut.timeline.anchors as anchors_mod

    doc = dict(TWO_PART)
    doc["sources"] = {"S01E01": {"duration": 1440.0}, "S01E04": {"duration": 1440.0}}
    doc["parts"] = [{"title": "p1", "segments": [
        {"src": "S01E01", "start": 100.0, "end": 200.0,
         "anchors": {"start": {"a": "a1:" + "QUJD" * 100}, "end": {"a": "a1:" + "QUJD" * 100}}},
        {"src": "S01E04", "start": 10.0, "end": 20.0, "audio": {"src": "S01E01", "start": 150.0}},
    ]}]
    tid = client.post(f"{E}/timelines", json=doc).json()["id"]

    seen = []

    def fake_find(ff, fp, path, t, anch, **kw):
        seen.append((path, t))
        return {"time": t + 2.3, "offset": 2.3, "method": "audio", "confidence": 0.9}

    monkeypatch.setattr(anchors_mod, "find_in_file", fake_find)
    # the mocked Sonarr files don't exist on disk; pretend they do
    from pathlib import Path
    monkeypatch.setattr(Path, "is_file", lambda self: True)

    job = client.post(f"/api/timelines/{tid}/sync").json()
    core = client.app_ref.state.core
    core.worker.run_pending()
    done = client.get(f"/api/jobs/{job['id']}").json()
    assert done["status"] == "done" and done["result"]["boundaries"] == 4

    rep = client.get(f"/api/timelines/{tid}/sync").json()
    assert rep["synced"] is True
    src = rep["sources"]["S01E01"]
    assert src["matched"] is True and src["strategy"] == "constant"
    assert [b["corrected"] for b in src["boundaries"]] == [102.3, 202.3]
    # sound borrowed from that file has moved with it, into a scene that has not
    from fanscut.timeline import render
    segments, _ = render.part_segments(core.get_timeline(tid)["doc"], 0, {
        "S01E01": ("/a.mkv", 1440.0), "S01E04": ("/b.mkv", 1440.0)}, render.corrected_map(rep))
    assert (segments[1].start, segments[1].fx["audio"]["start"]) == (10.0, 152.3)
    # writing on it leaves the matched cut points, the moved ones too
    client.put(f"/api/timelines/{tid}/cut-points",
               json={"part": 1, "segment": 1, "side": "start", "t": 103.0})
    seg = doc["parts"][0]["segments"][0]
    seg |= {"desc": "The harbour", "note": "Without the first shout"}
    doc |= {"title": "Another name", "notes": ["The songs stay in."]}
    saved = client.put(f"/api/timelines/{tid}", json=doc).json()
    assert saved["doc"]["notes"] == ["The songs stay in."] and saved["title"] == "Another name"
    kept = client.get(f"/api/timelines/{tid}/sync").json()
    assert [b["corrected"] for b in kept["sources"]["S01E01"]["boundaries"]] == [103.0, 202.3]
    # another cut point invalidates the sync
    seg["end"] = 210.0
    client.put(f"/api/timelines/{tid}", json=doc)
    assert client.get(f"/api/timelines/{tid}/sync").json()["synced"] is False


def test_timeline_sync_reports_missing_files(client, monkeypatch):
    tid = client.post(f"{E}/timelines", json=TWO_PART).json()["id"]  # S00E01 missing
    client.post(f"/api/timelines/{tid}/sync")
    core = client.app_ref.state.core
    from pathlib import Path
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    core.worker.run_pending()
    rep = client.get(f"/api/timelines/{tid}/sync").json()
    assert "S00E01" in rep["unmatched_sources"]
    assert rep["sources"]["S00E01"]["reason"] == "no file in this library"


def test_render_can_skip_the_fanscut_collection(client, monkeypatch):
    """Build's "Add it to the FansCut collection" checkbox reaches the job and the Plex step."""
    core = client.app_ref.state.core
    core.cfg.library.plex.url, core.cfg.library.plex.token = "http://plex", "t"
    monkeypatch.setattr(core, "_plex_refresh", lambda outputs: "refreshed")
    touched = []
    with monkeypatch.context() as m:
        m.setattr(core.library, "plex", lambda: touched.append(1))
        result = core._plex_finalize("Took", ["/out/Took.mkv"], collection=False)
    assert result == {"plex": "refreshed", "plex_added": False}
    assert touched == []

    tid = client.post(f"{E}/timelines", json=TWO_PART).json()["id"]
    monkeypatch.setattr(core, "_timeline_ctx", lambda t: (TWO_PART, "k", {"ok": True}))
    job = client.post(f"/api/timelines/{tid}/render", json={"collection": False}).json()
    assert client.get(f"/api/jobs/{job['id']}").json()["payload"]["collection"] is False


def test_add_to_plex_settings_are_honoured(client, monkeypatch):
    core = client.app_ref.state.core
    core.cfg.library.plex.url, core.cfg.library.plex.token = "http://plex", "t"
    calls = []
    monkeypatch.setattr(core, "_plex_refresh", lambda outputs: calls.append("refresh") or "refreshed")
    monkeypatch.setattr(core, "_plex_find", lambda title: calls.append("find") or (None, ""))

    core.cfg.render.plex_refresh = False
    core.cfg.render.plex_collection = ""
    assert core._plex_finalize("Took", ["/out/Took.mkv"])["plex"] == "Plex refresh is off"
    assert calls == []  # neither a rescan nor a collection lookup

    core.cfg.render.plex_refresh, core.cfg.render.plex_collection = True, "Fan edits"
    result = core._plex_finalize("Took", ["/out/Took.mkv"])
    assert calls == ["refresh", "find"] and "not found in Plex yet" in result["plex"]
    assert not result["plex_added"]


def test_plex_completion_requires_successful_collection_add(client, monkeypatch):
    from unittest.mock import Mock

    core = client.app_ref.state.core
    core.cfg.library.plex.url, core.cfg.library.plex.token = "http://plex", "t"
    core.cfg.render.plex_refresh = False
    plex = Mock()
    monkeypatch.setattr(core.library, "plex", lambda: plex)
    monkeypatch.setattr(core, "_plex_find", lambda title: ({"ratingKey": "123"}, "2"))
    plex.add_to_collection.side_effect = RuntimeError("offline")
    assert not core._plex_finalize("Took", ["cut.mkv"])["plex_added"]
    plex.add_to_collection.side_effect = None
    assert core._plex_finalize("Took", ["cut.mkv"])["plex_added"]


def test_a_cut_of_films_keeps_its_own_name(client):
    core = client.app_ref.state.core
    doc = {"title": "Took", "series": {"title": "Took"}}
    assert core._timeline_name("movie:901", doc) == "Took"
    assert core._timeline_name("movie:901", {**doc, "title": "Took — one movie"}) == (
        "Took (one movie)")
