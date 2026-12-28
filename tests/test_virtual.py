"""Virtual movies: MKVs joined without a copy, checked frame by frame with ffmpeg."""

import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from fanscut.config import FFmpegCfg
from fanscut.render.ffmpeg import probe
from fanscut.virtual import cards, mkv
from fanscut.virtual.check import Film, aac, check, language
from fanscut.virtual.fit import Fit, alike, hidden, picture_area
from fanscut.virtual.fit import part as fitted_part
from tests.conftest import needs_ffmpeg

CFG = FFmpegCfg()
X264 = ["-c:v", "libx264", "-preset", "ultrafast"]
X265 = ["-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=error"]
HASH = 5  # its place in a line of framemd5; FFmpeg 9 can write more after it


def film(path: Path, *, seconds: float = 8, tone: int = 440, video=(*X264, "-bf", "2"),
         audio=("ac3", "ac3"), size="160x120", pix="yuv420p", rate="24000/1001",
         langs=("eng", "spa"), channels="2", subs=True, extra=()) -> Path:
    """A little film: moving test picture, one tone per audio track, SRT, a keyframe a second."""
    path.parent.mkdir(parents=True, exist_ok=True)
    srt = path.with_suffix(".srt")
    srt.write_text("1\n00:00:01,000 --> 00:00:02,000\nhello\n", encoding="utf-8")
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
           f"testsrc2=size={size}:rate={rate}:duration={seconds}"]
    for i in range(len(audio)):
        cmd += ["-f", "lavfi", "-i",
                f"sine=frequency={tone + 200 * i}:sample_rate=48000:duration={seconds}"]
    cmd += ["-i", str(srt), "-map", "0:v"]
    for i, codec in enumerate(audio):
        cmd += ["-map", f"{i + 1}:a", f"-c:a:{i}", codec, f"-metadata:s:a:{i}",
                f"language={langs[i]}"]
    if subs:
        cmd += ["-map", f"{len(audio) + 1}:s", "-c:s", "srt"]
    cmd += [*video, "-g", "24", "-pix_fmt", pix, "-ac", channels, "-strict", "-2",
            "-cluster_time_limit", "1000", *extra, str(path)]
    subprocess.run(cmd, check=True)
    return path


def part(path: Path, stop: float | None = None, chapter: str = "", start: float = 0) -> mkv.Part:
    head = mkv.read_head(str(path))
    index = mkv.read_index(head)
    return mkv.Part(head, index, stop, chapter,
                    start=mkv.start_point(head, index, start) if start else 0)


def write(layout: mkv.Layout, out: Path) -> Path:
    out.write_bytes(b"".join(layout.read(0, layout.size)))
    assert out.stat().st_size == layout.size
    return out


def frames(path: Path, stream="0:v", *before: str) -> list[str]:
    """One hash per decoded frame, and proof that ffmpeg had nothing to complain about."""
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "warning", *before, "-i", str(path),
                        "-map", stream, "-fps_mode", "passthrough", "-f", "framemd5", "-"]
                       if stream == "0:v" else
                       ["ffmpeg", "-nostdin", "-v", "warning", *before, "-i", str(path),
                        "-map", stream, "-f", "framemd5", "-"],
                       capture_output=True, text=True, check=True)
    # FFmpeg 9 says that it leaves out a tag, which is about its own output
    assert not [x for x in r.stderr.splitlines()
                if x.strip() and "Discarding stream metadata" not in x], r.stderr
    return [x.split(",")[HASH].strip() for x in r.stdout.splitlines() if x and x[0] != "#"]


def packets(path: Path, stream: str) -> list[str]:
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", stream,
                        "-c", "copy", "-f", "framemd5", "-"],
                       capture_output=True, text=True, check=True)
    return [x.split(",")[HASH].strip() for x in r.stdout.splitlines() if x and x[0] != "#"]


def area(f: Film):
    return picture_area("ffmpeg", f.head)


def fit_part(path: Path, fit: Fit, stop: float | None = None, chapter: str = "",
             start: float = 0) -> mkv.Part:
    head = mkv.read_head(str(path))
    index = mkv.read_index(head)
    blocks = {n: mkv.Blocks.load(b.dump()) for n, b in
              mkv.read_blocks(head, index, fit.scan).items()}
    return fitted_part(head, index, fit, blocks, stop, chapter,
                       mkv.start_point(head, index, start) if start else 0)


