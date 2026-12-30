"""FansCut's entry in Marcarr's app registry: registered at start, in the background,
and never a reason for FansCut not to start."""

from __future__ import annotations

import json
import threading
import time

import pytest
import responses

from fanscut import __version__, doctor
from fanscut.scenes import analysis, registry
from fanscut.scenes.registry import Registry, needs

URL = "http://marcarr.test:7470"
REGISTER = f"{URL}/api/v1/apps/register"


def _reply(**modules):
    mods = {m: {"status": "available", "enabled": True, "state": "on", "detail": ""}
            for m in ("shots", "subtitles", "scenes", "signals", "cast", "faces")}
    mods["tags"] = {"status": "available", "enabled": False, "state": "needs_approval",
                    "detail": "Needs your OK: requested by fanscut"}
    mods.update(modules)
    return {"app": {"name": "fanscut", "version": __version__, "needs": list(mods),
                    "source": "http", "status": "active"},
            "modules": mods, "heartbeat_seconds": 21600, "stale_after_seconds": 604800}


@pytest.fixture
def reg(cfg):
    cfg.marcarr.url = URL
    cfg.marcarr.api_key = "mk_data"
    r = Registry(lambda: cfg)
    r.cfg = cfg  # type: ignore[attr-defined]
    yield r
    r.stop()


