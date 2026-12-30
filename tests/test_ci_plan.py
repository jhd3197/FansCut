"""Event routing and promotion evidence. No live GitHub requests or Git checkout needed."""

import importlib.util
import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ci_plan", ROOT / ".github/scripts/ci_plan.py")
plan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plan)
REPO = "jhd3197/FansCut"
HEAD, SHA, TREE = "a" * 40, "b" * 40, "c" * 40
TAG = "refs/tags/v1.2.3"


def workflow(name):
    return yaml.load((ROOT / f".github/workflows/{name}.yml").read_text(encoding="utf-8"),
                     Loader=yaml.BaseLoader)


def test_a_single_pr_caller_owns_application_checks():
    for name in ("backend-ci", "frontend-ci", "docker-ci", "codeql", "docs", "winget"):
        assert "pull_request" not in workflow(name)["on"]
    jobs = workflow("ci")["jobs"]
    assert jobs["gitleaks"]["needs"] == "result"
    assert set(jobs["result"]["needs"]) == {"plan", "backend", "frontend", "docker", "docs",
                                            "scan", "winget"}
    assert workflow("frontend-ci")["jobs"]["check"]["steps"].count(
        {"run": "npm run build", "if": "inputs.browser"}) == 1


def test_only_promote_after_assets_and_image_pass():
    release = workflow("release")
    assert release["on"]["push"]["branches"] == ["dev"]
    jobs = release["jobs"]
    assert jobs["downloads"]["with"]["dry_run"] == "true"
    assert jobs["downloads"]["with"]["publish_ghcr"] == "false"
    assert set(jobs["publish"]["needs"]) == {"image", "downloads"}
    assert set(jobs["promote"]["needs"]) == {"image", "publish"}
    assert jobs["winget"]["needs"] == "promote"


def test_routing_for_quick_and_full_checks():
    docs = plan.selection(["README.md", "CHANGELOG.md"])
    assert docs["docs"] and not any(docs[n] for n in ("full", "docker", "image", "browser"))
    assert plan.selection(["docker-entrypoint.sh"])["docker"]
    assert plan.selection(["ui/src/page.js"])["browser"]
    ui_tests = plan.selection(["ui/e2e/virtual.e2e.js", "ui/src/page.test.jsx"])
    assert ui_tests["browser"] and not ui_tests["image"]
    assert plan.selection(["ui/e2e/virtual.e2e.js", "ui/src/page.jsx"])["image"]
    assert plan.selection(["fanscut/render/plan.py"])["render"]
    assert plan.selection(["new-runtime-input"])["image"]
    assert not plan.selection(["tests/test_ci_plan.py"])["image"]
    promotion = plan.selection([], full=True)
    assert all(promotion[n] for n in ("full", "docker", "browser", "docs", "scan", "workflows"))
    assert not promotion["smoke"] and not promotion["render"]


