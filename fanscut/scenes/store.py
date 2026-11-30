"""SQLite storage of the cut tags (``fc:``) FansCut made before Marcarr kept them.

Every tag of a film's scenes now lives in Marcarr (link.py), cut tags included.
The rows here are the ones made earlier: they are still shown and can be edited
until ``SceneService.move_cut_tags`` copies them to Marcarr, which marks each row
moved (``moved_at``) and leaves it in place."""

from __future__ import annotations

import datetime as _dt
import json
import re
import uuid
from typing import Any

from marcarr.common.db import Database, dumps
from marcarr.common.errors import AppError, NotFoundError

STATUSES = ("proposed", "accepted", "rejected")
TAG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
MAX_TAGS = 20
MAX_PEOPLE = 40
MAX_SUMMARY = 500
SMART = "fc:"  # FansCut's own (smart) tags; content tags have no prefix


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def norm_tag(tag: Any) -> str:
    """ "Great Hall" -> "great-hall"; "fc:No face" -> "fc:no-face" (FansCut's smart
    tags keep their prefix); rejects anything that isn't a short slug."""
    if not isinstance(tag, str):
        raise AppError("tags must be strings")
    raw = tag.strip().lower()
    prefix = SMART if raw.startswith(SMART) else ""
    t = re.sub(r"[^a-z0-9]+", "-", raw[len(prefix) :]).strip("-")
    if not TAG_RE.match(t):
        raise AppError(f"bad tag {tag!r} (letters, digits and dashes, up to 40)")
    return prefix + t


def clean_tags(tags: Any) -> list[str]:
    if not isinstance(tags, list) or not tags:
        raise AppError("give at least one tag")
    out: list[str] = []
    for t in tags[:MAX_TAGS]:
        n = norm_tag(t)
        if n not in out:
            out.append(n)
    return out


def clean_people(people: Any) -> list[dict[str, str]]:
    if people is None:
        return []
    if not isinstance(people, list):
        raise AppError("people must be a list")
    out = []
    for p in people[:MAX_PEOPLE]:
        if isinstance(p, str):
            p = {"character": p}
        if not isinstance(p, dict):
            raise AppError("each person is a name or {name, character}")
        entry = {k: str(p[k]).strip()[:120] for k in ("name", "character") if p.get(k)}
        if entry:
            out.append(entry)
    return out


def clean_range(start: Any, end: Any, duration: float | None = None) -> tuple[float, float]:
    try:
        a, b = float(start), float(end)
    except (TypeError, ValueError) as exc:
        raise AppError("start and end must be seconds") from exc
    if a < 0 or b <= a:
        raise AppError("end must be after start, both from 0")
    if duration and b > duration + 5:
        raise AppError(f"end {b:.1f}s is past the film's end ({duration:.1f}s)")
    return round(a, 3), round(b, 3)


