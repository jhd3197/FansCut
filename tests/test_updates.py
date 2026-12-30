"""The daily look for a newer FansCut."""

from __future__ import annotations

import pytest
import requests

from fanscut import updates


class GitHub:
    """A session that answers with one release, or not at all."""

    def __init__(self, tag: str | None = "v0.2.0"):
        self.tag, self.asked = tag, 0

    def get(self, url, **kw):
        self.asked += 1
        assert url == updates.LATEST
        if self.tag is None:
            raise requests.ConnectionError("no network")
        r = requests.Response()
        r.status_code = 200
        r._content = b'{"tag_name": "%s"}' % self.tag.encode()
        return r


@pytest.fixture
def at(monkeypatch):
    monkeypatch.setattr(updates, "__version__", "0.1.9")
    now = {"t": 0.0}

    def make(gh, on=True):
        return updates.Updates(gh, lambda: on, clock=lambda: now["t"])
    return make, now


def test_versions_are_compared_by_number():
    assert updates.order("0.1.9") < updates.order("0.1.10.dev0") < updates.order("v0.1.10")
    assert updates.order("nightly") is None


def test_a_newer_release_is_found_and_asked_for_once_a_day(at):
    make, now = at
    gh = GitHub("v0.1.10")
    u = make(gh)
    got = u.look()
    assert got["newer"] and got["latest"] == "0.1.10"
    assert got["url"].endswith("/releases/tag/v0.1.10")
    u.look()
    assert gh.asked == 1
    now["t"] = updates.DAY
    u.look()
    assert gh.asked == 2


@pytest.mark.parametrize("tag", ["v0.1.9", "v0.1.8"])
def test_the_same_or_an_older_release_is_no_news(at, tag):
    make, _ = at
    assert not make(GitHub(tag)).look()["newer"]


def test_turned_off_it_asks_only_when_told_to(at):
    make, _ = at
    gh = GitHub()
    u = make(gh, on=False)
    assert u.look()["latest"] == "" and gh.asked == 0
    assert u.look(now=True)["newer"] and gh.asked == 1


def test_no_answer_is_no_news_and_is_tried_again_in_an_hour(at):
    make, now = at
    gh = GitHub(None)
    u = make(gh)
    got = u.look()
    assert got["error"] and not got["newer"]
    u.look()
    assert gh.asked == 1
    gh.tag, now["t"] = "v0.2.0", updates.RETRY
    assert u.look()["newer"] and not u.look()["error"]


def test_an_odd_tag_is_not_put_in_a_link(at):
    make, _ = at
    got = make(GitHub("../../evil")).look()
    assert got["url"] == "" and got["error"]


def test_offline_mode_and_the_setting_turn_the_daily_look_off(client):
    core = client.app_ref.state.core
    gh = GitHub("v99.0.0")
    core.updates.session = gh
    core.cfg.catalogues.offline = True
    assert client.get("/api/update").json()["latest"] == ""
    core.cfg.catalogues.offline = False
    core.cfg.network.check_updates = False
    assert client.get("/api/update").json()["latest"] == "" and gh.asked == 0
    core.cfg.network.check_updates = True
    assert client.get("/api/update").json()["newer"] is True