def as_film(path: Path, title="A film") -> Film:
    return Film(title, mkv.read_head(str(path)), probe(CFG, str(path)))


# -- the joined file -----------------------------------------------------------------
@needs_ffmpeg
@pytest.mark.parametrize("a, b, pix, audio, channels", [
    # different encoder settings: each film needs its own parameter sets
    ((*X264, "-bf", "2"), (*X264, "-coder", "0", "-refs", "3"), "yuv420p", "ac3", "6"),
    ((*X264, "-bf", "2"), (*X264, "-x264-params", "aud=1"), "yuv420p10le", "eac3", "2"),
    ((*X265,), (*X265[:-1], "log-level=error:ctu=32:aud=1"), "yuv420p10le", "aac", "2"),
    ((*X264,), (*X264, "-refs", "4"), "yuv420p", "dca", "6"),
    ((*X264,), (*X264, "-refs", "4"), "yuv420p", "libmp3lame", "2"),
], ids=["h264-ac3", "h264-10bit-eac3", "hevc-aac", "h264-dts", "h264-mp3"])
def test_joined_film_is_frame_for_frame_the_originals(tmp_path, a, b, pix, audio, channels):
    kw = {"pix": pix, "audio": (audio, audio), "channels": channels}
    one = film(tmp_path / "one.mkv", video=a, **kw)
    two = film(tmp_path / "two.mkv", video=b, tone=700, **kw)
    films = [as_film(one), as_film(two)]
    report = check(films, True)
    assert report.problems == []
    card = tmp_path / "card.mkv"
    cards.make(CFG, card, "The Second Film", 3, [f.head for f in films], films[0].info)
    layout = mkv.Layout([part(one, 5000, "One"), part(card), part(two, None, "Two")], "Both")
    out = write(layout, tmp_path / "joined.mkv")

    got, first, second = frames(out), frames(one), frames(two)
    middle = frames(card)
    n = len(got) - len(middle) - len(second)
    assert len(middle) == 72 and len(second) == 192
    assert 5 * 23 <= n < 7 * 24  # it stops at the first cluster past 5 s
    # frames right at a cut mid-GOP can lack a reference that comes later; there are none here
    assert got[:n] == first[:n]
    assert got[n:n + len(middle)] == middle
    assert got[n + len(middle):] == second
    for stream in ("0:a:0", "0:a:1"):
        whole = packets(out, stream)
        last = packets(two, stream)
        assert whole[-len(last):] == last
        frames(out, stream)  # decodes across both joins without a complaint

    info = probe(CFG, str(out))
    assert info["duration"] == pytest.approx(layout.duration / 1000)
    assert [t["language"] for t in info["audio_tracks"]] == ["eng", "spa"]
    assert len(info["subtitle_tracks"]) == 1
    # seeking into the second film starts from its own keyframe
    at = layout.starts[2] / 1000 + 4
    assert frames(out, "0:v", "-ss", f"{at:.3f}")[-24:] == second[-24:]


@needs_ffmpeg
def test_any_byte_range_matches_the_whole(tmp_path):
    one, two = film(tmp_path / "one.mkv"), film(tmp_path / "two.mkv", video=(*X264, "-refs", "4"))
    layout = mkv.Layout([part(one, 4000, "One"), part(two, None, "Two")])
    whole = b"".join(layout.read(0, layout.size))
    cuts = [0, 1, len(layout.pieces[0]) - 3, layout.offsets[5] - 2, layout.offsets[9],
            layout.size // 2, layout.size - 5]
    for a in cuts:
        for n in (1, 7, 5000, 200_000):
            assert b"".join(layout.read(a, n)) == whole[a:a + n]
    assert b"".join(layout.read(layout.size, 10)) == b""
    # what is made up is small: the films' own bytes are read from the films
    assert layout.generated < 0.2 * layout.size


@needs_ffmpeg
def test_chapters_name_the_films_and_index_survives_storage(tmp_path):
    one, two = film(tmp_path / "one.mkv"), film(tmp_path / "two.mkv", tone=700)
    p = part(one, 4000, "First, 1999")
    again = mkv.Index.load(p.index.dump())
    assert again == p.index
    layout = mkv.Layout([p, part(two, None, "Second")])
    out = write(layout, tmp_path / "joined.mkv")
    r = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "csv", str(out)],
                       capture_output=True, text=True, check=True).stdout
    assert "First, 1999" in r and "Second" in r
    assert f"{layout.starts[1]}000000" in r


