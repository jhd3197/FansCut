"""Sound made for films whose main track is in another format than the others have."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fanscut.config import FFmpegCfg
from fanscut.render.ffmpeg import probe
from fanscut.server import create_app
from fanscut.timeline import recipe
from fanscut.virtual import finder, mkv, sounds, soundtracks
from fanscut.virtual.check import Film, check
from fanscut.virtual.fit import Fit
from fanscut.virtual.fit import part as fitted_part
from tests.conftest import needs_ffmpeg
from tests.test_virtual import X264, as_film, film, frames, packets, write
from tests.test_virtual_api import digest, make
from tests.test_virtual_joins import SHOW, episode, heard, path_of, tone

pytestmark = needs_ffmpeg
CFG = FFmpegCfg()
# How far off sound may be, in samples: 7 ms. The files made here say that they start 5 ms
# late, which FansCut drops and mkvmerge never writes. Lips and words part at 40.
OFF = 340
TALK = ("-metadata:s:a:1", "title=Commentary with the cast")


def noisy(path: Path, seed: int, *tracks: tuple[str, int, str], seconds: float = 8) -> Path:
    """A film with noise for sound, never twice the same: (codec, channels, title) of each
    track, all of them the same noise."""
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
           f"testsrc2=size=160x120:rate=24:duration={seconds}", "-f", "lavfi", "-i",
           f"anoisesrc=seed={seed}:amplitude=0.2:sample_rate=48000:duration={seconds}",
           "-map", "0:v"]
    for i, (codec, channels, title) in enumerate(tracks):
        cmd += ["-map", "1:a", f"-c:a:{i}", codec, f"-ac:a:{i}", str(channels),
                f"-metadata:s:a:{i}", "language=eng", f"-metadata:s:a:{i}", f"title={title}",
                f"-disposition:a:{i}", "default" if not i else "0"]
    subprocess.run([*cmd, *X264, "-g", "24", "-strict", "-2", "-cluster_time_limit", "1000",
                    str(path)], check=True)
    return path


def maker(tmp_path: Path) -> soundtracks.Soundtracks:
    return soundtracks.Soundtracks(SimpleNamespace(  # type: ignore[arg-type]
        cfg=SimpleNamespace(ffmpeg=CFG, data_dir=tmp_path / "data")))


def fitting(tmp_path: Path, f: Film, fit: Fit, stop: float | None = None, chapter: str = "",
            start: float = 0) -> mkv.Part:
    index = mkv.read_index(f.head)
    made = maker(tmp_path).make(f, index, fit, f.title, lambda _: None)
    return fitted_part(f.head, index, fit, mkv.read_blocks(f.head, index, fit.scan), stop, chapter,
                       mkv.start_point(f.head, index, start) if start else 0, sounds=made)


def late(a: np.ndarray, b: np.ndarray) -> int:
    """By how many samples `b` comes after `a`."""
    n = 1 << 17
    x = np.fft.irfft(np.fft.rfft(b[:n], 2 * n) * np.conj(np.fft.rfft(a[:n], 2 * n)))
    k = int(np.argmax(x))
    return k if k < n else k - 2 * n


def by_clock(path: Path, track: int, at: float, seconds: float) -> np.ndarray:
    """What is heard from a moment on, by the file's own times."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-copyts", "-i", str(path), "-map",
                          f"0:a:{track}", "-af", "aresample=async=1:first_pts=0,"
                          f"atrim=start={at}:duration={seconds}", "-ac", "1", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def test_only_the_missing_sound_is_made(tmp_path):
    """As the three Lord of the Rings films have it: no two begin with the same format, and
    two of them have AC3 on another track."""
    paths = [noisy(tmp_path / "a.mkv", 1, ("eac3", 6, "Atmos"), ("ac3", 2, "Commentary")),
             noisy(tmp_path / "b.mkv", 2, ("aac", 6, "Web"), ("flac", 6, "Lossless"),
                   ("ac3", 6, "Embedded")),
             noisy(tmp_path / "c.mkv", 3, ("flac", 6, "Lossless"), ("ac3", 6, "Dolby Digital"))]
    films = [as_film(p, t) for p, t in zip(paths, "ABC", strict=True)]
    r = check(films, False)
    assert r.problems == [] and r.warnings == [] and r.silent == [[], [], []]
    assert [f.moves.get(4 if i == 1 else 3, 0) for i, f in enumerate(r.fits)] == [0, 2, 2]
    assert [[(n, m.source) for n, m in f.made.items()] for f in r.fits] == [[(2, 2)], [], []]
    assert [n["film"] for n in r.notes] == [0, 1, 2]
    assert r.notes[0]["text"] == (
        "FansCut makes an AC3 5.1 track from its sound, like the others have. Its own is "
        "E-AC3 5.1, and still there to pick.")
    assert r.notes[1]["text"] == ("Its AC3 5.1 track plays, like the others have. Its AAC 5.1 "
                                  "track is still there to pick.")
    assert r.unhappy(0) and not r.unhappy(1) and r.score(0) > r.score(1)

    parts = [fitting(tmp_path, f, fit, None, f.title)
             for f, fit in zip(films, r.fits, strict=True)]
    layout = mkv.Layout(parts)
    out = write(layout, tmp_path / "joined.mkv")
    assert frames(out) == [x for p in paths for x in frames(p)]
    frames(out, "0:a:0")  # decodes from end to end without a complaint
    got = packets(out, "0:a:0")
    assert got[-len(packets(paths[2], "0:a:1")):] == packets(paths[2], "0:a:1")
    info = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
         "stream=codec_name,channels:stream_disposition=default:stream_tags=language,title",
         "-of", "json", str(out)], capture_output=True, check=True).stdout)["streams"]
    assert (info[0]["codec_name"], info[0]["channels"]) == ("ac3", 6)
    assert info[0]["tags"]["language"] == "eng" and "title" not in info[0]["tags"]
    # players pick the one that never stops, not one that a single film has
    assert [s["disposition"]["default"] for s in info] == [1] + [0] * (len(info) - 1)
    # what each film says, when it says it, and as loud: made from its E-AC3, or its own AC3
    for n, (p, own, alike) in enumerate(zip(paths, (0, 2, 1), (0.8, 0.99, 0.99), strict=True)):
        mine, theirs = by_clock(p, own, 2, 5), by_clock(out, 0, layout.starts[n] / 1000 + 2, 5)
        k = late(mine, theirs)
        assert abs(k) <= OFF, n
        a, b = mine[4800:200_000], theirs[4800 + k:200_000 + k]
        assert np.corrcoef(a, b)[0, 1] > alike, n
        assert b.std() / a.std() == pytest.approx(1, abs=.12 if alike < 0.9 else .01), n
    whole = out.read_bytes()  # any range is right, also one inside the made packets
    made = [i for i, x in enumerate(layout.pieces) if isinstance(x, mkv.Packets)]
    assert len(made) > 5
    for a in range(layout.offsets[made[1]] - 60, layout.offsets[made[1] + 1] + 60, 997):
        assert b"".join(layout.read(a, 41)) == whole[a:a + 41]


