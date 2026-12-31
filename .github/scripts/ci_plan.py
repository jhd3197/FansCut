"""Select checks and reuse only a successful PR run that tested this exact Git tree."""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).rstrip("\n")


def api(path: str):
    repo = os.environ["GITHUB_REPOSITORY"]
    return json.loads(subprocess.check_output(["gh", "api", f"repos/{repo}/{path}"], timeout=60))


def selection(files: list[str], full: bool = False) -> dict[str, bool]:
    # Only skip the dev image for known non-runtime files. README supplies package
    # metadata but a prose-only edit need not publish a new application.
    docs = ("docs/", "README.md", "CONTRIBUTING.md", "mkdocs.yml", ".lychee.toml")
    maintenance = (*docs, "CHANGELOG.md", "AGENTS.md", "SECURITY.md", "tests/", "ui/e2e/",
                   "ui/playwright.config.js",
                   "community/", ".github/", "dev.sh", "dev.ps1", "scripts/")
    docker = ("Dockerfile", ".dockerignore", "docker-entrypoint.sh", "requirements.",
              "pyproject.toml", ".github/workflows/docker-ci.yml", ".github/scripts/ci_images.py")
    image = any(f.startswith(docker) or (
        not f.startswith(maintenance) and
        not (f.startswith("ui/src/") and f.endswith((".test.js", ".test.jsx")))
    ) for f in files)
    render = ("fanscut/render/", "fanscut/timeline/render", "tests/test_render_ffmpeg.py")
    browser = ("ui/", "fanscut/routes/", "fanscut/server.py", "fanscut/core.py",
               ".github/workflows/frontend-ci.yml")
    return {
        "full": full,
        "image": image,
        "smoke": image and not full,
        "render": not full and any(f.startswith(render) for f in files),
        "browser": full or any(f.startswith(browser) for f in files),
        "docker": full or any(f.startswith(docker) for f in files),
        "docs": full or any(f.startswith((*docs, ".github/workflows/docs.yml")) for f in files),
        "scan": full or any(f.startswith(("fanscut/", "ui/", "community/", ".github/"))
                            for f in files),
        "workflows": full or any(f.startswith(".github/workflows/") for f in files),
    }


