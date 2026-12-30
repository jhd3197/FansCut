"""A show played as one movie: its episodes, their starts and ends, and replaced files."""

import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fanscut.server import create_app
from fanscut.virtual import service
from tests.conftest import needs_ffmpeg
from tests.test_virtual import film, frames

pytestmark = needs_ffmpeg
SHOW = "folder:Harbor Lights"


def path_of(root: Path, season: int, number: int, extra: str = "") -> Path:
    return root / "Harbor Lights" / f"Season {season:02d}" / (
        f"Harbor Lights - S{season:02d}E{number:02d}{extra}.mkv")


@pytest.fixture(scope="module")
def episodes(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("shows")
    for n, (season, number) in enumerate(((0, 1), (1, 1), (1, 2), (1, 3), (2, 1))):
        film(path_of(root, season, number), tone=300 + 150 * n)
    return root


@pytest.fixture
def shows(episodes, tmp_path) -> Path:
    shutil.copytree(episodes, tmp_path / "shows")
    return tmp_path / "shows"


@pytest.fixture
def client(cfg, tmp_path, shows):
    cfg.library.folder.path = str(shows)
    cfg.catalogues.offline = True
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        c.core = c.app.state.core  # type: ignore[attr-defined]
        yield c


def view(client, v: dict) -> dict:
    client.core.worker.run_pending()
    return client.get(f"/api/virtual/{v['id']}").json()


def make(client, **body) -> dict:
    r = client.post("/api/virtual", json={"series": SHOW, **body})
    assert r.status_code == 201, r.text
    return view(client, r.json())


def save(client, v: dict, join: str = "straight", **points) -> dict:
    """Save starts and ends by episode: S01E02=(start, end). They follow each other as they
    are: what a join looks like is in test_virtual_joins.py."""
    films = [{"key": f["key"], "episode": f["episode"], "start": points.get(f["episode"], (0, 0))[0],
              "credits": points.get(f["episode"], (0, None))[1], "join": join}
             for f in v["films"]]
    r = client.put(f"/api/virtual/{v['id']}", json={"films": films})
    assert r.status_code == 200, r.text
    return view(client, v)


def play(client, v: dict, out: Path) -> list[str]:
    r = client.get(f"/api/virtual/drive/{v['file']}")
    assert r.status_code == 200, r.text
    out.write_bytes(r.content)
    return frames(out)


def test_a_show_plays_as_one_movie_from_its_page(client, shows, tmp_path):
    v = make(client)
    assert v["state"] == "ready" and v["title"] == "Harbor Lights" and v["series"] == SHOW
    assert [f["episode"] for f in v["films"]] == ["S01E01", "S01E02", "S01E03", "S02E01"]
    assert not v["intermission"] and v["credits_seconds"] == 0 and v["extra"] == 0
    assert [e["episode"] for e in v["left_out"]] == ["S00E01"]  # specials only when asked for
    assert v["duration"] == pytest.approx(32, abs=1.2)  # in full until points are saved
    assert v["cover"] == f"film:{SHOW}"
    assert client.get(f"/api/virtual/{v['id']}/cover").headers["content-type"] == "image/jpeg"

    v = save(client, v, S01E01=(None, 5.0), S01E02=(3.3, 6.0), S02E01=(2.1, 7.0))
    assert v["state"] == "ready" and [f.get("start") for f in v["films"]] == [None, 3.3, None, 2.1]
    got = play(client, v, tmp_path / "joined.mkv")
    one, two, last = (frames(path_of(shows, *e)) for e in ((1, 1), (1, 2), (2, 1)))
    assert got[:110] == one[:110]
    # 3.3 s: from the keyframe at 3 s, not later (every episode here has the same picture)
    second = got.index(two[72], 110)
    assert got[second - 1] != two[71] and got[second:second + 60] == two[72:132]
    assert got[-(192 - 48):] == last[48:]  # the last one plays to its end
    client.core.virtual._layouts.clear()  # as after a restart
    assert play(client, v, tmp_path / "again.mkv") == got

    still = client.get(f"/api/virtual/{v['id']}/films/1/frame", params={"t": 3})
    assert still.headers["content-type"] == "image/jpeg"
    row = next(c for c in client.get("/api/cuts").json()["cuts"] if c["kind"] == "virtual")
    assert row["tmdb_ids"] == [] and len(row["films"]) == 4 and row["series_key"] == SHOW


def test_seasons_can_be_picked_and_requests_are_checked(client):
    v = make(client, seasons=[0, 1], title="The first year", intermission=True)
    assert [f["episode"] for f in v["films"]] == ["S00E01", "S01E01", "S01E02", "S01E03"]
    assert v["intermission"] and v["duration"] > 4 * 8 + 3 * 11
    assert [e["episode"] for e in v["left_out"]] == ["S02E01"]
    for body, status in (({"seasons": [2]}, 400), ({"seasons": [7]}, 400),
                         ({"series": "folder:Nope"}, 404)):
        assert client.post("/api/virtual", json={"series": SHOW, **body}).status_code == status
    url, key = f"/api/virtual/{v['id']}", {"key": SHOW}
    for films, status in (([{"episode": "S01E01"}, {"episode": "S01E01"}], 400),
                          ([{"episode": "S01E01"}, {"episode": "S09E09"}], 404),
                          ([{"episode": "S01E01"}, {"episode": "first"}], 422),
                          ([{"episode": "S01E01", "start": 7.5, "credits": 4}, {"episode": "S01E02"}],
                           400),
                          ([{"episode": "S01E01", "start": 60}, {"episode": "S01E02"}], 400),
                          ([{"episode": "S01E01", "credits": 60}, {"episode": "S01E02"}], 400)):
        r = client.put(url, json={"films": [{**key, **f} for f in films]})
        assert r.status_code == status, (films, r.text)


def test_two_episodes_in_one_file_are_one_entry(client, monkeypatch):
    real = client.core.library.episodes

    def episodes(key):
        eps = real(key)
        eps[2].title, eps[1].title = "Fog", "Tide"
        eps[2].file = eps[1].file  # as Sonarr says it
        return eps
    monkeypatch.setattr(client.core.library, "episodes", episodes)
    v = make(client)
    assert [f["title"] for f in v["films"]] == ["S01E01–E02 · Tide / Fog", "S01E03", "S02E01"]
    assert v["left_out"][0]["episode"] == "S00E01" and len(v["left_out"]) == 1


def test_it_says_when_a_start_has_to_be_much_earlier(client, shows):
    path = path_of(shows, 1, 2)
    path.unlink()
    film(path, extra=("-g", "500"))  # one keyframe, at the beginning
    v = save(client, make(client), S01E02=(7, None))
    assert v["state"] == "ready" and v["duration"] == pytest.approx(32, abs=1.2)
    assert [n["film"] for n in v["notes"] if "7 s earlier" in n["text"]] == [1]


def test_an_episode_that_does_not_fit_is_named(client, shows):
    film(path_of(shows, 1, 2), size="320x240")
    v = make(client)
    assert v["state"] == "blocked" and [p["film"] for p in v["problems"]] == [1]


# -- suggested starts and ends ------------------------------------------------------------
def show_with_openings(root: Path) -> None:
    """Three episodes: 4 s of opening, a title card on white, the story, and white again."""
    for n in (1, 2, 3):
        out = path_of(root, 3, n)
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
             "testsrc2=size=160x120:rate=24000/1001:duration=30", "-f", "lavfi", "-i",
             f"sine=frequency={300 + 90 * n}:sample_rate=48000:duration=30", "-vf",
             "drawbox=c=white:t=fill:enable='between(t,6,7)+between(t,20,21)'",
             "-c:v", "libx264", "-preset", "ultrafast", "-g", "24", "-pix_fmt", "yuv420p",
             "-c:a", "ac3", "-ac", "2", "-cluster_time_limit", "1000", str(out)], check=True)