def test_made_sound_follows_a_film_that_starts_late_and_stops_early(tmp_path):
    a = as_film(noisy(tmp_path / "a.mkv", 5, ("aac", 2, "")), "A")
    b = as_film(noisy(tmp_path / "b.mkv", 6, ("ac3", 2, "")), "B")
    r = check([b, a], False)
    assert [list(f.made) for f in r.fits] == [[], [2]]
    parts = [fitting(tmp_path, b, r.fits[0], None, "B"),
             fitting(tmp_path, a, r.fits[1], 6000, "A", start=3000)]
    layout = mkv.Layout(parts)
    out = write(layout, tmp_path / "joined.mkv")
    frames(out, "0:a:0")
    begun = parts[1].start / 1000
    mine = by_clock(Path(a.head.path), 0, begun + 0.5, 2)
    theirs = by_clock(out, 0, layout.starts[1] / 1000 + 0.5, 2)
    assert 2 <= begun <= 3 and abs(late(mine, theirs)) <= OFF
    assert probe(CFG, str(out))["duration"] < 8 + 5


def test_which_format_is_taken(tmp_path):
    def those(*films):
        r = check([as_film(f) for f in films], False)
        return r, [sorted(f.made) for f in r.fits]
    ac3 = film(tmp_path / "ac3.mkv", subs=False, channels="6", langs=("eng", "eng"))
    aac = film(tmp_path / "aac.mkv", subs=False, channels="6", audio=("aac",))
    flac = film(tmp_path / "flac.mkv", subs=False, channels="6", audio=("flac",))
    opus = film(tmp_path / "opus.mkv", subs=False, channels="6", audio=("libopus",))
    # the fewest films get another sound, and of two formats the one receivers know
    assert those(aac, aac, ac3)[1] == [[], [], [2]]
    assert those(aac, ac3)[1] == [[2], []]
    r, made = those(flac, opus)
    assert made == [[], []] and "Opus 5.1 audio; in the others it is FLAC" in r.problems[0]["text"]
    # talk about the film is not its sound, however well it fits
    talk = film(tmp_path / "talk.mkv", subs=False, channels="6", audio=("flac", "ac3"),
                langs=("eng", "eng"), extra=TALK)
    r, made = those(talk, ac3)
    assert made == [[2], []] and r.fits[0].made[2].source == 2
    # surround sound is not turned into stereo; stereo plays among surround
    two = film(tmp_path / "two.mkv", subs=False, channels="2", audio=("ac3",))
    assert those(two, flac)[0].problems != []
    assert those(two, ac3)[1] == those(two, aac)[1] == [[2], []]
    # the language most films are in, where a film has it
    both = film(tmp_path / "both.mkv", subs=False, channels="6", audio=("aac", "aac"),
                langs=("spa", "eng"))
    r, made = those(both, ac3, ac3)
    assert made[0] == [2] and r.fits[0].made[2].source == 3 and r.warnings == []
    only = film(tmp_path / "only.mkv", subs=False, channels="6", audio=("aac",), langs=("spa",))
    r, made = those(only, ac3, ac3)
    assert made[0] == [2] and r.warnings == ["A film is in Spanish where the others are in English."]


