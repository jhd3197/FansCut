"""/agent.md: the page an AI agent reads before it makes a cut."""

from __future__ import annotations

import json
import re
from pathlib import Path

import fanscut
from fanscut.config import Config
from fanscut.timeline.recipe import validate
from fanscut.timeline.teaser import is_teaser

GUIDE = (Path(fanscut.__file__).parent / "agent.md").read_text(encoding="utf-8")


def test_guide_has_this_fanscuts_address(client):
    r = client.get("/agent.md")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert "127.0.0.1:6464" not in r.text and f"{client.base_url}/api/scenes/index" in r.text


def test_guide_needs_no_key_and_does_not_show_it(client, app_cfg: Config):
    app_cfg.server.auth = "api_key"
    r = client.get("/agent.md")
    assert r.status_code == 200 and app_cfg.server.api_key not in r.text
    assert client.get("/api/cuts").status_code == 401


def test_every_call_in_the_guide_exists(client):
    paths = {re.sub(r"\{[^}]+\}", "*", p): set(ops) for p, ops in client.get("/openapi.json").json()["paths"].items()}
    calls = re.findall(r"`(GET|POST|PUT) (/api/[^`?\s]+)", GUIDE)
    calls += [("POST", p) for p in re.findall(r"-X POST http://127\.0\.0\.1:6464(/api/\S+)", GUIDE)]
    assert len(calls) > 8
    for method, path in calls:
        known = re.sub(r"/ID\b", "/*", path).replace("movie:901", "*")
        assert method.lower() in paths.get(known, ()), f"{method} {path}"


def test_the_cut_in_the_guide_is_valid():
    doc = json.loads(re.search(r"```json\n(.+?)```", GUIDE, re.S)[1])
    validate(doc)
    teaser = json.loads(f"{{{re.search(r'`(.type.: .trailer.)`', GUIDE)[1]}}}")
    validate({**doc, **teaser})
    assert is_teaser(teaser)


def test_every_scene_option_in_the_guide_is_valid():
    doc = json.loads(re.search(r"```json\n(.+?)```", GUIDE, re.S)[1])
    rows = re.findall(r'^\| `(".+?)` \|', GUIDE, re.M)
    assert len(rows) == 8
    for row in rows:
        seg = {"src": "M901", "start": 10, "end": 30, **json.loads(f"{{{row}}}")}
        validate({**doc, "parts": [{"title": "Low Water", "segments": [seg]}]})
