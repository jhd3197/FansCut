# Contributing

## While you work

Run `./dev.sh quick` or `.\dev.ps1 quick` for Ruff, mypy, Python tests that
don't require FFmpeg, UI lint, types, unit tests and the community worker tests.
For one Python file, use `./dev.sh test tests/test_planner.py`. To run only the
media cases, use `python -m pytest -m ffmpeg` with FFmpeg and ffprobe installed.
Use the shared `needs_ffmpeg` decorator for any test that requires them.

## Before every commit

Run the complete local checks from the repo root (`.\dev.ps1 validate` on Windows).

```bash
./dev.sh validate
```

It runs `ruff check .`, `mypy fanscut/`, `pytest` (with an 85% coverage floor in
CI), and the UI lint, type check (`tsc` over files marked `// @ts-check`), unit
tests (Vitest) and build. Browser tests are separate: `cd ui && npm run build &&
npm run e2e` (Playwright starts its own server on a throwaway library). Commit when it ends with `all good`. Checking
only the files you touched is not enough: CI checks the whole package, and mypy
catches what ruff does not.

Set up with `./dev.sh setup`, or by hand: `pip install -e ".[dev]"`.

Dependencies: `requirements.txt` lists the runtime packages; `requirements.lock`
pins them and everything they pull in, with hashes, for the Docker image.
After changing `requirements.txt`, refresh the lock:
`uv pip compile requirements.txt --universal --python-version 3.11 --generate-hashes -o requirements.lock`. A venv
outside the repo works too: `FANSCUT_VENV=/path/to/venv ./dev.sh validate`.

Optional: `pip install pre-commit && pre-commit install` runs ruff, mypy and
gitleaks on each commit.

## Branches and releases

- Work lands on `dev`. Feature pull requests target `dev`, never `main`.
- `main` only takes pull requests from this repo's `dev`. The Main Promotion
  check fails any other source. Merge with a regular merge commit, not a
  squash.
- Feature PRs get **Quick CI**, with focused render, browser, container,
  documentation and analysis jobs as needed. The **CI** workflow can also
  run the full checks on demand. **Promotion CI** tests the proposed merge
  into `main` on all three supported Python versions with FFmpeg, coverage,
  Playwright, Docker, docs and CodeQL. The required `gitleaks` check scans
  every PR and enforces the result of the applicable CI suite.
- Releases use Marcarr to build the downloads (see [docs/RELEASING.md](docs/RELEASING.md)).
  On `dev`, set `__version__` in `fanscut/__init__.py` to the final `X.Y.Z` and
  regular-merge that PR. Open a `dev` → `main` PR and regular-merge it when the
  promotion checks are green. Tag the merge commit on `main` (`vX.Y.Z`) and push
  the tag; do not create the GitHub release by hand. The tag workflow publishes
  the standalone assets, the GitHub release, and `ghcr.io/jhd3197/fanscut`
  (`X.Y.Z`, `X.Y`, `latest`, and the git SHA). Changes to the app on `dev` publish
  `:dev` and a `:{next}.devN` image; it does not create a GitHub release.
- Label PRs so the generated notes group them: `feature` / `enhancement`,
  `fix` / `bug`, or leave them unlabelled (Other). `dependencies`,
  `skip-changelog`, and `ignore-for-release` are omitted.

## Conventions

- Tests, fixtures, comments, docs examples and commit messages use invented
  names: the show "Harbor Lights", characters Kaito, Mina, Ren, Sora, Tomoe.
  Never real titles, characters or catalogue ids. Real names may appear only in
  git-ignored places (`work/`, `docs/plans/`).
- No third-party filler dataset is committed. Tests use the tiny invented
  snapshot in `tests/fixtures/fillers/`.
- Tests are offline. HTTP is mocked with `responses`; the few tests that need a
  real ffmpeg generate tiny lavfi videos and skip when ffmpeg is missing.
- The repo does not run `ruff format`; run `ruff check` (safe fixes only).
- Plain imperative commit messages ("Add cut planner"), small logical commits.
- No accounts or cloud services: FansCut is single-user and self-hosted. The
  only auth is the optional API key (`fanscut/security.py`).

## Layout

```
fanscut/        the Python package
  library/      one view over Sonarr, Plex and a media folder; path mapping
  catalogues/   AniList and Jikan lookups, cached in SQLite, rate limited
  fillers/      AniFiller snapshot loader, Jikan flags, label resolution
  fingerprint/  audio features, matching, OP/ED/recap detection (numpy)
  planner.py    pure cut planner
  render/       ffmpeg wrappers, render plans, runner
  schema.py     FansCut's tables (migrations), job lanes and pruning
  core.py       ties it together; routes/ stay thin
  server.py     FastAPI app, docs at /docs
ui/             React + Vite web UI (npm run dev / lint / test / build)
tests/
```

The shared plumbing comes from Marcarr's `marcarr.common`: the SQLite
connection and migration runner, the job queue, the errors, `ConfigBase` (secrets, masking, env overrides) and the
Plex, Sonarr and Radarr clients. FansCut keeps only what is its own on top.
