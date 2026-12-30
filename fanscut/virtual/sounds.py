"""The sound of a few seconds of a film, exact to the sample, and how to make more of it.

A join clip's sound starts and ends in the middle of its neighbours', so it is placed by
counting audio packets, not by time: a file's timestamps are rounded, and being a few
samples off is a click."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..render import ffmpeg
from .check import aac
from .mkv import Frame, Track

PACKETS = (256, 512, 576, 768, 1024, 1152, 1536, 2048)  # samples a packet can hold


@dataclass(frozen=True)
class Codec:
    encoder: str
    raw: str  # ffmpeg's name for a plain stream of its packets
    packet: int  # samples the encoder puts in one
    delay: int  # samples between what goes into the encoder and what comes out decoded
    rates: dict[int, str]  # by number of channels
    extra: tuple[str, ...] = ()


CODECS = {
    "A_AC3": Codec("ac3", "ac3", 1536, 256, {1: "128k", 2: "256k", 6: "448k"}),
    "A_EAC3": Codec("eac3", "eac3", 1536, 256, {1: "128k", 2: "256k", 6: "448k"}),
    "A_DTS": Codec("dca", "dts", 512, 512, {1: "768k", 2: "768k", 6: "1509k"}),
    "A_AAC": Codec("aac", "aac", 1024, 1024, {1: "128k", 2: "192k", 6: "384k"}),
    # packets that borrow room from earlier ones can't follow a cut
    "A_MPEG/L3": Codec("libmp3lame", "mp3", 1152, 1105, {1: "128k", 2: "192k"},
                       ("-reservoir", "0"))}


def _adts(private: bytes, size: int) -> bytes:
    """The header an AAC packet needs outside an MKV."""
    kind, rate, channels, _ = aac(private)
    n = size + 7
    return bytes((0xFF, 0xF1, (kind - 1) << 6 | rate << 2 | channels >> 2,
                  (channels & 3) << 6 | n >> 11, n >> 3 & 0xFF, (n & 7) << 5 | 0x1F, 0xFC))


def decode(binary: str, track: Track, packets: list[Frame]) -> tuple[np.ndarray, int]:
    """(samples by channel, how many each packet holds): packet n starts at n times that."""
    codec = CODECS[track.codec]
    data = b"".join(_adts(track.private, len(p.data)) + p.data for p in packets) \
        if track.codec == "A_AAC" else b"".join(p.data for p in packets)
    level = ["-drc_scale", "0"] if codec.raw in ("ac3", "eac3") else []  # as it was mixed
    raw = ffmpeg.run_piped([binary, "-v", "error", *level, "-f", codec.raw, "-i", "-",
                            "-ac", str(track.channels), "-f", "f32le", "-"], data)
    x = np.frombuffer(raw, np.float32).reshape(-1, track.channels)
    each = len(x) / max(1, len(packets))
    packet = min(PACKETS, key=lambda n: abs(n - each))
    if abs(packet - each) > packet * 0.12:
        raise ValueError("its sound could not be read")
    # a decoder can hold back its first packets, but always gives the last one
    whole = np.zeros((len(packets) * packet, track.channels), np.float32)
    n = min(len(whole), len(x))
    whole[len(whole) - n:] = x[len(x) - n:]
    return whole, packet


def level(codec: str, packet: bytes) -> int | None:
    """The dialogue level an AC3 stream states: receivers turn the sound down by it, so a
    clip has to state the same one."""
    bits = int.from_bytes(packet[:16].ljust(16, b"\0"), "big")

    def at(first: int, n: int) -> int:
        return bits >> (128 - first - n) & ((1 << n) - 1)
    if at(0, 16) != 0x0B77:
        return None
    if codec == "A_EAC3":
        value = at(45, 5)
    else:
        layout, p = at(48, 3), 51
        p += 2 * (layout & 1 and layout != 1) + 2 * bool(layout & 4) + 2 * (layout == 2)
        value = at(p + 1, 5)
    return -value if value else None


def arguments(track: Track, i: int, first: bytes) -> list[str]:
    """ffmpeg's options to make the clip's audio track `i` like `track`. `first`: one of its
    own packets."""
    codec = CODECS[track.codec]
    out = [f"-c:a:{i}", codec.encoder, f"-b:a:{i}", codec.rates[track.channels]]
    for k in range(0, len(codec.extra), 2):
        out += [f"{codec.extra[k]}:a:{i}", codec.extra[k + 1]]
    said = level(track.codec, first) if codec.raw in ("ac3", "eac3") else None
    return [*out, f"-dialnorm:a:{i}", str(said)] if said else out


def cut(x: np.ndarray, first: int, n: int) -> np.ndarray:
    """n samples from `first` on, silent where there are none."""
    out = np.zeros((n, x.shape[1]), np.float32)
    a, b = max(first, 0), min(first + n, len(x))
    if b > a:
        out[a - first:b - first] = x[a:b]
    return out


def hit(mono: np.ndarray, rate: float, first: int, last: int) -> tuple[int, float]:
    """(where, how strong): the sample between two others at which the most notes start at
    once, such as the last chord of the music that ends an episode."""
    n, hop, lag = 512, 96, 4
    x = mono[max(0, first - n):last + n]
    if len(x) < n + hop * (lag + 2):
        return first, 0.0
    windows = np.lib.stride_tricks.sliding_window_view(x, n)[::hop] * np.hanning(n)
    loud = np.log1p(3000 * np.abs(np.fft.rfft(windows, axis=1)) / n)
    rise = np.maximum(loud[lag:] - loud[:-lag], 0).mean(1)
    where = max(0, first - n) + np.arange(len(rise)) * hop + n // 2 + lag * hop
    rise = np.where((where >= first) & (where < last), rise, 0)
    k = int(np.argmax(rise))
    return int(where[k]), float(rise[k])
