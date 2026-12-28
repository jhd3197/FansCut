import os
import re
from pathlib import Path

import pytest
from marcarr.common.errors import FFmpegError

from fanscut.config import FFmpegCfg
from fanscut.models import Segment
from fanscut.planner import CutOptions, CutPlan
from fanscut.render import ffmpeg
from fanscut.render import plan as rp


def q(path):
    """The concat-list line for a path, the way _concat_quote writes it on this OS."""
    return "file '" + os.path.abspath(path).replace("'", "'\\''") + "'"

VID = {"codec": "h264", "width": 1280, "height": 720, "pix_fmt": "yuv420p", "fps": 24.0}
AUD = {"codec": "aac", "sample_rate": 48000, "channels": 2}


def info(**over):
    return {"duration": 100.0, "video": {**VID, **over.get("video", {})},
            **({} if over.get("no_audio") else {"audio": {**AUD, **over.get("audio", {})}})}


def cut_of(segs, **opts):
    return CutPlan(segs, sorted({s.episode_id for s in segs}), [], 0, sum(s.duration for s in segs),
                   CutOptions(**opts))


SEGS = [Segment("S01E01", "/m/a.mkv", 0, 40), Segment("S01E01", "/m/a.mkv", 50, 90),
        Segment("S01E02", "/m/b.mkv", 5, 95)]
OUT = Path("/out/Harbor Lights - fan cut.mkv")
WORK = Path("/work")


def build(segs=SEGS, probe=None, **kw):
    return rp.build_plan(cut_of(segs, **kw.pop("opts", {})), kw.pop("ff", FFmpegCfg()), OUT, WORK,
                         probe or (lambda _f: info()), {"S01E01": "S01E01 Pilot"}, **kw)


@pytest.fixture(autouse=True)
def one_command(monkeypatch):
    """Most of these look at what is in the filters, so a longer cut fits in one command too."""
    monkeypatch.setattr(rp, "PIECE_SECONDS", 600.0)


def test_copy_mode_concat_list_and_chapters():
    plan = build()
    assert plan.mode == "copy"
    lines = plan.files["concat.txt"].splitlines()
    assert lines[:3] == [q("/m/a.mkv"), "inpoint 0.000", "outpoint 40.000"]
    assert lines[-3:] == [q("/m/b.mkv"), "inpoint 5.000", "outpoint 95.000"]
    assert "-c" in plan.command and plan.command[plan.command.index("-c") + 1] == "copy"
    assert plan.command[-1] == str(OUT.with_name("Harbor Lights - fan cut.part.mkv"))
    assert [(c["title"], c["start"], c["end"]) for c in plan.chapters] == [
        ("S01E01 Pilot", 0, 80), ("S01E02", 80, 170)]
    assert plan.total_seconds == 170
    assert "START=80000" in plan.files["chapters.ffmeta"]
    assert "-progress" in plan.command


def test_contiguous_segments_of_one_file_are_joined():
    segs = [Segment("S01E01", "/m/a.mkv", 0, 40), Segment("S01E01", "/m/a.mkv", 40, 80)]
    plan = build(segs)
    assert plan.files["concat.txt"].count("file ") == 1
    assert "outpoint 80.000" in plan.files["concat.txt"]


def test_single_quote_in_path_is_escaped():
    plan = build([Segment("S01E01", "/m/Kaito's/a.mkv", 0, 10)])
    assert q("/m/Kaito's/a.mkv") in plan.files["concat.txt"]
    assert "'\\''" in plan.files["concat.txt"]  # the quote really is escaped


def test_chapter_titles_escape_metadata_syntax():
    plan = rp.build_plan(cut_of(SEGS[:1]), FFmpegCfg(), OUT, WORK, lambda _f: info(),
                         {"S01E01": "A=B;C#D"})
    assert r"title=A\=B\;C\#D" in plan.files["chapters.ffmeta"]