def version() -> str:
    source = Path("fanscut/__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__ = "(\d+\.\d+\.\d+)"$', source, re.M)
    if not match:
        raise ValueError("Set __version__ to a final X.Y.Z before promotion")
    value = match[1]
    headings = re.findall(r"^## (.+)$", Path("CHANGELOG.md").read_text(encoding="utf-8"), re.M)
    if not headings or headings[0] != value:
        raise ValueError(f"Start the changelog with ## {value} before promotion")
    return value


def tested(pr: dict, tree: str, full: bool) -> bool:
    # After a PR closes GitHub may omit pull_requests from a run. Use the PR
    # number and actual checkout tree recorded in the successful gate instead.
    head = pr["head"]["sha"]
    gate = "Promotion CI" if full else "Quick CI"
    receipt = f"PR {pr['number']} tree {tree}"
    runs = api(f"actions/runs?event=pull_request&head_sha={head}&per_page=100")
    repo = os.environ["GITHUB_REPOSITORY"]
    for run in runs["workflow_runs"]:
        if (run["path"] != ".github/workflows/ci.yml" or run["head_sha"] != head
                or (run["head_repository"] or {}).get("full_name") != repo):
            continue
        if run["conclusion"] != "success":
            return False
        jobs = api(f"actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
        for job in jobs:
            if job["name"] == gate:
                return job["conclusion"] == "success" and any(
                    s["name"] == receipt and s["conclusion"] == "success" for s in job["steps"]
                )
    return False


def push_plan(repo: str, sha: str, ref: str, tree: str) -> dict[str, bool]:
    stable = ref.startswith("refs/tags/")
    if repo != "jhd3197/FansCut" or (not stable and ref != "refs/heads/dev"):
        raise ValueError("Unexpected publishing repository or branch")
    if stable:
        if ref != f"refs/tags/v{version()}":
            raise ValueError("Tag does not match the final FansCut version")
        commit = api(f"commits/{sha}")
        if not commit["commit"]["verification"]["verified"]:
            raise ValueError("GitHub did not verify the release commit")
        if api("commits/main")["sha"] != sha:
            raise ValueError("Tag must point to the current main merge commit")
    base = "main" if stable else "dev"
    prs = api(f"commits/{sha}/pulls")
    pr = next((p for p in prs if p["merged_at"] and p["merge_commit_sha"] == sha
               and p["base"]["ref"] == base and p["base"]["repo"]["full_name"] == repo
               and (p["head"]["repo"] or {}).get("full_name") == repo
               and (not stable or p["head"]["ref"] == "dev")), None)
    if stable and not pr:
        raise ValueError("Release requires the exact merged dev → main PR commit")
    if stable:
        parents = commit["parents"]
        if len(parents) != 2 or parents[1]["sha"] != pr["head"]["sha"]:
            raise ValueError("Release must be a regular merge of the tested dev head")
    try:
        reuse = bool(pr and tested(pr, tree, stable))
    except subprocess.SubprocessError:
        # Reading a prior run is an optimization. Never skip tests on API errors.
        reuse = False
    print("Reusing successful PR checks for this tree." if reuse else
          "No matching PR result. Running checks before publishing.")
    return {"reuse": reuse, "stable": stable}


def previous_push_passed(sha: str, merged_at: str) -> bool:
    # A docs change can overtake a pending dev build. In that case the older
    # build refuses to move :dev, so this push must supply a fresh image.
    runs = api(f"actions/runs?event=push&head_sha={sha}")["workflow_runs"]
    # If it finished after this merge, the old promotion may have exited
    # successfully without moving any aliases because it was already stale.
    return any(run["path"] == ".github/workflows/release.yml" and run["head_branch"] == "dev"
               and run["conclusion"] == "success"
               and datetime.fromisoformat(run["updated_at"]) < datetime.fromisoformat(merged_at)
               for run in runs)


def main() -> None:
    env = os.environ
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    tree = git("rev-parse", "HEAD^{tree}")
    ref = env["GITHUB_REF"]
    full = env.get("INPUT_FULL") == "true"
    files = []
    outputs = {}
    if env["GITHUB_EVENT_NAME"] == "pull_request":
        pr = event["pull_request"]
        full = pr["base"]["ref"] == "main"
        if full:
            if (pr["head"]["ref"] != "dev" or
                    (pr["head"]["repo"] or {}).get("full_name") != env["GITHUB_REPOSITORY"]):
                raise ValueError("Only this repository's dev branch may promote to main")
            version()
        files = git("diff", "--name-only", "--no-renames", "-z", "HEAD^1", "HEAD").split("\0")
    elif env["GITHUB_EVENT_NAME"] == "push":
        full = ref.startswith("refs/tags/")
        # A fallback push run cannot assume the last PR covers every change
        # since the last dev image. Include browser and render smoke tests.
        files = ["fanscut/render/", "ui/", "Dockerfile", "docs/", ".github/workflows/"]
        if env.get("PREFLIGHT") == "true":
            sha = git("rev-parse", "HEAD")
            if sha != env["GITHUB_SHA"]:
                raise ValueError("Checkout differs from the push")
            outputs = push_plan(env["GITHUB_REPOSITORY"], sha, ref, tree)
            if not full:
                # A multi-commit update might include untested changes before
                # the final PR. A normal merge has the old tip as first parent.
                if event["before"] == git("rev-parse", "HEAD^1"):
                    files = git("diff", "--name-only", "--no-renames", "-z",
                                "HEAD^1", "HEAD").split("\0")
                else:
                    outputs["reuse"] = False
    outputs.update(selection([f for f in files if f], full))
    if env["GITHUB_EVENT_NAME"] == "push":
        # Release already smoke-tests the multi-platform candidate by digest.
        outputs["docker"] = False
    # Check changes to the installer workflow against the latest public
    # installer once, on the feature PR. The tag tests the new installer.
    outputs["winget"] = env["GITHUB_EVENT_NAME"] == "pull_request" and not full and bool(
        {".github/workflows/winget.yml", ".github/workflows/release.yml",
         ".github/scripts/New-WinGetManifest.ps1"}.intersection(files)
    )
    if ("reuse" in outputs and not full and not outputs["image"]
            and not previous_push_passed(event["before"], event["head_commit"]["timestamp"])):
        outputs.update(image=True, reuse=False)
    with Path(env["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as out:
        print(f"tree={tree}", file=out)
        for name, value in outputs.items():
            print(f"{name}={str(value).lower()}", file=out)


if __name__ == "__main__":
    main()
