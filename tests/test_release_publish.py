"""Offline contract for the final GitHub release step, including interrupted writes."""

import hashlib
import importlib.util
import json
import subprocess
from pathlib import Path
from unittest.mock import Mock, call

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/publish_release.py"
spec = importlib.util.spec_from_file_location("publish_release", SCRIPT)
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)
REPO, TAG, SHA = "studio/harbor", "v1.9.3", "a" * 40
ROOT = f"repos/{REPO}/releases"


@pytest.fixture
def gh(monkeypatch):
    client = Mock()
    monkeypatch.setattr(publisher, "gh", client)
    monkeypatch.setattr(publisher.time, "sleep", lambda _: None)
    return client


@pytest.fixture
def assets(tmp_path):
    suffixes = ["win-x64.zip", "win-x64-installer.exe"]
    for arch in ("x64", "arm64"):
        suffixes.extend([f"linux-{arch}.tar.gz", f"linux-musl-{arch}.tar.gz",
                         f"osx-{arch}.tar.gz", f"osx-{arch}-app.zip"])
    lines = []
    for suffix in suffixes:
        name = f"FansCut.main.1.9.3.{suffix}"
        data = name.encode()
        (tmp_path / name).write_bytes(data)
        line = f"{hashlib.sha256(data).hexdigest()}  {name}\n"
        (tmp_path / (name + ".sha256")).write_text(line)
        lines.append(line)
    (tmp_path / "SHA256SUMS").write_text("".join(lines))
    return [{"name": p.name, "state": "uploaded", "size": p.stat().st_size,
             "digest": "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()}
            for p in sorted(tmp_path.iterdir())]


def snapshot(assets=None, *, draft=True, previous="v1.9.2"):
    releases = [] if assets is None else [
        {"id": 8, "draft": draft, "prerelease": False, "tag_name": TAG, "assets": assets}]
    older = {"tag_name": previous, "draft": False, "prerelease": False}
    return [json.dumps([releases, [older]]), SHA]


@pytest.mark.parametrize("problem", ["extra", "empty", "missing", "sidecar", "tampered", "duplicate"])
def test_invalid_package_never_contacts_github(tmp_path, assets, gh, problem):
    binary = tmp_path / assets[0]["name"]
    if problem == "extra":
        (tmp_path / "unexpected").write_text("extra")
    elif problem == "empty":
        binary.write_bytes(b"")
    elif problem == "missing":
        binary.unlink()
    elif problem == "sidecar":
        (tmp_path / (binary.name + ".sha256")).write_text("wrong")
    elif problem == "tampered":
        binary.write_bytes(b"different")
    else:
        sums = tmp_path / "SHA256SUMS"
        sums.write_bytes(sums.read_bytes() * 2)
    with pytest.raises(ValueError):
        publisher.publish(tmp_path, REPO, TAG, SHA)
    gh.assert_not_called()


def test_retry_resumes_draft_and_verifies_every_file_before_publishing(tmp_path, assets, gh):
    placeholder = {**assets[1], "state": "starter", "size": 0, "id": 77}
    gh.side_effect = [
        *snapshot(), "draft", *snapshot([]), subprocess.TimeoutExpired("gh", 30),
        *snapshot([assets[0], placeholder]), "removed", "uploaded", *snapshot(assets), "live",
    ]
    publisher.publish(tmp_path, REPO, TAG, SHA)
    calls = gh.call_args_list
    assert calls[2] == call("release", "create", TAG, "--repo", REPO, "--draft", "--verify-tag",
                            "--target", SHA, "--title", "FansCut 1.9.3", "--generate-notes",
                            "--notes-start-tag", "v1.9.2")
    assert calls[8] == call("api", f"{ROOT}/assets/77", "-X", "DELETE")
    for index, pending in [(5, assets), (9, assets[1:])]:
        assert calls[index] == call("release", "upload", TAG, "--repo", REPO,
                                    *(str(tmp_path / a["name"]) for a in pending))
    assert calls[-1] == call("api", f"{ROOT}/8", "-X", "PATCH", "-F", "draft=false",
                             "-f", "make_latest=true")


def test_lost_publish_response_is_safe_to_retry(tmp_path, assets, gh):
    gh.side_effect = [*snapshot(assets), *snapshot(assets), subprocess.TimeoutExpired("gh", 30),
                      *snapshot(assets, draft=False)]
    publisher.publish(tmp_path, REPO, TAG, SHA)
    assert sum("PATCH" in c.args for c in gh.call_args_list) == 1
    assert all(c.args[0] == "api" for c in gh.call_args_list)


@pytest.mark.parametrize("create", ["draft", subprocess.TimeoutExpired("gh", 30)])
def test_delayed_draft_and_assets_only_repeat_reads(tmp_path, assets, gh, create):
    gh.side_effect = [
        *snapshot(), create, *snapshot(), *snapshot(), *snapshot([]), "uploaded",
        *snapshot([]), subprocess.TimeoutExpired("gh", 30),
        *snapshot(assets[:-1]), *snapshot(assets), "live",
    ]
    publisher.publish(tmp_path, REPO, TAG, SHA)
    assert [c.args[1] for c in gh.call_args_list if c.args[0] == "release"] == ["create", "upload"]
    assert sum("PATCH" in c.args for c in gh.call_args_list) == 1
    assert "PATCH" in gh.call_args_list[-1].args


@pytest.mark.parametrize("draft_visible", [False, True])
def test_stale_reads_time_out_without_duplicate_writes(tmp_path, assets, gh, draft_visible):
    first = [*snapshot([]), "uploaded"] if draft_visible else [*snapshot(), "draft"]
    stale = snapshot(assets[:-1]) if draft_visible else snapshot()
    gh.side_effect = first + stale * 6
    with pytest.raises(RuntimeError, match="did not confirm"):
        publisher.publish(tmp_path, REPO, TAG, SHA)
    assert sum(c.args[0] == "release" for c in gh.call_args_list) == 1
    assert not any("PATCH" in c.args for c in gh.call_args_list)


def test_replaced_draft_is_not_published(tmp_path, assets, gh):
    listing, sha = snapshot(assets)
    changed = json.loads(listing)
    changed[0][0]["id"] = 9
    gh.side_effect = [*snapshot([]), "uploaded", json.dumps(changed), sha]
    with pytest.raises(ValueError, match="changed during upload"):
        publisher.publish(tmp_path, REPO, TAG, SHA)
    assert not any("PATCH" in c.args for c in gh.call_args_list)


@pytest.mark.parametrize("bad", [{"digest": "sha256:wrong"}, {"size": 1}, {"state": "starter"}])
@pytest.mark.parametrize("published", [False, True])
def test_bad_remote_file_is_never_published_or_overwritten(tmp_path, assets, gh, bad, published):
    damaged = snapshot([{**assets[0], **bad}, *assets[1:]], draft=not published)
    gh.side_effect = damaged if published else [*snapshot([]), "uploaded", *damaged]
    with pytest.raises(ValueError, match="failed verification"):
        publisher.publish(tmp_path, REPO, TAG, SHA)
    assert gh.call_count == (2 if published else 5)


def test_stale_while_uploading_stays_a_draft(tmp_path, assets, gh):
    gh.side_effect = [*snapshot([]), "uploaded", *snapshot(assets, previous="v1.10.0")]
    with pytest.raises(ValueError, match="newer release"):
        publisher.publish(tmp_path, REPO, TAG, SHA)


def test_tag_moved_after_build(tmp_path, assets, gh):
    gh.side_effect = [snapshot()[0], "b" * 40]
    with pytest.raises(ValueError, match="no longer points"):
        publisher.publish(tmp_path, REPO, TAG, SHA)


def test_transient_errors_have_a_retry_limit(tmp_path, assets, gh):
    gh.side_effect = subprocess.CalledProcessError(1, "gh")
    with pytest.raises(subprocess.CalledProcessError):
        publisher.publish(tmp_path, REPO, TAG, SHA)
    assert gh.call_count == 3


def test_preserve_generated_notes_and_credit_each_author_once():
    notes = "Add cuts by @harbor in #1\nFix joins by @harbor in #2"
    assert publisher.contributor_notes(notes) == [
        "-f", f"body={notes}\n\n## Contributors\n\n@harbor"]
    assert publisher.contributor_notes(notes + "\n## Contributors\n@harbor") == []
