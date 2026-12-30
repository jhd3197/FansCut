"""Cut templates: files, timeline, optional private repo push."""

from __future__ import annotations

import json

import pytest
import responses

from fanscut import templates
from tests.test_api import matched  # noqa: F401  (fixture)
from tests.test_suggestions import took_library  # noqa: F401  (fixture)


def test_alias_is_short_unique_and_legal():
    used: set[str] = set()
    assert templates.alias("The Desolation of Smaug", used) == "DS"
    assert templates.alias("Desolation Smaug", used) == "DS2"
    assert templates.alias("1917", used).startswith("M")


def _keys(client):
    return [m["key"] for m in client.get("/api/library/movies").json()["movies"]]


def test_trilogy_merge_preview_and_create(client, took_library, tmp_path):  # noqa: F811
    body = {"title": "Both Tides", "movies": _keys(client)}
    files = client.post("/api/templates/trilogy-merge/preview", json=body).json()["files"]
    assert set(files) == {"README.md", "fanscut.json", "outline.md"}
    doc = json.loads(files["fanscut.json"])
    assert len(doc["parts"]) == 1 and len(doc["parts"][0]["segments"]) == 3
    assert "No video, audio, subtitles" in files["README.md"]
    r = client.post("/api/templates/trilogy-merge/create", json=body).json()
    assert client.get(f"/api/timelines/{r['id']}").json()["title"] == "Both Tides"
    assert sorted(r["files"]) == ["README.md", "fanscut.json", "outline.md"]


def test_watch_order_is_one_part_per_film(client, took_library):  # noqa: F811
    doc = json.loads(client.post("/api/templates/watch-order/preview",
                                 json={"movies": _keys(client)}).json()["files"]["fanscut.json"])
    assert len(doc["parts"]) == 3


def test_merge_needs_two_films(client, took_library):  # noqa: F811
    r = client.post("/api/templates/trilogy-merge/preview", json={"movies": _keys(client)[:1]})
    assert r.status_code == 400


def test_canon_template_keeps_canon_and_mixed(matched):  # noqa: F811
    doc = json.loads(matched.post("/api/templates/canon/preview",
                                  json={"series_key": "sonarr:7"}).json()["files"]["fanscut.json"])
    labels = {e["id"]: e["label"] for e in
              matched.get("/api/series/sonarr:7/episodes").json()["episodes"]}
    assert doc["sources"] and all(labels[k] in ("canon", "mixed") for k in doc["sources"])


def test_push_needs_token_then_creates_private_repo(client, took_library):  # noqa: F811
    body = {"movies": _keys(client), "push": {"name": "Both Tides", "private": True}}
    r = client.post("/api/templates/trilogy-merge/create", json=body)
    assert r.status_code == 400 and "token" in r.json()["detail"]
    client.app_ref.state.core.cfg.community.github_token = "t"
    took_library.add(responses.POST, "https://api.github.com/user/repos",
                     json={"full_name": "me/both-tides"})
    for f in ("fanscut.json", "README.md", "outline.md"):
        took_library.add(responses.PUT, f"https://api.github.com/repos/me/both-tides/contents/{f}",
                         json={"commit": {"sha": "c" * 40}})
    out = client.post("/api/templates/trilogy-merge/create", json=body).json()
    assert out["repo"] == "https://github.com/me/both-tides"
    sent = json.loads(took_library.calls[-4].request.body)  # the create-repo call
    assert sent == {**sent, "name": "both-tides", "private": True}


def test_unknown_template(client):
    assert client.post("/api/templates/nope/preview", json={}).status_code == 400


@pytest.mark.parametrize("tid", [t["id"] for t in templates.TEMPLATES])
def test_templates_listed(client, tid):
    assert tid in [t["id"] for t in client.get("/api/templates").json()["templates"]]


