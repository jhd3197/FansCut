"""Rebuild fanscut/virtual/series.json, the film series FansCut can find in a library.

    python scripts/build-film-series.py

The list comes from Wikidata (public domain, CC0): every film series there whose films have
a TMDB id, in order of release. It is asked in a few small questions, one after the other:
together they are too much for one minute of its query service.
"""

from __future__ import annotations

import collections
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

ENDPOINT = "https://query.wikidata.org/sparql"
OUT = Path(__file__).resolve().parent.parent / "fanscut" / "virtual" / "series.json"
FEATURE = 45  # minutes: specials and cartoons between two films are left out
MOST = 40  # longer lists are studios' and TV strands' catalogues, not a story
NOT_A_SERIES = ("feature film", "animated classics", "original movies", " in film", "remakes",
                "xxx", "parody", "animation studios", "anthology films", "filmography",
                "list of", "making of", "animation film")
CLASSES = """SELECT DISTINCT ?class WHERE {
  VALUES ?top { wd:Q24856 wd:Q196600 }  # film series, media franchise
  ?class wdt:P279* ?top . }"""
SERIES = """SELECT DISTINCT ?series ?collection ?name WHERE {
  VALUES ?class { %s }
  ?series wdt:P31 ?class .
  OPTIONAL { ?series wdt:P11805 ?collection . }  # TMDB collection id
  OPTIONAL { ?series rdfs:label ?en . FILTER(LANG(?en) = "en") }
  OPTIONAL { ?series rdfs:label ?mul . FILTER(LANG(?mul) = "mul") }
  BIND(COALESCE(?en, ?mul) AS ?name) FILTER(BOUND(?name))
}"""
MEMBERS = """SELECT DISTINCT ?series ?film ?tmdb WHERE {
  { ?film wdt:P179 ?series . } UNION { ?series wdt:P527 ?film . }
  ?film wdt:P4947 ?tmdb .  # TMDB movie id
}"""
IN_SERIES = "{ ?film wdt:P179 [] . } UNION { [] wdt:P527 ?film . } ?film wdt:P4947 [] ."
RELEASED = f"""SELECT ?film (MIN(?date) AS ?released) WHERE {{
  {IN_SERIES} ?film wdt:P577 ?date . }} GROUP BY ?film"""
TITLES = f"""SELECT DISTINCT ?film ?title ?lang WHERE {{
  {IN_SERIES} ?film rdfs:label ?title .
  BIND(LANG(?title) AS ?lang) FILTER(?lang IN ("en", "mul")) }}"""
MINUTES = f"""SELECT ?film (MAX(?length) AS ?minutes) WHERE {{
  {IN_SERIES} ?film wdt:P2047 ?length . }} GROUP BY ?film"""
SHORT = "SELECT DISTINCT ?film WHERE { ?film wdt:P31 wd:Q24862 ; wdt:P4947 [] . }"
ADULT = "SELECT DISTINCT ?film WHERE { ?film (wdt:P31|wdt:P136) wd:Q185529 ; wdt:P4947 [] . }"


def ask(query: str) -> list[dict[str, str]]:
    req = urllib.request.Request(
        ENDPOINT, data=urllib.parse.urlencode({"query": query}).encode(),
        headers={"User-Agent": "FansCut-series-list/1.0",
                 "Accept": "application/sparql-results+json",
                 "Content-Type": "application/x-www-form-urlencoded"})
    started = time.monotonic()
    with urllib.request.urlopen(req, timeout=90) as r:
        rows = json.load(r)["results"]["bindings"]
    print(f"{len(rows)} rows in {time.monotonic() - started:.0f} s")
    time.sleep(2)
    return [{k: v["value"].rsplit("/entity/", 1)[-1] for k, v in row.items()} for row in rows]


def fetch() -> list[dict[str, str]]:
    """One row per film of a series, with what is known about both."""
    classes = " ".join(f"wd:{r['class']}" for r in ask(CLASSES))
    series = {r["series"]: r for r in ask(SERIES % classes)}
    films: dict[str, dict[str, str]] = collections.defaultdict(dict)
    for r in ask(RELEASED) + ask(MINUTES):
        films[r["film"]].update(r)
    for r in sorted(ask(TITLES), key=lambda r: r["lang"], reverse=True):  # English wins
        films[r["film"]]["title"] = r["title"]
    for mark, query in (("short", SHORT), ("adult", ADULT)):
        for r in ask(query):
            films[r["film"]][mark] = "yes"
    return [{**films[r["film"]], **series[r["series"]], **r}
            for r in ask(MEMBERS) if r["series"] in series]


def _title(name: str) -> str:
    """The joined movie's title: "Bourne franchise" is Bourne, "The Matrix series" The Matrix."""
    short = re.sub(r"[\s(]+((film|movie)\s+)?(series|franchise|films)\)?$", "", name)
    return (short[:1].upper() + short[1:]) or name


def _wanted(r: dict[str, str]) -> bool:
    try:
        minutes = float(r.get("minutes", FEATURE))
    except ValueError:
        minutes = FEATURE
    # a few lengths are in hours: those are features too
    return "short" not in r and "adult" not in r and not 4 < minutes < FEATURE


def build(rows: list[dict[str, str]]) -> list[list[object]]:
    """[[id, name, [[TMDB id, title, year], ...]], ...]; id is "tmdb-<collection>" or a
    Wikidata id."""
    series: dict[str, dict[int, tuple[str, str]]] = collections.defaultdict(dict)
    names: dict[str, tuple[str, str]] = {}
    left_out: set[str] = set()
    for r in rows:
        name, title, qid = r["name"], r.get("title", ""), r["series"]
        if "adult" in r:
            left_out.add(qid)
        if not title or not _wanted(r) or not r["tmdb"].isdigit() \
                or not r.get("released", "")[:4].isdigit():
            continue
        names[qid] = name, r.get("collection") or names.get(qid, ("", ""))[1]
        series[qid][int(r["tmdb"])] = r["released"], title
    out: list[list[object]] = []
    for qid, films in series.items():
        name, collection = names[qid]
        if qid in left_out or not 2 <= len(films) <= MOST \
                or any(x in name.lower() for x in NOT_A_SERIES):
            continue
        ordered = sorted(films.items(), key=lambda f: (f[1][0], f[0]))
        out.append([f"tmdb-{collection}" if collection.isdigit() else qid,
                    _title(name),
                    [[tmdb, title, int(date[:4])] for tmdb, (date, title) in ordered]])
    out.sort(key=lambda s: len(s[2]))  # type: ignore[arg-type]
    once = {str(s[0]): s for s in out}  # two entries for one TMDB collection: the fuller one
    return sorted(once.values(), key=lambda s: (str(s[1]).lower(), str(s[0])))


if __name__ == "__main__":
    found = build(fetch())
    OUT.write_text("[\n" + ",\n".join(
        json.dumps(s, ensure_ascii=False, separators=(",", ":")) for s in found) + "\n]\n",
        encoding="utf-8", newline="\n")
    print(f"{len(found)} series, {sum(len(s[2]) for s in found)} films")  # type: ignore[arg-type]
