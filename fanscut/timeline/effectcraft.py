"""Open in EffectCraft: the scenes of a cut as short files, in a project of their own.

EffectCraft reads a film to its end before it shows it, which takes many minutes for a big one
on a server. So the scenes are cut out first, the pictures as they are, the sound as WAV, which
every version of it plays. Each project gets a folder of its own under the data folder, and
none is ever written over: what was done to it in EffectCraft is in there.

FansCut needs none of this. It is there where EffectCraft is installed, on the computer
FansCut runs on.
"""

from __future__ import annotations

import datetime as _dt
import functools
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any, Protocol

from marcarr.common.errors import AppError, NotFoundError
from marcarr.common.jobs import JobContext, JobStore, Worker

from ..config import Config
from ..models import Segment
from ..render import effectcraft as engine
from ..render import effects, ffmpeg, plan
from . import fcpxml, room

KIND = "effectcraft"
COPIES = ("hevc", "h264", "av1")  # what it plays from an MP4 as it is
AT_ONCE = 3  # scenes that are cut out side by side
_INFO = "info.json"  # written last: a folder without it isn't finished


def found(cfg: Config) -> tuple[Path, Path] | None:
    """The app and its command-line tool, which makes the projects. None without either, and
    in a container, which has no screen."""
    if Path("/.dockerenv").exists():
        return None
    exe = ".exe" if sys.platform == "win32" else ""
    places = [Path(cfg.render.effectcraft_cli).parent] if cfg.render.effectcraft_cli else []
    if sys.platform == "win32":
        for base, below in (("LOCALAPPDATA", "Programs"), ("PROGRAMFILES", ""),
                            ("PROGRAMFILES(X86)", "")):
            if root := os.environ.get(base):
                places += [Path(root, below, "ArtCraft", "EffectCraft"),
                           Path(root, below, "EffectCraft")]
    elif sys.platform == "darwin":
        places += [Path("/Applications/EffectCraft.app/Contents/MacOS"),
                   Path("/opt/homebrew/bin"), Path("/usr/local/bin")]

    def look(name: str) -> Path | None:
        there = next((p / f"{name}{exe}" for p in places if (p / f"{name}{exe}").is_file()), None)
        on_path = None if there else shutil.which(name)
        return there or (Path(on_path) if on_path else None)

    app, cli = look("effectcraft"), look("effectcraft-cli")
    return (app, cli) if app and cli else None


class Host(Protocol):
    """What this needs of FansCut's core."""

    jobs: JobStore
    worker: Worker

    @property
    def cfg(self) -> Config:
        """The settings as they are now."""

    @property
    def prober(self) -> Callable[[str], dict[str, Any]]:
        """What is known of a film."""

    def get_timeline(self, tid: str, with_doc: bool = True) -> dict[str, Any]:
        """The cut; NotFoundError when it isn't there."""

    def timeline_scenes(self, tid: str) -> tuple[str, list[fcpxml.Part]]:
        """Its title and its parts, lined up to the user's films."""

    def audio_tracks(self, segments: list[Segment]) -> tuple[dict[str, int], list[str]]:
        """Which sound track of each film, and warnings."""


