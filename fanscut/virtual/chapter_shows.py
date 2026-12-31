"""Local chapter show recipes. Only the CLI can register files for publishing."""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any
from xml.etree import ElementTree as ET

from marcarr.common.errors import AppError, FFmpegError, NotFoundError
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..config import Config
from ..render.ffmpeg import run_capture
from ..render.plan import safe_name
from .chapters import chapter
from .drive import Drive

if TYPE_CHECKING:
    from ..core import Core

IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
MOVIES = {".mp4", ".mov", ".mkv", ".m4v"}


class Volume(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=150)
    file: Path
    poster: Path | None = None
    still: Path | None = None
    chapters: bool = True


class Show(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    title: str = Field(min_length=1, max_length=100)
    volumes: list[Volume] = Field(min_length=1, max_length=99)
    playlist: str = Field(default="", max_length=150)
    shelf: str = Field(default="", max_length=150)
    summary: str = ""
    poster: Path | None = None
    background: Path | None = None
    full_poster: Path | None = None
    stills: Path | None = None

    @field_validator("id")
    @classmethod
    def simple_id(cls, value: str) -> str:
        if not IDENTIFIER.fullmatch(value):
            raise ValueError("use lowercase letters, digits, dashes and underscores for id")
        return value

    @field_validator("title")
    @classmethod
    def folder(cls, value: str) -> str:
        if value != safe_name(value) or value in {".", ".."} or Path(value).is_absolute():
            raise ValueError("use a simple folder name for the show title")
        return value


def store(cfg: Config) -> Path:
    return cfg.data_dir / "chapter-shows"


def save(path: Path, content: bytes, *, public: bool = False) -> None:
    """Readers, including an active mount, see only complete files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Plex may run as another user. Apply the normal umask to media sidecars,
    # keeping recipes and drive manifests private regardless of that mask.
    tmp = path.parent / f".{secrets.token_hex(16)}.tmp"
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666 if public else 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def from_folder(folder: Path) -> Show:
    """Take only sibling films. A local playlist can reserve a missing volume's place."""
    folder = folder.resolve()
    title = folder.name
    name = re.sub("[^a-z0-9]+", "-", title.lower())[:64].strip("-")
    playlist = folder / f"{title}.m3u8"
    if playlist.is_file():
        entries = [s.strip() for s in playlist.read_text(encoding="utf-8-sig").splitlines()
                   if s.strip() and not s.lstrip().startswith("#")]
        if any(re.search(r"[\\/:]", s) or s in (".", "..") for s in entries):
            raise AppError("The playlist must contain just file names from this folder")
        files = [folder / s for s in entries]
    else:
        files = sorted((p for p in folder.iterdir()
                        if p.suffix.lower() in MOVIES and p.is_file()),
                       key=lambda p: [int(s) if s.isdigit() else s
                                      for s in re.split(r"([0-9]+)", p.name.casefold())])
    if not files or len(set(files)) != len(files) or len(files) > 99:
        raise AppError("Choose a show folder containing 1 to 99 distinct volume files")
    if any(p.resolve().parent != folder or p.suffix.lower() not in MOVIES for p in files):
        raise AppError("Use local MP4, MOV, M4V or MKV volumes in this folder")
    volumes = []
    for i, f in enumerate(files, 1):
        label = f.stem.removeprefix(title + " ").strip(" -") or f.stem
        cover = folder / f"volume-{i}.jpg"
        volumes.append(Volume(title=label, file=f, poster=cover if cover.is_file()
                              else f.with_suffix(".jpg")))
    return Show(id=name, title=title, volumes=volumes, poster=folder / "poster.jpg",
                background=folder / "background.jpg", stills=folder / "stills",
                shelf=f"{title} · Volumes")


def register(cfg: Config, recipe: Path) -> Show:
    """Accept a trusted local manifest, with paths relative to the file."""
    show = (from_folder(recipe) if recipe.is_dir()
            else Show.model_validate_json(recipe.read_bytes()))

    def local(p: Path | None) -> Path | None:
        return (recipe.parent / p).resolve() if p else None

    def picture(p: Path | None) -> Path | None:
        path = local(p)
        if path and path.suffix.lower() not in {".jpg", ".jpeg"}:
            raise AppError("Choose a JPEG file for the artwork")
        return path

    for v in show.volumes:
        v.file = (recipe.parent / v.file).resolve()
        if v.file.suffix.lower() not in MOVIES:
            raise AppError("Choose a local MP4, MOV, M4V or MKV volume")
        v.poster, v.still = picture(v.poster), picture(v.still)
    show.poster, show.background = picture(show.poster), picture(show.background)
    show.full_poster, show.stills = picture(show.full_poster), local(show.stills)
    if len({v.file for v in show.volumes}) != len(show.volumes):
        raise AppError("A volume file can appear only once")
    for p in store(cfg).glob("*.json"):
        other = Show.model_validate_json(p.read_bytes())
        if (show.id == other.id) != (show.title.casefold() == other.title.casefold()):
            raise AppError("A chapter show already uses that id or folder")
        if (show.id == other.id and (store(cfg) / "managed" / p.name).exists()
                and [v.file for v in show.volumes[:len(other.volumes)]]
                != [v.file for v in other.volumes]):
            raise AppError("Keep published volume paths in their original order. "
                           "Add new volumes at the end")
    save(store(cfg) / f"{show.id}.json", show.model_dump_json(indent=2).encode())
    return show


def recipe(cfg: Config, name: str) -> Show:
    if IDENTIFIER.fullmatch(name):
        path = store(cfg) / f"{name}.json"
        if path.is_file():
            return Show.model_validate_json(path.read_bytes())
    raise NotFoundError("No chapter show with that id")


@dataclass(frozen=True)
class Episode:
    title: str
    start: int
    end: int


@lru_cache(maxsize=128)
def _probe(probe: str, path: Path, size: int, modified: int) -> tuple[Episode, ...]:
    raw = run_capture([probe, "-v", "error", "-of", "json", "-show_chapters",
                       "-show_entries", "format=duration", str(path)], timeout=30)
    doc = json.loads(raw)
    duration = round(float(doc["format"]["duration"]) * 1000)
    result: list[Episode] = []
    for n, ch in enumerate(doc.get("chapters", []), 1):
        start, end = (round(float(ch[k]) * 1000) for k in ("start_time", "end_time"))
        if start < 0 or end <= start or end > duration + 100 or (
                result and start < result[-1].end):
            raise ValueError("Chapter times overlap or fall outside the volume")
        title = str(ch.get("tags", {}).get("title") or f"Chapter {n}")
        result.append(Episode(title, start, end))
    for ep in result:
        chapter(path, ep.start, ep.end)
    return tuple(result)


@dataclass(frozen=True)
class Choice:
    number: int
    volume: Volume
    mode: str
    reason: str = ""
    episodes: tuple[Episode, ...] = ()

    def view(self) -> dict[str, Any]:
        return {"number": self.number, "title": self.volume.title, "mode": self.mode,
                "reason": self.reason, "episodes": len(self.episodes)}


def plan(cfg: Config, show: Show, problem: str = "") -> list[Choice]:
    """Keep the declared positions even if a volume is missing."""
    out = []
    for n, v in enumerate(show.volumes, 1):
        if not v.file.is_file():
            out.append(Choice(n, v, "missing", "The volume file is missing"))
            continue
        reason = problem if v.chapters else "Full volume only by request"
        if not reason:
            try:
                st = v.file.stat()
                eps = _probe(cfg.ffmpeg.probe_binary, v.file, st.st_size, st.st_mtime_ns)
                if len(eps) >= 2:
                    out.append(Choice(n, v, "chapters", episodes=eps))
                    continue
                reason = "Fewer than two chapter markers"
            except (KeyError, TypeError, OSError, FFmpegError, OverflowError):
                reason = "Could not read chapter times"
            except ValueError as exc:
                reason = str(exc)
        out.append(Choice(n, v, "full", reason))
    return out


def nfo(tag: str, **values: str | int) -> str:
    node = ET.Element(tag)
    for k, v in values.items():
        ET.SubElement(node, k).text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(v))
    return ET.tostring(node, encoding="unicode")


