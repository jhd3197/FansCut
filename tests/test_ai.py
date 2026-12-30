"""AI recipe generation: JSON extraction, endpoint plumbing, validation gate."""

import json

import pytest

from fanscut import ai
from fanscut.config import AICfg
from fanscut.models import Episode, Series
from tests.conftest import SERIES
from tests.test_api import E, episodes

LLM = "http://ollama.test:11434/v1"

RECIPE = {"schema": 2, "series": {"title": "Harbor Lights"}, "preset": "custom",
          "episodes": {"S01E02": {"include": False},
                       "S01E04": {"segments": [[10, 95]]}}}


def test_extract_json_tolerates_fences_and_chatter():
    assert ai.extract_json('{"a": 1}') == {"a": 1}
    fenced = f"Here you go!\n```json\n{RECIPE}\n```\nHope that helps."
    fenced = fenced.replace(str(RECIPE), json.dumps(RECIPE))
    assert ai.extract_json(fenced)["schema"] == 2
    with pytest.raises(ai.AIError):
        ai.extract_json("no json here")
    with pytest.raises(ai.AIError):
        ai.extract_json("{broken")


def _series():
    return Series(key=SERIES, source="sonarr", title="Harbor Lights")


def _episodes():
    return [Episode(season=1, number=n, title=f"Episode {n}", duration=1440.0)
            for n in range(1, 7)]


def test_generate_recipe_validates_llm_output(fake_llm):
    cfg = AICfg(base_url=LLM, model="test-model")
    with fake_llm.answering(json.dumps(RECIPE)):
        doc = ai.generate_recipe(cfg, _series(), _episodes(), "drop ep 2; keep 0:10-1:35 of ep 4")
        assert fake_llm.models == ["openai/test-model"]
    assert doc["episodes"]["S01E04"]["segments"] == [[10.0, 95.0]]


def test_generate_recipe_rejects_bad_llm_output(fake_llm):
    cfg = AICfg(base_url=LLM, model="test-model")
    bad = {"schema": 2, "episodes": {"S01E01": {"label": "epic"}}}
    with fake_llm.answering(json.dumps(bad)), pytest.raises(Exception, match="label"):
        ai.generate_recipe(cfg, _series(), _episodes(), "notes")


def test_unconfigured_or_empty_input():
    with pytest.raises(ai.AIError, match="not configured"):
        ai.generate_recipe(AICfg(), _series(), _episodes(), "notes")
    with pytest.raises(ai.AIError, match="no notes"):
        ai.generate_recipe(AICfg(base_url=LLM, model="m"), _series(), _episodes(), "  ")


def test_ai_recipe_endpoint(client, app_cfg, fake_llm):
    app_cfg.ai.base_url = LLM
    app_cfg.ai.model = "test-model"
    client.get(f"{E}/episodes")  # warm the 30s library cache before the nested mock blocks Sonarr
    with fake_llm.answering(json.dumps(RECIPE)):
        r = client.post(f"{E}/recipe/ai", json={"notes": "drop episode 2, keep 0:10-1:35 of ep 4"})
        assert r.status_code == 200
        assert r.json()["recipe"]["episodes"]["S01E04"]["segments"] == [[10.0, 95.0]]
        assert "import" not in r.json()
        # apply=true imports it: episode 2 excluded, episode 4 has segments
        r2 = client.post(f"{E}/recipe/ai", json={"notes": "same", "apply": True})
        assert r2.json()["import"] == {"applied": 2, "skipped": []}
    eps = episodes(client)
    assert eps["S01E02"]["include"] is False
    assert eps["S01E04"]["segments"] == [[10.0, 95.0]]


