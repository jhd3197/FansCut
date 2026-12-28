"""Scene anchors: lossy cut-point fingerprints that survive different releases.

Raw timestamps only work for someone with the author's exact files. An anchor
is a small non-invertible hash of the content around a cut point: 8 s of audio
binarised Haitsma–Kalker style ("a1:"), or 8 s of video as dHashes ("v1:" for
dubs, where the dialogue track differs). On import the anchor is slid across
the user's own file and the cut is re-timed to where it matches.

Nothing here can be turned back into watchable content: 10 audio frames/s at
1 bit per band-difference, 4 video frames/s at 64 bits each.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import subprocess
from collections.abc import Callable
from typing import Any

import numpy as np
from marcarr.common.db import Database
from marcarr.common.errors import AppError, FFmpegError
from numpy.lib.stride_tricks import sliding_window_view

from .. import procs
from ..config import FFmpegCfg, FingerprintCfg
from ..fingerprint.audio import features
from ..render import ffmpeg
from ..render.plan import ON_CARD

WINDOW = 4.0  # seconds each side of the cut point
AUDIO_FPS = 10  # fingerprint/audio.py frame rate
VIDEO_FPS = 4
PHASES = 6  # looked for between those too: a moving picture is another one a frame later
AUDIO_BER_MAX = 0.32  # accept an audio match under this bit error rate; wrong places: 0.45+
VIDEO_DIST_MAX = 5.0  # true dHash matches score <1; unrelated content ~9+ (tuned on fixtures)
VIDEO_CLEAR = 1.0  # and it must fit that much better than any place a second or more away
SEARCH = 90.0  # seconds either side of the recipe time to search
NEAR = 4.0  # ... and first of all: most copies of a film are cut alike
BARS = "cropdetect=limit=0.094:round=16:reset=0"  # as ffmpeg.detect_crop looks for them


# -- audio anchors -------------------------------------------------------------
def binarize(feats: np.ndarray) -> np.ndarray:
    """(n, 40) features -> (n-2, 39) bits: sign of the band-difference change.

    Adjacent frames are averaged first: without it, codec seek jitter flips
    near-zero differences and the same file matches at ~0.23 BER instead of ~0.18.
    """
    if len(feats) > 2:
        feats = (feats[:-1] + feats[1:]) / 2
    d = feats[:, :-1] - feats[:, 1:]
    return (d[1:] - d[:-1] > 0).astype(np.uint8)


def encode_bits(bits: np.ndarray, prefix: str) -> str:
    return f"{prefix}:" + base64.b64encode(np.packbits(bits).tobytes()).decode()


def decode_bits(s: str, cols: int) -> np.ndarray:
    raw = base64.b64decode(s[3:])
    bits = np.unpackbits(np.frombuffer(raw, dtype=np.uint8))
    bits = bits[:bits.size - bits.size % cols]  # drop packbits' zero padding
    if bits.size == 0:
        raise AppError(f"anchor {s[:3]}… decodes to nothing")
    return bits.reshape(-1, cols)


def audio_anchor(feats: np.ndarray) -> str:
    return encode_bits(binarize(feats), "a1")


def match_audio(anchor: np.ndarray, hay: np.ndarray) -> tuple[int, float]:
    """Slide (m,39) anchor bits over (n,39) hay bits -> (best frame, bit error rate)."""
    m = len(anchor)
    if len(hay) < m or m == 0:
        return -1, 1.0
    wins = sliding_window_view(hay, m, axis=0)  # (n-m+1, 39, m)
    bers = (wins != anchor.T[None]).mean(axis=(1, 2))
    best = int(np.argmin(bers))
    return best, float(bers[best])


# -- video anchors ---------------------------------------------------------------
def dhash64(gray: np.ndarray) -> np.uint64:
    """One (8, 9) grayscale frame -> 64-bit difference hash."""
    diff = (gray[:, 1:] > gray[:, :-1]).astype(np.uint8).reshape(64)
    return np.packbits(diff).view(np.uint64)[0]


def video_hashes(frames: np.ndarray) -> np.ndarray:
    """(n, 8, 9) uint8 frames -> (n,) uint64 hashes."""
    return np.array([dhash64(f) for f in frames], dtype=np.uint64)


def _popcount(x: np.ndarray) -> np.ndarray:
    """Bit count per uint64 element, any shape."""
    b = np.ascontiguousarray(x).view(np.uint8).reshape(*x.shape, 8)
    return np.unpackbits(b, axis=-1).sum(axis=-1)


def encode_hashes(hashes: np.ndarray) -> str:
    """(n,) uint64 -> "v1:<base64>"; big-endian so recipes cross machines."""
    return "v1:" + base64.b64encode(hashes.astype(">u8").tobytes()).decode()


def decode_hashes(s: str) -> np.ndarray:
    return np.frombuffer(base64.b64decode(s[3:]), dtype=">u8").astype(np.uint64)


def match_video(anchor: np.ndarray, hay: np.ndarray) -> tuple[int, float]:
    """Slide (m,) uint64 hashes over (n,) -> (best frame, mean bit distance). -1 when other
    places fit as well: a picture that hardly changes says nothing about the moment."""
    m = len(anchor)
    if len(hay) < m or m == 0:
        return -1, 64.0
    wins = sliding_window_view(hay, m)  # (n-m+1, m)
    dists = _popcount(np.bitwise_xor(wins, anchor[None, :])).mean(axis=1)
    best = int(np.argmin(dists))
    others = dists[np.abs(np.arange(len(dists)) - best) > VIDEO_FPS]
    if len(others) and others.min() < dists[best] + VIDEO_CLEAR:
        return -1, float(dists[best])
    return best, float(dists[best])


# -- making anchors (author side) ------------------------------------------------
class AnchorCache:
    """SQLite cache: file identity + cut position + kind -> anchor string."""

    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def key(path: str, t: float, kinds: tuple[str, ...]) -> str | None:
        try:
            st = os.stat(path)
        except OSError:
            return None
        raw = f"{path}|{st.st_mtime}|{st.st_size}|{t:.2f}|{''.join(sorted(kinds))}"
        return hashlib.sha256(raw.encode()).hexdigest()

    def get(self, path: str, t: float, kinds: tuple[str, ...]) -> dict[str, str] | None:
        k = self.key(path, t, kinds)
        row = self.db.one("SELECT value FROM anchor_cache WHERE key = ?", (k,)) if k else None
        if row is None:
            return None
        return {v.split(":", 1)[0]: v for v in row["value"].split("\n")}

    def put(self, path: str, t: float, anchors: dict[str, str]) -> None:
        kinds = tuple(anchors)
        k = self.key(path, t, kinds)
        if k:
            self.db.execute("INSERT OR REPLACE INTO anchor_cache (key, value) VALUES (?,?)",
                            (k, "\n".join(anchors[k2] for k2 in sorted(kinds))))


def _audio_at(ff: FFmpegCfg, path: str, t: float, fp: FingerprintCfg) -> np.ndarray:
    # decode a little past the window: features() loses ~0.2 s to its FFT padding,
    # and the anchor must cover the cut point symmetrically
    start = max(t - WINDOW, 0.0)
    pcm = ffmpeg.decode_audio(ff, path, start, 2 * WINDOW + 0.35, fp.sample_rate)
    return features(pcm, fp.sample_rate)[:int(2 * WINDOW * AUDIO_FPS)]


_bars: dict[str, str] = {}  # file -> its black bars, as last seen


def _look(ff: FFmpegCfg, path: str, start: float, bars: str | None
          ) -> tuple[str | None, np.ndarray]:
    """(the black bars of these seconds, the pictures without `bars`). Both come from one read:
    ffmpeg.detect_crop and then ffmpeg.decode_video would decode a 4K film twice."""
    def read(how: list[str]) -> tuple[str | None, np.ndarray]:
        cmd = [ff.binary, "-v", "info", *how, "-ss", f"{start:.3f}", "-t", f"{2 * WINDOW:.3f}",
               "-i", path, "-an", "-vf", BARS, "-f", "null", "-",
               "-an", "-vf", (f"crop={bars}," if bars else "")
               + f"fps={VIDEO_FPS},scale=9:8,format=gray", "-f", "rawvideo", "-"]
        try:
            proc = procs.run(cmd, 300)
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            raise FFmpegError(f"{ff.binary} could not read {path}") from exc
        if proc.returncode != 0:
            raise FFmpegError(f"{ff.binary} exited {proc.returncode} on the pictures of {path}")
        seen = re.findall(rb"crop=(\d+:\d+:\d+:\d+)", proc.stderr)
        return (seen[-1].decode() if seen else None,
                np.frombuffer(proc.stdout, dtype=np.uint8).reshape(-1, 8, 9))

    if ff.nvenc and ffmpeg.card_works(ff):  # the same pictures, several times faster for AV1
        try:
            found = read(ON_CARD)
            if len(found[1]):
                return found
        except FFmpegError:
            pass  # not every card reads AV1
    return read([])


def _video_anchor(ff: FFmpegCfg, path: str, t: float) -> str:
    start = max(t - WINDOW, 0.0)
    film = AnchorCache.key(path, 0.0, ()) or path
    guess = _bars.get(film)
    bars, frames = _look(ff, path, start, guess)
    if bars != guess:
        frames = _look(ff, path, start, bars)[1]
        if bars:
            _bars[film] = bars
    return encode_hashes(video_hashes(frames))


def make_anchors(ff: FFmpegCfg, path: str, t: float, fp: FingerprintCfg,
                 kinds: tuple[str, ...] = ("a", "v"),
                 cache: AnchorCache | None = None) -> dict[str, str]:
    """Anchors for a cut at t seconds in the author's file."""
    if cache:
        hit = cache.get(path, t, kinds)
        if hit and all(k in hit for k in kinds):
            return hit
    out: dict[str, str] = {}
    if "a" in kinds:
        out["a"] = audio_anchor(_audio_at(ff, path, t, fp))
    if "v" in kinds:
        out["v"] = _video_anchor(ff, path, t)
    if cache:
        cache.put(path, t, out)
    return out