def same_moment(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Two moments saying the same thing: half the shorter one's time shared and at
    least half of the smaller tag set shared."""
    shared = min(a["end"], b["end"]) - max(a["start"], b["start"])
    shorter = min(a["end"] - a["start"], b["end"] - b["start"])
    if shorter <= 0 or shared < 0.5 * shorter:
        return False
    ta, tb = set(a["tags"]), set(b["tags"])
    return bool(ta and tb) and 2 * len(ta & tb) >= min(len(ta), len(tb))


class SceneStore:
    def __init__(self, db: Database):
        self.db = db

    # -- tags -------------------------------------------------------------------
    @staticmethod
    def _row(r: Any) -> dict[str, Any]:
        d = dict(r)
        d["tags"] = json.loads(d["tags"])
        d["people"] = json.loads(d["people"])
        d["evidence"] = json.loads(d.get("evidence") or "[]")
        # leftover local cut tags predate found_by; Marcarr-sourced rows carry it in _row()
        d["found_by"] = d.get("found_by") or ""
        return d

    def add_tag(
        self,
        film_key: str,
        tmdb_id: int | None,
        start: float,
        end: float,
        tags: list[str],
        people: list[dict[str, str]],
        summary: str = "",
        source: str = "user",
        status: str = "proposed",
        confidence: float | None = None,
        evidence: list[str] | None = None,
    ) -> dict[str, Any]:
        if status not in STATUSES:
            raise AppError(f"status must be one of {', '.join(STATUSES)}")
        tid = uuid.uuid4().hex[:12]
        now = _now()
        self.db.execute(
            "INSERT INTO scene_tags (id, film_key, tmdb_id, start, end, tags, people, summary,"
            " source, status, confidence, evidence, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                tid,
                film_key,
                tmdb_id,
                start,
                end,
                dumps(tags),
                dumps(people),
                summary[:MAX_SUMMARY],
                source[:80],
                status,
                confidence,
                dumps([str(x)[:60] for x in (evidence or [])][:12]),
                now,
                now,
            ),
        )
        return self.tag(tid)

    def tag(self, tid: str) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM scene_tags WHERE id = ?", (tid,))
        if r is None:
            raise NotFoundError(f"scene tag {tid} not found")
        return self._row(r)

    def update_tag(self, tid: str, changes: dict[str, Any]) -> dict[str, Any]:
        cur = self.tag(tid)
        fields: dict[str, Any] = {}
        if "start" in changes or "end" in changes:
            fields["start"], fields["end"] = clean_range(
                changes.get("start", cur["start"]), changes.get("end", cur["end"])
            )
        if "tags" in changes:
            fields["tags"] = dumps(clean_tags(changes["tags"]))
        if "people" in changes:
            fields["people"] = dumps(clean_people(changes["people"]))
        if "summary" in changes:
            fields["summary"] = str(changes["summary"] or "")[:MAX_SUMMARY]
        if "status" in changes:
            if changes["status"] not in STATUSES:
                raise AppError(f"status must be one of {', '.join(STATUSES)}")
            fields["status"] = changes["status"]
        if not fields:
            return cur
        fields["updated_at"] = _now()
        sets = ", ".join(f"{k} = ?" for k in fields)
        self.db.execute(f"UPDATE scene_tags SET {sets} WHERE id = ?", (*fields.values(), tid))  # noqa: S608
        return self.tag(tid)

    def delete_tag(self, tid: str) -> None:
        self.tag(tid)
        self.db.execute("DELETE FROM scene_tags WHERE id = ?", (tid,))

    def delete_source(self, film_key: str, source: str) -> int:
        """Drop every tag range of one film made by *source*."""
        with self.db.transaction():
            n = self.db.one(
                "SELECT COUNT(*) AS n FROM scene_tags WHERE film_key = ? AND source = ?",
                (film_key, source),
            )
            self.db.execute(
                "DELETE FROM scene_tags WHERE film_key = ? AND source = ?", (film_key, source)
            )
        return int(n["n"]) if n else 0

    def tidy(self, film_key: str, auto_accept: float = 1.0) -> dict[str, int]:
        """AI proposals at or above *auto_accept* become tags, and moments that say
        the same thing twice (most of their tags shared, half their time shared) become
        one: the better one stays (a person's over the AI's, accepted over proposed,
        surer, longer) and takes the other's tags, people and evidence."""
        rows = [r for r in self.tags([film_key]) if r["status"] != "rejected"]
        accepted = 0
        with self.db.transaction():
            for r in rows:
                if (
                    r["status"] == "proposed"
                    and str(r["source"]).startswith("ai:")
                    and r["confidence"] is not None
                    and r["confidence"] >= auto_accept
                ):
                    self.db.execute(
                        "UPDATE scene_tags SET status = 'accepted', updated_at = ? WHERE id = ?",
                        (_now(), r["id"]),
                    )
                    r["status"] = "accepted"
                    accepted += 1

            def rank(r: dict[str, Any]) -> tuple:
                return (
                    not str(r["source"]).startswith("ai:"),
                    r["status"] == "accepted",
                    r["confidence"] or 0,
                    r["end"] - r["start"],
                )

            merged = 0
            alive = sorted(rows, key=rank, reverse=True)
            kept: list[dict[str, Any]] = []
            for r in alive:
                twin = next((k for k in kept if same_moment(k, r)), None)
                if twin is None:
                    kept.append(r)
                    continue
                twin["tags"] = list(dict.fromkeys([*twin["tags"], *r["tags"]]))[:MAX_TAGS]
                names = {(p.get("name"), p.get("character")) for p in twin["people"]}
                twin["people"] += [
                    p for p in r["people"] if (p.get("name"), p.get("character")) not in names
                ]
                twin["evidence"] = list(dict.fromkeys([*twin["evidence"], *r["evidence"]]))[:12]
                self.db.execute(
                    "UPDATE scene_tags SET tags = ?, people = ?, evidence = ?, updated_at = ?"
                    " WHERE id = ?",
                    (
                        dumps(twin["tags"]),
                        dumps(twin["people"][:MAX_PEOPLE]),
                        dumps(twin["evidence"]),
                        _now(),
                        twin["id"],
                    ),
                )
                self.db.execute("DELETE FROM scene_tags WHERE id = ?", (r["id"],))
                merged += 1
        return {"auto_accepted": accepted, "merged": merged}

    def mark_moved(self, tid: str) -> None:
        """This row is in Marcarr now: it is no longer listed here."""
        self.db.execute("UPDATE scene_tags SET moved_at = ? WHERE id = ?", (_now(), tid))

    def moved(self) -> int:
        r = self.db.one("SELECT COUNT(*) AS n FROM scene_tags WHERE moved_at IS NOT NULL")
        return int(r["n"]) if r else 0

    def tags(
        self, film_keys: list[str] | None = None, tag: str | None = None, status: str | None = None
    ) -> list[dict[str, Any]]:
        """The tags still kept here (the ones moved to Marcarr are left out)."""
        sql, args = "SELECT * FROM scene_tags WHERE moved_at IS NULL", []
        if film_keys is not None:
            if not film_keys:
                return []
            sql += f" AND film_key IN ({','.join('?' * len(film_keys))})"
            args += film_keys
        if status:
            sql += " AND status = ?"
            args.append(status)
        rows = [self._row(r) for r in self.db.query(sql + " ORDER BY film_key, start", args)]
        if tag:
            want = norm_tag(tag)
            rows = [r for r in rows if want in r["tags"]]
        return rows

    def overlapping(
        self, film_key: str, start: float, end: float, tag: str
    ) -> dict[str, Any] | None:
        """An existing tag range with *tag* that overlaps [start, end] (to avoid duplicates)."""
        for r in self.tags([film_key], tag):
            if r["status"] != "rejected" and r["start"] < end and r["end"] > start:
                return r
        return None

    def tag_counts(self) -> list[dict[str, Any]]:
        counts: dict[str, dict[str, int]] = {}
        for r in self.db.query("SELECT tags, status FROM scene_tags WHERE moved_at IS NULL"):
            for t in json.loads(r["tags"]):
                c = counts.setdefault(t, {"proposed": 0, "accepted": 0, "rejected": 0})
                c[r["status"]] += 1
        from . import vocab

        return [
            {
                "tag": t,
                "name": vocab.name(t),
                "family": (vocab.get(t) or {}).get("family"),
                "smart": vocab.is_smart(t),
                **c,
            }
            for t, c in sorted(counts.items())
        ]