@needs_ffmpeg
def test_a_film_that_shrank_stops_the_read(tmp_path):
    one = film(tmp_path / "one.mkv")
    layout = mkv.Layout([part(one)])
    one.write_bytes(one.read_bytes()[:5000])
    with pytest.raises(OSError, match="shorter"):
        list(layout.read(0, layout.size))


@needs_ffmpeg
def test_files_that_cannot_be_read_say_why(tmp_path):
    avi = tmp_path / "film.avi"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=64x48:duration=1", *X264, "-bf", "0", str(avi)], check=True)
    assert not mkv.joinable(str(avi))
    with pytest.raises(mkv.MkvError, match="not an MKV"):
        mkv.read_head(str(avi))
    # written to a pipe: no sizes and no seek index, like a live recording
    live = tmp_path / "live.mkv"
    live.write_bytes(subprocess.run(["ffmpeg", "-v", "error", "-i", str(avi), "-c", "copy",
                                     "-f", "matroska", "-"], capture_output=True, check=True).stdout)
    with pytest.raises(mkv.MkvError, match="mkvmerge"):
        mkv.read_index(mkv.read_head(str(live)))
    # an unfinished download
    cut = film(tmp_path / "cut.mkv")
    cut.write_bytes(cut.read_bytes()[:-60_000])
    with pytest.raises(mkv.MkvError):
        mkv.read_index(mkv.read_head(str(cut)))
    junk = tmp_path / "junk.mkv"
    junk.write_bytes(b"\x1A\x45\xDF\xA3" + b"\0" * 50)
    with pytest.raises(mkv.MkvError, match="damaged"):
        mkv.read_head(str(junk))


# -- starting in the middle ------------------------------------------------------------
def first_frame(p: mkv.Part) -> int:
    """Which frame of its 23.976 film a part starts with: sound can come a little earlier."""
    ms = next(p.index.keys[c[0]][0][0] for c in p.index.clusters if c[1] >= p.start)
    assert 0 <= ms - p.start < 300
    return round(ms * 24 / 1001)


@needs_ffmpeg
@pytest.mark.parametrize("video, other, pix", [
    ((*X264, "-bf", "2"), None, "yuv420p"),
    ((*X264, "-bf", "2"), (*X264, "-refs", "4", "-x264-params", "aud=1"), "yuv420p"),
    # x265's own default: every keyframe but the first has frames that lean on earlier ones
    ((*X265[:-1], "log-level=error:open-gop=1:bframes=3:b-adapt=0"), None, "yuv420p10le"),
    ((*X265[:-1], "log-level=error:open-gop=1:bframes=3:b-adapt=0"),
     (*X265[:-1], "log-level=error:ctu=32:aud=1"), "yuv420p10le"),
], ids=["h264", "h264-other-settings", "hevc-open", "hevc-open-other-settings"])
def test_a_film_can_start_in_the_middle(tmp_path, video, other, pix):
    one = film(tmp_path / "one.mkv", video=video, pix=pix)
    two = film(tmp_path / "two.mkv", video=other or video, pix=pix, tone=700)
    a, b = part(one, 5000, "One", start=2600), part(two, None, "Two", start=4400)
    assert 1500 < a.start <= 2600 and 3300 < b.start <= 4400  # a keyframe a second
    layout = mkv.Layout([a, b])
    out = write(layout, tmp_path / "joined.mkv")
    first, second, got = frames(one), frames(two), frames(out)
    tail = second[first_frame(b):]
    assert got[-len(tail):] == tail
    n = len(got) - len(tail)
    assert got[:n] == first[first_frame(a):first_frame(a) + n] and 48 <= n < 24 * 4.5
    assert layout.duration == pytest.approx(
        layout.starts[1] + b.head.duration - b.start, abs=1)
    assert probe(CFG, str(out))["duration"] == pytest.approx(layout.duration / 1000)
    # the sound starts with the picture, and nothing of what was skipped is left
    sound = packets(two, "0:a:0")
    kept = packets(out, "0:a:0")
    step = b.head.duration / len(sound)
    at = round(b.start / step)
    assert any(kept[-len(sound) + k:] == sound[k:] for k in range(at - 3, at + 4))
    frames(out, "0:a:0")
    # the seek index counts from the new start
    at = layout.starts[1] / 1000 + 2
    assert frames(out, "0:v", "-ss", f"{at:.3f}")[-24:] == second[-24:]


