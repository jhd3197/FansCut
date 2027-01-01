"""Find repeated audio anywhere in a film without a frame-by-frame similarity matrix.

Index short sequences of spectral peaks. Several hits agreeing on the same
offset suggest a replay. Confirm on the actual waveform so that two different
readings of a line, steady pitches and silence don't count as duplicated audio.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

RATE = 4000  # mono signed 16-bit PCM
_HOP = RATE // 50
_FFT = 256
_CHUNK = 60 * RATE // _HOP
_STEP = RATE // 4


def _peaks(samples: np.ndarray, check: Callable[[], None]) -> np.ndarray:
    """One strongest voice-band frequency per 20 ms, zero for quiet frames."""
    frames = np.lib.stride_tricks.sliding_window_view(samples, _FFT)[::_HOP]
    peaks = np.zeros(len(frames), dtype=np.int32)
    window = np.hanning(_FFT).astype(np.float32)
    for base in range(0, len(frames), _CHUNK):
        check()
        chunk = frames[base:base + _CHUNK].astype(np.float32)
        loud = np.mean(chunk * chunk, axis=1) >= 24**2
        if loud.any():
            # Skip very low frequencies and the edge of the resampling filter.
            spectrum = np.abs(np.fft.rfft(chunk * window))[:, 6:120]
            peaks[base:base + len(chunk)] = np.where(loud, spectrum.argmax(axis=1) + 6, 0)
    return peaks


def _seeds(peaks: np.ndarray, check: Callable[[], None]) -> np.ndarray:
    """Return (coarse lag, later frame) pairs with multiple agreeing landmarks."""
    # Four pitches spaced 100 ms apart, with three different ones at the
    # start. Seven bits hold one FFT bin. Count each sustained key once.
    a, b, c, d = peaks[:-15], peaks[5:-10], peaks[10:-5], peaks[15:]
    good = (a > 0) & (b > 0) & (c > 0) & (d > 0) & (a != b) & (b != c) & (a != c)
    keys = np.where(good, (a << 21) | (b << 14) | (c << 7) | d, 0)
    positions = np.flatnonzero(good & (np.diff(keys, prepend=0) != 0))
    order = positions[np.argsort(keys[positions], kind="stable")]
    keys = keys[order]
    # Bound the fan-out of common sequences. A rare sequence remains indexed
    # across the entire soundtrack even when the two copies are hours apart.
    pairs = []
    n = len(peaks)
    for k in range(1, 5):
        check()
        lag = order[k:] - order[:-k]
        hit = (keys[k:] == keys[:-k]) & (lag >= 3 * RATE // _HOP)
        pairs.append(lag[hit] * n + order[k:][hit])
    # Packed keys sort by lag then occurrence. Require two hits in two seconds.
    offsets = np.sort(np.concatenate(pairs))
    lag, later = np.divmod(offsets, n)
    valid = (np.diff(lag) == 0) & (np.diff(later) <= 2 * RATE // _HOP)
    x, y = lag[1:][valid], later[1:][valid]
    # At most one verification per lag and second of a long repeated passage.
    keep = np.diff(x * n + y // (RATE // _HOP), prepend=-1) != 0
    return np.column_stack((x[keep], y[keep]))


def _similar(left: np.ndarray, right: np.ndarray, threshold: float) -> np.ndarray:
    """Compare loud waveform blocks independently of gain."""
    a, b = (np.mean(x * x, axis=1) for x in (left, right))
    loud = np.minimum(a, b) >= 24**2
    return loud & (np.mean(left * right, axis=1) >= threshold * np.sqrt(a * b))


def _verify(samples: np.ndarray, lag: int, pos: int) -> list[tuple[int, int, int]]:
    """Refine a frame offset to the sample, then compare quarter-second blocks."""
    # Find the exact delay near the promising landmark, even across gain changes.
    start = max(_HOP, min(pos - lag - RATE // 2, len(samples) - lag - RATE - _HOP))
    earlier = samples[start:start + RATE].astype(np.float32)
    later = samples[start + lag - _HOP:start + lag + RATE + _HOP].astype(np.float32)
    if len(later) != RATE + 2 * _HOP:
        return []
    earlier -= earlier.mean()
    lag += int(np.argmax(np.correlate(later, earlier))) - _HOP
    # Use a common grid so overlapping windows can be combined exactly.
    begin = max(0, (pos - lag) // _STEP - 24) * _STEP
    stop = min(begin + 48 * _STEP, (len(samples) - lag) // _STEP * _STEP)
    left = samples[begin:stop].astype(np.float32).reshape(-1, _STEP)
    right = samples[begin + lag:stop + lag].astype(np.float32).reshape(-1, _STEP)
    left -= left.mean(axis=1, keepdims=True)
    right -= right.mean(axis=1, keepdims=True)
    # Matching bass alone can mask different dialogue. Check the faster
    # changes as well, allowing a few missing blocks between spoken words.
    same = _similar(left, right, .60)
    if same.sum() < 9:
        return []
    hits = np.flatnonzero(same & _similar(np.diff(left), np.diff(right), .55))
    result = []
    for run in np.split(hits, np.flatnonzero(np.diff(hits) > 3) + 1):
        if len(run) < 9:
            continue
        first, last = int(run[0]), int(run[-1]) + 1
        if last - first >= 10 and len(run) >= .70 * (last - first):
            result.append((lag, begin + first * _STEP, begin + last * _STEP))
    return result


def _varied(peaks: np.ndarray, start: int, end: int) -> bool:
    """Reject sustained pitches and simple backing loops even at high correlation."""
    counts = np.bincount(peaks[start // _HOP:end // _HOP])[1:]
    # Require at least as much variety as seven equally frequent pitches.
    return bool(counts.sum() ** 2 >= 7 * np.sum(counts**2) > 0)


def matches(samples: np.ndarray, check: Callable[[], None]) -> list[tuple[float, float, float]]:
    """Report (later start, later end, earlier start) in seconds for manual review."""
    if len(samples) < 6 * RATE:
        return []
    peaks = _peaks(samples, check)
    seeds = _seeds(peaks, check)
    found = []
    for i, (lag, pos) in enumerate(seeds):
        if i % 100 == 0:
            check()
        found.extend(_verify(samples, int(lag) * _HOP, int(pos) * _HOP))
    merged: list[tuple[int, int, int]] = []
    for delay, a, b in sorted(found):
        if merged and delay == merged[-1][0] and a <= merged[-1][2]:
            _, a, end = merged.pop()
            b = max(b, end)
        # A cycling sound cannot replay more than the distance between copies.
        merged.append((delay, a, min(b, a + delay)))
    return sorted(((a + d) / RATE, (b + d) / RATE, a / RATE) for d, a, b in merged
                  if _varied(peaks, a, b) and _varied(peaks, a + d, b + d))