@pytest.mark.parametrize(("other", "word"), [
    (info(video={"codec": "hevc"}), "differ"),
    (info(video={"width": 1920, "height": 1080}), "differ"),
    (info(audio={"sample_rate": 44100}), "differ"),
])
def test_mismatched_files_fall_back_to_encode(other, word):
    plan = build(probe=lambda f: other if f.endswith("b.mkv") else info())
    assert plan.mode == "encode" and word in plan.reason
    assert plan.command[plan.command.index("-c:v") + 1] == "libx264"
    assert ffmpeg.graph_option(FFmpegCfg()) in plan.command


OLD, NEW = "-filter_complex_script", "-/filter_complex"


@pytest.mark.parametrize(("says", "option"), [
    ("ffmpeg version 6.1.1-3ubuntu5\nlibavutil      58. 29.100 / 58. 29.100\n", OLD),
    ("ffmpeg version 7.1.1\nlibavutil      59. 39.100 / 59. 39.100\n", NEW),
    ("ffmpeg version 9.1\nlibavutil      61. 19.100 / 61. 19.100\n", NEW),
    ("ffmpeg version 2026-12-20-git-1a2b3c\nlibavutil      61. 25.100 / 61. 25.100\n", NEW),
    ("ffmpeg version made at home\n", NEW),
    (None, NEW),  # it could not say
])
def test_the_filters_are_read_with_an_option_that_this_ffmpeg_has(monkeypatch, says, option):
    """FFmpeg 9 no longer has the old one, FFmpeg 6 doesn't have the new one yet."""
    asked = []

    def run(cmd, timeout=300):
        asked.append(cmd)
        if says is None:
            raise FFmpegError("busy")
        return says.encode()

    monkeypatch.setattr(ffmpeg, "run_capture", run)
    ffmpeg.forget()
    try:
        for cfg in (FFmpegCfg(), FFmpegCfg(nvenc=True)):
            plan = build(mode="encode", ff=cfg)
            assert plan.command[plan.command.index(option) + 1].endswith("filter.txt")
        long = build(segs=[Segment("S01E01", "/m/a.mkv", 0, 1000 * n) for n in (1, 2)],
                     mode="encode", ff=FFmpegCfg(nvenc=True))
        made = [c for p in [*long.pieces, long.sound] for c in (p.command, p.plain) if c]
        assert len(made) > 3 and all(option in c for c in made)
        assert len(asked) == 1 or says is None  # once is enough
    finally:
        ffmpeg.forget()


def test_encode_filter_script_trims_each_segment_and_concats():
    plan = build(mode="encode")
    f = plan.files["filter.txt"]
    assert f.count("atrim=start=") == 3
    assert "[1:v:0]trim=start=5.000:end=95.000" in f  # file b is the second input
    assert "concat=n=3:v=1:a=0[v]" in f  # video concats in one go
    assert "[a0][a1][a2]concat=n=3:v=0:a=1[a]" in f  # and so does the sound
    assert "scale=1280:720" in f and "fade" not in f
    assert plan.command.count("-i") == 3  # two media files + the chapter metadata


def test_xfade_extends_previous_audio_and_crossfades():
    segs = [Segment("S01E01", "/m/a.mkv", 0, 40), Segment("S01E01", "/m/a.mkv", 50, 90)]
    segs[1].xfade_ms = 400
    plan = build(segs, mode="encode")
    f = plan.files["filter.txt"]
    assert "atrim=start=0.000:end=40.400" in f  # outgoing audio runs 0.4 s past its video cut
    assert "afade=t=in:ss=0:ns=19200" in f  # 0.4 s of overlap, mixed on its own
    with pytest.raises(ValueError, match="crossfade"):
        build(segs, mode="copy")
    # without the probe durations there's no room info, so no extension
    plan2 = build(segs, probe=lambda _f: info(), mode="encode")
    assert "atrim=start=0.000:end=40.400" in plan2.files["filter.txt"]


