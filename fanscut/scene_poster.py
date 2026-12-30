"""A poster out of a scene. A trailer, a song or a short has no poster of its own, and the one of
the movie it came with says nothing about it, so it gets a picture from its own scenes: the best
of a few looked at, cut to the shape of a poster."""

from __future__ import annotations

import io
import logging
import random
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from marcarr.common.errors import AppError, NotFoundError

from .config import Config
from .render import ffmpeg

log = logging.getLogger("fanscut.posters")

LOOKED_AT = 6  # places looked at for one poster
INSIDE = 24  # places to choose from in a finished movie
GOOD = 0.5  # a score to stop at, when any scene will do
WAIT = 60  # seconds, for one picture
SHORTEST = 0.8  # seconds; a shorter scene is a flash
HEIGHT = 1500
STILL = 1280  # px wide, the picture on the player
SMALL = 320  # px wide, to compare them
DARK = 18  # of 255: a line of a picture no brighter than this belongs to the black bars

Place = tuple[str, float]  # (file, second)


class Cuts(Protocol):
    """What a poster needs to know of the app."""

    cfg: Config
    prober: ffmpeg.Prober

    @property
    def built_in_plex(self) -> Any:
        """The movies made from a cut, wherever they are now."""

    def _timeline_ctx(self, tid: str) -> tuple[dict[str, Any], str, dict[str, Any]]:
        """A cut, its series and its sync report."""

    def kept_scenes(self, doc: dict[str, Any], key: str
                    ) -> tuple[dict[str, tuple[str | None, float | None]],
                               list[dict[str, Any]]]:
        """Its files, and the scenes it takes from them."""

    def _preview_path(self, file: str, what: str, ext: str) -> Path:
        """Where a still of a film is kept."""

    def _keep(self, tmp: Path, out: Path) -> None:
        """Put a finished still in its place."""


