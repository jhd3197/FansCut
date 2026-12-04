"""Load and list schema-1 template definitions from a directory of JSON files."""

from __future__ import annotations

import json
from collections.abc import Iterable
from importlib import resources
from pathlib import Path
from typing import Any

from .schema import TemplateError, flatten, validate_definition

_BUILTIN_PKG = "fanscut.templates.builtins"
_BUILTIN_DIR = "v1"


def load_file(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TemplateError(f"template: cannot read {path.name}") from exc
    return validate_definition(raw)


def load_dir(folder: Path) -> list[dict[str, Any]]:
    """Every ``*.json`` in ``folder``, cleaned and sorted by ``order`` then id."""
    if not folder.is_dir():
        raise TemplateError(f"template: no such folder {folder}")
    return _sorted(load_file(p) for p in sorted(folder.glob("*.json")))


def load_builtins() -> list[dict[str, Any]]:
    """The shipped templates (schema v1), from the package data."""
    root = resources.files(_BUILTIN_PKG).joinpath(_BUILTIN_DIR)
    defs = []
    for item in root.iterdir():
        if item.name.endswith(".json"):
            try:
                raw = json.loads(item.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise TemplateError(f"template: cannot read {item.name}") from exc
            defs.append(validate_definition(raw))
    if not defs:
        raise TemplateError("template: no built-in definitions found")
    return _sorted(defs)


def _sorted(defs: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out = list(defs)
    seen: set[str] = set()
    for d in out:
        if d["id"] in seen:
            raise TemplateError(f"template: duplicate id {d['id']!r}")
        seen.add(d["id"])
    out.sort(key=lambda d: (d.get("order", 100), d["id"]))
    return out


def as_public(defs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [flatten(d) for d in defs]
