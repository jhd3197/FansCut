"""Turn a template definition plus the user's library into a fanscut.json recipe."""

from __future__ import annotations

import json
import re
from typing import Any

from marcarr.common.errors import AppError

SLUG_RE = re.compile(r"[^a-z0-9]+")


def slug(title: str) -> str:
    return SLUG_RE.sub("-", title.lower()).strip("-")[:60] or "cut"


def alias(title: str, used: set[str]) -> str:
    """'The Desolation of Smaug' -> 'DOS' (unique, upper-case, recipe-legal)."""
    words = [
        w
        for w in re.findall(r"[A-Za-z0-9]+", title)
        if w.lower() not in {"the", "of", "a", "an", "and"}
    ] or ["SRC"]
    base = "".join(w[0] for w in words).upper()
    base = base if len(base) >= 2 else (words[0][:3].upper() + "X")[:3]
    if not base[0].isalpha():
        base = "M" + base
    out, n = base[:14], 2
    while out in used:
        out, n = f"{base[:12]}{n}", n + 1
    used.add(out)
    return out


def runtime_label(seconds: float) -> str:
    """A short length for previews: '26s', '12 min', '1 hr 5 min'."""
    s = max(0, int(round(float(seconds))))
    if s < 60:
        return f"{s}s"
    m, rem = divmod(s, 60)
    if m < 60:
        return f"{m} min" if rem == 0 else f"{m} min {rem}s"
    h, m = divmod(m, 60)
    if m == 0:
        return f"{h} hr"
    return f"{h} hr {m} min"


def movie_doc(
    template: dict[str, Any], title: str, films: list[dict[str, Any]], author: str = ""
) -> dict[str, Any]:
    """films: [{tmdb, title, year, duration, edition?}] in the chosen order."""
    need = int(template.get("min_items") or (2 if template.get("kind") == "merge" else 1))
    if len(films) < need:
        raise AppError("pick at least two films" if need >= 2 else "pick at least one film")
    used: set[str] = set()
    sources, segs, parts = {}, [], []
    for f in films:
        if not f.get("duration"):
            raise AppError(f"{f['title']}: no runtime known (is the file on disk?)")
        key = alias(f["title"], used)
        src: dict[str, Any] = {
            "kind": "movie",
            "tmdb": f["tmdb"],
            "note": f["title"],
            "duration": round(float(f["duration"]), 3),
        }
        if f.get("edition"):
            src["edition"] = f["edition"]
        sources[key] = src
        seg = {"src": key, "start": 0.0, "end": src["duration"], "desc": f["title"]}
        segs.append(seg)
        parts.append({"title": f["title"], "segments": [seg]})
    tagline = str(
        template.get("tagline")
        or ("{n} films, as one" if template.get("kind") == "merge" else "in story order")
    )
    category = str(
        template.get("category")
        or ("Joined films" if template.get("kind") == "merge" else "Watch in story order")
    )
    return {
        "schema": 2,
        "kind": "timeline",
        "title": title,
        "series": {"title": title},
        "category": category,
        "tagline": tagline.format(n=len(films), title=title),
        "sources": sources,
        "parts": [{"title": title, "segments": segs}] if template.get("kind") == "merge" else parts,
        "credits": {
            "author": author or "you",
            "based_on": f"FansCut template: {template['label']}",
            "license": "CC-BY-4.0",
        },
    }


def series_doc(
    template: dict[str, Any],
    title: str,
    series: dict[str, Any],
    episodes: list[dict[str, Any]],
    author: str = "",
) -> dict[str, Any]:
    """episodes: [{id, season, title, duration, label?}] in aired order."""
    keep = [e for e in episodes if e.get("duration")]
    if template.get("kind") == "canon" or template.get("id") == "canon":
        keep = [e for e in keep if e.get("label") in ("canon", "mixed")]
    if not keep:
        raise AppError(
            "no episodes with a known runtime"
            + (
                " and a canon/mixed label (match the show first)"
                if template.get("kind") == "canon" or template.get("id") == "canon"
                else ""
            )
        )
    sources = {
        e["id"]: {
            "duration": round(float(e["duration"]), 3),
            **({"note": e["title"]} if e.get("title") else {}),
        }
        for e in keep
    }
    by_season: dict[int, list[dict[str, Any]]] = {}
    for e in keep:
        by_season.setdefault(e["season"], []).append(
            {
                "src": e["id"],
                "start": 0.0,
                "end": sources[e["id"]]["duration"],
                **({"desc": e["title"]} if e.get("title") else {}),
            }
        )
    parts = [
        {"title": "Specials" if s == 0 else f"Season {s}", "segments": segs}
        for s, segs in sorted(by_season.items())
    ]
    ser = {"title": series["title"]}
    if series.get("tvdb_id"):
        ser["tvdb_id"] = series["tvdb_id"]
    tagline = str(
        template.get("tagline")
        or ("in story order" if template.get("kind") == "chronological" else "no filler")
    )
    category = str(template.get("category") or ("Anime" if series.get("is_anime") else "Shows"))
    if series.get("is_anime") and category == "Shows":
        category = "Anime"
    return {
        "schema": 2,
        "kind": "timeline",
        "title": title,
        "series": ser,
        "category": category,
        "tagline": tagline,
        "sources": sources,
        "parts": parts,
        "credits": {
            "author": author or "you",
            "based_on": f"FansCut template: {template['label']}",
            "license": "CC-BY-4.0",
        },
    }


