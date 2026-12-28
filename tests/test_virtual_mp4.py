"""MP4 films in virtual movies: each is read as the MKV it could have been, and ffmpeg says
whether that is the same film."""

import struct
import subprocess
from pathlib import Path

import pytest

from fanscut.virtual import mkv, mp4
from fanscut.virtual.check import check
from fanscut.virtual.fit import Fit
from tests.conftest import needs_ffmpeg
from tests.test_virtual import (
    HASH,
    X264,
    X265,
    area,
    as_film,
    film,
    fit_part,
    frames,
    packets,
    part,
    write,
)

HVC1 = (*X265, "-tag:v", "hvc1")


def mp4_film(path: Path, *, extra=(), **kw) -> Path:
    """The same little film in an MP4, subtitles included."""
    return film(path, extra=("-c:s", "mov_text", *extra), **kw)


def as_mkv(path: Path) -> Path:
    """What `mkv.py` sees of an MP4, written down."""
    out = path.with_name(f"{path.stem} as mkv.mkv")
    with mkv._open(str(path)) as f:
        out.write_bytes(f.read())
    return out


def timed(path: Path, stream: str) -> list[tuple[int, str]]:
    """(ms, hash) of each decoded frame."""
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", stream,
                        "-fps_mode", "passthrough", "-f", "framemd5", "-"],
                       capture_output=True, text=True, check=True)
    lines = r.stdout.splitlines()
    num, den = map(int, next(x for x in lines if x.startswith("#tb")).split(":")[1].split("/"))
    rows = [x.split(",") for x in lines if x and x[0] != "#"]
    return [(round(int(x[2]) * num / den * 1000), x[HASH].strip()) for x in rows]


def edit(path: Path, name: bytes, change) -> None:
    """Change a box's contents in place."""
    b = bytearray(path.read_bytes())
    at = b.index(name, b.index(b"moov")) + 4
    change(memoryview(b)[at:])
    path.write_bytes(b)


@needs_ffmpeg
@pytest.mark.parametrize("video, audio, extra", [
    ((*X264, "-bf", "2"), "aac", ()),
    ((*X264, "-bf", "2"), "ac3", ("-movflags", "+faststart")),
    ((*HVC1,), "eac3", ()),
    ((*X264, "-bf", "0"), "libmp3lame", ()),
    ((*X264, "-bf", "2"), "aac", ("-use_editlist", "0")),
], ids=["aac", "ac3-index-first", "hevc-eac3", "mp3", "no-edit-list"])
def test_an_mp4_reads_as_the_same_film_in_an_mkv(tmp_path, video, audio, extra):
    one = mp4_film(tmp_path / "Harbor Lights.mp4", video=video, audio=(audio, audio),
                   extra=extra)
    out = as_mkv(one)
    # every picture, at the moment ffmpeg shows it
    want, got = timed(one, "0:v:0"), timed(out, "0:v:0")
    assert len(got) == 192 and [h for _, h in got] == [h for _, h in want]
    assert max(abs(a - b) for (a, _), (b, _) in zip(got, want, strict=True)) <= 1
    # all sound from the beginning on; an encoder's run-up is left out
    for stream in ("0:a:0", "0:a:1"):
        want, got = packets(one, stream), packets(out, stream)
        assert len(want) - len(got) <= 2 and want[-len(got):] == got
    texts = [subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-map", "0:s:0", "-f", "srt",
                             "-"], capture_output=True, text=True, check=True).stdout
             for p in (one, out)]
    assert texts[0] == texts[1] and texts[1].split("\n")[2] == "hello"
    tracks = mkv.read_head(str(one)).tracks
    assert [t.kind for t in tracks] == [mkv.VIDEO, mkv.AUDIO, mkv.AUDIO, mkv.SUBTITLE]
    assert [(t.channels, t.rate, t.language) for t in tracks[1:3]] == [
        (2, 48000, "eng"), (2, 48000, "spa")]


