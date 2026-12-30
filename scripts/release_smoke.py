"""Build two small cuts with a finished download, using its own Python and FFmpeg.

The release workflow runs this in every download (`smoke_script`) and stops when it fails. An
FFmpeg that FansCut can't build with would otherwise only be noticed by the people who install it.

The films are made up here. They have different sizes, so the cuts have to be encoded. The short
cut is one command, the long one is encoded in pieces and joined.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import fanscut
from fanscut.config import Config
from fanscut.core import Core
from fanscut.schema import Database

FILMS = {990001: ("Harbor Lights (2001)", "320x180"), 990002: ("Tide Pool (2002)", "426x240")}
SECONDS = 90
EVERY = 5  # a subtitle line starts at 0, 5, 10 and so on, and stays for two seconds

SHORT = [("HARB", 10, 20), ("TIDE", 31, 41), ("HARB", 50, 60)]
LONG = [("HARB", 0, 60), ("TIDE", 10, 80), ("HARB", 65, 85)]


def make_film(folder: Path, tmdb: int, name: str, size: str) -> None:
    home = folder / f"{name} {{tmdb-{tmdb}}}"
    home.mkdir(parents=True)
    subprocess.run(
        ["ffmpeg", "-v", "error",
         "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=12:duration={SECONDS}",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={SECONDS}",
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
         str(home / f"{name}.mkv")], check=True, timeout=120)
    at = "{:02d}:{:02d}:{:02d},000".format
    lines = [f"{n}\n{at(0, t // 60, t % 60)} --> {at(0, (t + 2) // 60, (t + 2) % 60)}\nLine {n}\n"
             for n, t in enumerate(range(0, SECONDS, EVERY), 1)]
    (home / f"{name}.en.srt").write_text("\n".join(lines), encoding="utf-8")


def build(core: Core, title: str, scenes: list[tuple[str, int, int]]) -> None:
    cut = core.create_timeline(title, {
        "schema": 2, "kind": "timeline", "title": title, "series": {"title": title},
        "sources": {"HARB": {"kind": "movie", "tmdb": 990001, "duration": float(SECONDS)},
                    "TIDE": {"kind": "movie", "tmdb": 990002, "duration": float(SECONDS)}},
        "parts": [{"title": "One", "segments": [
            {"src": src, "start": start, "end": end} for src, start, end in scenes]}]})
    for step in (core.submit_timeline_sync, core.submit_timeline_render):
        job = step(cut["id"])
        core.worker.run_pending()
        done = core.jobs.get(job["id"])
        if done["status"] != "done":
            raise SystemExit(f"{title}: {done['kind']} {done['status']}: {done['message']}")

    [film] = Path(core.cfg.output_dir).glob(f"**/{title}*.mkv")
    seen = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
         "-of", "json", str(film)], capture_output=True, text=True, check=True, timeout=60).stdout)
    wanted = sum(end - start for _, start, end in scenes)
    lines = sum(t < end and t + 2 > start  # one that reaches over a cut is only shortened
                for _, start, end in scenes for t in range(0, SECONDS, EVERY))
    long = float(seen["format"]["duration"])
    kinds = {s["codec_type"] for s in seen["streams"]}
    if abs(long - wanted) > 1 or not {"video", "audio"} <= kinds:
        raise SystemExit(f"{title}: {long:.1f} s of {sorted(kinds)}, but the cut is {wanted} s")
    [srt] = film.parent.glob(f"{film.stem}*.srt")
    got = srt.read_text(encoding="utf-8").count("-->")
    if got != lines:
        raise SystemExit(f"{title}: {got} subtitle lines instead of {lines}")
    print(f"fanscut {fanscut.__version__} built {title}: {long:.1f} s, {got} subtitle lines")


def main() -> None:
    work = Path(os.environ["SMOKE_DIR"])
    for tmdb, (name, size) in FILMS.items():
        make_film(work / "films", tmdb, name, size)
    cfg = Config()
    cfg.paths.data_dir, cfg.paths.output_dir = str(work / "data"), str(work / "out")
    cfg.library.movies.path = str(work / "films")
    cfg.catalogues.offline = True  # nothing here needs the internet
    cfg.ffmpeg.preset = "ultrafast"
    db = Database(cfg.db_path)
    core = Core(cfg, db)
    build(core, "Two Harbours", SHORT)
    build(core, "Long Harbours", LONG)


if __name__ == "__main__":
    main()