def summarize(template: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    """What a preview shows on /new: contents and an estimated length."""
    parts_out = []
    runtime = 0.0
    used: dict[str, int] = {}
    for p in doc.get("parts") or []:
        segs = list(p.get("segments") or [])
        pr = sum(float(s["end"]) - float(s["start"]) for s in segs)
        runtime += pr
        items = [
            {
                "src": s["src"],
                "start": float(s["start"]),
                "end": float(s["end"]),
                "desc": s.get("desc") or "",
            }
            for s in segs[:40]
        ]
        parts_out.append(
            {
                "title": p.get("title") or "Part",
                "segments": len(segs),
                "runtime_seconds": round(pr, 3),
                "runtime_label": runtime_label(pr),
                "items": items,
            }
        )
        for s in segs:
            used[s["src"]] = used.get(s["src"], 0) + 1
    notes = [doc["sources"][k].get("note") or k for k in used if k in doc.get("sources", {})]
    return {
        "title": doc.get("title") or template.get("label") or "Cut",
        "kind": template.get("kind") or "cut",
        "label": template.get("label") or "",
        "description": template.get("description") or "",
        "tagline": doc.get("tagline") or "",
        "runtime_seconds": round(runtime, 3),
        "runtime_label": runtime_label(runtime),
        "part_count": len(parts_out),
        "segment_count": sum(p["segments"] for p in parts_out),
        "source_count": len(used) or len(doc.get("sources") or {}),
        "sources": notes,
        "parts": parts_out,
    }


def files(template: dict[str, Any], doc: dict[str, Any]) -> dict[str, str]:
    """README.md, fanscut.json and outline.md for a new cut repo."""
    srcs = doc["sources"]
    lines = []
    for k, s in srcs.items():
        what = s.get("note") or k
        ed = f" ({s['edition']})" if s.get("edition") else ""
        ident = f"TMDB {s['tmdb']}" if s.get("kind") == "movie" else k
        lines.append(f"- `{k}` {what}{ed} — {ident}")
    runtime = sum(seg["end"] - seg["start"] for p in doc["parts"] for seg in p["segments"])
    readme = f"""# {doc["title"]}

{template["description"]}

A [FansCut](https://github.com/jhd3197/FansCut) cut. This repo holds the recipe
only: timestamps, ordering and fingerprints. No video, audio, subtitles or
artwork. You need your own copies of:

{chr(10).join(lines)}

## Use it

In FansCut, open **Community** and paste this repo's address under **Someone
sent you a cut?**. FansCut checks your copies, finds the cut points in them and
builds the cut on your machine.

Runtime as started: {round(runtime / 60)} min · template: {template["label"]}.

Credits: {doc["credits"].get("author", "")} · license {doc["credits"].get("license", "")}.
"""
    outline = [
        f"# {doc['title']} — outline",
        "",
        "Plan the cut here, then refine it in the FansCut editor. One line per",
        "segment: source, in, out, what happens.",
        "",
    ]
    for p in doc["parts"]:
        outline.append(f"## {p['title']}")
        for seg in p["segments"]:
            outline.append(
                f"- {seg['src']} {seg['start']:.0f}–{seg['end']:.0f}s "
                f"{seg.get('desc', '')}".rstrip()
            )
        outline.append("")
    # Validated so a published cut repo's fanscut.json always matches the
    # community (timeline schema 2) recipe.
    from fanscut.timeline import recipe as tl_recipe

    clean = tl_recipe.validate(doc)
    return {
        "README.md": readme,
        "fanscut.json": json.dumps(clean, indent=2, ensure_ascii=False) + "\n",
        "outline.md": "\n".join(outline),
    }