def active(cfg: Config, name: str) -> Path:
    if not IDENTIFIER.fullmatch(name):
        raise NotFoundError("Unknown show")
    return store(cfg) / "active" / f"{name}.json"


def directory(show: Show, choices: list[Choice]) -> dict[str, dict[str, Any]]:
    """Exactly these names can be served. Never interpret a URL as a local file path."""
    result: dict[str, dict[str, Any]] = {}
    for item in choices:
        if item.mode != "chapters":
            continue
        i, v = item.number, item.volume
        files: dict[str, Any] = {}
        result[f"Season {i:02d}"] = files
        files["season.nfo"] = {"xml": nfo("season", title=v.title, seasonnumber=i)}
        if v.poster and v.poster.is_file():
            files[f"Season{i:02d}.jpg"] = {"image": str(v.poster)}
        st = v.file.stat()
        for j, ep in enumerate(item.episodes, 1):
            code = f"S{i:02d}E{j:02d}"
            stem = f"{show.title} - {code}"
            files[stem + ".mkv"] = dict(file=str(v.file), size=st.st_size,
                                         modified=st.st_mtime_ns, start=ep.start, end=ep.end)
            files[stem + ".nfo"] = {"xml": nfo("episodedetails", title=ep.title, season=i,
                                               episode=j, showtitle=show.title)}
            if (show.stills and (pic := show.stills / f"{code}.jpg").is_file()
                    and not pic.is_symlink()):
                files[stem + ".jpg"] = {"image": str(pic)}
    return result