@pytest.mark.parametrize(("codec", "channels"), [
    ("A_AC3", 1), ("A_AC3", 2), ("A_AC3", 6), ("A_EAC3", 2), ("A_EAC3", 6), ("A_DTS", 6),
    ("A_AAC", 1), ("A_AAC", 2), ("A_AAC", 6)])
def test_every_format_comes_out_in_packets_of_the_size_expected(tmp_path, codec, channels):
    encoder = {"A_AC3": "ac3", "A_EAC3": "eac3", "A_DTS": "dca", "A_AAC": "aac"}[codec]
    want = as_film(noisy(tmp_path / "want.mkv", 1, (encoder, channels, ""), seconds=2))
    have = as_film(noisy(tmp_path / "have.mkv", 2, ("flac", channels, ""), seconds=3))
    r = check([want, have], False)
    assert list(r.fits[1].made) == [2]
    made = maker(tmp_path).make(have, mkv.read_index(have.head), r.fits[1], "x", lambda _: None)[2]
    assert made.at(made.count) == pytest.approx(3000, abs=60)
    assert made.each == sounds.CODECS[codec].packet / 48


@pytest.mark.parametrize("suffix", ["mkv", "mp4"])
def test_stereo_plays_among_surround_when_all_have_aac(tmp_path, suffix):
    """As most MP4 films have it. AAC packets all have another size."""
    paths = [noisy(tmp_path / f"a.{suffix}", 1, ("aac", 6, "")),
             noisy(tmp_path / f"b.{suffix}", 2, ("aac", 2, ""))]
    films = [as_film(p) for p in paths]
    r = check(films, False)
    assert r.problems == [] and [list(f.made) for f in r.fits] == [[], [2]]
    layout = mkv.Layout([fitting(tmp_path, f, fit) for f, fit in zip(films, r.fits, strict=True)])
    out = write(layout, tmp_path / "joined.mkv")
    assert frames(out) == [x for p in paths for x in frames(p)]
    frames(out, "0:a:0")
    mine, theirs = by_clock(paths[1], 0, 2, 5), by_clock(out, 0, layout.starts[1] / 1000 + 2, 5)
    k = late(mine, theirs)
    # ffmpeg notes in an MKV that AAC starts a packet late, and players hold the whole track to
    # it. mkvmerge does not, and an MP4 says it in its own way.
    assert abs(k) <= OFF + (1024 if suffix == "mkv" else 0)
    a, b = mine[4800:200_000], theirs[4800 + k:200_000 + k]
    # by_clock's one channel is an average: of two that have it, or of five where two do
    assert np.corrcoef(a, b)[0, 1] > 0.8
    whole = out.read_bytes()
    made = [i for i, x in enumerate(layout.pieces) if isinstance(x, mkv.Packets)]
    for at in range(layout.offsets[made[1]] - 60, layout.offsets[made[1] + 1] + 60, 997):
        assert b"".join(layout.read(at, 41)) == whole[at:at + 41]


