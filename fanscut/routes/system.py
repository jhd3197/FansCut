"""Health, doctor, settings and connection tests."""

from __future__ import annotations

import contextlib
import functools
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from marcarr.client import APIError, MarcarrClient
from marcarr.common.clients import PlexClient, RadarrClient, SonarrClient
from marcarr.common.errors import AppError, ClientError
from marcarr.common.redact import add_secrets, scrub
from pydantic import BaseModel

from .. import __version__, ai, config, doctor, logs
from ..jellyfin import JellyfinClient
from ..security import rate_limit
from . import CoreDep

TEST_TIMEOUT = 8.0

log = logging.getLogger("fanscut.routes.system")
router = APIRouter()


@router.get("/agent.md", tags=["system"], response_class=PlainTextResponse)
def agent_guide(request: Request) -> str:
    """How an AI agent makes a cut with this FansCut, with this FansCut's own address in it."""
    guide = (Path(__file__).parent.parent / "agent.md").read_text(encoding="utf-8")
    return guide.replace("http://127.0.0.1:6464", str(request.base_url).rstrip("/"))


@router.get("/healthz", tags=["system"])
def healthz(core: CoreDep, request: Request) -> JSONResponse:
    """200 when the database answers and the worker threads are up; 503 otherwise."""
    problems = []
    try:
        core.db.one("SELECT 1")
    except Exception as exc:  # noqa: BLE001 - any failure is "unhealthy"
        problems.append(f"database: {exc.__class__.__name__}")
    if request.app.state.worker_expected and not core.worker.alive():
        problems.append("worker stopped")
    body = {"status": "ok" if not problems else "unhealthy", "version": __version__,
            "commit": commit(), "problems": problems}
    return JSONResponse(body, status_code=200 if not problems else 503)


@functools.cache
def commit() -> str:
    """The build's git commit: FANSCUT_COMMIT (set in the Docker image), else the repo's HEAD."""
    env = os.environ.get("FANSCUT_COMMIT", "").strip()
    if env:
        return env[:12]
    repo = Path(__file__).resolve().parents[2]
    if not (repo / ".git").exists():
        return ""
    try:
        out = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short=12", "HEAD"],
                             capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def restart_needed(core: Any, request: Request) -> list[str]:
    from ..server import restart_snapshot

    now = restart_snapshot(core.cfg)
    return [k for k, v in request.app.state.boot.items() if now.get(k) != v]


@router.get("/api/status", tags=["system"])
def status(core: CoreDep, request: Request) -> dict[str, Any]:
    """Version and build, uptime, queue depth, and settings waiting for a restart.

    The UI polls this to offer a reload when the server was updated."""
    pending = restart_needed(core, request)
    return {"version": __version__, "commit": commit(),
            "started_at": round(request.app.state.started),
            "uptime_seconds": round(time.time() - request.app.state.started),
            "queue": core.jobs.depth(), "worker_alive": core.worker.alive(),
            "restart_required": bool(pending), "restart_fields": pending,
            "auth": core.cfg.server.auth}


@router.get("/api/update", tags=["system"])
def update(core: CoreDep, now: bool = False) -> dict[str, Any]:
    """The newest release and whether it is newer than this one. GitHub is asked once a day;
    `now` asks it again."""
    return core.updates.look(now)


