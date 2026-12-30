"""What goes wrong around a show: its drive sleeps, files are replaced, two people save at
once, a job outlives its movie, and cut files that are damaged or made to do harm."""

import base64
import json
import os
import threading
import types

import numpy as np
import pytest

from fanscut.virtual import joins, service, sharing
from tests.conftest import needs_ffmpeg
from tests.test_virtual import film
from tests.test_virtual_show import SHOW, client, episodes, make, path_of, save, shows, view

__all__ = ["client", "episodes", "shows"]  # fixtures
pytestmark = needs_ffmpeg
MARK = "a1:" + base64.b64encode(bytes(range(1, 251)) + bytes(130)).decode()


def sent(v: dict, **changes) -> list[dict]:
    """What the page sends to save its films. `changes`: by episode."""
    return [{"key": f["key"], "episode": f["episode"], "start": f.get("start") or None,
             "credits": f["credits"], "file": f["file"], "join": f["join"],
             **changes.get(f["episode"], {})} for f in v["films"]]


def test_a_show_is_still_there_when_its_drive_wakes_up(client, shows, tmp_path, monkeypatch):
    v = save(client, make(client), S01E02=(3.3, 6.0))
    url = f"/api/virtual/drive/{v['file']}"
    known = client.core.library.episodes(SHOW)  # Sonarr and Plex list them all the same
    monkeypatch.setattr(client.core.library, "episodes", lambda _: known)
    monkeypatch.setattr(service, "LOOK_AGAIN", 0)
    (shows / "Harbor Lights").rename(tmp_path / "away")
    assert client.get(url).status_code == 400  # a player asks, and it is looked at again
    now = view(client, v)
    assert now["state"] == "failed" and "Is its drive on?" in now["job"]["message"]
    assert now["served"] and "Harbor%20Lights/" in client.get("/api/virtual/drive/").text
    (tmp_path / "away").rename(shows / "Harbor Lights")
    assert client.get(url).status_code == 200 and view(client, v)["state"] == "ready"


def test_a_slow_drive_is_asked_about_many_files_at_once(tmp_path, monkeypatch):
    """A player waits for the answer whenever somebody jumps in a long show."""
    paths = [str(tmp_path / f"{i}.mkv") for i in range(service.AT_ONCE)]
    for path in paths:
        open(path, "wb").close()
    together = threading.Barrier(len(paths), timeout=20)  # raises when they come in groups
    real = os.stat

    def slow(path, *args, **kwargs):
        if str(path).startswith(str(tmp_path)):
            together.wait()
        return real(path, *args, **kwargs)
    monkeypatch.setattr(os, "stat", slow)
    assert [size for size, _ in service._stats(paths)] == [0] * len(paths)


def test_points_belong_to_the_file_they_were_picked_in(client, shows):
    v = save(client, make(client), S01E02=(3.3, 6.0))
    for seconds in (11, 5):  # replaced by a longer one, then by one that ends before the point
        film(path_of(shows, 1, 2), seconds=seconds, tone=900)
        client.post("/api/library/refresh")
        client.post(f"/api/virtual/{v['id']}/prepare")
        v = view(client, v)
        assert v["films"][1]["moved"]
        r = client.put(f"/api/virtual/{v['id']}", json={  # something else is changed
            "films": sent(v, S01E03={"join": "" if seconds == 5 else "cut"})})
        assert r.status_code == 200, r.text
        v = view(client, v)
        assert v["films"][1]["moved"] and v["films"][1]["credits"] == 6.0
        assert any("Check its start and end again" in n["text"] for n in v["notes"])
    r = client.put(f"/api/virtual/{v['id']}", json={
        "films": sent(v, S01E02={"start": 1.0, "credits": None})})
    assert r.status_code == 200 and not view(client, v)["films"][1]["moved"]
    r = client.put(f"/api/virtual/{v['id']}", json={"films": sent(v, S01E02={"credits": 7.0})})
    assert r.status_code == 400 and "ends before 7 s" in r.text


def test_two_saves_at_once_are_both_kept(client, monkeypatch):
    v = make(client)
    virtual = client.core.virtual
    slow = virtual._films

    def films(*args):
        out = slow(*args)
        monkeypatch.setattr(virtual, "_films", slow)
        virtual.update(v["id"], {"intermission": True, "title": "Renamed"})
        return out
    monkeypatch.setattr(virtual, "_films", films)
    now = client.put(f"/api/virtual/{v['id']}", json={"films": sent(v)[:3]}).json()
    assert (now["title"], now["intermission"], len(now["films"])) == ("Renamed", True, 3)


def test_a_join_that_failed_with_the_network_is_tried_again(client, monkeypatch):
    v = make(client)
    real = joins._make

    def broken(*_):
        raise OSError(64, "The specified network name is no longer available")
    monkeypatch.setattr(joins, "_make", broken)
    films = sent(v, S01E01={"credits": 6.0}, S01E02={"join": "cut"})
    client.put(f"/api/virtual/{v['id']}", json={"films": films})
    join = view(client, v)["films"][1]["joined"]
    assert join["mode"] == "straight" and "network name" in join["why"]
    monkeypatch.setattr(joins, "_make", real)
    client.post(f"/api/virtual/{v['id']}/prepare")
    join = view(client, v)["films"][1]["joined"]
    assert join["mode"] == "cut" and not join["why"]


