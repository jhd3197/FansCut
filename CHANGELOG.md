# Changelog

## Unreleased

Settings uses `@marcarr/settings-kit` 0.1.3: Clear on secret fields, Test
buttons on URL fields, an unsaved-changes guard for in-app navigation, and
separate Backup and About sections (About last). Connection tests no longer
return exception details to the client.

The release workflow is pinned to Marcarr `v0.3.3`. Pushes to `dev` publish
only the GHCR `:dev` image (plus `:{next}.devN` and `sha-<full SHA>`), not the
full standalone matrix. A `vX.Y.Z` tag on `main` still publishes the GitHub
release, standalone assets, and GHCR tags `latest` / `<version>` /
`sha-<full SHA>`. The version in `fanscut/__init__.py` is the source of truth
(currently `0.1.6.dev0`; the next published release will be 0.1.6).

## 0.1.5 and earlier

Notes for 0.1.0 through 0.1.5 are on the
[GitHub releases](https://github.com/jhd3197/FansCut/releases) page. Those
versions were numbered by the previous pipeline and were not written back into
`fanscut/__init__.py`.