def test_fade_transition_forces_encode_and_fades_only_at_episode_edges():
    plan = build(opts={"transition": "fade"})
    f = plan.files["filter.txt"]
    assert plan.mode == "encode" and "fade" in plan.reason
    assert len(re.findall(r"(?<!a)fade=t=in", f)) == 1  # only the second episode fades in
    assert len(re.findall(r"(?<!a)fade=t=out", f)) == 1  # only the first fades out
    assert "afade=t=in" in f and "afade=t=out" in f


def test_copy_refused_when_impossible():
    with pytest.raises(ValueError, match="cannot stream copy"):
        build(opts={"transition": "fade"}, mode="copy")
    with pytest.raises(ValueError, match="cannot stream copy"):
        build(probe=lambda f: info(video={"codec": "hevc"}) if f.endswith("b.mkv") else info(),
              mode="copy")


def test_nvenc_and_mp4_options():
    cfg = FFmpegCfg(nvenc=True, container="mp4", crf=23)
    plan = rp.build_plan(cut_of(SEGS), cfg, Path("/out/x.mp4"), WORK, lambda _f: info(), mode="encode")
    assert plan.command[plan.command.index("-c:v") + 1] == "h264_nvenc"
    assert "-cq" in plan.command and "+faststart" in plan.command


def test_surround_sound_stays_surround():
    six = {"channels": 6}
    plan = build(probe=lambda f: info(audio=six if f == "/m/b.mkv" else {}), mode="encode")
    script = plan.files["filter.txt"]
    assert script.count("channel_layouts=5.1(side)") == 3 and "stereo" not in script
    assert plan.command[plan.command.index("-c:a") + 1:][:3] == ["ac3", "-b:a", "640k"]
    assert plan.surround and any("5.1" in w for w in plan.warnings)
    edited = [Segment(s.episode_id, s.file, s.start, s.end, fx={"speed": 1.5}) for s in SEGS]
    script = build(edited, lambda _f: info(audio=six)).files["filter.txt"]
    assert "channel_layouts=5.1(side)" in script and "stereo" not in script


def test_only_the_track_that_plays_decides_between_stereo_and_surround():
    def probe(_f):
        return {**info(audio={"channels": 6}), "audio_tracks": [{"channels": 6}, {"channels": 2}]}
    picked = {"/m/a.mkv": 1, "/m/b.mkv": 1}
    plan = build(probe=probe, mode="encode", audio_map=picked)
    assert not plan.surround and "channel_layouts=stereo" in plan.files["filter.txt"]
    assert plan.command[plan.command.index("-c:a") + 1:][:3] == ["aac", "-b:a", "192k"]
    assert build(probe=probe, mode="encode").surround
    assert not build(probe=probe, mode="copy").surround  # the file keeps its own sound


def test_a_teaser_is_stereo():
    six = info(audio={"channels": 6})
    for mode in ("auto", "encode"):  # a copy would keep the film's own 5.1
        plan = rp.build_plan(cut_of(SEGS), FFmpegCfg(), Path("/out/x.mkv"), WORK, lambda _f: six,
                             mode=mode, stereo=True)
        assert plan.mode == "encode" and not plan.surround
        assert "channel_layouts=stereo" in plan.files["filter.txt"]
        assert plan.command[plan.command.index("-c:a") + 1] == "aac"
    two = rp.build_plan(cut_of(SEGS), FFmpegCfg(), Path("/out/x.mkv"), WORK, lambda _f: info(),
                        stereo=True)
    assert two.mode == "copy"  # stereo already


def test_a_long_teaser_keeps_its_ceiling_when_it_is_built_again(tmp_path, monkeypatch):
    monkeypatch.setattr(rp, "PIECE_SECONDS", 120.0)
    film = tmp_path / "a.mkv"
    film.write_bytes(b"film")
    segs = [Segment("A", str(film), 100 * k, 100 * k + 50) for k in range(6)]
    six = {"stereo": True, "probe": lambda _f: info(audio={"channels": 6})}
    first = build(segs=segs, **six)
    segs[5] = Segment("A", str(film), 900, 950)
    again = build(segs=segs, old=rp.reuse.Film(str(OUT), first.fps, first.made), **six)
    assert [bool(p.copy) for p in again.pieces] == [True, True, False]
    for plan in (first, again):  # the sound is always made whole
        assert "alimiter" in plan.files["filter.txt"]