class Projects:
    def __init__(self, core: Host):
        self.core = core

    # -- what there is ----------------------------------------------------------
    def _folder(self, tid: str) -> Path:
        self.core.get_timeline(tid, with_doc=False)  # 404 unless it is one of ours
        return self.core.cfg.data_dir / "effectcraft" / tid

    def _project(self, tid: str, n: int) -> tuple[Path, dict[str, Any]]:
        at = self._folder(tid) / str(n)
        try:
            return at, json.loads((at / _INFO).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise NotFoundError("That project isn't there any more") from exc

    def view(self, tid: str) -> dict[str, Any]:
        """The scenes to pick from, the projects made of them, and the one being made."""
        made = []
        for f in self._folder(tid).glob(f"*/{_INFO}"):
            if f.parent.name.isdecimal():
                n = int(f.parent.name)
                at, info = self._project(tid, n)
                size = sum(p.stat().st_size for p in at.rglob("*") if p.is_file())
                made.append({**info, "id": n, "bytes": size})
        job, scenes = self._job(tid), self._scenes(tid)
        return {"scenes": [{"name": s.reason, "seconds": round(_long(s), 3), "bytes": size}
                           for s, size in zip(scenes, self._sizes(scenes), strict=True)],
                "free": room.free_in(self.core.cfg.data_dir),
                "made": sorted(made, key=lambda m: -m["id"]),
                "job": {k: job[k] for k in ("id", "status", "progress", "message")}
                if job else None}

    def _job(self, tid: str) -> dict[str, Any] | None:
        return next((j for j in self.core.jobs.list(limit=200)
                     if j["kind"] == KIND and j["payload"].get("timeline_id") == tid), None)

    def _scenes(self, tid: str) -> list[Segment]:
        return [s for _name, scenes in self.core.timeline_scenes(tid)[1] for s in scenes]

    def _sizes(self, scenes: list[Segment]) -> list[int]:
        """About how many bytes the files of each scene get."""
        rate: dict[str, tuple[float, float]] = {}  # film -> bytes a second, seconds before a scene
        for film in dict.fromkeys(s.file for s in scenes):  # once each: it can be on a slow drive
            info = self.core.prober(film)
            if (info.get("video") or {}).get("codec") in COPIES:  # copied from a keyframe on
                rate[film] = Path(film).stat().st_size / max(info.get("duration") or 0, 1), 5
            else:
                rate[film] = 3_000_000, 0
        return [round(rate[s.file][0] * (s.end - s.start + 2 * engine.HANDLE + rate[s.file][1])
                      + 4 * 2 * effects.RATE * (s.duration + 2 * engine.HANDLE)) for s in scenes]

    # -- make one, open it, throw it away ----------------------------------------
    def submit(self, tid: str, first: int, last: int) -> dict[str, Any]:
        """A project of the scenes `first` to `last`, counted from 1."""
        running = self._job(tid)
        if running and running["status"] in ("queued", "running"):
            return running
        if found(self.core.cfg) is None:
            raise AppError("EffectCraft isn't installed on this computer")
        scenes = self._scenes(tid)[first - 1:last]
        if not scenes:
            raise AppError("Pick at least one scene")
        needs, free = sum(self._sizes(scenes)), room.free_in(self.core.cfg.data_dir)
        if free is not None and needs > free:
            raise AppError(f"{room.FULL}The scenes need about {needs / 1e9:.1f} GB and"
                              f" {free / 1e9:.1f} GB is free. Pick fewer scenes.")
        title = self.core.timeline_scenes(tid)[0]
        return self.core.worker.submit(KIND, f"Open {title} in EffectCraft",
                                       {"timeline_id": tid, "first": first, "last": last})

    def make(self, payload: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
        tid, first, last = payload["timeline_id"], payload["first"], payload["last"]
        there = found(self.core.cfg)
        if there is None:
            raise AppError("EffectCraft isn't installed on this computer")
        title, parts = self.core.timeline_scenes(tid)
        folder = self._folder(tid)
        folder.mkdir(parents=True, exist_ok=True)
        n = 1 + max((int(p.name) for p in folder.iterdir() if p.name.isdecimal()), default=0)
        at = folder / str(n)
        (at / "scenes").mkdir(parents=True)
        try:
            info = self._make(there[1], at, title, parts, (first, last), ctx)
            ctx.check()
            (at / _INFO).write_text(json.dumps(info), encoding="utf-8")
        except BaseException:
            shutil.rmtree(at, ignore_errors=True)
            raise
        self.open(tid, n)
        return {"project": n, "timeline_id": tid}

    def _make(self, cli: Path, at: Path, title: str, parts: list[fcpxml.Part],
              pick: tuple[int, int], ctx: JobContext) -> dict[str, Any]:
        first, last = pick
        flat = [(i, pi, s) for i, (pi, s) in enumerate(
            ((pi, s) for pi, (_name, scenes) in enumerate(parts) for s in scenes), start=1)
            if first <= i <= last]
        if not flat:
            raise AppError("Pick at least one scene")
        tracks, _warnings = self.core.audio_tracks([s for _i, _pi, s in flat])
        done: dict[int, Segment] = {}

        def one(i: int, s: Segment) -> None:
            ctx.check()
            done[i] = self._cut_out(s, at / "scenes", f"{i:03d}", tracks, ctx)
            ctx.progress(0.95 * len(done) / len(flat), f"Scene {len(done)} of {len(flat)}")

        ctx.progress(0.0, "Cutting out the scenes")
        with ThreadPoolExecutor(AT_ONCE) as pool:
            waiting = [pool.submit(one, i, s) for i, _pi, s in flat]
            try:
                for w in waiting:
                    w.result()
            except BaseException:
                pool.shutdown(wait=True, cancel_futures=True)
                raise
        cut = [(parts[pi][0], [done[i] for i, of, _s in flat if of == pi])
               for pi in dict.fromkeys(pi for _i, pi, _s in flat)]
        probe = functools.cache(lambda p: ffmpeg.probe(self.core.cfg.ffmpeg, p))
        timeline = at / "cut.fcpxml"
        timeline.write_text(fcpxml.write(title, cut, probe), encoding="utf-8")
        ctx.progress(0.96, "Making the project")
        steps = at / "steps.json"
        steps.write_text(json.dumps(self._steps(timeline, flat[0][2])), encoding="utf-8")
        engine._run([str(cli), "--empty", "--json", "--save-as", str(at / _name(title)), "run",
                     "--commands", str(steps)], timeout=600)
        scenes = [s for _i, _pi, s in flat]
        return {"file": _name(title), "first": first, "last": flat[-1][0], "scenes": len(scenes),
                "seconds": round(sum(_long(s) for s in scenes), 3),
                "left_out": fcpxml.left_out(scenes),
                "at": _dt.datetime.now().isoformat(timespec="seconds")}

    def _steps(self, timeline: Path, scene: Segment) -> list[dict[str, Any]]:
        space = engine.output_space(self.core.prober(scene.file))
        colour = [] if space == "rec709" else [
            {"command": "file.projectSettings", "params": {
                "bitDepth": 32, "workingSpace": "rec2020", "outputSpace": space}}]
        return [*colour, {"command": "file.importTimeline", "params": {"path": str(timeline)}}]

    def _cut_out(self, s: Segment, folder: Path, name: str, tracks: dict[str, int],
                 ctx: JobContext) -> Segment:
        """The scene, taken from the two files it now has."""
        ff = self.core.cfg.ffmpeg
        piece, offset = engine.cut_piece(ff, s, self.core.prober(s.file), folder, name, COPIES,
                                         ctx.cancel)
        fx, sound = dict(s.fx), dict(s.fx.get("audio") or {})
        src = s.audio_file or s.file
        wav = None
        if self.core.prober(src).get("audio"):
            speed = 1.0 if s.audio_file else float(fx.get("speed", 1.0))
            since = float(sound.get("start", 0)) if s.audio_file else s.start
            long = (s.end - s.start) if speed != 1 else s.duration
            before = min(engine.HANDLE, since)
            wav = folder / f"{name}.wav"
            # mixed to stereo the way a build does it, or scenes get quieter than the music
            mix = [f"aresample={effects.RATE}", "aformat=sample_fmts=fltp:channel_layouts=stereo",
                   *([effects.atempo(speed)] if speed != 1 else [])]
            ffmpeg.run_with_progress(
                [ff.binary, "-v", "error", "-y", "-progress", "pipe:1",
                 "-ss", f"{since - before:.4f}", "-t", f"{before + long + engine.HANDLE:.4f}",
                 "-i", src, "-map", f"0:a:{tracks.get(src, 0)}",
                 "-af", ",".join(mix), "-c:a", "pcm_f32le", str(wav)],
                long, lambda _p: None, ctx.cancel)
            fx["audio"] = {**sound, "start": before / speed}
        return replace(s, file=str(piece), start=offset, end=offset + s.end - s.start, fx=fx,
                       audio_file=str(wav) if wav else None)

    def open(self, tid: str, n: int) -> None:
        """Start EffectCraft with the project."""
        at, info = self._project(tid, n)
        there = found(self.core.cfg)
        if there is None:
            raise AppError("EffectCraft isn't installed on this computer")
        project = at / Path(info["file"]).name
        if not project.is_file():
            raise NotFoundError("That project isn't there any more")
        _start([str(there[0]), str(project)])

    def delete(self, tid: str, n: int) -> None:
        at, _info = self._project(tid, n)
        try:
            shutil.rmtree(at)
        except OSError as exc:
            raise AppError("Close it in EffectCraft first, then delete it") from exc


def _start(cmd: list[str]) -> None:
    """Start a program that goes on when FansCut is closed."""
    apart: dict[str, Any] = {"start_new_session": True}
    if sys.platform == "win32":
        apart = {"creationflags": subprocess.DETACHED_PROCESS
                 | subprocess.CREATE_NEW_PROCESS_GROUP}
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, **apart)
    except OSError as exc:
        raise AppError(f"EffectCraft didn't start: {exc}") from exc


def _long(s: Segment) -> float:
    """Seconds it takes there: a held picture doesn't come along."""
    return (s.end - s.start) / float(s.fx.get("speed", 1.0))


def _name(title: str) -> str:
    return f"{plan.safe_name(title)}.ecproj"
