"""The documented tag catalog stays in sync with Marcarr's occasion-cue fixes.

The labelling pipeline runs in Marcarr, so the full eval fixture from
Marcarr #77 cannot run here without copying unreleased labelling code.
These tests pin the catalog itself: the cues that caused snowy scenes to
be tagged Christmas, and bats or a pumpkin patch to be tagged Halloween,
must stay out of the list.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT / "docs" / "tags-v1.json").read_text(encoding="utf-8"))
BY_ID = {t["id"]: t for t in CATALOG["tags"]}


def cues(tag_id: str) -> tuple[list[str], list[str], str]:
    t = BY_ID[tag_id]
    c = t.get("cues") or {}
    return list(c.get("see") or []), list(c.get("hear") or []), t.get("hint") or ""


def test_catalog_is_the_shared_list() -> None:
    assert CATALOG["schema"] == 3 and CATALOG["kind"] == "fanscut-tags"
    assert CATALOG["version"] == 2
    assert "occasion" in CATALOG["families"] and "time" in CATALOG["families"]


def test_christmas_does_not_use_snow_or_bare_santa() -> None:
    see, hear, hint = cues("christmas")
    assert "snow" not in see
    assert "presents" not in hear
    assert "Santa" not in hear
    assert "carol" not in hear
    assert "Santa Claus" in see or "Santa Claus" in hear
    assert "Christmas" in hear
    assert "snow" in hint.lower() and "not Christmas" in hint


def test_halloween_does_not_use_bats_or_bare_pumpkins() -> None:
    see, hear, hint = cues("halloween")
    for bad in ("bats", "pumpkins", "black cats", "skeletons", "witch hats", "cobwebs"):
        assert bad not in see
        assert bad not in hear
    assert "jack-o'-lanterns" in see
    assert "Halloween" in hear
    assert "pumpkin" in hint.lower() and "not Halloween" in hint


@pytest.mark.parametrize(
    ("tag_id", "banned_see", "banned_hear"),
    [
        ("thanksgiving", ("roast turkey", "autumn leaves"), ("turkey", "grateful")),
        ("wedding", ("an altar", "bouquets"), ("I do",)),
        ("new-year", ("fireworks", "champagne"), ("midnight",)),
        ("valentines-day", ("roses",), ()),
        ("funeral", ("a grave",), ("buried",)),
        ("summer-holiday", (), ("holiday", "trip")),
        ("birthday", (), ("years old",)),
        ("festival", (), ("fair",)),
    ],
)
def test_other_occasions_drop_generic_cues(
    tag_id: str, banned_see: tuple[str, ...], banned_hear: tuple[str, ...]
) -> None:
    see, hear, hint = cues(tag_id)
    for word in banned_see:
        assert word not in see, word
    for word in banned_hear:
        assert word not in hear, word
    assert "alone" in hint.lower() or "not " in hint.lower()


def test_snow_and_rain_are_weather_cues_of_themselves() -> None:
    snow_see, snow_hear, _ = cues("snow")
    rain_see, rain_hear, _ = cues("rain")
    assert BY_ID["snow"]["family"] == "weather" and BY_ID["rain"]["family"] == "weather"
    assert "snow" in snow_see
    assert "rain" in rain_see
    assert "snow" in snow_hear


def test_installed_marcarr_catalog_matches_docs() -> None:
    """The installed Marcarr (0.3.6+, with #77) ships the same content-tag cues."""
    import marcarr
    from marcarr import api

    ver = tuple(int(x) for x in marcarr.__version__.split(".")[:3])
    assert ver >= (0, 3, 6)
    shipped = api.vocab.public()
    got = {t["id"]: t for t in shipped["tags"]}
    assert set(got) == set(BY_ID)
    for tag_id, expected in BY_ID.items():
        row = got[tag_id]
        assert row["hint"] == expected["hint"]
        assert (row.get("cues") or {}) == (expected.get("cues") or {})
        assert row["family"] == expected["family"]