def test_no_audio_drops_audio_with_warning():
    plan = build(probe=lambda _f: info(no_audio=True), mode="encode")
    assert plan.warnings and "[a]" not in plan.files["filter.txt"] and "-c:a" in plan.command
    assert "0:a:0" not in " ".join(build(probe=lambda _f: info(no_audio=True)).command)


def test_empty_cut_is_an_error():
    with pytest.raises(ValueError, match="empty"):
        build([])


def test_safe_name_and_unique_path(tmp_path):
    assert rp.safe_name('Harbor: Lights? <2>/x') == "Harbor Lights 2 x"
    assert rp.safe_name("...") == "fan cut"
    first = rp.unique_path(tmp_path, "cut", "mkv")
    first.touch()
    assert rp.unique_path(tmp_path, "cut", "mkv").name == "cut (2).mkv"


def test_to_dict_is_json_ready():
    import json
    json.dumps(build().to_dict())


UHD_HDR = {"codec": "hevc", "width": 3840, "height": 1600, "pix_fmt": "yuv420p10le",
           "fps": 23.976, "color_transfer": "smpte2084"}


def test_fast_quality_is_1080p_sdr_h264_and_tone_maps_only_hdr():
    probe = lambda f: info(video=UHD_HDR) if f == "/m/a.mkv" else info()  # noqa: E731
    best = build(probe=probe)
    assert "libx265" in best.command and "hdr10=1" in " ".join(best.command)
    fast = build(probe=probe, quality="fast")
    cmd = " ".join(fast.command)
    assert fast.mode == "encode" and "libx264" in fast.command and "bt2020" not in cmd
    assert fast.reason == "files differ in codec, size, frame rate or audio format"
    assert build(probe=lambda f: info(video=UHD_HDR), quality="fast").reason == "fast quality: 1080p"
    script = fast.files["filter.txt"]
    chains = [line for line in script.splitlines() if line.startswith(("[0:v", "[1:v"))]
    a_chain, b_chain = chains[0], chains[-1]  # a.mkv (HDR) first, b.mkv (SDR) last
    assert "scale=1920:800" in a_chain and "colours1.cube" in a_chain  # the HDR 4K file
    assert "lut3d" not in b_chain  # the SDR one is only scaled
    assert fast.tables == {"colours1.cube": ("/m/a.mkv", "smpte2084")} and not best.tables
    assert any("fast quality: 1920x800 H.264, HDR tone-mapped" in w for w in fast.warnings)


def test_fast_quality_changes_nothing_for_small_sdr_files():
    assert rp.fast_size(1280, 720) == (1280, 720)  # never upscaled
    assert rp.fast_size(3840, 2160) == (1920, 1080) and rp.fast_size(4096, 1716) == (1920, 804)
    assert not rp.fast_differs([info()])
    plan = build(quality="fast")
    assert plan.mode == "copy"  # same as best: nothing to make smaller
    with pytest.raises(ValueError, match="fast quality"):
        build(probe=lambda f: info(video=UHD_HDR), quality="fast", mode="copy")


def test_fast_quality_tone_maps_edited_segments_too():
    probe = lambda f: info(video=UHD_HDR)  # noqa: E731
    seg = Segment("S01E01", "/m/a.mkv", 0, 40)
    seg.fx = {"video": {"grade": {"saturation": 0.9}}}
    fast = build(segs=[seg, Segment("S01E01", "/m/a.mkv", 50, 90)], probe=probe, quality="fast")
    assert fast.files["filter.txt"].count("lut3d=") == 2
    assert "scale=1920:800" in fast.files["filter.txt"] and "libx264" in fast.command


