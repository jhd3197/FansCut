# Changelog

## Unreleased

Switch the release process to Marcarr's shared reusable workflow: a `vX.Y.Z`
tag on `main` publishes the GitHub release, standalone assets, and the GHCR
image. The version in `fanscut/__init__.py` is now the source of truth (currently
`0.1.6.dev0`; the next published release will be 0.1.6). Pushes to `dev`
publish `:dev` and `:{next}.devN` images; they do not create a GitHub release.

## 0.1.5 and earlier

Notes for 0.1.0 through 0.1.5 are on the
[GitHub releases](https://github.com/jhd3197/FansCut/releases) page. Those
versions were numbered by the previous pipeline and were not written back into
`fanscut/__init__.py`.