def test_points_are_suggested_and_nothing_is_cut_before_they_are_saved(client, shows, monkeypatch):
    show_with_openings(shows)
    client.post("/api/library/refresh")
    listened = []

    def detect(key, season, progress):
        listened.append(season)
        progress(1.0)
        found = {f"S03E{n:02d}": {"intro": (0.5, 4.0), "outro": (24.0, 28.0)} for n in (1, 2, 3)}
        client.core.store_detected(key, found)
        return found
    monkeypatch.setattr(client.core, "detect_season", detect)
    v = make(client, seasons=[3])
    assert listened == [3] and v["looking"] is None
    assert v["duration"] == pytest.approx(90, abs=1.5)  # only suggested
    first, middle, last = (f["suggested"] for f in v["films"])
    # the movie keeps its first opening and its last credits
    assert first["start"] is None and last["credits"] is None
    assert middle["start"] == pytest.approx(7, abs=.2)
    assert middle["credits"] == first["credits"] == pytest.approx(20, abs=.2)
    assert middle["look"] == ""

    v = save(client, v, S03E01=(None, first["credits"]), S03E02=(middle["start"], middle["credits"]),
             S03E03=(last["start"], None))
    assert v["duration"] == pytest.approx(20 + 13 + 23, abs=3.5)
    # asked again, it goes by what is known: nothing is decoded twice
    monkeypatch.setattr(service.points, "plain_runs", lambda *a: pytest.fail("read again"))
    assert client.post(f"/api/virtual/{v['id']}/points").status_code == 202
    assert view(client, v)["films"][1]["suggested"] == middle
    assert listened == [3]