class ChapterDrive(Drive):
    """A second read-only mount keeps TV episodes out of the movie scanner."""

    def __init__(self, core: Core):
        super().__init__(core)
        self.publish_lock = threading.Lock()

    @property
    def _file(self) -> Path:
        return store(self.core.cfg) / "mount" / "drive.json"

    @property
    def _log(self) -> Path:
        return self._file.with_suffix(".log")

    @property
    def _mount_dir(self) -> Path:
        return store(self.core.cfg) / "drive"

    def address(self) -> str:
        self.listening = self.core.in_plex.drive.listening
        return super().address().removesuffix("virtual/drive/") + "chapter-files/"

    def available(self) -> list[str]:
        return sorted(p.stem for p in (store(self.core.cfg) / "active").glob("*.json")
                      if IDENTIFIER.fullmatch(p.stem))

    def ours(self, at: str) -> bool:
        return self.running() and bool(at) and bool(self.names(at) & set(self.available()))

    def revive(self) -> None:
        saved = self.saved()
        if saved["on"] and saved["at"] and self.available() and not self.missing():
            threading.Thread(target=self._again, args=(saved["at"],), daemon=True,
                             name="fanscut-chapter-drive").start()

    def problem(self) -> str:
        missing = self.missing()
        if missing:
            return "Missing " + " and ".join(m["name"] for m in missing)
        if self.shut_out():
            return "Plex cannot read this virtual drive"
        return ""

    def overview(self) -> dict[str, Any]:
        cfg, plex = self.core.cfg, self.core.in_plex
        shows = []
        for path in sorted(store(cfg).glob("*.json")):
            show = recipe(cfg, path.stem)
            choices = plan(cfg, show, self.problem())
            shows.append({"id": show.id, "title": show.title,
                          "volumes": [c.view() for c in choices],
                          "published": (store(cfg) / "published" / path.name).is_file()})
        return {"shows": shows, "drive": self.running(),
                "plex": plex.set_up() and plex.here()}