@needs_ffmpeg
def test_a_start_steps_back_to_a_picture_that_needs_no_other(tmp_path):
    """x264 with open groups: only the first picture stands alone."""
    open_ = film(tmp_path / "open.mkv", video=(*X264, "-bf", "2", "-x264-params", "open-gop=1"))
    head = mkv.read_head(str(open_))
    index = mkv.read_index(head)
    assert len(index.keys) > 5 and mkv.start_point(head, index, 5000) == 0
    closed = part(film(tmp_path / "closed.mkv"), start=900)
    assert closed.start == 0  # the next one would be past the wanted point
    # by one frame is fine; its sound begins a little before the picture at 1000
    assert 800 < part(tmp_path / "closed.mkv", start=960).start <= 1000


@needs_ffmpeg
def test_a_start_keeps_moved_and_doubled_tracks_right(tmp_path):
    usual = film(tmp_path / "usual.mkv")
    only = film(tmp_path / "only.mkv", tone=1300, audio=("ac3",), langs=("eng",),
                extra=("-vf", "pad=160:184:0:32:black"))
    r = check([as_film(only, "Only"), as_film(usual), as_film(usual)], False, area)
    assert r.problems == [] and r.fits[0].echoes and r.fits[0].moves and r.fits[0].trim
    p = fit_part(only, r.fits[0], 6000, "Only", start=3200)
    assert p.start > 2000
    layout = mkv.Layout([part(usual, 3000), p, part(usual)])
    out = write(layout, tmp_path / "joined.mkv")
    english, spanish = packets(out, "0:a:0"), packets(out, "0:a:1")
    sound = packets(only, "0:a:0")
    whole = packets(usual, "0:a:0")
    n = len([x for x in english if x in set(sound)])
    middle = english[-len(whole) - n:-len(whole)]
    at = round(p.start / 32)  # an AC3 packet is 32 ms; a steady tone's packets repeat
    assert n > 80 and any(middle == sound[k:k + n] for k in range(at - 3, at + 4))
    assert spanish[-len(whole) - n:-len(whole)] == middle  # the same sound on both tracks
    frames(out, "0:a:1")
    whole = frames(usual)
    got = frames(out)
    assert got[-len(whole):] == whole and whole[:48] == got[:48]


@needs_ffmpeg
def test_parts_can_follow_without_a_gap(tmp_path):
    one = film(tmp_path / "one.mkv")
    a, b = part(one, 3000), part(one, None, start=3000)
    usual = mkv.Layout([a, b])
    a.gap = 0
    layout = mkv.Layout([a, b])
    assert usual.starts[1] - layout.starts[1] == mkv.GAP_MS
    assert usual.duration - layout.duration == mkv.GAP_MS


# -- what can be joined ----------------------------------------------------------------
@needs_ffmpeg
def test_the_odd_film_out_is_named(tmp_path):
    a, b = film(tmp_path / "a.mkv"), film(tmp_path / "b.mkv")
    big = film(tmp_path / "big.mkv", size="320x240")
    r = check([as_film(big), as_film(a), as_film(b)], True)
    assert r.problems == [{"film": 0, "text": "it has a 320x240 picture; "
                                              "the others have a 160x120 picture"}]
    flac, vorbis = (film(tmp_path / f"{x}.mkv", audio=(x, "ac3")) for x in ("flac", "libvorbis"))
    r = check([as_film(flac), as_film(flac), as_film(vorbis)], False)
    assert r.problems == [{"film": 2, "text": "track 2 is Vorbis stereo audio; "
                                              "in the others it is FLAC stereo audio"}]
    hevc = film(tmp_path / "hevc.mkv", video=X265)
    r = check([as_film(a), as_film(b), as_film(hevc)], False)
    assert [p["film"] for p in r.problems] == [2] and "HEVC" in r.problems[0]["text"]


