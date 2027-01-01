"""FansCut's database on marcarr.common: its tables (migrations), its job lanes and
the clean-up of old rows.

The connection, transactions and migration runner are marcarr.common.db's; the job
queue is marcarr.common.jobs'. What is FansCut's own is here: the tables (never edit
a released step; append a new one), which job kinds run in the "heavy" lane, and
prune()."""

from __future__ import annotations

import datetime as _dt
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from marcarr.common import db as _db
from marcarr.common.jobs import Finished, Handler, JobStore, Worker

dumps = _db.dumps


def _v1() -> str:
    return """
        CREATE TABLE matches (
            series_key TEXT NOT NULL,
            season     INTEGER NOT NULL,        -- -1 = the whole series
            mal_id     INTEGER,
            anilist_id INTEGER,
            title      TEXT NOT NULL DEFAULT '',
            source     TEXT NOT NULL DEFAULT 'auto',   -- auto | manual
            PRIMARY KEY (series_key, season)
        );
        CREATE TABLE overrides (
            series_key TEXT NOT NULL,
            episode_id TEXT NOT NULL,
            label      TEXT,
            include    INTEGER,
            PRIMARY KEY (series_key, episode_id)
        );
        CREATE TABLE trims (
            series_key TEXT NOT NULL,
            episode_id TEXT NOT NULL,
            kind       TEXT NOT NULL,           -- intro | outro | recap | preview
            start      REAL,                    -- NULL start/end = cleared on purpose
            end        REAL,
            source     TEXT NOT NULL DEFAULT 'auto',   -- auto | user
            PRIMARY KEY (series_key, episode_id, kind)
        );
        CREATE TABLE series_settings (
            series_key TEXT PRIMARY KEY,
            settings   TEXT NOT NULL DEFAULT '{}'
        );
        CREATE TABLE http_cache (
            key        TEXT PRIMARY KEY,
            body       TEXT NOT NULL,
            fetched_at REAL NOT NULL
        );
        CREATE TABLE probe_cache (
            path   TEXT PRIMARY KEY,
            mtime  REAL NOT NULL,
            size   INTEGER NOT NULL,
            info   TEXT NOT NULL
        );
        CREATE TABLE jobs (
            id         TEXT PRIMARY KEY,
            kind       TEXT NOT NULL,
            title      TEXT NOT NULL DEFAULT '',
            status     TEXT NOT NULL DEFAULT 'queued',  -- queued|running|done|failed|cancelled
            progress   REAL NOT NULL DEFAULT 0,
            message    TEXT NOT NULL DEFAULT '',
            payload    TEXT NOT NULL DEFAULT '{}',
            result     TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
    """


def _v3() -> str:
    return """
        CREATE TABLE custom_segments (
            series_key TEXT NOT NULL,
            episode_id TEXT NOT NULL,
            ranges     TEXT NOT NULL DEFAULT '[]',   -- JSON [[start, end], ...] in seconds
            PRIMARY KEY (series_key, episode_id)
        );
    """


def _v2() -> str:
    return """
        CREATE TABLE renders (
            hash       TEXT PRIMARY KEY,        -- content hash of the render inputs
            series_key TEXT NOT NULL,
            title      TEXT NOT NULL DEFAULT '',
            path       TEXT NOT NULL,
            mode       TEXT NOT NULL DEFAULT '',        -- copy | encode
            keep       INTEGER NOT NULL DEFAULT 1,      -- 0 = evict after render.ephemeral_days
            size_bytes INTEGER NOT NULL DEFAULT 0,
            job_id     TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
    """


def _v4() -> str:
    return """
        CREATE TABLE fingerprint_cache (
            key        TEXT PRIMARY KEY,        -- file identity + fingerprint settings
            head       BLOB NOT NULL,           -- float32 feature frames, head_rows x 40
            head_rows  INTEGER NOT NULL,
            tail       BLOB NOT NULL,
            tail_rows  INTEGER NOT NULL,
            tail_start REAL NOT NULL,
            duration   REAL NOT NULL
        );
    """


