# Releasing FansCut

Feature PRs target `dev`. Use a regular merge for the promotion from this
repository's `dev` to `main`. Only a final version tag on that merge publishes
a stable release. Never force-push, move a version tag or create a release by hand.

## What runs when

| Event | Checks and outputs |
| --- | --- |
| PR into dev | Quick CI runs Ruff, mypy, Python 3.11 without the FFmpeg group, UI lint, types, Vitest and the Node worker tests. Application changes add two short render tests. Render changes get the render module tests instead. UI and server changes add Playwright against a single UI build. Other checks cover relevant Docker, workflow, docs and CodeQL changes. |
| Push to dev | Reuse the successful PR result for the same tree, otherwise run quick checks here. For image changes, publish a tested multi-platform dev image. Skip a new image for docs or tests alone if the preceding push already succeeded. |
| PR from dev to main | Promotion CI runs on the proposed merge. It checks the final version and changelog, Python 3.11, 3.12 and 3.13 with FFmpeg and 85% coverage on each, UI and worker tests, Chromium, Docker startup, docs, links, actionlint and CodeQL. |
| Merge to main | No new build. Tag the merge when ready. |
| Push of vX.Y.Z | Verify the promotion and reuse its test result if the tree matches. Build and check all downloads and the registry image, publish the finished draft, promote the image digest and run WinGet. |

The required `gitleaks` job still scans every PR. Its final step also checks
that **Quick CI** or **Promotion CI** passed. A cancelled or unexpectedly
skipped check fails the gate. **Require dev source** remains required on main.
These names preserve the current GitHub rulesets.

The test result records the **PR number and Git tree** of the checkout that
passed. Release looks up the merged PR and its CI run on the same repository
and head commit. Quick results cannot stand in for full results. Missing or
stale evidence runs the appropriate suite again. A tag on the wrong commit or
an unverified commit fails before any build starts.

## Cutting a release

1. On a branch from `dev`, set `__version__` in `fanscut/__init__.py` to the
   final `X.Y.Z`. Rename the first changelog section from `## Unreleased` to
   `## X.Y.Z`. Regular-merge that PR into `dev` once green.
2. Open a `dev` → `main` PR. Wait for **Promotion CI**, **gitleaks** and
   **Require dev source**. Merge with a regular merge commit.
3. Tag the GitHub-verified merge at the current tip of `main`.
   ```bash
   git fetch origin main
   git tag -a vX.Y.Z origin/main -m "FansCut X.Y.Z"
   git push origin vX.Y.Z
   ```
