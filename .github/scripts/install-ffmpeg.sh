#!/usr/bin/env bash
set -euo pipefail

# Fail the job if either tool is missing. Otherwise pytest skips the media tests.
if ! command -v ffmpeg >/dev/null || ! command -v ffprobe >/dev/null; then
    sudo apt-get -o Acquire::Retries=2 update
    sudo apt-get -o Acquire::Retries=2 install -y --no-install-recommends ffmpeg
fi
ffmpeg -version
ffprobe -version
