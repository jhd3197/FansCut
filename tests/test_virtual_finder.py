"""The list of film series, matching it to a library, and drawing covers."""

import json
import re
import runpy
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from fanscut.library import known
from fanscut.models import Movie
from fanscut.virtual import covers, finder

ROOT = Path(__file__).resolve().parent.parent


def movie(title: str, year: int, tmdb: int | None = None, **kw) -> Movie:
    name = f"{title} ({year})"
    return Movie(key=f"folder:{name}", source="folder", title=title, year=year, tmdb_id=tmdb,
                 file=kw.pop("file", f"/films/{name}/{name}.mkv"), **kw)


# -- the list -----------------------------------------------------------------------------
def test_the_list_is_sound():
    series = finder.known_series()
    assert len(series) > 1000
    assert len({s.id for s in series}) == len(series)
    for s in series:
        assert s.name and 2 <= len(s.films) <= 40, s.name
        assert len({f[0] for f in s.films}) == len(s.films), s.name
        years = [f[2] for f in s.films]
        assert years == sorted(years) and all(f[1] for f in s.films), s.name
    by_id = {s.id: s for s in series}
    for fact in known.KNOWN_MOVIES:  # what FansCut already knew by hand agrees with it
        films = {f[0]: f[2] for f in by_id[f"tmdb-{fact['collection']}"].films}
        assert films[fact["tmdb"]] == fact["year"], fact["title"]
    text = (ROOT / "fanscut" / "virtual" / "series.json").read_text(encoding="utf-8").lower()
    assert not re.search(r"\bxxx\b|porn", text)


def test_the_list_is_built_from_wikidata_rows():
    build = runpy.run_path(str(ROOT / "scripts" / "build-film-series.py"))["build"]

    def row(series, tmdb, year, title, **kw):
        return {"series": series, "name": f"{series} film series", "film": f"Q9{tmdb}",
                "tmdb": str(tmdb), "released": f"{year}-05-01", "title": title, **kw}
    rows = [row("Q1", 2, 1999, "Second", collection="77"), row("Q1", 1, 1997, "First"),
            row("Q1", 3, 1998, "A cartoon", short="x"), row("Q1", 4, 1998, "Special", minutes="22"),
            row("Q1", 5, 2001, "Long", minutes="2"),  # in hours
            row("Q2", 6, 2000, "Alone"),
            row("Q5", 1, 1997, "First", collection="77"), row("Q5", 2, 1999, "Second"),
            row("Q3", 7, 2000, "A"), row("Q3", 8, 2001, "B", adult="x"), row("Q3", 9, 2002, "C"),
            *(row("Q4", 100 + i, 1990, f"No {i}") for i in range(60))]
    assert build(rows) == [["tmdb-77", "Q1",
                            [[1, "First", 1997], [2, "Second", 1999], [5, "Long", 2001]]]]


# -- a library ----------------------------------------------------------------------------
def test_films_are_matched_by_id_or_by_title_and_year():
    films = [movie("Harry Potter and the Sorcerer's Stone", 2001),  # the American title
             movie("Harry Potter and the Chamber of Secrets", 2002, 672),
             movie("Harry Potter and the Deathly Hallows - Part 1", 2011),  # a year out
             movie("The Matrix", 1999), movie("The Matrix", 2030)]
    sets = finder.find(films)
    [hp] = [s for s in sets if s.series.id == "tmdb-1241"]
    assert sorted(hp.owned) == [0, 1, 6] and len(hp.series.films) == 8
    assert finder.tmdb_of(films[4]) is None  # nothing by that name in 2030
    assert not [s for s in sets if "Matrix" in s.series.name]  # one film is no series


def test_an_mkv_is_taken_over_another_copy_and_off_disk_films_are_missing():
    films = [movie("Toy Story", 1995, 862, file="/a/Toy Story.mp4"),
             movie("Toy Story", 1995, 862, file="/b/Toy Story.mkv"),
             movie("Toy Story 2", 1999, 863), movie("Toy Story 3", 2010, 10193, file=None)]
    s = next(s for s in finder.find(films) if s.series.id == "tmdb-10194")
    assert [m.file for m in s.movies][0] == "/b/Toy Story.mkv" and len(s.owned) == 2


def test_the_librarys_own_collections_count_too():
    films = [movie("Tide Pool", 2001, 901, collections=["Tide Pool"], tmdb_collection=9),
             movie("Tide Pool Two", 2003, 902, collections=["Tide Pool"], tmdb_collection=9),
             movie("Other", 2003, 903, collections=["IMDb Top 250"]),
             movie("Another", 2004, 904, collections=["IMDb Top 250"])]
    assert [(s.series.id, len(s.owned)) for s in finder.find(films)] == [("tmdb-9", 2)]


# -- covers -------------------------------------------------------------------------------
def poster(i: int) -> Image.Image:
    img = Image.new("RGB", (400, 600), (40 + 20 * (i % 10), 60, 200 - 15 * (i % 10)))
    ImageDraw.Draw(img).ellipse((100, 80, 300, 380), fill="white")
    return img


@pytest.mark.parametrize("n", [2, 3, 5, 8, 14, 50])
@pytest.mark.parametrize("style", covers.STYLES)
def test_every_style_takes_any_number_of_films(style, n):
    title = "A Series With a Fairly Long Name" if n % 2 else "Tides"
    img = covers.MAKE[style]([poster(i) for i in range(n)], title, f"{n} films in one")
    assert img.size == (1000, 1500) and img.mode == "RGB"
    assert len(covers.jpeg(img)) < 2_000_000


def test_the_grid_shows_whole_posters():
    for n in range(2, 51):
        side, places, free = covers._placed(n)
        cells = [(x + a, y + b) for x, y, size in places for a in range(size) for b in range(size)]
        assert len(places) == n and len(set(cells)) == len(cells) == side * side - len(free)
        assert all(0 <= x < side and 0 <= y < side for x, y in cells)


def test_a_film_without_a_poster_gets_its_name():
    img = covers.blank("Tide Pool")
    assert img.getextrema()[0][1] == 255  # white letters
    assert covers.opened(b"not a picture") is None
    assert json.dumps(covers.tone([img, poster(1)]))  # plain numbers