4. Check the [release](https://github.com/jhd3197/FansCut/releases), the ten
   downloads with individual checksums and `SHA256SUMS`. Confirm the version,
   minor version, commit and `latest` image tags share the tested digest.
5. Merge `main` back into `dev` with a regular PR. Start the next `.dev0`
   version and a new `## Unreleased` section.

## Recovering a failed publish

In Actions, open the original tag run and choose **Re-run failed jobs**.
Keep the same tag and successful build artifacts. The shared workflow retains
`standalone-all` for seven days. A fresh build may produce different bytes.

- If packaging fails, the tested Docker candidate has no public version or
  moving tag. Resolve the build failure before publishing.
- If an upload fails, the draft stays unpublished. A retry checks uploaded
  sizes and SHA-256 digests and uploads only missing assets. Investigate any
  conflict before retrying. Existing published files are never overwritten.
- GitHub can take a few seconds to show a new draft or its files. The publisher
  waits up to a minute for them to appear. If it still cannot confirm them,
  check the draft on GitHub and rerun the failed job with the original artifacts.
- If registry promotion fails after GitHub publication, retry the promotion
  job with its original digest. It checks the current release before moving
  aliases. Do not rebuild the downloads or delete the GitHub release.
- If WinGet fails, rerun that job separately.

## WinGet

New versions are **not** submitted to Microsoft for now. A release still tests the
installer, and the submission is skipped. To submit again from the next tag on, set the
Actions variable `WINGET_SUBMIT` to `true` in the repository's settings.

After a stable tag publishes, the WinGet job builds the three manifests for
`jhd3197.FansCut` from the versioned installer URL and GitHub's SHA-256 digest.
It uses Inno Setup's `/CURRENTUSER` because FansCut needs a writable folder.
A disposable Windows runner validates the manifests and downloads the installers
with WinGet. It checks their hashes, runs Inno Setup directly for a silent
install and uninstall, and upgrades from the previous release with a file in
`config`. Microsoft checks installation through WinGet after submission.
Pull requests touching the WinGet scripts or release workflows run the same
checks against the latest stable release, without submitting anything.

With `WINGET_SUBMIT` on, a separate runner submits the tested files to
[winget-pkgs](https://github.com/microsoft/winget-pkgs/pulls?q=is%3Apr+in%3Atitle+jhd3197.FansCut).
Set the FansCut Actions secret `WINGET_TOKEN` to a dedicated
[classic GitHub token with public_repo scope](https://github.com/microsoft/winget-create/blob/main/doc/token.md).
The repository's default token cannot open pull requests in Microsoft's repository.
Keep the submitting account's fork of `winget-pkgs` available.

If the log says the fork could not be synced, press **Sync fork** on GitHub in the
submitting account's `winget-pkgs`, on `master`, and re-run the failed job.

If submission fails, check for an existing PR and renew the secret if needed.
Re-run the failed job in Actions. The release is already published, so leave
the tag and assets in place. The `winget-manifest` artifact contains the
files for manual submission if needed. Microsoft reviews each version before
it becomes available through WinGet.

## Dry runs

In Actions, use **CI** to run quick checks or select **Run all promotion
checks** for the full test suite. Use **Release** to try packaging from any
branch including `dev`. Manual runs never push images, tag commits, create
releases or submit to WinGet.

```bash
gh workflow run ci.yml --ref dev -f full=false
gh workflow run ci.yml --ref dev -f full=true
gh workflow run release.yml --ref dev -f build=container
gh workflow run release.yml --ref dev -f build=sample
gh workflow run release.yml --ref dev -f build=all
```

The sample builds Linux x64, Windows x64 and Apple Silicon downloads.
The full run covers all seven platform targets. Download `standalone-all`
from that run to check the files. The container preview runs a local amd64
build and smoke test on the runner. New manual inputs become available when
the workflows reach the default branch.

## Release notes and PR labels

Notes are generated with `gh release create --generate-notes`, driven by `.github/release.yml`:

| Labels | Section |
| --- | --- |
| `feature`, `enhancement` | Features |
| `fix`, `bug` | Fixes |
| none of the above | Other |
| `dependencies`, `skip-changelog`, `ignore-for-release` | omitted |

Add `feature` or `fix` when you open the PR; the pull request template reminds
you.

## How the workflow is wired

FansCut calls [Marcarr v0.3.11](https://github.com/jhd3197/marcarr/blob/v0.3.11/.github/workflows/release-reusable.yml)
by commit SHA in dry-run mode only. Marcarr builds the packaged UI and wheel
once for all downloads, runs `scripts/release_smoke.py` with each distribution's
own Python and FFmpeg, and produces the combined checksums. FansCut checks
the exact asset names and bytes locally and on the GitHub draft. FansCut
does not publish to PyPI.

Docker builds Linux amd64 and arm64 together and stages the image by digest.
The workflow checks both architectures and starts amd64 to verify the UI,
health, version and source commit. After the GitHub release is live,
FansCut promotes that digest to `X.Y.Z`, `X.Y`, `latest` and `sha-<commit>`.
Dev builds use `dev`, `{next}.devN` and `sha-<commit>`, after verifying the
current dev head. GHCR uses the workflow token. Docker Hub is optional and
uses `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` when both are set.