def test_model_spec_maps_config_to_prompture():
    assert ai.model_spec(AICfg(model="claude/claude-opus-5-5", api_key="k")) == \
        ("claude/claude-opus-5-5", {"api_key": "k"})
    assert ai.model_spec(AICfg(base_url=LLM + "/", model="qwen3:8b")) == \
        ("openai/qwen3:8b", {"base_url": LLM, "api_key": "not-needed"})
    assert ai.model_spec(AICfg(model="ollama/qwen3-vl:8b", base_url="http://box:11434")) == \
        ("ollama/qwen3-vl:8b", {"endpoint": "http://box:11434"})
    cfg = AICfg(model="claude/claude-opus-5-5", vision_model="ollama/qwen3-vl:8b")
    assert ai.model_spec(cfg, vision=True)[0] == "ollama/qwen3-vl:8b"
    assert ai.model_spec(cfg)[0] == "claude/claude-opus-5-5"
    with pytest.raises(ai.AIError, match="provider prefix"):
        ai.model_spec(AICfg(model="qwen3:8b"))


# -- keys per provider, and the models they give -------------------------------------
def test_each_provider_uses_its_own_key():
    cfg = AICfg(model="openai/some-model", vision_model="claude/other", api_key="old",
                keys={"openai": "mine"})
    assert ai.model_spec(cfg)[1]["api_key"] == "mine"
    assert ai.model_spec(cfg, vision=True)[1]["api_key"] == "old"
    # a login takes no key
    assert ai.model_spec(AICfg(model="codex/default", api_key="old"))[1] == {}


@pytest.fixture
def found(monkeypatch):
    from marcarr import models

    asked = []

    def available(cfg, refresh=False):
        asked.append((dict(cfg.keys), refresh))
        row = {"id": "codex/default", "name": "default", "vision": None}
        return {"providers": [{"id": "codex", "name": "Codex", "source": "live", "models": [row]}],
                "keys": [{"provider": p, "set": False, "listed": False} for p in ("openai", "bfl")]}

    monkeypatch.setattr(models, "available", available)
    return asked


def test_models_are_listed_with_a_key_that_is_not_saved_yet(client, found):
    r = client.post("/api/ai/models?refresh=true", json={"ai": {"keys": {"openai": "sk-typed-now"}}})
    assert r.status_code == 200, r.text
    assert found == [({"openai": "sk-typed-now"}, True)]
    assert [k["provider"] for k in r.json()["keys"]] == ["openai"]  # one for text
    assert r.json()["providers"][0]["models"][0]["vision"] is False  # a login can't see
    assert client.get("/api/settings").json()["ai"]["keys"] == {}  # and nothing was saved


def test_a_saved_key_is_masked_and_kept(client, found):
    client.put("/api/settings", json={"ai": {"keys": {"openai": "sk-secret-one"}}})
    ai_now = client.get("/api/settings").json()["ai"]
    assert ai_now["keys"] == {"openai": "••••"}
    client.post("/api/ai/models", json={"ai": ai_now})
    assert found[-1][0] == {"openai": "sk-secret-one"}
    # saving the page keeps it, and an emptied field takes it away
    client.put("/api/settings", json={"ai": ai_now})
    assert client.app.state.core.cfg.ai.keys == {"openai": "sk-secret-one"}
    client.put("/api/settings", json={"ai": {**ai_now, "keys": {"openai": ""}}})
    assert not client.app.state.core.cfg.ai.keys.get("openai")


def test_trying_a_model(client, fake_llm):
    with fake_llm.answering("ready"):
        ok = client.post("/api/ai/try", json={"ai": {"model": "ollama/small"}}).json()
    assert ok["ok"] and ok["message"].startswith("ollama/small answered in")
    no = client.post("/api/ai/try", json={"ai": {"model": ""}}).json()
    assert not no["ok"] and "not configured" in no["message"]


def test_the_saved_key_never_goes_to_a_new_address(client, fake_llm):
    client.put("/api/settings", json={"ai": {"base_url": LLM, "model": "m", "api_key": "sk-abc123"}})
    with fake_llm.answering("ready"):
        body = {"base_url": "http://elsewhere.test/v1", "model": "m", "api_key": "••••"}
        no = client.post("/api/ai/try", json={"ai": body}).json()
        assert not no["ok"] and "enter the key again" in no["message"]
        assert fake_llm.models == []