@pytest.fixture
def release(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    Path("fanscut").mkdir()
    Path("fanscut/__init__.py").write_text('__version__ = "1.2.3"\n')
    Path("CHANGELOG.md").write_text("# Changelog\n\n## 1.2.3\n")
    pr = {"number": 14, "merged_at": "yesterday", "merge_commit_sha": SHA,
          "base": {"repo": {"full_name": REPO}, "ref": "main"},
          "head": {"repo": {"full_name": REPO}, "ref": "dev", "sha": HEAD}}
    run = {"id": 10, "path": ".github/workflows/ci.yml", "head_sha": HEAD,
           "head_repository": {"full_name": REPO}, "conclusion": "success"}
    job = {"name": "Promotion CI", "conclusion": "success",
           "steps": [{"name": f"PR 14 tree {TREE}", "conclusion": "success"}]}
    responses = {
        f"commits/{SHA}": {"commit": {"verification": {"verified": True}},
                           "parents": [{"sha": TREE}, {"sha": HEAD}]},
        "commits/main": {"sha": SHA},
        f"commits/{SHA}/pulls": [pr],
        f"actions/runs?event=pull_request&head_sha={HEAD}&per_page=100": {"workflow_runs": [run]},
        "actions/runs/10/jobs?per_page=100": {"jobs": [job]},
    }
    monkeypatch.setattr(plan, "api", responses.__getitem__)
    return pr, run, job, responses


def test_same_tree_is_reused_only_at_the_right_level(release):
    pr, _, job, _ = release
    assert plan.push_plan(REPO, SHA, TAG, TREE) == {"stable": True, "reuse": True}
    assert not plan.push_plan(REPO, SHA, TAG, "d" * 40)["reuse"]
    job["name"] = "Quick CI"
    assert not plan.push_plan(REPO, SHA, TAG, TREE)["reuse"]
    pr["base"]["ref"] = "dev"
    pr["head"]["ref"] = "feature"
    assert plan.push_plan(REPO, SHA, "refs/heads/dev", TREE) == {"stable": False, "reuse": True}


@pytest.mark.parametrize("invalid", ["run", "job", "step", "workflow", "pr", "fork", "missing"])
def test_incomplete_evidence_never_skips_checks(release, invalid):
    pr, run, job, _ = release
    if invalid == "run":
        run["conclusion"] = "cancelled"
    elif invalid == "job":
        job["conclusion"] = "skipped"
    elif invalid == "step":
        job["steps"][0]["conclusion"] = "failure"
    elif invalid == "workflow":
        run["path"] = ".github/workflows/other.yml"
    elif invalid == "pr":
        pr["number"] = 15
    elif invalid == "fork":
        run["head_repository"]["full_name"] = "other/FansCut"
    else:
        job["steps"] = []
    assert not plan.push_plan(REPO, SHA, TAG, TREE)["reuse"]


@pytest.mark.parametrize("invalid", ["unverified", "main", "merge", "squash", "fork", "branch", "changelog"])
def test_bad_release_is_rejected_before_building(release, invalid):
    pr, _, _, responses = release
    if invalid == "unverified":
        responses[f"commits/{SHA}"]["commit"]["verification"]["verified"] = False
    elif invalid == "main":
        responses["commits/main"]["sha"] = HEAD
    elif invalid == "merge":
        pr["merge_commit_sha"] = HEAD
    elif invalid == "squash":
        responses[f"commits/{SHA}"]["parents"].pop()
    elif invalid == "fork":
        pr["head"]["repo"]["full_name"] = "other/FansCut"
    elif invalid == "branch":
        pr["head"]["ref"] = "patch"
    else:
        Path("CHANGELOG.md").write_text("## Unreleased\n")
    with pytest.raises(ValueError):
        plan.push_plan(REPO, SHA, TAG, TREE)


def test_failed_actions_lookup_falls_back_to_full_checks(release, monkeypatch):
    monkeypatch.setattr(plan, "tested", Mock(side_effect=subprocess.TimeoutExpired("gh", 60)))
    assert plan.push_plan(REPO, SHA, TAG, TREE) == {"stable": True, "reuse": False}


def test_fork_branch_named_dev_gets_normal_checks_and_cannot_promote(release, monkeypatch):
    pr = release[0]
    pr["head"]["repo"]["full_name"] = "other/FansCut"
    monkeypatch.setenv("GITHUB_EVENT_PATH", "event.json")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("GITHUB_OUTPUT", "output")
    monkeypatch.setenv("GITHUB_REF", "refs/pull/14/merge")
    monkeypatch.setattr(plan, "git", Mock(side_effect=[TREE, TREE, "ui/src/page.js\0"]))
    Path("event.json").write_text(json.dumps({"pull_request": pr}))
    with pytest.raises(ValueError, match="dev branch"):
        plan.main()
    pr["base"]["ref"] = "dev"
    Path("event.json").write_text(json.dumps({"pull_request": pr}))
    plan.main()
    assert "full=false" in Path("output").read_text()
    assert "browser=true" in Path("output").read_text()


@pytest.mark.parametrize(("conclusion", "finished", "reuse"), [
    (None, "11:59", False), ("failure", "11:59", False),
    ("success", "12:01", False), ("success", "11:59", True),
])
def test_docs_push_catches_up_if_prior_image_was_pending_or_failed(
    tmp_path, monkeypatch, conclusion, finished, reuse
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_EVENT_PATH", "event.json")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_OUTPUT", "output")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/dev")
    monkeypatch.setenv("GITHUB_SHA", SHA)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("PREFLIGHT", "true")
    Path("event.json").write_text(json.dumps({
        "before": HEAD, "head_commit": {"timestamp": "2026-01-01T12:00:00Z"},
    }))
    run = {"path": ".github/workflows/release.yml", "head_branch": "dev",
           "updated_at": f"2026-01-01T{finished}:00Z", "conclusion": conclusion}
    monkeypatch.setattr(plan, "git", Mock(side_effect=[TREE, SHA, HEAD, "README.md\0"]))
    monkeypatch.setattr(plan, "push_plan", lambda *_: {"reuse": True, "stable": False})
    monkeypatch.setattr(plan, "api", lambda _: {"workflow_runs": [run]})
    plan.main()
    results = Path("output").read_text()
    assert f"reuse={str(reuse).lower()}" in results
    assert f"image={str(not reuse).lower()}" in results