def _wait(reg, state, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        st = reg.status(refresh=False)
        if st["state"] == state:
            return st
        time.sleep(0.01)
    raise AssertionError(f"still {reg.status(refresh=False)}")


@responses.activate
def test_fanscut_registers_what_it_needs(reg):
    responses.add(responses.POST, REGISTER, json=_reply())
    reg.cfg.marcarr.app_url = "http://fanscut:6464"
    reg.cfg.scenes.signals = False
    reg.start()
    st = _wait(reg, "registered")
    call = responses.calls[0].request
    body = json.loads(call.body)
    assert body["name"] == "fanscut" and body["version"] == __version__
    assert body["needs"] == ["shots", "subtitles", "scenes", "cast", "faces", "tags"]
    assert body["base_url"] == "http://fanscut:6464"
    assert call.headers["X-Api-Key"] == "mk_data" and "apikey=" not in call.url
    assert call.headers["User-Agent"].startswith("fanscut/")
    # Marcarr says per module whether it runs: tags wait for its owner's OK
    assert st["modules"]["scenes"]["enabled"] is True
    assert st["modules"]["tags"] == {"enabled": False, "state": "needs_approval", "status": "available",
                                     "detail": "Needs your OK: requested by fanscut",
                                     "effective": "needs_approval",
                                     "reason": "Needs your OK: requested by fanscut"}
    assert st["error"] == "" and st["refused"] is False
    assert "signals" in needs(_with(reg.cfg, signals=True))


def _with(cfg, signals):
    cfg = cfg.model_copy(deep=True)
    cfg.scenes.signals = signals
    return cfg


@responses.activate
def test_a_key_with_only_apps_register_can_be_set_apart(reg):
    responses.add(responses.POST, REGISTER, json=_reply())
    reg.cfg.marcarr.register_key = "mk_register"
    reg.start()
    _wait(reg, "registered")
    assert responses.calls[0].request.headers["X-Api-Key"] == "mk_register"


@responses.activate
def test_a_refused_key_is_reported_and_tried_again(reg, monkeypatch):
    monkeypatch.setattr(registry, "RETRY_FIRST", 0.01)
    responses.add(responses.POST, REGISTER, status=403, json={"detail": "key lacks apps:register"})
    reg.start()  # does not raise: FansCut starts without it
    st = _wait(reg, "failed")
    assert st["refused"] is True and "apps:register" in st["error"] and "403" in st["error"]
    row = doctor._marcarr(st)
    assert row["ok"] is False and "apps:register" in row["detail"]
    # the owner fixes the key in Marcarr: the next try works, nothing to restart
    responses.replace(responses.POST, REGISTER, json=_reply())
    st = _wait(reg, "registered")
    assert st["error"] == "" and doctor._marcarr(st)["ok"] is True


@responses.activate
def test_an_older_marcarr_without_the_registry_is_not_a_setup_error(reg, monkeypatch):
    monkeypatch.setattr(registry, "RETRY_FIRST", 0.01)
    responses.add(responses.POST, REGISTER, status=404, json={"detail": "Not Found"})
    reg.start()
    st = _wait(reg, "failed")
    assert st["refused"] is False and "older than Marcarr 0.3" in st["error"]
    assert doctor._marcarr(st)["ok"] is True


@responses.activate
def test_a_marcarr_that_is_down_does_not_fail_the_doctor(reg, monkeypatch):
    import requests

    monkeypatch.setattr(registry, "RETRY_FIRST", 0.01)
    responses.add(responses.POST, REGISTER, body=requests.ConnectionError("refused"))
    reg.start()
    st = _wait(reg, "failed")
    assert st["refused"] is False and "did not answer" in st["error"]
    assert doctor._marcarr(st)["ok"] is True
    assert reg.status(refresh=False)["modules"] == {}


def test_registering_is_off_until_start_and_when_switched_off(reg):
    reg.sync()  # a test app or the CLI: never started, never calls Marcarr
    assert reg.status()["state"] == "off"
    reg.cfg.marcarr.register_app = False
    reg.start()
    assert reg.status()["state"] == "off"
    assert doctor._marcarr(reg.status())["off"] is True
    reg.cfg.marcarr.register_app, reg.cfg.marcarr.url = True, ""
    reg.sync()
    assert reg.status()["state"] == "off"  # no Marcarr address: nothing to tell


@responses.activate
def test_a_settings_change_registers_again_only_when_it_matters(reg):
    responses.add(responses.POST, REGISTER, json=_reply())
    reg.start()
    _wait(reg, "registered")
    reg.sync()
    reg.cfg.network.timeout = 3.0  # unrelated
    reg.sync()
    assert len(responses.calls) == 1
    reg.cfg.scenes.signals = not reg.cfg.scenes.signals  # what FansCut needs changed
    reg.sync()
    _wait(reg, "registered")
    deadline = time.monotonic() + 5
    while len(responses.calls) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(responses.calls) == 2


@responses.activate
def test_a_waiting_module_is_asked_about_again_soon(reg, monkeypatch):
    """The owner allows tags in Marcarr: the film page learns it without a 6 hour wait."""
    responses.add(responses.POST, REGISTER, json=_reply())
    reg.start()
    _wait(reg, "registered")
    assert reg.status()["modules"]["tags"]["enabled"] is False
    assert len(responses.calls) == 1  # asked a moment ago: reused
    responses.replace(responses.POST, REGISTER,
                      json=_reply(tags={"status": "available", "enabled": True, "state": "on", "detail": ""}))
    # Cross the actual refresh interval even on a coarse monotonic clock.
    monkeypatch.setattr(reg, "_beaten", reg._beaten - registry.REFRESH)
    assert reg.status()["modules"]["tags"]["enabled"] is True
    assert len(responses.calls) == 2


@responses.activate
def test_a_heartbeat_that_fails_keeps_the_last_answer(reg, monkeypatch):
    responses.add(responses.POST, REGISTER, json=_reply())
    reg.start()
    _wait(reg, "registered")
    responses.replace(responses.POST, REGISTER, status=403, json={"detail": "revoked"})
    monkeypatch.setattr(reg, "_beaten", reg._beaten - registry.REFRESH)
    st = reg.status()
    assert st["state"] == "failed" and st["refused"] and st["modules"]["scenes"]["enabled"]


def test_the_film_page_says_what_marcarr_will_not_run():
    mods = {"tags": {"enabled": False, "state": "needs_approval",
                     "detail": "Needs your OK: requested by fanscut"},
            "faces": {"enabled": False, "state": "forced_off", "detail": ""},
            "shots": {"enabled": True, "state": "on", "detail": ""}}

    def step(sid, state="todo", detail="Not tagged"):
        return {"id": sid, "state": state, "detail": detail, "job": None}

    tags = analysis._hold(step("tags"), mods)
    assert tags["detail"] == "Needs your OK: requested by fanscut"
    assert tags["module"] == {"name": "tags", "state": "needs_approval"}
    faces = analysis._hold(step("faces"), mods)
    assert "faces" in faces["detail"] and "forced_off" in faces["detail"]
    # a step that has its result keeps it, and one whose modules run is left alone
    assert analysis._hold(step("tags", "done", "12 tags"), mods)["detail"] == "12 tags"
    assert analysis._hold(step("shots"), mods)["detail"] == "Not tagged"
    assert analysis._hold(step("speech"), mods)["detail"] == "Not tagged"  # unknown module: left


def test_every_module_fanscut_asks_for_is_one_marcarr_has():
    from marcarr import api

    from fanscut.config import Config

    assert set(needs(_with(Config(), True))) <= set(api.STEPS)
    assert {m for ms in analysis.MODULES.values() for m in ms} <= set(api.STEPS)


def test_the_server_starts_and_stops_with_marcarr_unreachable(tmp_path, cfg, monkeypatch):
    """The lifespan registers in the background: a Marcarr that never answers cannot
    hold it up, and stopping the app stops the retries."""
    from fastapi.testclient import TestClient

    from fanscut.server import create_app

    monkeypatch.setattr(registry, "RETRY_FIRST", 0.01)
    started = threading.Event()
    stopped = threading.Event()

    def never(*args, stop, **kwargs):
        started.set()
        if stop.wait(30):
            stopped.set()
        raise TimeoutError("Marcarr did not answer")

    monkeypatch.setattr(registry, "register_app", never)
    cfg.marcarr.url = URL
    t0 = time.monotonic()
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=True)) as c:
        assert c.get("/healthz").status_code == 200
        assert started.wait(5)
        assert c.get("/api/doctor").json()["checks"][-1]["name"] == "marcarr"
    assert stopped.wait(5)
    assert time.monotonic() - t0 < 10


@responses.activate
def test_status_carries_marcarr_effective_state(reg):
    """Marcarr 0.3 says when a module that is on runs degraded; Settings shows it."""
    responses.add(responses.POST, REGISTER, json=_reply(scenes={
        "status": "available", "enabled": True, "state": "on", "detail": "On in Settings",
        "effective": "degraded", "reason": "Runs without subtitles"}))
    reg.start()
    st = _wait(reg, "registered")
    assert st["modules"]["scenes"]["effective"] == "degraded"
    assert st["modules"]["scenes"]["reason"] == "Runs without subtitles"
    assert st["modules"]["shots"]["effective"] == "on"
