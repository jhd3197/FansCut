"""Where an episode's story starts and ends: read from what is known, looked up, suggested."""

import subprocess
from pathlib import Path

import pytest

from fanscut.virtual.points import Seen, plain_runs, read_trims, suggest, windows
from tests.conftest import needs_ffmpeg


def trim(start, end, source="auto"):
    return {"start": start, "end": end, "source": source}


def test_the_parts_around_a_story_are_added_up():
    s = read_trims({"intro": trim(2, 48), "outro": trim(1300, 1340)}, 1342)
    assert (s.opening, s.credits, s.late) == (48, 1300, False)
    assert windows(s) == ((46, 75), (1280, 21))
    # a recap before or after the opening, and a preview after the credits
    s = read_trims({"recap": trim(0, 30), "intro": trim(35, 80), "outro": trim(1300, 1330),
                    "preview": trim(1331, 1342)}, 1342)
    assert (s.opening, s.credits) == (80, 1300)
    # nothing known: nothing to leave out
    s = read_trims({}, 1342)
    assert (s.opening, s.credits) == (None, None) and windows(s) == (None, None)


def test_a_scene_before_the_opening_or_after_the_credits_is_kept():
    s = read_trims({"intro": trim(95, 185), "outro": trim(1200, 1240)}, 1342)
    assert s.late and s.opening is None and s.credits is None
    # a recap, then a scene, then the opening: only the recap goes
    s = read_trims({"recap": trim(0, 25), "intro": trim(120, 210)}, 1342)
    assert s.opening == 25 and not s.late


def test_what_the_user_set_is_taken_as_it_is():
    s = read_trims({"intro": trim(2, 50, "user"), "outro": trim(None, None, "user")}, 1342)
    assert s.opening == 50 and s.opening_set and s.credits is None
    assert windows(s) == (None, None)
    assert windows(read_trims({"intro": trim(2, 20), "outro": trim(100, 118)}, 120)) == (
        (18, 42), (80, 21))  # a short: each look stays in its own half
    other = Seen(opening=48, credits=1300, head=[(83, 83.4)])
    out = suggest({"a": s, "b": other, "c": Seen(opening=48, credits=1300, head=[(84, 84.5)])})
    assert out["a"]["start"] == 50 and out["b"]["start"] == 83.4


def season(n=8, **changes) -> dict[str, Seen]:
    """Episodes whose opening ends at 48 s and whose recap fades out near 84 s."""
    out = {f"S01E{i:02d}": Seen(opening=48, credits=1300, head=[(47.0, 48.2), (83 + i % 3, 84.0)],
                                tail=[(1288.9, 1290.1), (1294, 1295)]) for i in range(1, n + 1)}
    for k, v in changes.items():
        out[k] = v
    return out


def test_a_plain_picture_counts_when_other_episodes_have_one_there():
    out = suggest(season())
    # it starts as the last one goes, and ends as the first one comes
    assert out["S01E01"] == {"start": 84.0, "stop": 1288.9, "look": ""}

    # a scene fades out at 112 s: starting after it would skip half a minute of story
    own = Seen(opening=48, credits=1300, head=[(47, 48.2), (83, 83.8), (111, 112)],
               tail=[(1281, 1282), (1289, 1290)])
    out = suggest(season(S01E05=own))
    assert out["S01E05"] == {"start": 83.8, "stop": 1289, "look": ""}

    # a longer recap that nobody shares: from the earlier point, and worth a look
    long = Seen(opening=48, credits=1300, head=[(47, 48.2), (117, 118)])
    out = suggest(season(S01E05=long))
    assert out["S01E05"]["start"] == 48.2 and "another point" in out["S01E05"]["look"]
    assert out["S01E05"]["stop"] == 1300  # no fade found: where the credits start


def test_reasons_to_check_an_episode_first():
    out = suggest(season(S01E02=Seen(late=True, credits=1300), S01E03=Seen(credits=1300),
                         S01E04=Seen(opening=48, head=[(83, 84)])))
    assert out["S01E02"]["start"] is None and "scene comes before" in out["S01E02"]["look"]
    assert out["S01E03"]["look"] == "No opening found."
    assert out["S01E04"]["stop"] is None and out["S01E04"]["look"] == "No credits found."
    assert suggest({}) == {}
    alone = suggest({"S01E01": Seen(opening=48, credits=1300, head=[(83, 84)])})
    assert alone["S01E01"]["start"] == 48  # nobody to agree with


@needs_ffmpeg
@pytest.mark.parametrize("colour", ["white", "black"])
def test_plain_pictures_are_seen(tmp_path: Path, colour):
    path = tmp_path / "e.mkv"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc2=size=160x120:rate=24:duration=12", "-vf",
         f"drawbox=c={colour}:t=fill:enable='between(t,5,6)'",
         "-c:v", "libx264", "-preset", "ultrafast", str(path)], check=True)
    [(start, end)] = plain_runs("ffmpeg", str(path), 1, 10)
    assert start == pytest.approx(5, abs=.3) and end == pytest.approx(6, abs=.3)
    assert plain_runs("ffmpeg", str(path), 8, 3) == []
    assert plain_runs("ffmpeg", str(path), 500, 3) == []  # past the end
