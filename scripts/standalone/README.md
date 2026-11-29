Standalone packagers used by the shared Marcarr release workflow.

These started as the copies in jhd3197/marcarr at
94527d5cb1b29d4d91a567bcd355a5e8f4a516c2, adapted for FansCut:

- The Unix launcher and macOS .app set `FANSCUT_CONFIG` and listen on port 6464.
- `EXTRAS` may be empty (FansCut has no `all` extra).
- The smoke test imports FansCut's runtime dependencies (not OpenCV) and
  checks `/healthz`.

`read-version.py` has to live here: the reusable workflow's prepare job does
not yet check out `pipeline_ref` before it reads the version and runs
`scripts/build-ui.sh`.