# -- matching on import (user side) ------------------------------------------------
def _video_at(ff: FFmpegCfg, path: str, start: float, duration: float) -> np.ndarray:
    crop = ffmpeg.detect_crop(ff, path, start, min(duration, 60.0))
    return ffmpeg.decode_video(ff, path, start, duration, VIDEO_FPS * PHASES, crop)


def find_in_file(ff: FFmpegCfg, fp: FingerprintCfg, path: str, t: float,
                 anchors: dict[str, str], search: float = SEARCH,
                 widen: bool = True) -> dict[str, Any]:
    """Locate the recipe's cut time t in the user's file.

    Returns {time, offset, method, confidence}. method is audio | video | none.
    """
    audio_bits = decode_bits(anchors["a"], 39) if "a" in anchors else None
    video_bits = decode_hashes(anchors["v"]) if "v" in anchors else None
    # how far into the anchor the cut is: less than half for one near the file's beginning
    lead = min(t, WINDOW)

    def hear(start: float, duration: float) -> dict[str, Any] | None:
        if audio_bits is not None:
            pcm = ffmpeg.decode_audio(ff, path, start, duration, fp.sample_rate)
            pos, ber = match_audio(audio_bits, binarize(features(pcm, fp.sample_rate)))
            if pos >= 0 and ber <= AUDIO_BER_MAX:
                hit = start + lead + pos / AUDIO_FPS
                return {"time": round(hit, 2), "offset": round(hit - t, 2),
                        "method": "audio", "confidence": round(1 - ber / AUDIO_BER_MAX, 3)}
        return None

    def look(start: float, duration: float) -> dict[str, Any] | None:
        if video_bits is not None:
            frames = _video_at(ff, path, start, duration)
            hashes = video_hashes(frames)
            tried = [(*match_video(video_bits, hashes[p::PHASES]), p) for p in range(PHASES)]
            pos, dist, phase = min((x for x in tried if x[0] >= 0), key=lambda x: x[1],
                                   default=(-1, 64.0, 0))
            if pos >= 0 and dist <= VIDEO_DIST_MAX:
                # ffmpeg takes the last picture before the next half step. With the longer steps
                # of an anchor that is 2 phases later in the film.
                hit = start + lead + (pos + (phase - (PHASES // 2 - 1)) / PHASES) / VIDEO_FPS
                return {"time": round(hit, 2), "offset": round(hit - t, 2),
                        "method": "video", "confidence": round(1 - dist / VIDEO_DIST_MAX, 3)}
        return None

    def around(reach: float) -> tuple[float, float]:
        return max(t - reach - WINDOW, 0.0), 2 * (reach + WINDOW)

    found = (hear(*around(NEAR)) or hear(*around(search))
             or look(*around(NEAR)) or look(*around(search)))
    if found is None and widen:
        try:
            total = float(ffmpeg.probe(ff, path).get("duration") or 0.0)
        except AppError:
            total = 0.0
        if total > around(search)[1]:
            found = hear(0.0, total) or look(0.0, total)
    if found is None:
        return {"time": t, "offset": None, "method": "none", "confidence": 0.0}
    return found


# -- reconciling one episode's boundaries --------------------------------------------
DRIFT_MIN = 0.5 / 60  # 0.5 s of drift per minute of runtime = a speedup
OUTLIER_S = 1.0


def reconcile(boundaries: list[dict[str, Any]]) -> dict[str, Any]:
    """One episode's boundary matches -> corrected times with a strategy.

    boundaries: [{"t": recipe time, "offset": float|None, "confidence": 0..1}, ...]
    Most releases have one constant offset (median wins, outliers flagged). Steady
    drift gets a linear fit (PAL speedup). A mid-episode jump (ads cut out) falls
    back to per-boundary offsets. Unmatched boundaries take the episode model.
    """
    matched = [(b["t"], b["offset"]) for b in boundaries if b.get("offset") is not None]
    strategy = "raw"
    model: Any = None
    median = 0.0
    if matched:
        ts = np.array([m[0] for m in matched])
        offs = np.array([m[1] for m in matched])
        median = float(np.median(offs))
        strategy, model = "constant", (lambda t, m=median: m)
        if len(matched) >= 3:
            a, b = np.polyfit(ts, offs, 1)
            if abs(a) > DRIFT_MIN and np.abs(offs - (a * ts + b)).max() < 2 * OUTLIER_S:
                strategy, model = "linear", (lambda t, a=a, b=b: a * t + b)
        if strategy == "constant":
            inliers = int((np.abs(offs - median) <= OUTLIER_S).sum())
            if inliers * 2 < len(matched):
                # no majority cluster: the release has a mid-episode jump
                strategy = "per-boundary"
    out = []
    for bnd in boundaries:
        t, off = bnd["t"], bnd.get("offset")
        if strategy == "per-boundary":
            corrected = t + (off if off is not None else median)
            outlier = False
            own = off is not None
        elif model is not None:
            model_off = model(t)
            own = off is not None and abs(off - model_off) <= OUTLIER_S
            corrected = t + (off if own else model_off)
            outlier = bool(off is not None and not own)
        else:
            corrected, own, outlier = t, False, False
        out.append({**bnd, "offset": off if off is not None else None,
                    "corrected": round(float(corrected), 2),
                    "outlier": outlier,
                    "low_confidence": not own or bnd.get("confidence", 0) < 0.3})
    return {"strategy": strategy, "boundaries": out}


# -- a whole film's cut points at once -------------------------------------------------
FINE = 0.2  # a match is up to this far off: it is looked for in steps of 0.1 or 0.25 s
LOOKS = 9  # cut points whose sound is looked at closely: enough for a median
FRAMES = 5  # ... and whose picture is, to find the frame


def close_look(ff: FFmpegCfg, fp: FingerprintCfg, path: str, t: float, offset: float,
               anchor: str) -> float | None:
    """The offset of an audio match to a hundredth of a second: the anchor is made again from
    the user's file, a little earlier and later each time, until it is most like the author's."""
    want = decode_bits(anchor, 39)
    start = max(t - WINDOW, 0.0) + offset - FINE
    if start < 0:
        return None
    try:
        pcm = ffmpeg.decode_audio(ff, path, start, 2 * WINDOW + 0.35 + 2 * FINE, fp.sample_rate)
    except AppError:
        return None
    size, step = int((2 * WINDOW + 0.35) * fp.sample_rate), fp.sample_rate // 100
    wrong = []
    for k in range(round(2 * FINE * 100) + 1):
        bits = binarize(features(pcm[k * step:k * step + size], fp.sample_rate)[:len(want) + 2])
        if len(bits) != len(want):
            break
        wrong.append(float((bits != want).mean()))
    if not wrong or min(wrong) > AUDIO_BER_MAX:
        return None
    return round(offset - FINE + int(np.argmin(wrong)) / 100, 3)


def agreed(places: list[tuple[int, float]]) -> float:
    """How many frames, from what each place says and how clearly it says it. A picture that
    hardly moves fits several frames about as well, so it has little say.

    A whole number where the places agree. They don't when the frames of the two files fall
    between each other: then it is the average."""
    middle = float(np.median([n for n, _ in places]))
    near = [(n, clear) for n, clear in places if abs(n - middle) <= 1]
    said = [clear for _, clear in near]
    if not sum(said):
        return middle
    n = float(np.average([n for n, _ in near], weights=said))
    return float(round(n)) if abs(n - round(n)) < 0.1 else n


def frames_moved(ff: FFmpegCfg, path: str, fps: float, about: int, reach: int,
                 marks: list[tuple[float, str]]) -> float | None:
    """How many frames the picture has moved, `about` give or take `reach`. Sound can't tell:
    in many files it starts some hundredths of a second before or after the picture."""
    def movement(mark: str) -> float:
        h = decode_hashes(mark)
        return float(_popcount(np.bitwise_xor(h[1:], h[:-1])).mean()) if len(h) > 1 else 0.0

    best = []
    # a still picture fits every frame: take the places where the most happens
    for t, mark in sorted(marks, key=lambda m: -movement(m[1]))[:FRAMES]:
        want, first = decode_hashes(mark), max(t - WINDOW, 0.0)
        wrong: dict[int, float] = {}
        try:
            crop = ffmpeg.detect_crop(ff, path, max(first + about / fps, 0.0), 2 * WINDOW)
            for n in range(about - reach, about + reach + 1):
                if first + n / fps < 0:
                    continue
                got = video_hashes(ffmpeg.decode_video(ff, path, first + n / fps, 2 * WINDOW,
                                                       VIDEO_FPS, crop))
                m = min(len(got), len(want))
                if m:
                    wrong[n] = float(_popcount(np.bitwise_xor(got[:m], want[:m])).mean())
        except AppError:
            continue
        # black fits all of them alike: then it is where the sound says
        n = min(wrong, key=lambda n: (wrong[n], abs(n - about)), default=about)
        if wrong and wrong[n] <= VIDEO_DIST_MAX:
            others = [w for m, w in wrong.items() if m != n]
            best.append((n, min(others) - wrong[n] if others else 0.0))
    return agreed(best) if best else None


def recheck(ff: FFmpegCfg, fp: FingerprintCfg, path: str, b: dict[str, Any],
            marks: dict[str, str], moved: float) -> dict[str, Any]:
    """A cut point that was found away from where all the others say it is. Silence is found
    anywhere, and so is music that comes back: when the sound is there as well, that's it."""
    if close_look(ff, fp, path, b["t"], moved, marks["a"]) is None:
        return b
    return {**b, "time": round(b["t"] + moved, 2), "offset": round(moved, 2), "outlier": False,
            "low_confidence": b["confidence"] < 0.3}


def settle(ff: FFmpegCfg, fp: FingerprintCfg, path: str, rec: dict[str, Any],
           marks: list[dict[str, str] | None]) -> tuple[dict[str, Any], Callable[[float], float]]:
    """reconcile() for a cut that takes many scenes from one file: (the report, how far any
    other moment of that file has moved).

    One match is a tenth of a second coarse. That is two or three frames: each cut would show
    a flash of the next shot, and scenes that follow on would repeat or lose a bit. So the
    cut points that agree all move by the same number of frames, which is none in the release
    the cut was made from. `marks`: the anchors, in the order of the cut points.
    """
    bounds = rec["boundaries"]
    found = [b for b in bounds if b["offset"] is not None]
    if not found:
        return rec, lambda t: 0.0
    if rec["strategy"] == "per-boundary":
        ts, offs = (np.array([b[k] for b in found]) for k in ("t", "offset"))
        return rec, lambda t: float(offs[np.abs(ts - t).argmin()])
    if rec["strategy"] == "linear":
        a, b0 = np.polyfit([b["t"] for b in found], [b["offset"] for b in found], 1)

        def moved(t: float) -> float:
            return float(a * t + b0)
    else:
        middle = float(np.median([b["offset"] for b in found]))
        near = sorted(((b, m) for b, m in zip(bounds, marks, strict=True)
                       if m and b["offset"] is not None
                       and abs(b["offset"] - middle) <= FINE + 0.1),
                      key=lambda p: -p[0]["confidence"])
        heard = [p for p in near if p[0]["method"] == "audio"]
        looks = [x for b, m in heard[:LOOKS]
                 if (x := close_look(ff, fp, path, b["t"], b["offset"], m["a"])) is not None]
        # without a look only pictures matched, as in a dub
        shift = float(np.median(looks)) if looks else middle
        try:
            fps = float((ffmpeg.probe(ff, path).get("video") or {}).get("fps") or 0)
        except AppError:
            fps = 0.0
        if looks and abs(shift) < 0.005:
            shift = 0.0  # the very same sound
        elif fps > 0:
            about = round(shift * fps)
            frame = frames_moved(ff, path, fps, about, 2 if looks else round(fps / VIDEO_FPS),
                                [(b["t"], m["v"]) for b, m in near if "v" in m])
            shift = (about if frame is None else frame) / fps
            if frame is None and abs(shift) <= FINE:
                shift = 0.0

        def moved(t: float) -> float:
            return shift
    bounds = [recheck(ff, fp, path, b, m, moved(b["t"])) if b["outlier"] and m and "a" in m else b
              for b, m in zip(bounds, marks, strict=True)]
    out = [b if b["offset"] is not None and abs(b["offset"] - moved(b["t"])) > FINE + 0.1
           and not b["outlier"] else {**b, "corrected": round(b["t"] + moved(b["t"]), 3)}
           for b in bounds]
    return {**rec, "boundaries": out}, moved
