import os
import stat

import pytest
from marcarr.common.errors import ConfigError

from fanscut import config
from fanscut.schema import Database


def test_missing_file_gives_defaults(tmp_path):
    cfg = config.load(tmp_path / "nope.yaml")
    assert cfg.server.port == 6464
    assert cfg.cut.preset == "canon_only"


def test_load_partial_yaml(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("server:\n  port: 7000\nlibrary:\n  folder:\n    path: /media\n")
    cfg = config.load(p)
    assert cfg.server.port == 7000 and cfg.library.folder.path == "/media"
    assert cfg.ffmpeg.binary == "ffmpeg"


@pytest.mark.parametrize("text", ["server: [1, 2", "- just\n- a list\n", "server:\n  port: many\n"])
def test_bad_config_raises(tmp_path, text):
    p = tmp_path / "c.yaml"
    p.write_text(text)
    with pytest.raises(ConfigError):
        config.load(p)


def test_env_path(tmp_path, monkeypatch):
    p = tmp_path / "env.yaml"
    p.write_text("server:\n  port: 1234\n")
    monkeypatch.setenv("FANSCUT_CONFIG", str(p))
    assert config.load().server.port == 1234


def test_secrets_masked_and_kept_on_update():
    cfg = config.parse({"library": {"sonarr": {"url": "http://s", "api_key": "secret"}}})
    shown = config.masked(cfg)
    assert shown["library"]["sonarr"]["api_key"] == config.MASK
    updated = config.merge_update(cfg, shown | {"server": {"port": 9000}})
    assert updated.library.sonarr.api_key == "secret"
    assert updated.server.port == 9000
    changed = config.merge_update(cfg, {"library": {"sonarr": {"api_key": "new"}}})
    assert changed.library.sonarr.api_key == "new"
    assert config.MASK == "••••"  # marcarr.common's mask; it was "***"
    # the old mask still keeps the stored secret (the Plex sign-in on Settings sends it)
    kept = config.merge_update(cfg, {"library": {"sonarr": {"api_key": "***"}}})
    assert kept.library.sonarr.api_key == "secret"
    assert "config_version" not in shown  # the file's layout version is not a setting


def test_save_round_trip(tmp_path):
    cfg = config.parse({"cut": {"pad": 2.0}})
    config.save(cfg, tmp_path / "sub" / "c.yaml")
    assert config.load(tmp_path / "sub" / "c.yaml").cut.pad == 2.0


def test_migrations_apply_once(tmp_path):
    path = tmp_path / "x.db"
    d = Database(path)
    d.execute("INSERT INTO matches (series_key, season) VALUES ('a', -1)")
    d.close()
    d2 = Database(path)  # reopening must not re-run the schema
    assert d2.one("SELECT COUNT(*) AS n FROM matches")["n"] == 1
    assert d2.one("PRAGMA user_version")[0] >= 1


# -- secrets from the environment ------------------------------------------------
ENV_NAMES = [n for k in config.ENV_FIELDS for n in (k, f"{k}_FILE")]


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    # Default paths like ./data are relative to the working directory. Give each
    # test its own database, including when several workers migrate it at once.
    monkeypatch.chdir(tmp_path)
    for n in ENV_NAMES:
        monkeypatch.delenv(n, raising=False)
    return monkeypatch


def test_env_overrides_file(tmp_path, clean_env):
    p = tmp_path / "c.yaml"
    p.write_text("library:\n  sonarr:\n    url: http://file\n    api_key: from-file\n")
    clean_env.setenv("FANSCUT_SONARR_API_KEY", "from-env")
    clean_env.setenv("FANSCUT_PLEX_URL", "")  # empty = no override
    cfg = config.load(p)
    assert cfg.library.sonarr.api_key == "from-env"
    assert cfg.library.sonarr.url == "http://file"
    assert cfg.library.plex.url == ""


def test_data_dir_env_overrides_file(tmp_path, clean_env):
    p = tmp_path / "c.yaml"
    p.write_text("paths:\n  data_dir: /from-file\n")
    dest = tmp_path / "from-env"
    clean_env.setenv("FANSCUT_DATA_DIR", str(dest))
    cfg = config.load(p)
    assert cfg.paths.data_dir == str(dest)
    assert cfg.data_dir == dest


def test_serve_creates_data_dir_from_env(tmp_path, clean_env):
    p = tmp_path / "c.yaml"
    p.write_text("server:\n  host: 127.0.0.1\n  port: 6464\npaths:\n  data_dir: ./data\n")
    dest = tmp_path / "env-data"
    clean_env.setenv("FANSCUT_DATA_DIR", str(dest))
    from fanscut.server import create_app
    create_app(config_path=p, start_worker=False)
    assert dest.is_dir()


def test_env_file_variant_and_precedence(tmp_path, clean_env):
    f = tmp_path / "token"
    f.write_text("  plex-from-file\n")
    clean_env.setenv("FANSCUT_PLEX_TOKEN_FILE", str(f))
    assert config.load(tmp_path / "none.yaml").library.plex.token == "plex-from-file"
    clean_env.setenv("FANSCUT_PLEX_TOKEN", "plain")
    assert config.load(tmp_path / "none.yaml").library.plex.token == "plain"


def test_env_file_unreadable(tmp_path, clean_env):
    clean_env.setenv("FANSCUT_PLEX_TOKEN_FILE", str(tmp_path / "missing"))
    with pytest.raises(ConfigError):
        config.load(tmp_path / "none.yaml")


def test_save_never_writes_env_values(tmp_path, clean_env):
    p = tmp_path / "c.yaml"
    p.write_text("library:\n  sonarr:\n    api_key: from-file\n")
    clean_env.setenv("FANSCUT_SONARR_API_KEY", "from-env")
    clean_env.setenv("FANSCUT_PLEX_TOKEN", "plex-env")
    config.save(config.load(p), p)
    text = p.read_text()
    assert "from-env" not in text and "plex-env" not in text
    assert "from-file" in text  # the file keeps its own value
    clean_env.delenv("FANSCUT_SONARR_API_KEY")
    assert config.load(p).library.sonarr.api_key == "from-file"


@pytest.mark.skipif(os.name != "posix", reason="POSIX modes")
def test_save_mode_0600(tmp_path):
    p = tmp_path / "c.yaml"
    config.save(config.Config(), p)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600


def test_yaml_error_does_not_quote_file(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("library:\n  sonarr:\n    api_key: [topsecret\n")
    with pytest.raises(ConfigError) as ei:
        config.load(p)
    assert "topsecret" not in str(ei.value)


def test_settings_api_env_round_trip(tmp_path, clean_env):
    from fastapi.testclient import TestClient

    from fanscut.server import create_app

    p = tmp_path / "config.yaml"
    p.write_text("library:\n  sonarr:\n    api_key: from-file\n")
    clean_env.setenv("FANSCUT_SONARR_API_KEY", "from-env")
    clean_env.setenv("FANSCUT_PLEX_TOKEN", "plex-env")
    with TestClient(create_app(config.load(p), p, start_worker=False)) as c:
        got = c.get("/api/settings").json()
        assert got["library"]["sonarr"]["api_key"] == config.MASK
        assert got["library"]["plex"]["token"] == config.MASK
        assert "from-env" not in c.get("/api/settings").text
        assert got["env_locked"] == ["library.plex.token", "library.sonarr.api_key"]
        got["server"]["port"] = 7001
        assert c.put("/api/settings", json=got).status_code == 200
        assert c.app.state.core.cfg.library.sonarr.api_key == "from-env"  # type: ignore[attr-defined]
    text = p.read_text()
    assert "from-env" not in text and "plex-env" not in text and "from-file" in text
    assert "7001" in text


def test_save_is_atomic_and_keeps_a_backup(tmp_path):
    from fanscut.config import Config, load, save

    p = tmp_path / "config.yaml"
    c = Config()
    save(c, p)
    c.server.port = 7000
    save(c, p)
    (backup,) = c.backups(p)  # ConfigBase keeps timestamped copies: config.yaml.<stamp>.bak
    assert backup.name.startswith("config.yaml.") and backup.name.endswith(".bak")
    assert "port: 6464" in backup.read_text()
    assert load(p).server.port == 7000
    assert not list(tmp_path.glob(".config.yaml.*.tmp"))
    save(c, p)  # nothing changed: no write, no new backup
    assert len(c.backups(p)) == 1


def test_saves_keep_only_the_last_backups(tmp_path):
    from fanscut.config import Config, save

    p = tmp_path / "config.yaml"
    c = Config()
    save(c, p)
    for port in range(7000, 7000 + Config.BACKUPS + 3):
        c.server.port = port
        save(c, p)
    kept = c.backups(p)
    assert len(kept) == Config.BACKUPS
    assert f"port: {7000 + Config.BACKUPS + 1}" in kept[-1].read_text()  # the one before last


def test_config_migrations_run_and_back_up(tmp_path, monkeypatch):
    from fanscut import config

    def rename_port(raw):
        if "listen" in raw.get("server", {}):
            raw["server"]["port"] = raw["server"].pop("listen")
        return raw

    monkeypatch.setattr(config.Config, "CONFIG_MIGRATIONS", (config._m1, rename_port))
    p = tmp_path / "config.yaml"
    p.write_text("config_version: 1\nserver:\n  listen: 7100\n", encoding="utf-8")
    assert config.load(p).server.port == 7100
    assert (tmp_path / "config.yaml.pre-migrate.bak").read_text().count("listen") == 1
    assert "config_version: 2" in p.read_text()
    p.write_text("config_version: 9\n", encoding="utf-8")
    import pytest

    with pytest.raises(config.ConfigError, match="newer"):
        config.load(p)


def test_existing_configs_still_migrate(tmp_path):
    """What FansCut wrote before ConfigBase ran the migrations: an unnumbered file, and one
    numbered by FansCut's own migrate()."""
    from fanscut import config

    old = tmp_path / "config.yaml"
    old.write_text("# mine\nserver:\n  port: 7001\nlibrary:\n  sonarr:\n    url: http://s\n"
                   "    api_key: k\n", encoding="utf-8")
    cfg = config.load(old)
    assert cfg.server.port == 7001 and cfg.library.sonarr.api_key == "k"
    assert old.read_text().startswith("# mine")  # the first step changes nothing: not rewritten
    assert not (tmp_path / "config.yaml.pre-migrate.bak").exists()
    # saved, it carries the version first, and loads again without a migration
    config.save(cfg, old)
    text = old.read_text()
    assert text.startswith("config_version: 1\n")
    assert config.load(old).library.sonarr.api_key == "k"
    # a config.yaml.bak from the single-backup days is left alone
    legacy = tmp_path / "config.yaml.bak"
    legacy.write_text("port: 1\n", encoding="utf-8")
    cfg.server.port = 7002
    config.save(cfg, old)
    assert legacy.read_text() == "port: 1\n"
    assert len(cfg.backups(old)) == 2


def test_a_plain_old_config_is_not_rewritten(tmp_path):
    from fanscut import config

    p = tmp_path / "config.yaml"
    p.write_text("# mine\nserver:\n  port: 7001\n", encoding="utf-8")
    assert config.load(p).server.port == 7001
    assert p.read_text().startswith("# mine")


def test_failed_migration_leaves_the_database_untouched(tmp_path, monkeypatch):
    import sqlite3

    import pytest

    from fanscut import schema as db_mod

    path = tmp_path / "f.db"
    db_mod.Database(path).close()
    monkeypatch.setattr(db_mod, "MIGRATIONS",
                        [*db_mod.MIGRATIONS, lambda: "CREATE TABLE half (x);\nNOT SQL;"])
    with pytest.raises(sqlite3.Error):
        db_mod.Database(path)
    con = sqlite3.connect(path)
    assert con.execute("PRAGMA user_version").fetchone()[0] == len(db_mod.MIGRATIONS) - 1
    assert not con.execute("SELECT name FROM sqlite_master WHERE name='half'").fetchall()


def test_transaction_rolls_back(db):
    import pytest

    def insert_then_fail():
        with db.transaction():
            db.execute("INSERT INTO series_settings (series_key, settings) VALUES ('a', '{}')")
            raise RuntimeError

    with pytest.raises(RuntimeError):
        insert_then_fail()
    assert db.one("SELECT * FROM series_settings") is None


def test_deleting_a_timeline_cascades(db):
    db.execute("INSERT INTO timelines (id, series_key, title, doc, created_at, updated_at)"
               " VALUES ('t1','sonarr:7','T','{}','x','x')")
    db.execute("INSERT INTO timeline_syncs VALUES ('t1','{}','x')")
    db.execute("INSERT INTO installs (timeline_id, repo, ref, sha, installed_at, updated_at)"
               " VALUES ('t1','kaito/cut','main','s','x','x')")
    db.execute("DELETE FROM timelines WHERE id='t1'")
    assert db.one("SELECT * FROM timeline_syncs") is None and db.one("SELECT * FROM installs") is None


def test_prune_drops_old_finished_jobs(db):
    db.execute("INSERT INTO jobs (id, kind, status, created_at, updated_at) VALUES"
               " ('old','k','done','2000-01-01','2000-01-01'), ('q','k','queued','2000-01-01','2000-01-01')")
    assert db.prune()["jobs"] == 1
    assert [r["id"] for r in db.query("SELECT id FROM jobs")] == ["q"]


def test_scene_marker_poster_defaults():
    cfg = config.Config()
    assert cfg.scenes.families_off == [] and cfg.scenes.signals is True
    assert cfg.scenes.search_closely == []
    assert cfg.scenes.extend == "ambient" and cfg.scenes.custom_tags == []
    assert cfg.markers.check and not cfg.markers.auto_install and not cfg.markers.share
    assert cfg.markers.reviewed_only and not cfg.markers.share_people
    assert cfg.markers.index_url.endswith("fanscut-community/main/index.json")
    assert cfg.posters.layout == "frame" and cfg.posters.title and cfg.posters.stills == 4
    assert cfg.posters.weights.model_dump() == {"exposure": 30, "contrast": 25, "color": 25,
                                                "detail": 20}


def test_scene_marker_poster_update_and_validation():
    cfg = config.merge_update(config.Config(), {
        "scenes": {"families_off": ["mood", "mood"], "extend": "filler",
                   "custom_tags": [" great-hall ", "", "great-hall"]},
        "markers": {"share": True},
        "posters": {"layout": "grid", "stills": 6, "weights": {"detail": 50}},
    })
    assert cfg.scenes.families_off == ["mood"] and cfg.scenes.extend == "filler"
    assert cfg.scenes.custom_tags == ["great-hall"]
    assert cfg.markers.share and cfg.posters.layout == "grid" and cfg.posters.stills == 6
    assert cfg.posters.weights.detail == 50
    for bad in ({"scenes": {"families_off": ["nope"]}}, {"scenes": {"extend": "all"}},
                {"posters": {"stills": 3}}, {"posters": {"weights": {"color": 51}}},
                {"posters": {"layout": "collage"}}, {"markers": {"nope": 1}}):
        with pytest.raises(ConfigError):
            config.merge_update(cfg, bad)


def test_settings_save_takes_back_what_the_settings_page_was_shown(tmp_path, clean_env):
    from fastapi.testclient import TestClient

    from fanscut.server import create_app

    p = tmp_path / "config.yaml"
    p.write_text("")
    with TestClient(create_app(config.load(p), p, start_worker=False)) as c:
        shown = c.get("/api/settings").json()
        assert "env_locked" in shown and "config_version" not in shown
        shown["restart_required"], shown["restart_fields"] = False, []  # the PUT reply's extras
        shown["config_version"] = 1
        assert c.put("/api/settings", json=shown).status_code == 200
        bad = c.put("/api/settings", json={"nope": 1})  # a key nobody showed stays refused
        assert bad.status_code == 400 and "nope" in bad.json()["detail"]
        ro = c.put("/api/settings", json={"server": {"auth": "api_key"}})
        assert ro.status_code == 400 and "config.yaml" in ro.json()["detail"]


def test_settings_api_returns_and_accepts_scene_keys(tmp_path, clean_env):
    from fastapi.testclient import TestClient

    from fanscut.server import create_app

    p = tmp_path / "config.yaml"
    p.write_text("")
    with TestClient(create_app(config.load(p), p, start_worker=False)) as c:
        got = c.get("/api/settings").json()
        assert got["posters"]["weights"]["exposure"] == 30 and got["markers"]["check"] is True
        got["scenes"]["families_off"] = ["content"]
        got["posters"]["weights"]["contrast"] = 40
        assert c.put("/api/settings", json=got).status_code == 200
        got["posters"]["stills"] = 5
        assert c.put("/api/settings", json=got).status_code >= 400
    assert config.load(p).scenes.families_off == ["content"]
    assert config.load(p).posters.weights.contrast == 40
