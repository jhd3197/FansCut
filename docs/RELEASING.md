# Releasing FansCut

Releases follow the shared pipeline in [Marcarr's
RELEASING.md](https://github.com/jhd3197/marcarr/blob/dev/docs/RELEASING.md):
auto-generated notes, a `github-actions` publisher, standalone downloads with
checksums, and a GHCR image. FansCut is not published to PyPI.

Nothing goes to `main` except through this path. Feature work stays on `dev`.
Do not force-push. `main` only accepts a regular merge of a `dev` → `main` PR
from this repository (the Main Promotion check enforces that).

## Cutting a release

1. On `dev`, set `__version__` in `fanscut/__init__.py` to the final `X.Y.Z`
   (not a `.dev0`) and turn the changelog's **Unreleased** section into
   `## X.Y.Z`. Open a PR into `dev` and regular-merge it when CI is green.
2. Open a `dev` → `main` PR. Regular-merge it when the push-to-`dev` CI for
   that commit is green.
3. Tag the merge commit on `main` and push the tag:
   ```
   git tag -a vX.Y.Z <main-sha>
   git push origin vX.Y.Z
   ```
   Do **not** create the GitHub release by hand. The tag-push workflow, running
   as `github-actions[bot]`, verifies the tag (it must be on `main` and the
   commit must be GitHub-verified), builds every standalone asset, publishes
   GHCR, and creates the GitHub release with generated notes and the assets
   attached.
4. Check the [release](https://github.com/jhd3197/FansCut/releases),
   `ghcr.io/jhd3197/fanscut:X.Y.Z` (also `X.Y` and `latest`, same multi-arch
   digest), and that each asset has a matching `.sha256` plus a combined
   `SHA256SUMS`.
5. Merge `main` back into `dev` with a regular PR, then set `__version__` on
   `dev` to the next `.dev0` (for example `0.1.7.dev0`).

A push to `dev` still publishes `ghcr.io/jhd3197/fanscut:dev`, a
`:{next}.devN` tag, and `sha-<full 40-char commit SHA>` (see
`publish_dev_images` below). With `dev_docker_only`, that run builds only the
image: it skips the standalone matrix and does not create a GitHub release.

0.1.5 and earlier were cut the old way: a merge into `main` auto-bumped the
patch version and created the GitHub release. From the first release that
includes this pipeline, a `vX.Y.Z` tag on `main` is what starts a stable
publish, and the version in `fanscut/__init__.py` is the source of truth.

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

## Dry-run (no publish)

On the Actions tab, run **Release** with `workflow_dispatch`. That is always a
dry run: it builds and smoke-tests the full standalone matrix from the branch
you select, and uploads the artifacts (`standalone-all`, including
`SHA256SUMS`). It does not create a tag, a GitHub release, or a GHCR publish.

`dev` is the exception: with `dev_docker_only`, a dry run on `dev` builds only the
container image, so no download is tested. To try the downloads before a release,
run it on a branch that is at the same commit as `dev`.

To dry-run the docker-only dev-image path from a feature branch (the same
path a push to `dev` uses), check **simulate_dev_push**. The reusable
workflow builds the image and never logs in or pushes. That input is dry-run
only: a run with `dry_run: false` fails fast. Until this input exists on
`main`, dispatch it with the CLI against a branch that already has the field.

From the CLI: `gh workflow run release.yml --ref your-branch -f dry_run=true`. Add
`-f simulate_dev_push=true` for the docker-only path. Any other branch works once
this workflow exists on the default branch (`main`). The branch part of
asset names is sanitized to `[A-Za-z0-9._-]`.

The heavy matrix does **not** run on pull requests. Everyday CI stays the
existing unit tests, UI checks, Docker smoke, and secret scan.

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

`.github/workflows/release.yml` calls
`jhd3197/marcarr/.github/workflows/release-reusable.yml@v0.3.11`.
`pipeline_ref` is omitted so it defaults to that same tag.

A tagged `vX.Y.Z` release publishes GHCR as `latest`, `X.Y.Z`, `X.Y`, and
`sha-<full 40-char commit SHA>`.

FansCut-specific inputs:

- `health_path: /healthz`
- `publish_pypi: false`
- `publish_ghcr: true`
- `publish_dev_images: true`, `dev_branch: dev`, and `dev_docker_only: true`
  (a push to `dev` publishes `:dev`, `:{next}.devN`, and `sha-<full SHA>`
  only; skipped on a dry run)
- `simulate_dev_push` (workflow_dispatch checkbox): dry-run the docker-only
  dev-image path on the current branch; the image is built and not pushed
- `extras: ""` (the wheel has no `all` extra)
- `ui_path: ui` and `ui_dir: fanscut/ui`
- `default_port: "6464"`
- `data_dir_env: FANSCUT_DATA_DIR` (standalone launchers and the smoke
  test; the app must create that folder)
- `smoke_imports: fanscut.server,numpy,PIL,prompture`
- `smoke_script: scripts/release_smoke.py`: every download builds two small cuts
  with its own Python and FFmpeg, and a cut that comes out wrong stops the
  release
- `installer_app_id: "{2c5575b8-30aa-43e0-99d0-89fc3fa64f81}"`
- `platforms: all`

Pipeline scripts stay in the Marcarr repo. This repo does not copy
`scripts/standalone`, `scripts/windows`, or `scripts/build-ui.sh`. The packaged
UI still lands in `fanscut/ui` because `ui_dir()` and the wheel's package data
look there.

The calling workflow grants `contents: write` and `packages: write`. GHCR uses
`GITHUB_TOKEN`. Docker Hub is also pushed when `DOCKERHUB_USERNAME` /
`DOCKERHUB_TOKEN` are set.