def test_input_clusters_seek_near_segments_and_cap_the_count():
    near = [Segment("A", "/m/a.mkv", 600, 610), Segment("A", "/m/a.mkv", 650, 660)]
    far = Segment("A", "/m/a.mkv", 3000, 3010)
    other = Segment("B", "/m/b.mkv", 5, 9)
    inputs, at, bridge = rp.input_clusters([*near, far, other])
    assert inputs == [("/m/a.mkv", 585.0), ("/m/a.mkv", 2985.0), ("/m/b.mkv", 0.0)]
    assert at == [(0, 585.0), (0, 585.0), (1, 2985.0), (2, 0.0)] and bridge == [None] * 4

    music = Segment("A", "/m/a.mkv", 600, 610)
    music.audio_file, music.fx = "/m/score.mkv", {"audio": {"src": "S", "start": 120.0}}
    inputs, _at, bridge = rp.input_clusters([music])
    assert inputs[-1] == ("/m/score.mkv", 105.0) and bridge == [(1, 105.0)]

    many = [Segment("A", "/m/a.mkv", k * 500, k * 500 + 5) for k in range(120, 0, -1)]
    inputs, at, _b = rp.input_clusters(many)
    assert inputs == [("/m/a.mkv", 485.0)]  # past MAX_INPUTS: one input per file
    assert at == [(0, 485.0)] * 120


def test_a_scene_that_plays_later_is_not_read_first():
    """It would wait in memory, as raw pictures, for everything that plays before it."""
    cold_open = Segment("A", "/m/a.mkv", 600, 650)
    before = [Segment("A", "/m/a.mkv", 130, 180), Segment("A", "/m/a.mkv", 185, 580)]
    after = [Segment("A", "/m/a.mkv", 648.5, 700), Segment("A", "/m/a.mkv", 640, 660),
             Segment("A", "/m/a.mkv", 300, 310)]
    inputs, at, _b = rp.input_clusters([cold_open, *before, *after])
    assert [off for _f, off in inputs] == [585.0, 115.0, 285.0]
    # each one is read on from: a second or two of overlap is fine, 60 s of it is not
    assert [n for n, _off in at] == [0, 1, 1, 0, 1, 2]


def test_encode_command_seeks_and_trims_relative_to_the_seek():
    segs = [Segment("S01E01", "/m/a.mkv", 1200, 1230), Segment("S01E02", "/m/b.mkv", 5, 95)]
    plan = build(segs=segs, probe=lambda f: info(video={"codec": "hevc"}) if f == "/m/a.mkv" else info())
    cmd = plan.command
    i = cmd.index("/m/a.mkv")
    assert cmd[i - 3:i] == ["-ss", "1185.000", "-i"]
    assert "trim=start=15.000:end=45.000" in plan.files["filter.txt"]
    assert "trim=start=5.000:end=95.000" in plan.files["filter.txt"]  # b.mkv: no seek


def test_a_long_cut_is_made_in_short_pieces(monkeypatch):
    """Some are made at a time, and a change makes a whole piece again."""
    segs = [Segment(f"S01E{k:02d}", f"/m/{k}.mkv", 100, 160) for k in range(5)]
    assert build(segs=segs, mode="encode").pieces == []
    monkeypatch.setattr(rp, "PIECE_SECONDS", 120.0)
    assert build(segs=segs[:2], mode="encode").pieces == []  # starting ffmpeg takes time too
    assert build(segs=segs, mode="copy").pieces == []
    assert [p.seconds for p in build(segs=segs, mode="encode").pieces] == [120, 120, 60]
    long = [Segment("S01E01", "/m/a.mkv", 100, 700)]  # one scene is never split
    assert [p.seconds for p in build(segs=long, mode="encode").pieces] == [600]