@needs_ffmpeg
def test_language_changes_and_missing_tracks_are_warnings(tmp_path):
    a = film(tmp_path / "a.mkv", subs=False)
    b = film(tmp_path / "b.mkv", langs=("eng", "fre"), subs=False)
    c = film(tmp_path / "c.mkv", audio=("ac3",), subs=False)
    r = check([as_film(a, "A"), as_film(b, "B"), as_film(c, "C")], True)
    assert r.problems == []
    assert r.warnings == []  # an extra language in one film is not missing from the others
    assert r.fits[1].moves == {3: 4}  # French does not turn up on the Spanish track
    r = check([as_film(a, "A"), as_film(a, "A again"), as_film(b, "B"), as_film(c, "C")], True)
    assert r.warnings == ["B has no Spanish audio: its English audio plays on the Spanish track.",
                          "C has no Spanish audio: its English audio plays on the Spanish track."]
    d = film(tmp_path / "d.mkv", audio=("ac3", "eac3"), subs=False)
    r = check([as_film(a, "A"), as_film(a, "A again"), as_film(d, "D")], False)
    assert r.warnings == ["D has its Spanish audio as E-AC3 stereo audio, on a track of its own: "
                          "switch to that one when it starts."]


# -- making a film fit ------------------------------------------------------------------
HDR10 = (*X265[:-1], "log-level=error:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc")


def with_dolby(path: Path, profile: int, without: int) -> Path:
    """The film again, labelled as Dolby Vision the way mkvmerge does it. `without`: what its
    picture is without that data (1 or 6 = HDR10, 0 = nothing to be shown)."""
    p = part(path)
    settings = bytes((1, 0, profile << 1, 6 << 3 | 0b101, without << 4)).ljust(24, b"\0")
    label = mkv.master(0x41E4, mkv.master(0x41E7, b"dvcC" if profile < 8 else b"dvvC")
                       + mkv.master(0x41ED, settings))
    entry = next(d for _, d, _ in mkv.children(p.head.video.raw))
    p.head.tracks = [replace(t, raw=mkv.master(0xAE, entry + label)) if t is p.head.video else t
                     for t in p.head.tracks]
    return write(mkv.Layout([p]), path.with_name(f"dolby-{profile}-{path.name}"))


def hdr(path: Path) -> str:
    return probe(CFG, str(path))["video"]["hdr"]


@needs_ffmpeg
def test_films_with_and_without_dolby_vision_play_in_hdr10(tmp_path):
    kw = {"video": HDR10, "pix": "yuv420p10le"}
    plain = film(tmp_path / "plain.mkv", **kw)
    other = film(tmp_path / "other.mkv", tone=700, **kw)
    web, disc, only = with_dolby(other, 8, 1), with_dolby(other, 7, 6), with_dolby(other, 5, 0)
    assert [hdr(x) for x in (plain, web, disc)] == ["HDR10", "DV+HDR10", "DV+HDR10"]

    def joined(*paths: Path) -> Path:
        return write(mkv.Layout([part(x, chapter=x.stem) for x in paths]), tmp_path / "out.mkv")
    said = ("Its Dolby Vision is left out, because not every film has the same. "
            "It plays in HDR10, like the others.")
    r = check([as_film(web), as_film(disc), as_film(plain)], False)
    assert r.problems == [] and r.notes == [{"film": 0, "text": said}, {"film": 1, "text": said}]
    out = joined(web, disc, plain)
    assert hdr(out) == "HDR10"
    assert frames(out) == frames(other) * 2 + frames(plain)
    # two kinds are not the same thing either
    assert len(check([as_film(web), as_film(disc)], False).notes) == 2
    assert hdr(joined(web, disc)) == "HDR10"
    # the same in all of them stays
    r = check([as_film(web), as_film(web)], False)
    assert r.problems == [] and r.notes == [] and hdr(joined(web, web)) == "DV+HDR10"
    # one that has no HDR10 picture fits its own kind only
    r = check([as_film(only), as_film(web), as_film(plain)], False)
    assert r.problems == [{"film": 0, "text": "it has only Dolby Vision; the others have HDR10"}]
    assert check([as_film(only), as_film(only)], False).problems == []


