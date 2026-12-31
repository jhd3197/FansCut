"""Stage an untagged Docker index and promote that exact digest after checks pass.

Run 'prepare MODE' before building. Run 'promote MODE sha256:...' in a fresh job
with Docker Buildx, GH_TOKEN and optional DOCKERHUB_USERNAME/DOCKERHUB_TOKEN.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

REPO = "jhd3197/FansCut"
IMAGE = f"ghcr.io/{REPO.lower()}"


def require_push(mode: str, version: str) -> None:
    if mode == "stable" and re.fullmatch(r"\d+\.\d+\.\d+", version):
        ref = f"refs/tags/v{version}"
    elif mode == "dev":
        ref = "refs/heads/dev"
    else:
        raise ValueError(f"Invalid mode or version: {mode} {version}")
    if (os.environ["GITHUB_REPOSITORY"] != REPO or os.environ["GITHUB_EVENT_NAME"] != "push"
            or os.environ["GITHUB_REF"] != ref):
        raise ValueError(f"Expected a push to {REPO} {ref}")


def dev_tag(version: str, run_number: str) -> str:
    # Match Marcarr's numbering when dev still has the previous final version.
    match = re.fullmatch(r"(\d+\.\d+)\.(\d+)(\.(?:dev|post)\d+)?", version)
    if not match:
        raise ValueError(f"Invalid dev version: {version}")
    minor, patch, suffix = match.groups()
    return f"{minor}.{int(patch) + (0 if suffix else 1)}.dev{run_number}"


def login() -> list[str]:
    images = [IMAGE]
    subprocess.run(["docker", "login", "ghcr.io", "-u", os.environ["GITHUB_ACTOR"],
                    "--password-stdin"], input=os.environ["GH_TOKEN"], text=True, check=True)
    user = os.getenv("DOCKERHUB_USERNAME")
    token = os.getenv("DOCKERHUB_TOKEN")
    if user and token:
        subprocess.run(["docker", "login", "-u", user, "--password-stdin"],
                       input=token, text=True, check=True)
        images.append(f"docker.io/{user.lower()}/fanscut")
    return images


def prepare(mode: str, version: str) -> str:
    if mode == "check":
        return "type=docker,name=fanscut:ci"
    require_push(mode, version)
    images = ",".join(login())
    return f'type=image,"name={images}",push-by-digest=true,name-canonical=true,push=true'


def github(endpoint: str, field: str) -> str:
    return subprocess.check_output(
        ["gh", "api", f"repos/{REPO}/{endpoint}", "--jq", field], text=True, timeout=60
    ).strip()


def promote(mode: str, version: str, digest: str) -> None:
    require_push(mode, version)
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Expected the tested image digest")
    sha = os.environ["GITHUB_SHA"]
    images = login()
    if mode == "dev":
        if github("git/ref/heads/dev", ".object.sha") != sha:
            print("A newer commit is on dev. Leaving all tags unchanged.")
            return
        tags = [dev_tag(version, os.environ["GITHUB_RUN_NUMBER"]), f"sha-{sha}", "dev"]
    else:
        tag = f"v{version}"
        if (github("releases/latest", ".tag_name") != tag
                or github(f"commits/{tag}", ".sha") != sha):
            raise ValueError(f"{tag} on {sha} is not the current published release")
        tags = [version, f"sha-{sha}", version.rsplit(".", 1)[0], "latest"]
    for image in images:
        # A single source index preserves all platforms and attestations unchanged.
        args = [arg for tag in tags for arg in ("--tag", f"{image}:{tag}")]
        subprocess.run(["docker", "buildx", "imagetools", "create", *args, f"{image}@{digest}"],
                       check=True)


if __name__ == "__main__":
    source = Path("fanscut/__init__.py").read_text(encoding="utf-8")
    match = re.search(r"""^__version__\s*=\s*['"]([\d.a-z]+)['"]""", source, re.MULTILINE)
    if not match:
        sys.exit("Missing FansCut version")
    version = match[1]
    if sys.argv[1] == "prepare":
        exporter = prepare(sys.argv[2], version)
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as out:
            print(f"export={exporter}\nversion={version}", file=out)
    elif sys.argv[1] == "promote":
        promote(sys.argv[2], version, sys.argv[3])
    else:
        sys.exit("Expected prepare MODE or promote MODE DIGEST")
