"""Built-in cut templates, loaded from versioned JSON definitions.

    trilogy-merge   two or more films into one (one part, every film in order)
    watch-order     films as parts, in the order you pick (a playlist or a show)
    chronological   a series re-ordered by story time (one part per season to start)
    canon           a series without filler (canon and mixed episodes, whole)
    winter-edition  accepted Christmas or snow scenes of the films you pick

The output is the same repo shape as published cuts (jhd3197/took): the
recipe at the root, a README for people and an outline for the editor. It
holds no media: sources are TMDB ids / episode keys with the user's own
durations, ready to refine in the editor and share.

Definitions live in ``fanscut/templates/builtins/v1/`` (schema 1). A
themed / supercut template carries ``tag_rules`` (any/all tags, status,
optional found_by and clip length).
"""

from __future__ import annotations

from typing import Any

from .build import alias, files, movie_doc, runtime_label, series_doc, slug, summarize
from .load import as_public, load_builtins, load_dir, load_file
from .schema import SCHEMA, TemplateError, flatten, validate_definition

_DEFS = load_builtins()
TEMPLATES: list[dict[str, Any]] = as_public(_DEFS)


def get(tid: str) -> dict[str, Any]:
    t = next((t for t in TEMPLATES if t["id"] == tid), None)
    if t is None:
        raise TemplateError(f"unknown template {tid!r}")
    return t


__all__ = [
    "SCHEMA",
    "TEMPLATES",
    "TemplateError",
    "alias",
    "files",
    "flatten",
    "get",
    "load_builtins",
    "load_dir",
    "load_file",
    "movie_doc",
    "runtime_label",
    "series_doc",
    "slug",
    "summarize",
    "validate_definition",
]
