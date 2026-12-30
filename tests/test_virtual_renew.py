"""A film or an episode is replaced by a better file: the movie it is in is prepared again
before anyone plays it, and a player that comes first is told to try again."""

import pytest

from fanscut.virtual import renew, service
from tests.conftest import needs_ffmpeg
from tests.test_virtual import film
from tests.test_virtual_api import (  # noqa: F401 - pytest finds the fixtures here
    NAMES,
    client,
    films,
    library,
    make,
)

pytestmark = needs_ffmpeg


@pytest.fixture
def movie(client):  # noqa: F811
    v = make(client)
    client.core.library.refresh()
    return v


def jobs(client) -> int:  # noqa: F811
    return len(client.get("/api/jobs").json()["jobs"])


def look(client) -> list[str]:  # noqa: F811
    """What FansCut does every few minutes, after the library was listed again."""
    client.core.library.refresh()
    found: list[str] = client.core.in_plex.drive.renewer.look()
    return found


def now(client, v: dict) -> dict:  # noqa: F811
    client.core.worker.run_pending()
    return client.get(f"/api/virtual/{v['id']}").json()


def swap(library, n: int = 1, **kw) -> None:  # noqa: F811
    (library / NAMES[n] / "film.mkv").unlink()
    film(library / NAMES[n] / "film better.mkv", tone=900, **kw)


def test_a_replaced_film_is_prepared_before_anyone_plays_it(client, library, movie):  # noqa: F811
    assert look(client) == []
    swap(library, seconds=10)  # two more than the others
    before = jobs(client)
    assert look(client) == [movie["id"]]
    look(client)
    assert jobs(client) == before + 1  # once for each change
    v = now(client, movie)
    assert v["state"] == "ready" and v["duration"] == pytest.approx(movie["duration"] + 2, abs=.3)
    assert client.head(f"/api/virtual/drive/{v['file']}").status_code == 200
    assert look(client) == []


def test_no_disk_is_asked_while_the_library_is_the_same(client, movie, monkeypatch):  # noqa: F811
    monkeypatch.setattr(renew, "_stats", lambda paths: pytest.fail("woke the disk up"))
    assert look(client) == []


def test_a_film_that_is_gone_is_waited_for(client, library, movie):  # noqa: F811
    """Radarr deleted the old file and is still getting the new one."""
    path = library / NAMES[1] / "film.mkv"
    kept = path.read_bytes()
    path.unlink()
    url, before = f"/api/virtual/drive/{movie['file']}", jobs(client)
    assert look(client) == []
    r = client.get(url)
    assert r.status_code == 400 and "can't be opened" in r.json()["detail"]
    assert jobs(client) == before
    path.with_name("film better.mkv").write_bytes(kept)
    assert look(client) == [movie["id"]]
    assert now(client, movie)["state"] == "ready" and client.head(url).status_code == 200


@pytest.mark.parametrize("name", ["film.mkv", "film better.mkv"])
def test_a_player_that_comes_first_is_told_to_try_again(client, library, movie,  # noqa: F811
                                                        monkeypatch, name):
    monkeypatch.setattr(service, "LOOK_AGAIN", 0)
    (library / NAMES[1] / "film.mkv").unlink()
    film(library / NAMES[1] / name, seconds=8)
    url, before = f"/api/virtual/drive/{movie['file']}", jobs(client)
    for _ in range(3):  # players ask again and again
        r = client.get(url)
        assert r.status_code == 400 and "preparing it again" in r.json()["detail"]
    assert jobs(client) == before + 1
    assert now(client, movie)["state"] == "ready" and client.head(url).status_code == 200


def test_the_library_is_not_listed_for_every_try(client, library, movie, monkeypatch):  # noqa: F811
    monkeypatch.setattr(service, "LOOK_AGAIN", 0)
    (library / NAMES[1] / "film.mkv").unlink()
    listed: list[int] = []
    monkeypatch.setattr(client.core.library, "refresh", lambda: listed.append(1))
    for _ in range(5):
        assert client.get(f"/api/virtual/drive/{movie['file']}").status_code == 400
    assert len(listed) == 1


def test_an_end_picked_by_hand_stays_with_the_user(client, library, movie):  # noqa: F811
    """In a longer edition it would cut the film in the wrong place."""
    films = [{"key": f["key"], "credits": 4.0 if n == 1 else None}  # noqa: F811
             for n, f in enumerate(movie["films"])]
    r = client.put(f"/api/virtual/{movie['id']}", json={"films": films, "credits_seconds": 1})
    assert r.status_code == 200
    v = now(client, movie)
    assert v["state"] == "ready" and v["duration"] < movie["duration"] - 2
    swap(library, seconds=9)
    assert look(client) == []
    r = client.get(f"/api/virtual/drive/{v['file']}")
    assert "has changed" in r.json()["detail"] or "can't be opened" in r.json()["detail"]
    assert client.get(f"/api/virtual/{v['id']}").json()["state"] == "changed"

    (library / NAMES[1] / "film better.mkv").unlink()
    film(library / NAMES[1] / "film best.mkv", tone=800)  # as long as the old one
    assert look(client) == [v["id"]]
    again = now(client, v)
    assert (again["state"], again["films"][1]["credits"]) == ("ready", 4.0)
    assert again["duration"] == pytest.approx(v["duration"], abs=.3)


def test_another_film_may_change_beside_one_picked_by_hand(client, library, movie):  # noqa: F811
    films = [{"key": f["key"], "credits": 4.0 if n == 0 else None}  # noqa: F811
             for n, f in enumerate(movie["films"])]
    client.put(f"/api/virtual/{movie['id']}", json={"films": films})
    now(client, movie)
    swap(library, seconds=9)
    assert look(client) == [movie["id"]] and now(client, movie)["state"] == "ready"


def test_one_that_fails_does_not_stop_the_others(client, library, movie, monkeypatch):  # noqa: F811
    second = make(client, title="The Tides Again")
    swap(library)
    files, asked = client.core.virtual._files, []

    def broken(doc):
        asked.append(1)
        if len(asked) == 1:
            raise service.AppError("the library is off")
        return files(doc)
    monkeypatch.setattr(client.core.virtual, "_files", broken)
    assert len(look(client)) == 1 and len(asked) == 2
    monkeypatch.undo()
    assert sorted(look(client)) == sorted([movie["id"], second["id"]])


def test_it_looks_by_itself_until_fanscut_stops(client, monkeypatch):  # noqa: F811
    r, seen = client.core.in_plex.drive.renewer, []
    monkeypatch.setattr(renew, "FIRST", 0.01)
    monkeypatch.setattr(renew, "EVERY", 0.01)

    def round_() -> list[str]:
        seen.append(1)
        raise RuntimeError("once")  # the next round comes all the same
    monkeypatch.setattr(r, "look", round_)
    client.core.in_plex.drive.revive()
    for _ in range(200):
        if len(seen) > 2:
            break
        renew.time.sleep(0.02)
    client.core.in_plex.drive.close()
    renew.time.sleep(0.05)
    count = len(seen)
    renew.time.sleep(0.1)
    assert count > 2 and len(seen) == count
