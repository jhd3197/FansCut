"""Exercise Docker publication offline. A build must never update a moving tag."""

import importlib.util
import subprocess
from pathlib import Path
from unittest.mock import Mock, call

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/ci_images.py"
spec = importlib.util.spec_from_file_location("ci_images", SCRIPT)
images = importlib.util.module_from_spec(spec)
spec.loader.exec_module(images)
SHA, DIGEST = "a" * 40, "sha256:" + "b" * 64
GHCR, HUB = "ghcr.io/jhd3197/fanscut", "docker.io/studio/fanscut"


@pytest.fixture
def registry(monkeypatch):
    for name, value in {
        "GITHUB_REPOSITORY": "jhd3197/FansCut", "GITHUB_EVENT_NAME": "push",
        "GITHUB_REF": "refs/tags/v1.3.7", "GITHUB_ACTOR": "builder", "GITHUB_SHA": SHA,
        "GITHUB_RUN_NUMBER": "42", "GH_TOKEN": "test-token",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("DOCKERHUB_TOKEN", raising=False)
    monkeypatch.delenv("DOCKERHUB_USERNAME", raising=False)
    docker, gh = Mock(), Mock()
    monkeypatch.setattr(images.subprocess, "run", docker)
    monkeypatch.setattr(images, "github", gh)
    return docker, gh


def test_check_is_local_and_never_logs_in(registry, monkeypatch):
    docker, gh = registry
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    assert images.prepare("check", "1.3.7.dev0") == "type=docker,name=fanscut:ci"
    docker.assert_not_called()
    gh.assert_not_called()


@pytest.mark.parametrize(("key", "value"), [
    ("GITHUB_REPOSITORY", "studio/FansCut"), ("GITHUB_EVENT_NAME", "workflow_dispatch"),
    ("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_REF", "refs/tags/v1.3.6"),
])
def test_untrusted_or_wrong_ref_cannot_stage_or_promote(registry, monkeypatch, key, value):
    docker, gh = registry
    monkeypatch.setenv(key, value)
    for mode in ("dev", "stable", "typo"):
        with pytest.raises(ValueError):
            images.prepare(mode, "1.3.7")
        with pytest.raises(ValueError):
            images.promote(mode, "1.3.7", DIGEST)
    docker.assert_not_called()
    gh.assert_not_called()


def test_stage_untagged_in_both_registries(registry, monkeypatch):
    docker, gh = registry
    monkeypatch.setenv("DOCKERHUB_USERNAME", "Studio")
    monkeypatch.setenv("DOCKERHUB_TOKEN", "hub-token")
    assert images.prepare("stable", "1.3.7") == (
        f'type=image,"name={GHCR},{HUB}",push-by-digest=true,name-canonical=true,push=true')
    assert [c.kwargs["input"] for c in docker.call_args_list] == ["test-token", "hub-token"]
    assert all(c.args[0][:2] == ["docker", "login"] for c in docker.call_args_list)
    gh.assert_not_called()


def promotion(image, tags):
    options = [arg for tag in tags for arg in ("--tag", f"{image}:{tag}")]
    return call(["docker", "buildx", "imagetools", "create", *options, f"{image}@{DIGEST}"],
                check=True)


@pytest.mark.parametrize("version", ["1.3.7", "1.3.8.dev0"])
def test_dev_only_updates_current_push(registry, monkeypatch, version):
    docker, gh = registry
    monkeypatch.setenv("GITHUB_REF", "refs/heads/dev")
    gh.side_effect = ["c" * 40, SHA]
    images.promote("dev", version, DIGEST)
    assert docker.call_count == 1  # login only
    images.promote("dev", version, DIGEST)
    assert gh.call_args_list == [call("git/ref/heads/dev", ".object.sha")] * 2
    assert docker.call_args_list[2:] == [promotion(GHCR, ["1.3.8.dev42", f"sha-{SHA}", "dev"])]


@pytest.mark.parametrize("answers", [["v1.3.8"], ["v1.3.7", "c" * 40]])
def test_stale_or_moved_stable_release_cannot_promote(registry, answers):
    docker, gh = registry
    gh.side_effect = answers
    with pytest.raises(ValueError, match="current published release"):
        images.promote("stable", "1.3.7", DIGEST)
    assert docker.call_count == 1
    assert docker.call_args.args[0][1] == "login"


def test_missing_digest_cannot_publish(registry):
    docker, gh = registry
    with pytest.raises(ValueError, match="digest"):
        images.promote("stable", "1.3.7", "")
    docker.assert_not_called()
    gh.assert_not_called()


def test_retry_retags_same_verified_index_in_both_registries(registry, monkeypatch):
    docker, gh = registry
    monkeypatch.setenv("DOCKERHUB_USERNAME", "Studio")
    monkeypatch.setenv("DOCKERHUB_TOKEN", "hub-token")
    gh.side_effect = ["v1.3.7", SHA] * 2
    docker.side_effect = [None, None, None, subprocess.CalledProcessError(1, "docker")]
    with pytest.raises(subprocess.CalledProcessError):
        images.promote("stable", "1.3.7", DIGEST)
    docker.side_effect = None
    images.promote("stable", "1.3.7", DIGEST)
    tags = ["1.3.7", f"sha-{SHA}", "1.3", "latest"]
    assert gh.call_args_list == [call("releases/latest", ".tag_name"),
                                 call("commits/v1.3.7", ".sha")] * 2
    assert docker.call_args_list[2:4] == docker.call_args_list[6:] == [
        promotion(GHCR, tags), promotion(HUB, tags)]