def _v5() -> str:
    return """
        CREATE TABLE timelines (
            id         TEXT PRIMARY KEY,
            series_key TEXT NOT NULL,
            title      TEXT NOT NULL,
            doc        TEXT NOT NULL,            -- the validated recipe JSON
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE timeline_syncs (
            timeline_id TEXT PRIMARY KEY,
            report      TEXT NOT NULL,           -- sync report JSON (offsets, confidence)
            updated_at  TEXT NOT NULL
        );
        CREATE TABLE anchor_cache (
            key   TEXT PRIMARY KEY,              -- file identity + position + kind
            value TEXT NOT NULL                  -- "a1:<base64>" or "v1:<base64>"
        );
    """


def _v6() -> str:
    return """
        CREATE TABLE file_checks (
            path   TEXT NOT NULL,
            kind   TEXT NOT NULL,                  -- tail | crop
            mtime  REAL NOT NULL,
            size   INTEGER NOT NULL,
            result TEXT NOT NULL,                  -- JSON
            PRIMARY KEY (path, kind)
        );
    """


def _v7() -> str:
    return """
        CREATE TABLE installs (
            timeline_id  TEXT PRIMARY KEY,
            repo         TEXT NOT NULL,            -- owner/name on GitHub
            ref          TEXT NOT NULL,            -- branch it follows
            sha          TEXT NOT NULL,            -- commit the timeline came from
            poster       TEXT NOT NULL DEFAULT '', -- local poster file, '' = none
            installed_at TEXT NOT NULL,
            updated_at   TEXT NOT NULL
        );
    """


def _v8() -> str:
    # Index the queue's hot query; let a deleted timeline take its sync report
    # and install record with it (they used to be left behind).
    return """
        CREATE INDEX IF NOT EXISTS jobs_status_created ON jobs (status, created_at);
        ALTER TABLE jobs ADD COLUMN lane TEXT NOT NULL DEFAULT 'light';
        UPDATE jobs SET lane = 'heavy' WHERE kind IN ('render', 'timeline_render');
        CREATE TABLE timeline_syncs_new (
            timeline_id TEXT PRIMARY KEY REFERENCES timelines(id) ON DELETE CASCADE,
            report      TEXT NOT NULL,
            updated_at  TEXT NOT NULL
        );
        INSERT INTO timeline_syncs_new SELECT s.* FROM timeline_syncs s
            WHERE s.timeline_id IN (SELECT id FROM timelines);
        DROP TABLE timeline_syncs;
        ALTER TABLE timeline_syncs_new RENAME TO timeline_syncs;
        CREATE TABLE installs_new (
            timeline_id  TEXT PRIMARY KEY REFERENCES timelines(id) ON DELETE CASCADE,
            repo         TEXT NOT NULL,
            ref          TEXT NOT NULL,
            sha          TEXT NOT NULL,
            poster       TEXT NOT NULL DEFAULT '',
            installed_at TEXT NOT NULL,
            updated_at   TEXT NOT NULL
        );
        INSERT INTO installs_new SELECT i.* FROM installs i
            WHERE i.timeline_id IN (SELECT id FROM timelines);
        DROP TABLE installs;
        ALTER TABLE installs_new RENAME TO installs;
    """


def _v9() -> str:
    # What FansCut put into Plex: rendered cuts (found after Plex scans them) and
    # watch-order playlists, so My cuts can list playlists and open either in Plex.
    return """
        CREATE TABLE plex_items (
            kind        TEXT NOT NULL,             -- 'cut' or 'playlist'
            ref         TEXT NOT NULL,             -- timeline id, or the suggestion id
            rating_key  TEXT NOT NULL,             -- Plex's id for the item
            title       TEXT NOT NULL,
            detail      TEXT NOT NULL DEFAULT '{}',-- JSON: films for a playlist
            created_at  TEXT NOT NULL,
            PRIMARY KEY (kind, ref)
        );
    """


