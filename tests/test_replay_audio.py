"""Offline replay checks using only synthetic PCM."""

import numpy as np
import pytest

from fanscut.render.replay_audio import RATE, matches


def _noise(seconds: int, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.normal(0, 2500, RATE * seconds).astype("<i2")


def test_distant_replay_at_subframe_offset_with_gain_and_background_change():
    audio = _noise(410)
    # Spans the FFT chunk boundary; neither copy is aligned to a 20 ms frame.
    first, second = 58 * RATE + 125, 380 * RATE + 148
    n = 6 * RATE
    audio[second:second + n] = audio[first:first + n] // 2 + _noise(6, 3) // 10
    [(start, end, earlier)] = matches(audio, lambda: None)
    assert start == pytest.approx(second / RATE, abs=.26)
    assert end == pytest.approx(second / RATE + 6, abs=.26)
    assert start - earlier == pytest.approx((second - first) / RATE)


def test_points_to_both_sides_of_an_inserted_reply():
    audio = _noise(55)
    audio[30 * RATE:33 * RATE] = audio[2 * RATE:5 * RATE]
    audio[39 * RATE:50 * RATE] = audio[6 * RATE:17 * RATE]
    assert matches(audio, lambda: None) == [(30, 33, 2), (39, 50, 6)]


def test_quiet_tones_and_unrelated_audio_are_not_replays():
    assert not matches(np.zeros(RATE * 15, dtype="<i2"), lambda: None)
    t = np.arange(60 * RATE) / RATE
    tone = (5000 * np.sin(2 * np.pi * 430 * t)).astype("<i2")
    assert not matches(tone, lambda: None)
    assert not matches(_noise(30), lambda: None)
    assert not matches(_noise(3), lambda: None)


def test_same_bass_with_different_foreground_is_not_a_replay():
    # The bass is loud enough to dominate ordinary waveform correlation.
    rng = np.random.default_rng(14)
    bass = np.repeat(rng.uniform(98, 270, 100), RATE // 10)
    bed = (6500 * np.sin(2 * np.pi * np.cumsum(bass) / RATE)).astype("<i2")
    audio = np.tile(bed, 2) + _noise(20)
    assert not matches(audio, lambda: None)


def test_cancellation_during_indexing():
    def cancel():
        raise InterruptedError

    with pytest.raises(InterruptedError):
        matches(_noise(7), cancel)
