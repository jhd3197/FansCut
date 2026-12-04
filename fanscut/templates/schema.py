"""Schema v1 for a built-in (or user) cut template definition.

A template is a versioned JSON object: identity, who it is for, and — for a
themed supercut — the tag rules that pick scenes. Validation is hand-rolled
so FansCut does not need jsonschema as a direct dependency. The community
timeline recipe (fanscut.json schema 2) is validated separately by
``fanscut.timeline.recipe``.
"""

from __future__ import annotations

import re
from typing import Any

from marcarr.common.errors import AppError

SCHEMA = 1
KINDS = frozenset({"merge", "order", "chronological", "canon", "supercut"})
NEEDS = frozenset({"movies", "series"})
STATUSES = frozenset({"accepted", "proposed", "rejected", "any"})
ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
# Flattened onto the public template dict so existing callers (core, tests, UI)
# keep reading tags_any / min_segment at the top level.
RULE_KEYS = ("tags_any", "tags_all", "status", "found_by", "min_segment", "max_segment")


class TemplateError(AppError):
    """A template definition failed schema v1."""


def _text(v: Any, name: str, limit: int, required: bool = True) -> str:
    if v is None and not required:
        return ""
    if not isinstance(v, str) or not v.strip() or len(v) > limit:
        raise TemplateError(f"template: bad {name}")
    return v.strip()


def _opt_num(v: Any, name: str) -> float | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int | float):
        raise TemplateError(f"template: bad {name}")
    n = float(v)
    if n < 0:
        raise TemplateError(f"template: {name} must be >= 0")
    return n


def _tags(v: Any, name: str) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or not all(
        isinstance(x, str) and x.strip() and len(x) <= 40 for x in v
    ):
        raise TemplateError(f"template: bad {name}")
    return [x.strip() for x in v]


def _tag_rules(raw: Any, kind: str) -> dict[str, Any] | None:
    if raw is None:
        if kind == "supercut":
            raise TemplateError("template: a supercut needs tag_rules")
        return None
    if not isinstance(raw, dict):
        raise TemplateError("template: tag_rules must be an object")
    extra = set(raw) - set(RULE_KEYS)
    if extra:
        raise TemplateError(f"template: unknown tag_rules field {sorted(extra)[0]}")
    rules: dict[str, Any] = {}
    any_tags, all_tags = (
        _tags(raw.get("tags_any"), "tags_any"),
        _tags(raw.get("tags_all"), "tags_all"),
    )
    if any_tags:
        rules["tags_any"] = any_tags
    if all_tags:
        rules["tags_all"] = all_tags
    if not any_tags and not all_tags:
        raise TemplateError("template: tag_rules needs tags_any or tags_all")
    status = raw.get("status", "accepted")
    if status not in STATUSES:
        raise TemplateError("template: bad tag_rules.status")
    rules["status"] = status
    if raw.get("found_by") is not None:
        rules["found_by"] = _text(raw["found_by"], "found_by", 40)
    for key in ("min_segment", "max_segment"):
        n = _opt_num(raw.get(key), key)
        if n is not None:
            rules[key] = n
    if (
        "min_segment" in rules
        and "max_segment" in rules
        and rules["max_segment"] < rules["min_segment"]
    ):
        raise TemplateError("template: max_segment is shorter than min_segment")
    return rules


def validate_definition(raw: Any) -> dict[str, Any]:
    """Return a cleaned schema-1 template definition, or raise TemplateError."""
    if not isinstance(raw, dict):
        raise TemplateError("template: want a JSON object")
    if raw.get("schema") != SCHEMA:
        raise TemplateError("template: want schema 1")
    tid = raw.get("id")
    if not isinstance(tid, str) or not ID_RE.fullmatch(tid):
        raise TemplateError("template: bad id")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise TemplateError("template: bad kind")
    needs = raw.get("needs")
    if needs not in NEEDS:
        raise TemplateError("template: bad needs")
    if kind in {"chronological", "canon"} and needs != "series":
        raise TemplateError("template: chronological and canon templates need a series")
    if kind in {"merge", "order"} and needs != "movies":
        raise TemplateError("template: merge and order templates need movies")
    out: dict[str, Any] = {
        "schema": SCHEMA,
        "id": tid,
        "label": _text(raw.get("label"), "label", 60),
        "kind": kind,
        "needs": needs,
        "version": _text(raw.get("version", "1.0.0"), "version", 20),
        "description": _text(raw.get("description"), "description", 400),
    }
    if raw.get("order") is not None:
        if not isinstance(raw["order"], int) or isinstance(raw["order"], bool) or raw["order"] < 0:
            raise TemplateError("template: bad order")
        out["order"] = raw["order"]
    min_items = raw.get("min_items", 2 if kind == "merge" else 1)
    if not isinstance(min_items, int) or isinstance(min_items, bool) or min_items < 1:
        raise TemplateError("template: bad min_items")
    out["min_items"] = min_items
    if raw.get("category"):
        out["category"] = _text(raw["category"], "category", 40)
    if raw.get("tagline"):
        out["tagline"] = _text(raw["tagline"], "tagline", 80)
    for key in ("title_one", "title_many"):
        if raw.get(key):
            out[key] = _text(raw[key], key, 80)
    rules = _tag_rules(raw.get("tag_rules"), kind)
    if rules:
        out["tag_rules"] = rules
    return out


def flatten(defn: dict[str, Any]) -> dict[str, Any]:
    """Public template dict: tag rules copied to the top level for callers."""
    out = dict(defn)
    for k, v in (defn.get("tag_rules") or {}).items():
        out.setdefault(k, v)
    return out