def test_a_track_that_stops_early_or_has_no_room_is_refused(tmp_path, monkeypatch):
    a = as_film(noisy(tmp_path / "a.mkv", 1, ("ac3", 2, "")))
    b = as_film(noisy(tmp_path / "b.mkv", 2, ("aac", 2, "")))
    fit = check([a, b], False).fits[1]
    index, sound = mkv.read_index(b.head), maker(tmp_path)
    b.head.duration = 60_000
    with pytest.raises(soundtracks.SoundError, match="only 8 s long"):
        sound.make(b, index, fit, "x", lambda _: None)
    assert list(sound.folder.iterdir()) == []
    monkeypatch.setattr(soundtracks.shutil, "disk_usage", lambda _: SimpleNamespace(free=1000))
    with pytest.raises(soundtracks.SoundError, match="no room"):
        sound.make(b, index, fit, "x", lambda _: None)


# -- in the app ----------------------------------------------------------------------------
NAMES = ("Tide Pool (2001) {tmdb-901}", "Tide Pool Two (2003) {tmdb-902}",
         "Tide Pool Three (2005) {tmdb-903}")


@pytest.fixture
def client(cfg, tmp_path):
    for i, (name, audio) in enumerate(zip(NAMES, ("ac3", "aac", "ac3"), strict=True)):
        film(tmp_path / "movies" / name / "film.mkv", tone=300 + 200 * i, audio=(audio,),
             subs=False)
    cfg.library.movies.path = str(tmp_path / "movies")
    cfg.catalogues.offline = True
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        c.core = c.app.state.core  # type: ignore[attr-defined]
        yield c


def test_a_movie_with_made_sound_plays_and_cleans_up(client, tmp_path):
    before = digest(tmp_path / "movies")
    v = make(client)
    assert v["state"] == "ready", v["problems"]
    assert "makes an AC3 stereo track" in v["notes"][0]["text"] and v["notes"][0]["film"] == 1
    folder = tmp_path / "data" / "virtual" / "sounds"
    sound = next(folder.glob("*.sound"))
    assert v["extra"] > sound.stat().st_size > 100_000
    url = f"/api/virtual/drive/{v['file']}"
    out = tmp_path / "joined.mkv"
    out.write_bytes(client.get(url).content)
    client.core.virtual._layouts.clear()  # as after a restart: built from what is stored
    assert client.get(url).content == out.read_bytes()
    at = v["duration"] / 2
    assert tone(heard(out, 0, at, 2)) == pytest.approx(500, abs=3)  # the second film, AC3 now
    assert digest(tmp_path / "movies") == before

    stamp = sound.stat().st_mtime_ns
    client.post(f"/api/virtual/{v['id']}/prepare")
    client.core.worker.run_pending()
    assert sound.stat().st_mtime_ns == stamp  # made once
    client.core.virtual._looked.clear()
    kept = sound.read_bytes()
    sound.unlink()  # by someone tidying up: said, and made again
    assert client.get(url).status_code != 200
    client.post(f"/api/virtual/{v['id']}/prepare")
    client.core.worker.run_pending()
    assert len(sound.read_bytes()) == len(kept) and client.get(url).status_code == 200
    client.delete(f"/api/virtual/{v['id']}")
    assert list(folder.iterdir()) == []


