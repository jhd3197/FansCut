# Changelog

## Unreleased

The documented tag catalog (`docs/tags-v1.json`) matches Marcarr's occasion-cue
fixes: snow, bats and a pumpkin patch are no longer Christmas or Halloween
cues, Search closely defaults to none, and a tag read back can carry `found_by`
when Marcarr sends it. The labelling pipeline itself still runs in Marcarr;
these cue fixes are on Marcarr `dev` ([#77](https://github.com/jhd3197/marcarr/pull/77))
and are not in Marcarr 0.3.4 yet.

Settings uses `@marcarr/settings-kit` 0.1.4: the shared `AboutPanel` (Version,
Updates, Data folder, Logs, Links / Support), `UnsavedChangesDialog` instead of
`window.confirm`, Cancel on secret fields, `secretForTest` for connection tests,
`relatedKey` and `aria-label`s, env-locked Marcarr fields, and PathField Test
on media folders. Programmatic `navigate()` is guarded with `wrapNavigate`.

The Docker/runtime lock (`requirements.lock`) now pins `marcarr==0.3.4`.
The release workflow is pinned to Marcarr `v0.3.4`. Pushes to `dev` still
publish only the GHCR `:dev` image (plus `:{next}.devN` and `sha-<full SHA>`).
A `workflow_dispatch` dry run can set `simulate_dev_push` to exercise that
docker-only path from a branch (image built, not pushed). `FANSCUT_DATA_DIR`
overrides `paths.data_dir` so the v0.3.4 standalone smoke test (and the
packaged launchers) can point the data folder at a throwaway directory. A `vX.Y.Z` tag on
`main` still publishes the GitHub release, standalone assets, and GHCR tags
`latest` / `<version>` / `sha-<full SHA>`. The version in `fanscut/__init__.py`
is the source of truth (currently `0.1.6.dev0`; the next published release will
be 0.1.6).

0.1.3 of the kit (Clear on secrets, Test on URL fields, the unsaved-changes
guard, separate Backup and About, and generic connection-test errors) and the
`v0.3.3` pipeline pin shipped on `dev` / `main` ahead of this cut.

## 0.1.5 and earlier

Notes for 0.1.0 through 0.1.5 are on the
[GitHub releases](https://github.com/jhd3197/FansCut/releases) page. Those
versions were numbered by the previous pipeline and were not written back into
`fanscut/__init__.py`.