@needs_ffmpeg
def test_24_and_23_976_frames_a_second_play_as_they_are(tmp_path):
    a, b = film(tmp_path / "a.mkv"), film(tmp_path / "b.mkv", rate="24", tone=700)
    c = film(tmp_path / "c.mkv", rate="25")
    assert check([as_film(a), as_film(b)], False).problems == []
    r = check([as_film(a), as_film(b), as_film(c)], False)
    assert r.problems == [{"film": 2, "text": "it has 25 frames a second; "
                                              "the others have 23.98 frames a second"}]
    out = write(mkv.Layout([part(a, chapter="a"), part(b, chapter="b")]), tmp_path / "out.mkv")
    assert frames(out) == frames(a) + frames(b)
    times = [round(float(x) * 1000) for x in subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
         "-of", "csv=p=0", str(out)], capture_output=True, text=True, check=True
        ).stdout.replace(",", "").split()]
    times.sort()
    first, second = times[:192], times[192:]
    for own, rate in ((first, 24000 / 1001), (second, 24)):  # each at its own speed
        assert all(abs(t - own[0] - k * 1000 / rate) <= 1.01 for k, t in enumerate(own))


def cropped(path: Path, to: str) -> list[str]:
    r = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v", "-vf", f"crop={to}",
         "-fps_mode", "passthrough", "-f", "framemd5", "-"], capture_output=True, text=True,
        check=True).stdout
    return [x.split(",")[HASH].strip() for x in r.splitlines() if x[0] != "#"]


@needs_ffmpeg
@pytest.mark.parametrize("codec, pix, extra", [
    (X264, "yuv420p", ()),
    (X264, "yuv420p", ("-bsf:v", "dump_extra=freq=keyframe")),  # sizes repeated in the stream
    (X264, "yuv420p10le", ("-flags", "+ildct+ilme")),  # fields: the cut goes in steps of 4
    (X265, "yuv420p", ()),
    (X265, "yuv420p10le", ("-bsf:v", "dump_extra=freq=keyframe")),
], ids=["h264", "h264-in-band", "h264-interlaced", "hevc", "hevc-in-band"])
def test_black_bars_are_hidden_without_touching_the_picture(tmp_path, codec, pix, extra):
    wide = film(tmp_path / "wide.mkv", pix=pix, video=codec, extra=extra[-2:]
                if extra[:1] == ("-flags",) else ())
    boxed = film(tmp_path / "boxed.mkv", pix=pix, tone=700, video=codec,
                 extra=("-vf", "pad=160:184:0:32:black", *extra))
    films = [as_film(boxed, "Boxed"), as_film(wide, "Wide"), as_film(wide, "Wide 2")]
    r = check(films, False, area)
    assert r.problems == [] and r.fits[0].trim == (0, 0, 32, 32)
    assert r.notes == [{"film": 0, "text": "Its black bars are hidden, so its picture is "
                                           "160x120 like the others."}]
    out = write(mkv.Layout([fit_part(boxed, r.fits[0]), part(wide)]), tmp_path / "joined.mkv")
    video = probe(CFG, str(out))["video"]
    assert (video["width"], video["height"]) == (160, 120)
    assert frames(out) == cropped(boxed, "160:120:0:32") + frames(wide)


@needs_ffmpeg
def test_a_picture_is_never_cut_to_make_sizes_equal(tmp_path):
    small = film(tmp_path / "small.mkv", subs=False)
    full = film(tmp_path / "full.mkv", size="160x160", subs=False)
    r = check([as_film(full, "Full"), as_film(small), as_film(small)], False, area)
    assert [p["film"] for p in r.problems] == [0] and "160x160 picture" in r.problems[0]["text"]
    # a sliver is fine, and said
    near = film(tmp_path / "near.mkv", size="160x122", subs=False)
    r = check([as_film(near, "Near"), as_film(small), as_film(small)], False, area)
    assert r.problems == [] and "thin edge" in r.notes[0]["text"]