def test_a_piece_opens_few_files():
    """Memory goes by how many pictures are open at once, and by how large they are."""
    uhd = lambda _f: info(video={"width": 3840, "height": 2160})  # noqa: E731
    segs = [Segment(f"S01E{k:02d}", f"/m/{k}.mkv", 100, 120) for k in range(14)]
    assert [p.command.count("-i") for p in build(segs=segs, mode="encode").pieces] == [8, 6]
    assert build(segs=segs[:8], mode="encode").pieces == []
    assert build(segs=segs[:2], probe=uhd, mode="encode").pieces == []
    assert build(segs=segs, probe=uhd, mode="copy").pieces == []  # reads one after another

    plan = build(segs=segs[:5], probe=uhd, mode="encode")
    folder = OUT.with_name(".Harbor Lights - fan cut.pieces")
    assert plan.pieces_dir == str(folder)
    assert [p.command.count("-i") for p in plan.pieces] == [2, 2, 1]
    assert [p.seconds for p in plan.pieces] == [40, 40, 20]
    assert [p.command[-1] for p in plan.pieces] == [str(folder / f"000{n}.mp4") for n in (1, 2, 3)]
    assert all("-c:a" not in p.command and "libx264" in p.command for p in plan.pieces)
    assert plan.files["pieces.txt"].splitlines()[3:5] == [q(folder / "0002.mp4"),
                                                          "duration 40.000000"]
    # the sound is made whole, and the last step copies both and ends like any other plan
    assert plan.sound and plan.sound.command[-1] == str(folder / "sound.mkv")
    assert plan.sound.command[plan.sound.command.index("-c:a") + 1] == "aac"
    assert "[v" not in plan.files["filter.txt"] and "concat=n=5:v=0:a=1[a]" in plan.files["filter.txt"]
    assert ffmpeg.graph_option(FFmpegCfg()) not in plan.command
    assert [plan.command[plan.command.index(c) + 1] for c in ("-c:v", "-c:a")] == ["copy", "copy"]
    assert plan.command[-1] == plan.output_tmp and plan.to_dict()["pieces"][0][0] == "ffmpeg"

    vast = {"width": 9000, "height": 9000}
    silent = build(segs=segs, probe=lambda _f: info(no_audio=True, video=vast), mode="encode")
    assert len(silent.pieces) == 14 and "filter.txt" not in silent.files and not silent.sound
    assert silent.command.count("-i") == 2  # the pieces and the chapters


def test_a_piece_reads_no_more_of_a_film_than_it_shows():
    """A minute of 4K that is decoded for nothing takes longer than opening the file again."""
    segs = [Segment("A", "/m/a.mkv", 600, 610), Segment("A", "/m/a.mkv", 625, 640),
            Segment("A", "/m/a.mkv", 700, 710)]
    assert rp.input_clusters(segs)[0] == [("/m/a.mkv", 585.0)]
    assert rp.input_clusters(segs, sound=False)[0] == [("/m/a.mkv", 598.0), ("/m/a.mkv", 698.0)]


def on_card(video, quality="fast", fx=None):
    segs = [Segment("A", f"/m/{k}.mkv", 100, 160, fx=fx or {}) for k in range(3)]
    plan = rp.build_plan(cut_of(segs), FFmpegCfg(nvenc=True), OUT, WORK,
                         lambda _f: info(video=video), mode="encode", quality=quality)
    return plan, plan.pieces[0], plan.files["piece1.txt"], plan.files["plain1.txt"]


def test_the_card_makes_4k_smaller_before_it_is_fetched(monkeypatch):
    monkeypatch.setattr(rp, "PIECE_SECONDS", 60.0)
    plan, piece, graph, plain = on_card(UHD_HDR)
    assert "scale_cuda=1920:800:interp_algo=bicubic,hwdownload,format=p010le,fps=" in graph
    assert piece.command[piece.command.index("-hwaccel_output_format") + 1] == "cuda"
    # what runs when the card can't read the file knows nothing of it
    assert "cuda" not in plain and "scale=1920:800" in plain and "lut3d" in plain
    assert "-hwaccel" not in piece.plain and piece.plain[-1] == piece.path
    assert not any("cuda" in x for x in plan.sound.command)
    # nothing gets smaller, or the card can't read it: as before
    for video, quality in ((UHD_HDR, "best"), ({}, "best"), ({**UHD_HDR, "codec": "h264"}, "fast")):
        _, piece, graph, _ = on_card(video, quality)
        assert "cuda" not in graph and "-hwaccel_output_format" not in piece.command
        assert "-hwaccel" in piece.command


