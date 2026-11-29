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

0.1.5 and earlier were cut the old way: every push to `dev` published a `:dev`
image, and a merge into `main` auto-bumped the patch version and created the
GitHub release. From the first release that includes this pipeline, the tag is
what starts the publish, and the version in `fanscut/__init__.py` is the source
of truth.

## Dry-run (no publish)

On the Actions tab, run **Release** with `workflow_dispatch`. That is always a
dry run: it builds and smoke-tests the full standalone matrix from the branch
you select, and uploads the artifacts (`standalone-all`, including
`SHA256SUMS`). It does not create a tag, a GitHub release, or a GHCR publish.

From the CLI: `gh workflow run release.yml --ref dev -f dry_run=true`. Any
branch works once this workflow exists on the default branch (`main`). The
branch part of asset names is sanitized to `[A-Za-z0-9._-]`.

The heavy matrix does **not** run on pull requests. Everyday CI stays the
existing unit tests, UI checks, Docker smoke, and secret scan.

## Release notes and PR labels

Notes are generated with `gh release create --generate-notes`, driven by
[`.github/release.yml`](../.github/release.yml):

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
`jhd3197/marcarr/.github/workflows/release-reusable.yml`. Until Marcarr
`v0.3.3` is tagged, both `uses:` and the `pipeline_ref` input are pinned to
commit `94527d5cb1b29d4d91a567bcd355a5e8f4a516c2`. Bump both to `v0.3.3` once
that tag exists.

FansCut-specific inputs:

- `health_path: /healthz`
- `publish_pypi: false`
- `publish_ghcr: true`
- `extras` is empty (the wheel has no `all` extra)
- `ui_path: ui`

`scripts/standalone` and `scripts/windows` live in this repo so the prepare job
can read the version and build the UI, and so the Windows launcher is
`FansCut.bat` on port 6464 rather than Marcarr's defaults. Refresh them from
the Marcarr pin when the shared scripts change.

The calling workflow grants `contents: write` and `packages: write`. GHCR uses
`GITHUB_TOKEN`. Docker Hub is also pushed when `DOCKERHUB_USERNAME` /
`DOCKERHUB_TOKEN` are set.