def restarts(path: Path) -> int:
    """How often the decoder had to start anew: Plex's conversion on a graphics card ends
    where it does."""
    said = subprocess.run(["ffmpeg", "-hide_banner", "-v", "verbose", "-threads", "1", "-i",
                           str(path), "-map", "0:v", "-f", "null", "-"], capture_output=True,
                          text=True, check=True).stderr
    return said.count("Reinit context") - 2  # to look at the file, and to play it


@needs_ffmpeg
def test_a_decoder_goes_on_from_one_film_to_the_next(tmp_path):
    # as they come from different encoders: a few columns more or less, square pixels or no word
    sizes = "160x120", "158x120", "158x118"
    paths = [film(tmp_path / f"{i}.mkv", size=s, tone=300 + 200 * i, subs=False,
                  extra=("-vf", f"setsar={i % 2}")) for i, s in enumerate(sizes)]
    paths.append(film(tmp_path / "3.mkv", size="160x120", subs=False, extra=(
        "-vf", "setsar=0", "-bsf:v", "dump_extra=freq=keyframe")))  # says it in the stream too
    r = check([as_film(p) for p in paths], False, area)
    assert r.problems == [] and "(158x118)" in r.notes[0]["text"]
    assert [f.trim for f in r.fits] == [(0, 2, 0, 2), (0, 0, 0, 2), None, (0, 2, 0, 2)]
    parts = [fit_part(p, f) for p, f in zip(paths, r.fits, strict=True)]
    assert len({hidden(p.head.video) for p in parts}) == 1
    out = write(mkv.Layout(alike(parts)), tmp_path / "joined.mkv")
    before = write(mkv.Layout(parts), tmp_path / "before.mkv")
    assert restarts(out) == 0 and restarts(before) > 0
    assert probe(CFG, str(out))["video"]["height"] == 118
    assert frames(out) == [x for p in paths for x in cropped(p, "158:118:0:0")]
    assert alike(parts[:1]) == parts[:1]


@needs_ffmpeg
@pytest.mark.parametrize("said, square", [("0", True), ("1", True), ("16/15", False)])
def test_only_square_pixels_are_said_in_other_words(tmp_path, said, square):
    a = film(tmp_path / "a.mkv", subs=False, extra=("-vf", f"setsar={said}"))
    b = film(tmp_path / "b.mkv", subs=False, extra=("-vf", "setsar=0", "-level", "4.2"))
    first, second = alike([part(a), part(b)])
    assert (first.head.video.private == mkv.read_head(str(a)).video.private) == (said != "0")
    assert second.trimmed
    out = write(mkv.Layout([first, second]), tmp_path / "out.mkv")
    assert (restarts(out) == 0) == square


@needs_ffmpeg
def test_tracks_move_to_where_the_other_films_have_them(tmp_path):
    usual = film(tmp_path / "usual.mkv")  # English 2, Spanish 3, subtitles 4
    swapped = film(tmp_path / "swapped.mkv", tone=900, langs=("spa", "en"))
    only = film(tmp_path / "only.mkv", tone=1300, audio=("ac3",), langs=("eng",))  # subs on 3
    r = check([as_film(only, "Only"), as_film(usual), as_film(swapped), as_film(usual)], True)
    assert r.problems == [] and [f.moves for f in r.fits] == [{3: 4}, {}, {2: 3, 3: 2}, {}]
    assert r.warnings == ["Only has no Spanish audio: its English audio plays on the Spanish track."]
    assert r.fits[0].echoes == {3: 2}
    layout = mkv.Layout([fit_part(only, r.fits[0]), part(usual), fit_part(swapped, r.fits[2])])
    out = write(layout, tmp_path / "joined.mkv")
    info = probe(CFG, str(out))
    assert [t["language"] for t in info["audio_tracks"]] == ["eng", "spa"]
    first, second, third = packets(only, "0:a:0"), packets(usual, "0:a:0"), packets(swapped,
                                                                                    "0:a:1")
    assert packets(out, "0:a:0") == first + second + third
    assert packets(out, "0:a:1") == first + packets(usual, "0:a:1") + packets(swapped, "0:a:0")
    frames(out, "0:a:1")
    assert len(packets(out, "0:s:0")) == 3
    # what plays in between has a track 3 too, with no language: the films name it
    card = film(tmp_path / "card.mkv", seconds=1, langs=("und", "und"), subs=False)
    named = write(mkv.Layout([replace(fit_part(only, r.fits[0]), chapter="Only"), part(card),
                              part(usual, chapter="Usual")]), tmp_path / "named.mkv")
    assert [t["language"] for t in probe(CFG, str(named))["audio_tracks"]] == ["eng", "spa"]
    assert frames(out) == frames(only) + frames(usual) + frames(swapped)
    whole = out.read_bytes()  # a range that starts or ends inside a moved block is right too
    echo = next(i for i, x in enumerate(layout.pieces) if isinstance(x, mkv.Echo))
    for a in (*range(layout.offsets[4], layout.offsets[4] + 3000, 37),
              *range(layout.offsets[echo] - 60, layout.offsets[echo + 1] + 60, 1009)):
        assert b"".join(layout.read(a, 41)) == whole[a:a + 41]