def _v10() -> str:
    # A running job's structured phase ({"i", "n", "name", "detail"}) for the Jobs page,
    # and a cut's "rebuild only what changed when the recipe changes" option.
    return """
        ALTER TABLE jobs ADD COLUMN phase TEXT NOT NULL DEFAULT '{}';
        ALTER TABLE timelines ADD COLUMN auto_rebuild INTEGER NOT NULL DEFAULT 0;
    """


def _v11() -> str:
    # Scene tagging: each film's index (shots, subtitle lines, scenes), tagged
    # ranges with the people in them, and the cast from Plex or TMDB.
    return """
        CREATE TABLE scene_index (
            film_key   TEXT PRIMARY KEY,           -- movie key (radarr:12, plexmovie:3456, ...)
            doc        TEXT NOT NULL,              -- shots, subtitle lines, scenes (JSON)
            updated_at TEXT NOT NULL
        );
        CREATE TABLE scene_tags (
            id         TEXT PRIMARY KEY,
            film_key   TEXT NOT NULL,
            tmdb_id    INTEGER,
            start      REAL NOT NULL,
            end        REAL NOT NULL,
            tags       TEXT NOT NULL,              -- ["christmas", "great-hall"]
            people     TEXT NOT NULL,              -- [{"name": "...", "character": "..."}]
            summary    TEXT NOT NULL DEFAULT '',
            source     TEXT NOT NULL,              -- "user", "ai:<model>", "mcp"
            status     TEXT NOT NULL,              -- proposed | accepted | rejected
            confidence REAL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX scene_tags_film ON scene_tags (film_key, start);
        CREATE TABLE cast_cache (
            film_key   TEXT PRIMARY KEY,
            doc        TEXT NOT NULL,              -- {"source": "plex"|"tmdb", "cast": [...]}
            updated_at TEXT NOT NULL
        );
    """


def _v12() -> str:
    # What the vision check saw for a proposed tag ("pumpkins", "costumes"), as a
    # JSON list: the evidence shown next to the proposal.
    return "ALTER TABLE scene_tags ADD COLUMN evidence TEXT NOT NULL DEFAULT '[]';"


def _v13() -> str:
    # Cut tags now live in Marcarr. A row copied there keeps its place here with the
    # time it moved, so the copy can be checked before anything is thrown away.
    return "ALTER TABLE scene_tags ADD COLUMN moved_at TEXT;"


def _v14() -> str:
    # Virtual movies: several films served as one file, with nothing copied. `doc` is what
    # the user chose; `built` is what "prepare" found (files, sizes, cut times, problems).
    return """
        CREATE TABLE virtuals (
            id         TEXT PRIMARY KEY,
            title      TEXT NOT NULL,
            doc        TEXT NOT NULL,              -- films, credits, intermission (JSON)
            built      TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE mkv_facts (                   -- slow to find out, good until the file changes
            path  TEXT NOT NULL,
            kind  TEXT NOT NULL,                   -- "index", "area" or "track-<number>"
            mtime REAL NOT NULL,
            size  INTEGER NOT NULL,
            data  BLOB NOT NULL,
            PRIMARY KEY (path, kind)
        );
        CREATE TABLE virtual_sets (                -- film series in the library, checked
            id         TEXT PRIMARY KEY,
            films      TEXT NOT NULL,              -- [[library key, file], ...] (JSON)
            sig        TEXT NOT NULL,              -- of every file that could be played
            result     TEXT NOT NULL,              -- do they fit together (JSON)
            checked_at TEXT NOT NULL
        );
    """


def _v15() -> str:
    # Categories (Magic, Heists): `doc` is what the user changed and switched on, `remote`
    # the collections made for it in Plex and Jellyfin, with the items put in them.
    return """
        CREATE TABLE categories (
            id         TEXT PRIMARY KEY,           -- a list's id, "cuts", or a random one
            name       TEXT NOT NULL DEFAULT '',   -- '' = the list's own
            doc        TEXT NOT NULL DEFAULT '{}',
            remote     TEXT NOT NULL DEFAULT '{}',
            problems   TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL
        );
    """