def test_a_movie_deleted_during_its_job_leaves_nothing_behind(client, shows, monkeypatch):
    film(path_of(shows, 1, 2), size="320x240")
    client.post("/api/library/refresh")
    v = make(client)
    virtual = client.core.virtual

    def deleting(real):
        def do(*args, **how):
            gone = client.delete(f"/api/virtual/{v['id']}")
            assert gone.status_code == 200
            return real(*args, **how)
        return do
    client.post(f"/api/virtual/{v['id']}/copies", json={"films": []})
    with monkeypatch.context() as m:
        m.setattr(virtual.converted, "make", deleting(virtual.converted.make))
        client.core.worker.run_pending()
    assert not list(virtual.converted.folder.glob("*"))

    v = make(client, seasons=[1])
    client.put(f"/api/virtual/{v['id']}", json={"films": [
        f | {"credits": 6.0, "join": "cut"} for f in sent(v) if f["episode"] != "S01E02"]})
    with monkeypatch.context() as m:
        m.setattr(virtual, "_joined", deleting(virtual._joined))
        client.core.worker.run_pending()
    assert not virtual._folder(v["id"]).exists()


def test_copies_that_were_made_play_when_the_disk_is_full(client, shows, monkeypatch):
    for n in (2, 3):
        film(path_of(shows, 1, n), size="320x240")
    client.post("/api/library/refresh")
    v = make(client)
    assert sum(1 for f in v["films"] if f["fix"]) == 2
    room = iter((10 ** 12, 0))
    monkeypatch.setattr(service.shutil, "disk_usage",
                        lambda _: types.SimpleNamespace(free=next(room)))
    client.post(f"/api/virtual/{v['id']}/copies", json={"films": []})
    v = view(client, v)
    assert [f["episode"] for f in v["films"] if f["fix"]] == ["S01E03"]
    assert "not enough free space" in v["copying"]["message"]


# -- cut files -----------------------------------------------------------------------------
def cut_of(start=2.0, end=6.0, duration=8.0, **second) -> dict:
    segments = [{"src": f"S01E0{n}", "start": start, "end": end} for n in (1, 2, 3)]
    segments[1] |= second
    return {"schema": 2, "kind": "timeline", "title": "A cut", "series": {"title": "Harbor Lights"},
            "sources": {f"S01E0{n}": {"duration": duration} for n in (1, 2, 3)},
            "parts": [{"title": "All", "segments": segments}]}


def post(client, cut: dict):
    return client.post("/api/virtual/from-cut", content=json.dumps({"cut": cut}),
                       headers={"content-type": "application/json"})


@pytest.mark.parametrize("cut", [
    cut_of(duration=10 ** 400), cut_of(start=10 ** 400), cut_of(speed=10 ** 400),
    cut_of(hold=10 ** 400), cut_of(src=["S01E01"]), cut_of(start=float("nan")),
    cut_of(end=float("inf")), cut_of(start=-1), cut_of(transition={"type": ["join"]}),
    cut_of(anchors={"start": {"a": "a1:" + "AAAA" * 2000}}),  # would take gigabytes to look for
    cut_of(anchors={"start": {"a": "a1:AA=="}}), cut_of(anchors={"end": {"v": "v1:AAAA"}}),
    {**cut_of(), "parts": [None]}, {**cut_of(), "title": "\ud800"}])
def test_a_harmful_cut_file_is_refused(client, cut):
    r = post(client, cut)
    assert r.status_code == 400, r.text
    assert client.get("/api/virtual").json()["virtual"] == []


def test_an_episode_that_cannot_be_listened_to_does_not_stop_the_others(client, shows):
    path_of(shows, 1, 2).unlink()
    film(path_of(shows, 1, 2), audio=(), langs=())
    client.post("/api/library/refresh")
    v = view(client, post(client, cut_of(anchors={"start": {"a": MARK}})).json())
    assert v["state"] != "failed" and "cut" not in client.core.virtual._row(v["id"])["doc"]
    assert v["films"][1]["suggested"]["look"] == sharing.LOOK


def test_a_place_before_the_file_begins_is_no_start(client, monkeypatch):
    monkeypatch.setattr(sharing.anchors, "find_in_file", lambda _c, _f, _p, t, _m: {
        "offset": None if t < 3 else -2.5, "confidence": 0.9, "method": "audio"})
    marks = {"start": {"a": MARK}, "end": {"a": MARK}}
    v = view(client, post(client, cut_of(duration=10.5, anchors=marks)).json())
    assert v["films"][1].get("start") is None
    assert v["films"][1]["credits"] == pytest.approx(3.5, abs=0.01)  # on a whole frame
    assert v["films"][1]["suggested"]["look"] == sharing.LOOK
    r = client.put(f"/api/virtual/{v['id']}", json={"films": sent(v)})
    assert r.status_code == 200, r.text


def test_marks_are_as_long_as_the_ones_fanscut_makes():
    """The limit must never refuse a cut file that FansCut wrote."""
    from fanscut.timeline import anchors, recipe
    audio = anchors.audio_anchor(np.random.default_rng(1).random((80, 40)))
    video = anchors.encode_hashes(np.arange(32, dtype=np.uint64))
    assert recipe._anchors({"end": {"a": audio, "v": video}}, "it")["end"] == {
        "a": audio, "v": video}