def test_languages_are_compared_whatever_their_spelling():
    codes = ["en", "eng", "en-GB", "fre", "fr", "es-419", "spa"]
    tracks = [mkv.Track(1, 2, "A_AC3", b"", b"", c, 2, 48000, b"") for c in codes]
    assert [language(t) for t in tracks] == ["eng", "eng", "eng", "fra", "fra", "spa", "spa"]


@needs_ffmpeg
def test_intermission_needs_audio_it_can_imitate(tmp_path):
    a = film(tmp_path / "a.mkv", audio=("flac",), langs=("eng",))
    films = [as_film(a), as_film(a)]
    assert check(films, False).problems == []
    r = check(films, True)
    assert r.problems[0]["film"] is None and "FLAC stereo audio" in r.problems[0]["text"]


def test_aac_configs_are_read():
    assert aac(bytes.fromhex("1190")) == (2, 3, 2, False)  # LC, 48 kHz, stereo
    assert aac(bytes.fromhex("119056E500")) == (2, 3, 2, False)  # the same, said longer
    assert aac(bytes.fromhex("131056E59D4880"))[3] is True  # HE-AAC


@needs_ffmpeg
def test_intermission_takes_the_films_track_numbers(tmp_path):
    """The films' audio may sit on tracks 1 and 3 with the picture on 2."""
    a = film(tmp_path / "a.mkv", subs=False)
    mkv.renumber(str(a), {1: 2, 2: 1, 3: 7})
    f = as_film(a)
    assert [(t.number, t.kind) for t in f.head.tracks] == [(2, 1), (1, 2), (7, 2)]
    card = tmp_path / "card.mkv"
    cards.make(CFG, card, "Next one", 2, [f.head], f.info)
    assert sorted(t.number for t in mkv.read_head(str(card)).tracks) == [1, 2, 7]
    layout = mkv.Layout([part(a), part(card), part(a)])
    out = write(layout, tmp_path / "joined.mkv")
    assert len(frames(out)) == 192 + 48 + 192
    assert len(packets(out, "0:a:1")) > 2 * len(packets(a, "0:a:1"))


def test_card_text_fits_and_rates_are_exact():
    img = cards.draw(320, 136, "A Very Long Film Title That Would Never Fit On One Line " * 2, 5)
    assert img.size == (320, 136)
    assert img.crop((0, 0, 8, 136)).getextrema() == ((11, 11), (14, 14), (20, 20))  # margins
    assert [cards.rate(x) for x in (23.976, 24, 25, 29.97, 59.94)] == [
        "24000/1001", "24", "25", "30000/1001", "60000/1001"]


@needs_ffmpeg
def test_an_intermission_is_silent_on_a_track_that_only_one_film_has(tmp_path):
    one = film(tmp_path / "one.mkv", audio=("ac3", "flac"), subs=False)
    two = film(tmp_path / "two.mkv", audio=("ac3",), subs=False)
    films = [as_film(one), as_film(two)]
    report = check(films, True)
    assert report.problems == []
    card = tmp_path / "card.mkv"
    cards.make(CFG, card, "Two", 3, [f.head for f in films], films[0].info)
    assert [t.codec for t in mkv.read_head(str(card)).tracks[1:]] == ["A_AC3"]
    # but not on one that all of them play
    films[1] = as_film(film(tmp_path / "three.mkv", audio=("ac3", "flac"), subs=False))
    assert "can't match FLAC stereo audio (track 3)" in check(films, True).problems[0]["text"]