def test_a_join_between_episodes_in_two_formats(cfg, tmp_path):
    """The clip is made of the sound that plays, not of the format the file has."""
    for n, audio in ((1, "aac"), (2, "ac3")):
        episode(path_of(tmp_path / "shows", n), n, audio=(audio,))
    cfg.library.folder.path = str(tmp_path / "shows")
    cfg.catalogues.offline = True
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        core = c.app.state.core
        core.detect_season = lambda *a: {}
        v = c.post("/api/virtual", json={"series": SHOW}).json()
        core.worker.run_pending()
        c.put(f"/api/virtual/{v['id']}", json={"films": [
            {"key": SHOW, "episode": "S01E01", "credits": 12.0},
            {"key": SHOW, "episode": "S01E02", "start": 4.1}]})
        core.worker.run_pending()
        v = c.get(f"/api/virtual/{v['id']}").json()
        join = v["films"][1]["joined"]
        assert v["state"] == "ready" and join["mode"] == "blend" and not join["why"], v
        out = tmp_path / "joined.mkv"
        out.write_bytes(c.get(f"/api/virtual/drive/{v['file']}").content)
    frames(out, "0:a:0")
    level = np.sqrt((heard(out, 0, join["at"] - 3, 8).reshape(-1, 480) ** 2).mean(1))
    assert level.min() > 0.01  # no hole
    assert tone(heard(out, 0, join["at"] - 2, 1)) == pytest.approx(470, abs=3)
    assert tone(heard(out, 0, join["at"] + 5, 1)) == pytest.approx(640, abs=3)


def test_a_cut_file_takes_the_version_it_was_made_for(cfg, tmp_path, monkeypatch):
    """The extended film is first in the library; the cut file is of the shorter one."""
    monkeypatch.setattr(finder, "_titles", lambda: {
        "tide pool": [(2001, 862)], "tide pool two": [(2004, 863)]})
    root = tmp_path / "films"
    for i, name in enumerate(("Tide Pool (2001)", "Tide Pool Two (2004)")):
        film(root / name / f"{name}.mkv", seconds=10, tone=300 + 200 * i, subs=False)
    film(root / "Tide Pool (2001)" / "Tide Pool (2001) - In cinemas.mkv", seconds=8, subs=False)
    cfg.library.movies.path = str(root)
    cfg.catalogues.offline = True
    cut = {"schema": recipe.SCHEMA, "kind": recipe.KIND, "title": "The pool", "series": {"title": "The pool"},
           "sources": {"M862": {"kind": "movie", "tmdb": 862, "duration": 8.0},
                       "M863": {"kind": "movie", "tmdb": 863, "duration": 10.0}},
           "parts": [{"title": "The pool", "segments": [
               {"src": "M862", "start": 0, "end": 6}, {"src": "M863", "start": 0, "end": 10}]}]}
    with TestClient(create_app(cfg, tmp_path / "config.yaml", start_worker=False)) as c:
        core = c.app.state.core
        first = next(m for m in core.library.list_movies(merged=False)[0] if m.year == 2001)
        for wanted, name in ((8.0, " - In cinemas"), (10.0, "")):
            cut["sources"]["M862"]["duration"] = wanted
            r = c.post("/api/virtual/from-cut", json={"cut": cut})
            assert r.status_code == 201, r.text
            core.worker.run_pending()
            v = c.get(f"/api/virtual/{r.json()['id']}").json()
            assert v["state"] == "ready", (first.file, v["problems"])
            assert v["films"][0]["playing"] == f"Tide Pool (2001){name}.mkv"
            assert v["films"][0]["credits"] == 6 and not [
                n for n in v["notes"] if "not sure" in n["text"]]