@router.get("/api/logs", tags=["system"])
def get_logs(core: CoreDep, level: str = "INFO", search: str = "",
             skip: int = Query(0, ge=0), take: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    """The server log, newest first: at `level` or above, containing `search`."""
    return logs.read(core.cfg.data_dir, level, search, skip, take)


@router.get("/api/doctor", tags=["system"])
def get_doctor(core: CoreDep) -> dict[str, Any]:
    return doctor.run(core.cfg, core.scenes.registry.status())


@router.get("/api/programs", tags=["system"])
def get_programs(core: CoreDep) -> dict[str, Any]:
    """FFmpeg, and what the drive for Plex takes: which are there, and how far a download is."""
    return {"programs": core.programs.all()}


@router.post("/api/programs/{name}", tags=["system"])
def get_program(core: CoreDep, name: str) -> dict[str, Any]:
    """Download a missing one from where its makers keep it. Only the very file FansCut knows is
    used. Windows asks before it installs WinFsp, on the computer that runs FansCut."""
    return core.programs.get(name)


@router.get("/api/settings", tags=["settings"])
def get_settings(core: CoreDep) -> dict[str, Any]:
    return config.shown(core.cfg)


@router.post("/api/settings/detect", tags=["settings"])
def detect_local_apps(core: CoreDep, request: Request) -> dict[str, Any]:
    """Fill empty Plex/Radarr/Sonarr settings from the apps on this machine and save."""
    from ..library import autodetect

    found = autodetect.detect()
    new = core.cfg.model_copy(deep=True)
    filled = autodetect.fill(new, config.env_locked(), found)
    if filled:
        path: Path = request.app.state.config_path
        try:
            config.save(new, path)
        except OSError as exc:
            raise AppError(f"could not write {path}: {exc.strerror}") from exc
        core.apply_config(new)
    return {"filled": filled,
            "found": [{"service": f.service, "url": f.url, "source": f.source} for f in found],
            "settings": config.shown(core.cfg)}


@router.get("/api/settings/marcarr", tags=["settings"])
def marcarr_status(core: CoreDep) -> dict[str, Any]:
    """FansCut's registration with Marcarr and the state of each module it needs
    (off|pending|registered|failed; modules carry Marcarr's effective state)."""
    return dict(core.scenes.registry.status())


@router.put("/api/settings", tags=["settings"])
def put_settings(core: CoreDep, body: dict[str, Any], request: Request) -> dict[str, Any]:
    new = config.merge_update(core.cfg, body)
    path: Path = request.app.state.config_path
    try:
        config.save(new, path)
    except OSError as exc:
        raise AppError(f"could not write {path}: {exc.strerror}") from exc
    core.apply_config(new)
    pending = restart_needed(core, request)
    return config.shown(new) | {"restart_required": bool(pending), "restart_fields": pending}


class TestBody(BaseModel):
    url: str | None = None
    api_key: str | None = None
    token: str | None = None
    path: str | None = None


def _secret_for(posted_url: str | None, saved_url: str, posted: str | None, saved: str) -> str:
    """The secret to test with. A saved secret is only ever sent to the saved URL: a
    new URL needs its key typed in again, so a test cannot leak the stored one."""
    if posted not in (None, "", config.MASK, config.LEGACY_MASK):
        return posted or ""
    if posted_url and posted_url.rstrip("/") != saved_url.rstrip("/"):
        raise ValueError("enter the key again to test a different URL")
    return saved


@router.post("/api/settings/test/{service}", tags=["settings"],
             dependencies=[Depends(rate_limit("test", 20, 60))])
def test_connection(core: CoreDep, service: str, body: TestBody | None = None) -> dict[str, Any]:
    """Try a service with the posted values (falling back to saved ones); never raises."""
    body = body or TestBody()
    lib = core.cfg.library
    url = lambda posted, saved: saved if posted in (None, "") else posted  # noqa: E731
    try:
        if service == "sonarr":
            key = _secret_for(body.url, lib.sonarr.url, body.api_key, lib.sonarr.api_key)
            client = SonarrClient(url(body.url, lib.sonarr.url), key, timeout=TEST_TIMEOUT)
            st = client.system_status()
            return {"ok": True, "message": f"Sonarr {st.get('version', '')}".strip(),
                    **_arr_extras(client)}
        if service == "radarr":
            key = _secret_for(body.url, lib.radarr.url, body.api_key, lib.radarr.api_key)
            radarr = RadarrClient(url(body.url, lib.radarr.url), key, timeout=TEST_TIMEOUT)
            st = radarr.system_status()
            return {"ok": True, "message": f"Radarr {st.get('version', '')}".strip(),
                    **_arr_extras(radarr)}
        if service == "plex":
            token = _secret_for(body.url, lib.plex.url, body.token, lib.plex.token)
            ident = PlexClient(url(body.url, lib.plex.url), token,
                               timeout=TEST_TIMEOUT).identity()
            return {"ok": True, "message": f"Plex {ident.get('version', '')}".strip()}
        if service == "jellyfin":
            key = _secret_for(body.url, lib.jellyfin.url, body.api_key, lib.jellyfin.api_key)
            st = JellyfinClient(url(body.url, lib.jellyfin.url), key, timeout=TEST_TIMEOUT).info()
            return {"ok": True, "message": f"Jellyfin {st.get('Version', '')}".strip()}
        if service == "marcarr":
            m = core.cfg.marcarr
            key = _secret_for(body.url, m.url, body.api_key, m.api_key)
            st = MarcarrClient(url(body.url, m.url), key or None, timeout=TEST_TIMEOUT,
                               max_retries=0).status()
            return {"ok": True, "message": f"Marcarr {st.get('version', '')}".strip()}
        if service == "folder":
            raw = url(body.path, lib.folder.path)
            p = Path(raw)
            if not p.is_absolute():
                return {"ok": False, "message": "use an absolute path"}
            return {"ok": p.is_dir(), "message": "folder found" if p.is_dir() else "not a folder"}
    except ValueError as exc:
        return {"ok": False, "message": str(exc)}
    except (APIError, ClientError) as exc:
        log.warning("connection test for %s failed: %s", service, exc)
        return {"ok": False, "message": "could not connect"}
    raise AppError(f"unknown service {service!r}")


class AIBody(BaseModel):
    """The AI settings as they are on the page, saved or not."""

    ai: dict[str, Any] = {}


def _ai_settings(core: Any, body: AIBody) -> config.AICfg:
    cfg: config.AICfg = config.merge_update(core.cfg, {"ai": body.ai}).ai
    now = core.cfg.ai
    # as in _secret_for: the saved key only goes to the saved address
    if cfg.base_url and cfg.api_key == now.api_key and cfg.api_key:
        _secret_for(cfg.base_url, now.base_url, None, now.api_key)
    return cfg


@router.post("/api/ai/models", tags=["settings"],
             dependencies=[Depends(rate_limit("ai-models", 30, 60))])
def ai_models(core: CoreDep, body: AIBody, refresh: bool = False) -> dict[str, Any]:
    """The models these settings can use, by provider, and the providers that take a key.
    Takes the page's settings, so a key counts before it is saved."""
    try:
        return ai.models(_ai_settings(core, body), refresh)
    except ValueError as exc:
        raise AppError(str(exc)) from exc


@router.post("/api/ai/try", tags=["settings"],
             dependencies=[Depends(rate_limit("ai-try", 10, 60))])
def ai_try(core: CoreDep, body: AIBody) -> dict[str, Any]:
    """Ask the chosen model one short question; never raises for what the model did."""
    t0 = time.monotonic()
    try:
        cfg = _ai_settings(core, body)
        add_secrets([cfg.api_key, *cfg.keys.values()])  # one that isn't saved yet, too
        name = ai.try_model(cfg)
    except (ai.AIError, ValueError) as exc:
        return {"ok": False, "message": scrub(str(exc))[:300]}
    return {"ok": True, "message": f"{name} answered in {time.monotonic() - t0:.1f} s"}


def _arr_extras(client: Any) -> dict[str, Any]:
    """Tags and quality profiles, so the settings page can offer them (best effort)."""
    out: dict[str, Any] = {}
    for name, fn in (("tags", "tags"), ("profiles", "quality_profiles")):
        with contextlib.suppress(ClientError, AttributeError):
            out[name] = getattr(client, fn)()
    return out


# -- caches -----------------------------------------------------------------------
@router.get("/api/system/cache", tags=["system"])
def cache_stats(core: CoreDep) -> dict[str, Any]:
    """Sizes and hit counts of the art cache, the library listing cache and the
    catalogue HTTP cache."""
    row = core.db.one("SELECT COUNT(*) AS n, COALESCE(SUM(LENGTH(body)), 0) AS b FROM http_cache")
    return {"art": core.art.stats(), "library": core.library.cache.summary(),
            "http": {"rows": row["n"] if row else 0, "bytes": row["b"] if row else 0}}


@router.post("/api/system/cache/{name}/clear", tags=["system"])
def cache_clear(core: CoreDep, name: str) -> dict[str, Any]:
    if name == "art":
        return {"removed": core.art.clear()}
    if name == "library":
        core.library.refresh()
        return {"removed": 0}
    if name == "http":
        n = core.db.one("SELECT COUNT(*) AS n FROM http_cache")
        core.db.execute("DELETE FROM http_cache")
        return {"removed": n["n"] if n else 0}
    raise AppError(f"unknown cache {name!r}")