def bars(lum: np.ndarray) -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of the picture without its black bars."""
    rows = np.flatnonzero(lum.max(axis=1) > DARK)
    cols = np.flatnonzero(lum.max(axis=0) > DARK)
    h, w = lum.shape
    if not len(rows) or not len(cols):
        return 0, 0, w, h
    return int(cols[0]), int(rows[0]), int(cols[-1]) + 1, int(rows[-1]) + 1


def score(rgb: np.ndarray) -> float:
    """How good a picture is to look at, 0 to 1: light, contrast, colour and detail."""
    px = rgb.astype(np.float32) / 255
    lum = px @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    mean = float(lum.mean())
    light = 1 - min(1.0, abs(mean - 0.42) / 0.42)
    contrast = min(1.0, float(lum.std()) / 0.28)
    rg, yb = px[..., 0] - px[..., 1], (px[..., 0] + px[..., 1]) / 2 - px[..., 2]
    colour = min(1.0, float(np.hypot(rg.std(), yb.std())) / 0.2)
    detail = min(1.0, float(np.abs(np.diff(lum, axis=1)).mean()) / 0.05)
    total = 0.3 * light + 0.2 * contrast + 0.15 * colour + 0.35 * detail
    return total * 0.2 if mean < 0.07 or mean > 0.93 else total


def window(lum: np.ndarray, width: int) -> int:
    """Where a strip `width` wide starts that has the most in it. What is in focus has edges;
    of two places that are as good, the one nearer the middle."""
    w = lum.shape[1]
    if width >= w:
        return 0
    f = lum.astype(np.float32)
    edges = np.zeros(w, dtype=np.float32)
    edges[1:] = np.abs(np.diff(f, axis=1)).mean(axis=0)
    sums = np.convolve(edges, np.ones(width, dtype=np.float32), "valid")
    middle = (w - width) / 2
    near = 1 - 0.35 * np.abs(np.arange(len(sums)) - middle) / max(middle, 1)
    return int(np.argmax(sums * near))


def cropped(data: bytes) -> bytes:
    """A frame as a poster: 2:3, without black bars, as a JPEG."""
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        rgb = im.convert("RGB")
        rgb = rgb.crop(bars(np.asarray(rgb.convert("L"))))
        width = min(rgb.width, round(rgb.height * 2 / 3))
        x = window(np.asarray(rgb.convert("L")), width)
        height = min(rgb.height, round(width * 1.5))
        out = rgb.crop((x, 0, x + width, height)).resize((HEIGHT * 2 // 3, HEIGHT),
                                                         Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        out.save(buf, "JPEG", quality=90)
        return buf.getvalue()


def spread(places: list[Place], n: int) -> list[Place]:
    """n of them, evenly, without the first and the last: those are often black or titles."""
    if len(places) > n + 2:
        places = places[1:-1]
    if len(places) <= n:
        return places
    return [places[int((i + 0.5) * len(places) / n)] for i in range(n)]


def of(data: bytes) -> float:
    """The score of a picture file, its black bars left out."""
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        im.thumbnail((SMALL, SMALL))
        rgb = im.convert("RGB")
        return score(np.asarray(rgb.crop(bars(np.asarray(rgb.convert("L"))))))


class ScenePosters:
    def __init__(self, core: Cuts):
        self.core = core
        self._locks: dict[str, threading.Lock] = {}
        self._lock = threading.Lock()
        self._few = threading.Semaphore(2)  # a page full of new trailers asks for all at once

    @staticmethod
    def wanted(doc: dict[str, Any]) -> bool:
        """A trailer, a song or a short. A movie shows the posters of its films."""
        from .timeline.recipe import cut_type

        return bool(doc.get("extra_of")) or cut_type(doc) != "movie"

    def ensure(self, tid: str, out: Path) -> Path | None:
        """The poster of cut `tid`, made if it isn't there. None when none of its films are here."""
        with self._lock:
            lock = self._locks.setdefault(tid, threading.Lock())
        with lock:
            return out if out.is_file() else self._make(tid, out)

    def another(self, tid: str, out: Path) -> Path:
        """Of another scene, by chance: the first good picture, since someone is waiting."""
        places = self._places_of(tid)
        tries = random.sample(places, min(LOOKED_AT, len(places)))
        found: list[tuple[float, bytes]] = []
        pool = ThreadPoolExecutor(3)
        try:
            for job in as_completed([pool.submit(self._try, p, 0) for p in tries]):
                if data := job.result():
                    found.append((of(data), data))
                    if found[-1][0] >= GOOD:
                        break
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        if not found:
            raise NotFoundError("none of its films are here, so there is no scene to show")
        self._write(out, cropped(max(found, key=lambda x: x[0])[1]))
        return out

    def _make(self, tid: str, out: Path) -> Path | None:
        data = self.best(spread(self._places_of(tid), LOOKED_AT), 0)
        if data is None:
            return None
        self._write(out, cropped(data))
        return out

    def _places_of(self, tid: str) -> list[Place]:
        doc, key, _report = self.core._timeline_ctx(tid)
        film = next(iter(self.core.built_in_plex.built(tid)), None)
        # the finished movie first: it is short, and a long film can be slow to jump around in
        return self.inside(film) or self.places(doc, key, None)

    def inside(self, film: Path | None) -> list[Place]:
        """Places all through a finished movie."""
        long = float(self.core.prober(str(film)).get("duration") or 0) if film else 0
        return [(str(film), long * (i + 0.5) / INSIDE) for i in range(INSIDE)] if long else []

    def _write(self, out: Path, data: bytes) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(f".{uuid.uuid4().hex}.tmp")
        tmp.write_bytes(data)
        self.core._keep(tmp, out)

    def still(self, doc: dict[str, Any], key: str, film: Path | None) -> Path | None:
        """A wide picture of a cut, to show before it plays."""
        looked = spread(self.places(doc, key, film), LOOKED_AT)
        if not looked:
            return None
        out = self.core._preview_path(looked[0][0], f"still|{looked}", "jpg")
        with self._lock:
            lock = self._locks.setdefault(out.name, threading.Lock())
        with lock:
            if not out.is_file():
                data = self.best(looked, STILL)
                if data is None:
                    return None
                self._write(out, data)
        return out

    def best(self, looked: list[Place], width: int) -> bytes | None:
        """The best of these places as a JPEG; None when there is no picture in any."""
        with self._few, ThreadPoolExecutor(3) as pool:
            seen = [(s, p) for s, p in pool.map(self._look, looked) if s >= 0]
            return self._frame(max(seen, key=lambda x: x[0])[1], width) if seen else None

    def places(self, doc: dict[str, Any], key: str, film: Path | None) -> list[Place]:
        """The middle of every scene, in the user's own files, else in the finished movie."""
        files, scenes = self.core.kept_scenes(doc, key)
        out = [(str(files[g["src"]][0]), (float(g["start"]) + float(g["end"])) / 2)
               for g in scenes if files.get(g["src"], (None,))[0]
               and float(g["end"]) - float(g["start"]) >= SHORTEST]
        return out or self.inside(film)

    def _look(self, place: Place) -> tuple[float, Place]:
        data = self._try(place, SMALL)
        return (of(data) if data else -1), place

    def _try(self, place: Place, width: int) -> bytes | None:
        """A frame, or None when there is none or it takes too long."""
        try:
            return self._frame(place, width)
        except (AppError, ffmpeg.FFmpegError, OSError) as exc:
            log.info("no picture from %s at %.1f: %s", Path(place[0]).name, place[1], exc)
            return None

    def _frame(self, place: Place, width: int) -> bytes:
        """One frame as a JPEG; `width` 0 is as big as a poster needs it."""
        file, t = place
        hdr = (self.core.prober(file).get("video") or {}).get("hdr") not in (None, "", "SDR")
        size = f"scale={width}:-2" if width else f"scale=-2:'min({HEIGHT + 500},ih)'"

        def grab(chain: str) -> bytes:
            return ffmpeg.run_capture([
                self.core.cfg.ffmpeg.binary, "-v", "error", "-nostdin", "-ss", f"{t:.3f}",
                "-i", file, "-frames:v", "1", "-vf", chain, "-q:v", "2", "-f", "image2pipe",
                "-c:v", "mjpeg", "-pix_fmt", "yuvj420p", "pipe:1"], timeout=WAIT)

        try:
            data = grab(f"{size},{ffmpeg.HDR_TO_SDR}" if hdr else size)
        except ffmpeg.FFmpegError as exc:
            if not hdr or "timed out" in str(exc):
                raise
            data = grab(size)  # an ffmpeg without zscale
        if not data:
            raise NotFoundError("no frame at that time")
        return data
