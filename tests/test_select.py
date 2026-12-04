"""Unit tests for themed / multi-tag moment selection (no ffmpeg)."""

from fanscut.scenes.select import (
    describe_tags,
    order_segments,
    select_moments,
    tag_filter,
)


def _row(i, start, end, tags, *, status="accepted", film="a", found_by="", summary=""):
    return {
        "id": f"t{i}",
        "film_key": film,
        "tmdb_id": 671,
        "start": start,
        "end": end,
        "tags": tags,
        "status": status,
        "found_by": found_by,
        "summary": summary,
    }


ROWS = [
    _row(1, 0, 10, ["christmas"], summary="presents", found_by="dialogue"),
    _row(2, 8, 16, ["snow"], summary="courtyard", found_by="look-add"),
    _row(3, 40, 50, ["snow"], found_by="look-add"),
    _row(4, 0, 5, ["feast"], status="proposed", found_by="search-closely-scene"),
    _row(5, 0, 12, ["christmas"], film="b", found_by="dialogue"),
]


def test_tag_shorthand_is_tags_any():
    assert tag_filter("Christmas", None, None) == (["christmas"], [])
    assert tag_filter(None, ["snow", "christmas"], None) == (["snow", "christmas"], [])
    assert tag_filter("snow", ["christmas"], None) == (["christmas", "snow"], [])
    assert tag_filter(None, None, ["christmas", "snow"]) == ([], ["christmas", "snow"])


def test_describe_tags():
    assert describe_tags(["christmas", "snow"], []) == "christmas or snow"
    assert describe_tags([], ["christmas", "snow"]) == "christmas and snow"


def test_single_tag_accepted_only():
    out = select_moments(ROWS, tags_any=["christmas"])
    # a: 0-10 christmas overlaps snow 8-16 → merged 0-16, union has christmas
    # b: 0-12 christmas
    assert [(s["film_key"], s["start"], s["end"]) for s in out] == [("a", 0, 16), ("b", 0, 12)]


def test_tags_any_keeps_snow_only_and_merges_overlap():
    out = select_moments(ROWS, tags_any=["christmas", "snow"])
    assert [(s["film_key"], s["start"], s["end"], set(s["tags"])) for s in out] == [
        ("a", 0, 16, {"christmas", "snow"}),
        ("a", 40, 50, {"snow"}),
        ("b", 0, 12, {"christmas"}),
    ]


def test_tags_all_needs_the_union_on_one_stretch():
    out = select_moments(ROWS, tags_all=["christmas", "snow"])
    assert [(s["film_key"], s["start"], s["end"]) for s in out] == [("a", 0, 16)]


def test_found_by_and_status_and_length():
    assert select_moments(ROWS, tags_any=["christmas"], found_by=["look-add"]) == []
    only_look = select_moments(ROWS, tags_any=["snow"], found_by="look-add")
    assert [s["start"] for s in only_look] == [8, 40]  # christmas row dropped before merge
    proposed = select_moments(ROWS, tags_any=["feast"], status="proposed")
    assert len(proposed) == 1 and proposed[0]["start"] == 0
    # merged christmas+snow is 16s; snow-only is 10s. min 12 keeps the merge and film b (12s).
    long_ = select_moments(ROWS, tags_any=["christmas", "snow"], min_segment=12)
    assert [(s["film_key"], s["start"], s["end"]) for s in long_] == [("a", 0, 16), ("b", 0, 12)]
    short = select_moments(ROWS, tags_any=["snow"], max_segment=10)
    assert [(s["film_key"], s["start"]) for s in short] == [("a", 40)]


def test_source_time_order_follows_film_list():
    picked = select_moments(ROWS, tags_any=["christmas", "snow"])
    out = order_segments(picked, ["b", "a"])
    assert [s["film_key"] for s in out] == ["b", "a", "a"]
    assert [s["start"] for s in out] == [0, 0, 40]