def test_winter_edition_is_listed_and_needs_tagged_scenes(client, took_library):  # noqa: F811
    t = templates.get("winter-edition")
    assert t["tags_any"] == ["christmas", "snow"] and t["min_segment"] == 2.0
    assert t["needs"] == "movies"
    empty = client.post("/api/templates/winter-edition/preview", json={})
    assert empty.status_code == 400
    r = client.post("/api/templates/winter-edition/preview", json={"movies": _keys(client)})
    assert r.status_code == 400
    assert "christmas" in r.json()["detail"] or "snow" in r.json()["detail"]


def test_builtins_are_schema_v1_and_on_disk():
    from fanscut.templates.schema import SCHEMA, validate_definition

    assert templates.SCHEMA == SCHEMA == 1
    ids = [t["id"] for t in templates.TEMPLATES]
    assert ids == ["trilogy-merge", "watch-order", "chronological", "canon", "winter-edition"]
    for t in templates.load_builtins():
        again = validate_definition(t)
        assert again["id"] == t["id"] and again["schema"] == 1
    winter = templates.get("winter-edition")
    assert winter["kind"] == "supercut"
    assert winter["tags_any"] == ["christmas", "snow"]
    assert winter["tag_rules"]["min_segment"] == 2.0
    assert "Winter edition of {title}" in winter["title_one"]


def test_schema_rejects_bad_definitions():
    from fanscut.templates import TemplateError, validate_definition

    base = {"schema": 1, "id": "demo-cut", "label": "Demo", "kind": "supercut",
            "needs": "movies", "description": "A themed cut.",
            "tag_rules": {"tags_any": ["snow"]}}
    validate_definition(base)
    with pytest.raises(TemplateError):
        validate_definition({**base, "schema": 2})
    with pytest.raises(TemplateError):
        validate_definition({**base, "id": "Nope"})
    with pytest.raises(TemplateError):
        validate_definition({**{k: base[k] for k in base if k != "tag_rules"}})
    with pytest.raises(TemplateError):
        validate_definition({**base, "kind": "merge", "needs": "series",
                             "tag_rules": None})


def test_preview_includes_contents_and_estimated_length(client, took_library):  # noqa: F811
    body = {"title": "Both Tides", "movies": _keys(client)}
    r = client.post("/api/templates/trilogy-merge/preview", json=body).json()
    assert set(r["files"]) == {"README.md", "fanscut.json", "outline.md"}
    prev = r["preview"]
    assert prev["title"] == "Both Tides"
    assert prev["kind"] == "merge"
    assert prev["segment_count"] == 3 and prev["part_count"] == 1 and prev["source_count"] == 3
    assert prev["runtime_seconds"] > 0 and prev["runtime_label"]
    assert len(prev["parts"][0]["items"]) == 3


def test_exported_fanscut_json_validates_against_community_recipe(
        client, took_library):  # noqa: F811
    """A template export (and a timeline's fanscut.json) is a schema-2 community recipe."""
    from fanscut.timeline import recipe as tl_recipe
    from tests.test_community import TIDES

    body = {"title": "Both Tides", "movies": _keys(client)}
    created = client.post("/api/templates/trilogy-merge/create", json=body).json()
    files = client.post("/api/templates/trilogy-merge/preview", json=body).json()["files"]
    doc = json.loads(files["fanscut.json"])
    clean = tl_recipe.validate(doc)
    assert clean["schema"] == 2 and clean["kind"] == "timeline"
    assert clean["title"] == "Both Tides" and clean["parts"]
    # The live timeline exposes the same recipe the repo would publish.
    live = client.get(f"/api/timelines/{created['id']}").json()["doc"]
    assert tl_recipe.validate(live)["title"] == "Both Tides"
    # A published community cut (the TIDES fixture) also validates.
    assert tl_recipe.validate(TIDES)["id"] == "somebody/both-tides"


def test_runtime_label_wording():
    assert templates.runtime_label(26) == "26s"
    assert templates.runtime_label(60) == "1 min"
    assert templates.runtime_label(90) == "1 min 30s"
    assert templates.runtime_label(3661) == "1 hr 1 min"
