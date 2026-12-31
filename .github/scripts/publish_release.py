"""Publish a complete Marcarr standalone-all artifact. Safe to retry a failed upload."""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

TAG = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
DOWNLOADS = (
    "linux-x64.tar.gz", "linux-arm64.tar.gz", "linux-musl-x64.tar.gz", "linux-musl-arm64.tar.gz",
    "osx-x64.tar.gz", "osx-arm64.tar.gz", "osx-x64-app.zip", "osx-arm64-app.zip",
    "win-x64.zip", "win-x64-installer.exe",
)


def validate(folder: Path, tag: str) -> dict[str, tuple[int, str]]:
    if not TAG.fullmatch(tag):
        raise ValueError(f"Expected a final version tag, got {tag!r}")
    downloads = {f"FansCut.main.{tag[1:]}.{suffix}" for suffix in DOWNLOADS}
    expected = downloads | {name + ".sha256" for name in downloads} | {"SHA256SUMS"}
    difference = expected ^ {p.name for p in folder.iterdir()}
    if difference:
        raise ValueError(f"Missing or unexpected release files {sorted(difference)}")
    files = {}
    for name in sorted(expected):
        path = folder / name
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise ValueError(f"Expected a nonempty regular file for {name}")
        with path.open("rb") as binary:
            files[name] = path.stat().st_size, hashlib.file_digest(binary, "sha256").hexdigest()
    lines = []
    for name in downloads:
        line = f"{files[name][1]}  {name}"
        if (folder / (name + ".sha256")).read_text("ascii").splitlines() != [line]:
            raise ValueError(f"Incorrect checksum for {name}")
        lines.append(line)
    if sorted((folder / "SHA256SUMS").read_text("ascii").splitlines()) != sorted(lines):
        raise ValueError("SHA256SUMS does not match all ten downloads")
    return files


def gh(*args: str) -> str:
    return subprocess.check_output(["gh", *args], encoding="utf-8", timeout=900).strip()


def version(tag: str) -> tuple[int, ...]:
    return tuple(map(int, tag[1:].split(".")))


def contributor_notes(notes: str) -> list[str]:
    """Retain Marcarr's contributor credit when GitHub omits that section."""
    if re.search(r"^## Contributors", notes, re.M):
        return []
    authors = dict.fromkeys(re.findall(r"by (@[A-Za-z0-9_-]+) in ", notes))
    if not authors:
        return []
    return ["-f", "body=" + notes.rstrip() + "\n\n## Contributors\n\n" + ", ".join(authors)]


def current(repo: str, tag: str, sha: str) -> tuple[dict | None, str | None]:
    # The list endpoint includes drafts with a write token. The tag endpoint omits them.
    pages = json.loads(gh("api", f"repos/{repo}/releases?per_page=100", "--paginate", "--slurp"))
    releases = [release for page in pages for release in page]
    latest = max((r["tag_name"] for r in releases if not r["draft"] and not r["prerelease"]
                  and TAG.fullmatch(r["tag_name"])), key=version, default=None)
    if latest and version(latest) > version(tag):
        raise ValueError(f"Refusing to replace newer release {latest} with {tag}")
    if gh("api", f"repos/{repo}/commits/{tag}", "--jq", ".sha") != sha:
        raise ValueError(f"{tag} no longer points to {sha}")
    matches = [r for r in releases if r["tag_name"] == tag]
    if len(matches) > 1 or (matches and matches[0]["prerelease"]):
        raise ValueError(f"Conflicting releases for {tag}")
    return next(iter(matches), None), latest


def missing(release: dict, files: dict) -> list[str]:
    uploaded = set()
    for asset in release["assets"]:
        name = asset["name"]
        if name not in files or name in uploaded:
            raise ValueError(f"Unexpected remote asset {name}")
        size, digest = files[name]
        if (asset["state"] != "uploaded" or asset["size"] != size
                or asset.get("digest") != f"sha256:{digest}"):
            raise ValueError(f"Remote asset failed verification for {name}")
        uploaded.add(name)
    return sorted(files.keys() - uploaded)


def read_back(repo: str, tag: str, sha: str, *, release_id: int | None = None,
              files: dict | None = None) -> dict:
    """GitHub's release list can lag a successful create or upload by a few seconds."""
    last_error = None
    for delay in (0, 2, 4, 8, 16, 30):
        if delay:
            print(f"Waiting {delay}s for GitHub to show the changes to {tag}")
            time.sleep(delay)
        # Once a write succeeds, retry only reads, even if the CLI loses a response.
        try:
            release, _ = current(repo, tag, sha)
        except subprocess.SubprocessError as exc:
            last_error = exc
            continue
        last_error = None
        if release is None:
            continue
        if release_id is not None and release["id"] != release_id:
            raise ValueError(f"Release changed during upload for {tag}")
        if files is None or not missing(release, files):
            return release
    what = "uploads" if files is not None else "draft"
    raise RuntimeError(f"GitHub did not confirm the {what} for {tag}") from last_error


def publish(folder: Path, repo: str, tag: str, sha: str) -> None:
    files = validate(folder, tag)
    create_attempted = False
    # After a timeout, read back the server state before repeating any mutation.
    for attempt in range(3):
        try:
            release, previous = current(repo, tag, sha)
            if release is None and not create_attempted:
                start = ["--notes-start-tag", previous] if previous else []
                create_attempted = True
                gh("release", "create", tag, "--repo", repo, "--draft", "--verify-tag",
                   "--target", sha, "--title", f"FansCut {tag[1:]}", "--generate-notes", *start)
            if release is None:
                release = read_back(repo, tag, sha)
            if not release["draft"]:
                if missing(release, files):
                    raise ValueError(f"Published release {tag} is incomplete")
                print(f"{tag} already published and verified")
                return
            # An interrupted transfer can leave an empty placeholder in a draft.
            for asset in release["assets"].copy():
                if asset["state"] == "starter" and asset["size"] == 0 and asset["name"] in files:
                    gh("api", f"repos/{repo}/releases/assets/{asset['id']}", "-X", "DELETE")
                    release["assets"].remove(asset)
            pending = missing(release, files)
            if pending:
                gh("release", "upload", tag, "--repo", repo, *(str(folder / n) for n in pending))
            final = read_back(repo, tag, sha, release_id=release["id"], files=files)
            if final["draft"]:
                gh("api", f"repos/{repo}/releases/{final['id']}", "-X", "PATCH",
                   "-F", "draft=false", "-f", "make_latest=true",
                   *contributor_notes(final.get("body") or ""))
            print(f"Published {tag} with {len(files)} verified files")
            return
        except subprocess.SubprocessError:
            if attempt == 2:
                raise
            time.sleep(2 ** (attempt + 1))


if __name__ == "__main__":
    publish(Path(sys.argv[1]), os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_REF_NAME"],
            os.environ["GITHUB_SHA"])