@pytest.mark.parametrize(("crop", "size", "expect"), [
    (None, (3840, 1608), ("1920:804", "")),
    # bars at the top and bottom go: all of it gets smaller, then the bars are cut off
    ([0, 0.12778, 1, 0.74444], (3840, 2160), ("1920:1080", "crop=1920:804:0:138")),
    # half of a 4K picture is as large as the film already
    ([0.25, 0.25, 0.5, 0.5], (3840, 1608), (None, "crop=iw*0.50000")),
    (None, (7680, 3216), (None, "")),  # too much smaller for the card to do well
])
def test_what_comes_off_the_card(crop, size, expect):
    from fanscut.render.effects import OnCard, off_card

    fetch, cropped = off_card(OnCard(*size, "p010le"), 1920, 804, crop)
    assert fetch[-2:] == ["hwdownload", "format=p010le"]
    small, cut = expect
    assert fetch[0].startswith(f"scale_cuda={small}:") if small else len(fetch) == 2
    assert cropped.startswith(cut) and bool(cropped) == bool(cut)
    assert off_card(None, 1920, 804, None) == ([], "")


def test_the_card_and_the_table_do_not_change_what_a_piece_shows(tmp_path, monkeypatch):
    """So a film from before them, or made without the card, can be copied from."""
    monkeypatch.setattr(rp, "PIECE_SECONDS", 60.0)
    film = tmp_path / "a.mkv"
    film.write_bytes(b"film")
    segs = [Segment("A", str(film), 100 * k, 100 * k + 60) for k in (1, 2)]
    seen = []
    monkeypatch.setattr(rp.reuse, "shown", lambda made, *_a: seen.append(made.pictures) or ["", ""])
    rp.build_plan(cut_of(segs), FFmpegCfg(nvenc=True), OUT, WORK, lambda _f: info(video=UHD_HDR),
                  mode="encode", quality="fast")
    assert all("tonemap=hable" in x and "cuda" not in x and "lut3d" not in x for x in seen[0])


def test_a_dissolve_is_never_split_between_pieces():
    segs = [Segment("A", f"/m/{k}.mkv", 100, 160) for k in range(5)]
    segs[2].fx = {"transition": {"type": "dissolve", "duration": 1.0}}
    groups = [(0, 0), (1, 2), (3, 3), (4, 4)]
    assert rp.split(segs, groups, lambda _f: rp.OPEN_PIXELS) == groups
    assert rp.split(segs, groups, lambda _f: rp.OPEN_PIXELS // 3) == [(0, 2), (3, 4)]
    assert rp.split(segs, groups, lambda _f: 1, 120) == [(0, 0), (1, 2), (3, 4)]  # two minutes
    whole = build(segs=segs, probe=lambda _f: info(video={"width": 9000, "height": 9000}))
    assert [p.command.count("-i") for p in whole.pieces] == [1, 2, 1, 1]


def test_hdr_is_converted_after_the_picture_is_made_smaller():
    """The conversion is by far the slowest step, and 1080p has a quarter of the pixels."""
    for fx in ({}, {"video": {"mirror": True}}):
        seg = Segment("S01E01", "/m/a.mkv", 0, 40, fx=fx)
        f = build(segs=[seg], probe=lambda _f: info(video=UHD_HDR), quality="fast").files["filter.txt"]
        assert f.index("scale=1920:") < f.index("lut3d=") < f.index("pad=1920:")
        assert "force_divisible_by=2" in f