@needs_ffmpeg
def test_what_its_tables_say_is_what_reading_finds(tmp_path):
    one = mp4_film(tmp_path / "Harbor Lights.mp4", audio=("aac", "aac"))
    out = as_mkv(one)
    a, b = mkv.read_head(str(one)), mkv.read_head(str(out))
    assert (a.tracks, a.cues, a.duration, a.end) == (b.tracks, b.cues, b.duration, b.end)
    here, there = mkv.read_index(a), mkv.read_index(b)
    assert here == there and len(here.keys) == 8
    numbers = {t.number for t in a.tracks}
    assert mkv.read_blocks(a, here, numbers) == mkv.read_blocks(b, there, numbers)
    # any part of it can be read by itself
    whole = out.read_bytes()
    with mkv.Reader(str(one)) as r:
        for size in (1, 7, 300, 5003, 70_000):
            for at in range(0, len(whole), max(size, len(whole) // 97)):
                assert r.at(at, size) == whole[at:at + size]


@needs_ffmpeg
@pytest.mark.parametrize("name", ["two.mp4", "two.mkv"])
def test_mp4_films_join_with_each_other_and_with_mkv_films(tmp_path, name):
    one = mp4_film(tmp_path / "one.mp4", audio=("aac", "aac"))
    make = mp4_film if name.endswith("mp4") else film
    two = make(tmp_path / name, audio=("aac", "aac"), tone=700, video=(*X264, "-refs", "4"))
    report = check([as_film(one), as_film(two)], False)
    assert report.problems == [] and report.fits == [Fit(), Fit()]
    out = write(mkv.Layout([part(one, 5000, "One"), part(two, None, "Two")]),
                tmp_path / "joined.mkv")
    first, second, got = frames(one), frames(two), frames(out)
    n = len(got) - len(second)
    assert 5 * 23 <= n < 7 * 24 and got == first[:n] + second


@needs_ffmpeg
def test_tracks_of_an_mp4_go_where_the_others_have_them(tmp_path):
    one = film(tmp_path / "one.mkv", audio=("aac", "aac"))
    two = mp4_film(tmp_path / "two.mp4", audio=("aac", "aac"), langs=("spa", "eng"), tone=700)
    films = [as_film(one), as_film(two)]
    report = check(films, False, area)
    assert report.problems == [] and report.fits[1].moves == {2: 3, 3: 2}
    out = write(mkv.Layout([fit_part(p, f) for p, f in zip((one, two), report.fits, strict=True)]),
                tmp_path / "joined.mkv")
    own, other = packets(two, "0:a:0"), packets(two, "0:a:1")
    assert packets(out, "0:a:0")[-300:] == other[-300:]
    assert packets(out, "0:a:1")[-300:] == own[-300:]


@needs_ffmpeg
def test_pictures_an_mp4_hides_pass_in_no_time(tmp_path):
    one = mp4_film(tmp_path / "one.mp4", video=(*X264, "-bf", "0"), audio=("aac",))
    shown = timed(one, "0:v:0")

    def later(b):  # the film begins at its third picture
        struct.pack_into(">i", b, 12, 2 * 1001)
    edit(one, b"elst", later)
    assert [h for _, h in timed(one, "0:v:0")] == [h for _, h in shown][2:]
    assert [h for _, h in timed(as_mkv(one), "0:v:0")] == [h for _, h in shown]
    head = mkv.read_head(str(one))
    read = mkv.read_frames(head, mkv.read_index(head), 0, 1000, set())[head.video.number]
    assert [f.ms for f in read][:5] == [0, 1, 2, 42, 83]

    def much_later(b):
        struct.pack_into(">i", b, 12, 24 * 1001)
    edit(one, b"elst", much_later)
    with pytest.raises(mkv.MkvError, match="in the middle of its first scene"):
        mkv.read_head(str(one))


@needs_ffmpeg
@pytest.mark.parametrize("extra, why", [
    (("-movflags", "frag_keyframe+empty_moov"), "in pieces"),
    (("-c:a", "alac"), "alac sound"),
])
def test_mp4s_that_cannot_be_read_say_why(tmp_path, extra, why):
    one = film(tmp_path / "one.mp4", subs=False, audio=("aac",), extra=extra)
    assert mkv.joinable(str(one))
    with pytest.raises(mkv.MkvError, match=why):
        mkv.read_head(str(one))


@needs_ffmpeg
def test_a_damaged_mp4_is_refused(tmp_path):
    one = mp4_film(tmp_path / "one.mp4", extra=("-movflags", "+faststart"))
    whole = one.read_bytes()
    for n in (30, 400, 3000, len(whole) // 2, len(whole) - 100):
        one.write_bytes(whole[:n])
        with pytest.raises(mkv.MkvError, match="damaged or incomplete"):
            mkv.read_head(str(one))


@needs_ffmpeg
def test_wide_pixels_colours_and_screens_are_told(tmp_path):
    one = mp4_film(tmp_path / "one.mp4", pix="yuv420p10le", audio=("aac",), video=(
        *X265[:-1], "log-level=error:hdr10=1:master-display="
        "G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,50):max-cll=1000,400",
        "-tag:v", "hvc1", "-vf", "setsar=3/2,setparams=color_primaries=bt2020"
        ":color_trc=smpte2084:colorspace=bt2020nc"))
    out = as_mkv(one)
    mine, own = (as_film(p).info["video"] for p in (out, one))
    assert mine["hdr"] == own["hdr"] == "HDR10" and mine["fps"] == own["fps"]
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "stream=sample_aspect_ratio,color_transfer,color_primaries,color_space",
                        "-select_streams", "v", "-of", "csv=p=0", str(out)],
                       capture_output=True, text=True, check=True).stdout.strip()
    assert sorted(r.split(",")) == sorted(["3:2", "bt2020nc", "smpte2084", "bt2020"])


@needs_ffmpeg
def test_a_film_that_is_replaced_is_read_again(tmp_path):
    one = mp4_film(tmp_path / "one.mp4", audio=("aac",))
    first = mkv.read_head(str(one))
    mp4_film(one, audio=("aac",), seconds=5)
    assert mkv.read_head(str(one)).duration < first.duration - 2000


def test_a_line_of_subtitles_keeps_its_size():
    """Its place in the file is fixed before anyone has read it."""
    film = mp4.Film.__new__(mp4.Film)
    film._numbers, film._ms, film._lasts = [4], [250], [1500]
    for text, notes in ((b"hello", 0), (b"hello", 1), (b"hello", 2), (b"hello", 126),
                        (b"hello", 127), (b"hello", 128), (b"hello", 500), (b"", 12),
                        ("\ufeffhello".encode("utf-16-be"), 0)):
        data = len(text).to_bytes(2, "big") + text + b"x" * notes
        block = film._lead_of_text(len(data)) + film._line(0, data)
        assert len(block) == len(data) + mp4.TEXT_MORE - 2
        [(kind, start, end)] = mkv._spans(block, 0, len(block))
        inside = {i: block[a:b] for i, a, b in mkv._spans(block, start, end)}
        assert kind == mkv.BLOCK_GROUP and mkv.num(inside[0x9B]) == 1500
        said = inside[mkv.BLOCK]
        assert said[:4] == b"\x84\x00\xfa\x00"
        assert said[4:].strip() == (b"hello" if text else b"")