def _v16() -> str:
    # Shows as virtual movies: where each episode's story seems to start and end, by
    # episode (virtual/points.py). What the user accepts is saved in `doc`.
    return """
        ALTER TABLE virtuals ADD COLUMN points TEXT NOT NULL DEFAULT '{}';
    """


def _v17() -> str:
    # Sharing with the community, one row per cut of the user's. With `key`: the user shared it
    # (or tried to), and the key changes it or takes it down. With `cut` alone: it came from
    # the community. With neither: "Not now", so it is not asked again.
    return """
        CREATE TABLE shares (
            ref        TEXT PRIMARY KEY,           -- "virtual:<id>" or "timeline:<id>"
            cut        TEXT NOT NULL DEFAULT '',   -- its id in the community
            key        TEXT NOT NULL DEFAULT '',
            doc        TEXT NOT NULL DEFAULT '{}', -- name, note, by, and what was sent
            updated_at TEXT NOT NULL
        );
    """


def _v18() -> str:
    # What the pieces of a long film show (render/reuse.py): when its cut changes, the next
    # build copies the ones that stayed the same. JSON; empty = made in one go.
    return "ALTER TABLE renders ADD COLUMN pieces TEXT NOT NULL DEFAULT '';"


def _v19() -> str:
    # A repo can hold more than its main cut: which of its files this one came from.
    return "ALTER TABLE installs ADD COLUMN path TEXT NOT NULL DEFAULT 'fanscut.json';"


MIGRATIONS: list[Callable[[], str]] = [_v1, _v2, _v3, _v4, _v5, _v6, _v7, _v8, _v9, _v10, _v11,
                                       _v12, _v13, _v14, _v15, _v16, _v17, _v18, _v19]



# Four lanes, so a long render does not hold up quick work: "heavy" (renders), "light"
# (detection, syncs, lookups), "look" (going over the whole library, all of a film or every
# scene of a cut) and "sharpen" (better copies, which can take days), one job at a time in each.
HEAVY = frozenset({"render", "timeline_render", "virtual_copies", "cut_plex", "reviewed_plex"})
LANES: dict[str, str] = {**{kind: "heavy" for kind in HEAVY}, "virtual_find": "look",
                         "scene_index": "look", "timeline_flashes": "look",
                         "virtual_sharpen": "sharpen"}


class Database(_db.Database):
    """FansCut's SQLite file, migrated to its tables on open."""

    def __init__(self, path: Path | str, migrations: Sequence[_db.Migration] | None = None):
        super().__init__(path, MIGRATIONS if migrations is None else migrations)

    def prune(self, jobs_days: int = 30, http_days: int = 60) -> dict[str, int]:
        """Drop finished jobs and catalogue replies past their use, then let SQLite
        refresh its query statistics."""
        jobs_cut = (_dt.datetime.now() - _dt.timedelta(days=jobs_days)).isoformat(
            timespec="seconds")
        with self.transaction():
            jobs = len(self.query("SELECT id FROM jobs WHERE status IN ('done','failed',"
                                  "'cancelled') AND updated_at < ?", (jobs_cut,)))
            self.execute("DELETE FROM jobs WHERE status IN ('done','failed','cancelled')"
                         " AND updated_at < ?", (jobs_cut,))
            cut = time.time() - http_days * 86400
            http = len(self.query("SELECT key FROM http_cache WHERE fetched_at < ?", (cut,)))
            self.execute("DELETE FROM http_cache WHERE fetched_at < ?", (cut,))
        self.execute("PRAGMA optimize")
        return {"jobs": jobs, "http_cache": http}


def job_store(db: _db.Database) -> JobStore:
    """The job queue, with FansCut's lanes."""
    return JobStore(db, lanes=LANES)


def worker(store: JobStore, handlers: Mapping[str, Handler],
           on_finish: Finished | None = None) -> Worker:
    """One thread per lane; nothing pauses."""
    return Worker(store, handlers, on_finish, pausable=(),
                  threads={"heavy": 1, "light": 1, "look": 1, "sharpen": 1}, name="fanscut-worker")


__all__ = ["HEAVY", "LANES", "MIGRATIONS", "Database", "dumps", "job_store", "worker"]