def test_only_shows_have_points(client, cfg):
    assert client.post("/api/virtual/nope/points").status_code == 404


def test_a_season_that_cannot_be_listened_to_does_not_stop_the_search(client, monkeypatch):
    def fail(*a):
        raise service.FFmpegError("no sound")
    monkeypatch.setattr(client.core, "detect_season", fail)
    v = make(client)
    assert v["looking"] is None and v["state"] == "ready"
    assert v["films"][1]["suggested"]["look"] == "No opening found."


def test_an_added_episode_is_looked_at_too(client, monkeypatch):
    monkeypatch.setattr(client.core, "detect_season", lambda *a: {})
    v = make(client, seasons=[1])
    films = [{"key": SHOW, "episode": e} for e in ("S01E01", "S01E02", "S01E03", "S02E01")]
    assert client.put(f"/api/virtual/{v['id']}", json={"films": films}).status_code == 200
    v = view(client, v)
    assert v["films"][3]["suggested"]["look"] == ""  # the last: its credits stay
    assert v["films"][1]["suggested"]["look"] == "No opening found."


def test_the_job_that_is_running_is_shown_not_one_that_waits(client, monkeypatch):
    v = make(client)

    def job(status, vid=v["id"]):
        return {"id": status, "kind": "virtual_prepare", "status": status, "progress": .4,
                "message": "", "payload": {"virtual_id": vid}}
    for jobs, shown in (([job("queued"), job("running")], "running"),
                        ([job("queued"), job("done")], "queued"),
                        ([job("done"), job("running", "other")], "done"),
                        ([job("failed"), job("done")], "failed")):
        monkeypatch.setattr(client.core.jobs, "list", lambda limit=0, jobs=jobs: jobs)
        assert client.core.virtual._job(v["id"])["id"] == shown


# -- replaced files -----------------------------------------------------------------------
def test_a_replaced_episode_is_noticed_before_anyone_plays_it(client, shows):
    v = save(client, make(client), S01E02=(3.3, 6.0))
    path_of(shows, 1, 2).unlink()
    film(path_of(shows, 1, 2, " v2"), tone=900)
    client.core.library.refresh()  # as every few minutes
    assert client.core.in_plex.drive.renewer.look() == [v["id"]]
    now = view(client, v)
    assert now["state"] == "ready" and now["films"][1]["start"] == 3.3
    assert client.head(f"/api/virtual/drive/{v['file']}").status_code == 200


def test_a_replaced_episode_is_prepared_again_by_itself(client, shows, monkeypatch):
    v = save(client, make(client), S01E02=(3.3, 6.0))
    url = f"/api/virtual/drive/{v['file']}"
    monkeypatch.setattr(service, "LOOK_AGAIN", 0)
    path_of(shows, 1, 2).unlink()
    film(path_of(shows, 1, 2, " v2"), tone=900)  # a better file, under another name
    r = client.get(url)
    assert r.status_code == 400 and "preparing it now" in r.json()["detail"]
    jobs = len(client.get("/api/jobs").json()["jobs"])
    client.get(url)  # players ask again and again
    assert len(client.get("/api/jobs").json()["jobs"]) == jobs
    now = view(client, v)
    assert now["state"] == "ready" and client.get(url).status_code == 200
    assert now["films"][1]["start"] == 3.3 and not now["films"][1]["moved"]
    assert now["duration"] == pytest.approx(v["duration"], abs=.3)

    # one of another length: its points may be wrong, so it plays in full and says so
    film(path_of(shows, 1, 2, " v2"), seconds=11)
    assert client.get(url).status_code == 400
    now = view(client, v)
    assert now["films"][1]["moved"] and now["duration"] > v["duration"] + 6
    assert any("another length" in n["text"] for n in now["notes"])
