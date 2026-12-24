"""FansCut's entry in Marcarr's app registry (Marcarr docs/APPS.md).

At start FansCut tells Marcarr who it is and which analysis modules it needs
(``marcarr.client.register_app``) and keeps doing so (a heartbeat every few hours), so
Settings > Connected apps lists it and Marcarr turns those modules on. Marcarr answers
for each module whether it runs now (``enabled``, ``state``, ``detail``): tags cost AI
money, so Marcarr holds them until its owner allows them, and the film page shows that.

Registering never stops FansCut. It runs in the background, a Marcarr that is down or a
key without the ``apps:register`` scope is logged, kept in ``status()`` and tried again
every few minutes.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from marcarr.client import APIError, AppHandle, MarcarrClient, Registration, register_app

from .. import __version__
from ..config import Config

log = logging.getLogger(__name__)

NAME = "fanscut"
RETRY_FIRST = 30.0  # seconds before the first retry; doubles up to RETRY_MAX
RETRY_MAX = 300.0
REFRESH = 30.0  # seconds a reply is reused while a module still waits for approval
REGISTER_TIMEOUT = 10.0  # a Marcarr that does not answer must not hold anything up


def needs(cfg: Config) -> list[str]:
    """The Marcarr modules FansCut uses: what its film page and tag pages read."""
    out = ["shots", "subtitles", "scenes"]
    if cfg.scenes.signals:
        out.append("signals")
    return [*out, "cast", "faces", "tags"]


def refusal(exc: BaseException) -> str:
    """Why registering failed, in words for the person who set FansCut up."""
    if isinstance(exc, APIError):
        if exc.status is None:
            return f"Marcarr did not answer: {exc}"
        if exc.status in (401, 403):
            return (f"Marcarr refused the key ({exc.status}): give it the apps:register scope, "
                    "or set marcarr.register_key to a key that has only that scope")
        if exc.status == 404:
            return ("this Marcarr has no app registry (older than Marcarr 0.3): "
                    "FansCut works without it")
        if exc.status == 409:
            return f"the name {NAME!r} belongs to another key in Marcarr: {exc.detail or exc}"
        return f"Marcarr said {exc.status}: {exc.detail or exc}"
    return f"{exc.__class__.__name__}: {exc}"


def refused(exc: BaseException | None) -> bool:
    """Marcarr answered and said no (as opposed to not answering): a setting to fix.
    A 404 is a Marcarr older than the app registry: nothing to fix, FansCut works with it."""
    return (isinstance(exc, APIError) and exc.status is not None and exc.status < 500
            and exc.status != 404)


class Registry:
    def __init__(self, get_cfg: Callable[[], Config]):
        self._get_cfg = get_cfg
        self._lock = threading.Lock()
        self._started = False
        self._wanted: tuple[Any, ...] | None = None
        self._handle: AppHandle | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._error = ""
        self._refused = False
        self._pending = False
        self._beaten = 0.0

    # -- lifecycle -----------------------------------------------------------------
    def start(self) -> None:
        """Begin registering (server start). Settings saved later call sync()."""
        self._started = True
        self.sync()

    def sync(self) -> None:
        """Register again when the settings that matter have changed. A no-op until
        start(), so a test app or a CLI command never calls Marcarr."""
        if not self._started:
            return
        cfg = self._get_cfg()
        m = cfg.marcarr
        want = (bool(m.register_app and m.url), m.url, m.api_key, m.register_key, m.app_url,
                tuple(needs(cfg)))
        with self._lock:
            if want == self._wanted:
                return
            self._wanted = want
            self._halt()
            self._error, self._refused, self._pending, self._beaten = "", False, False, 0.0
            if not want[0]:
                return
            self._pending = True
            self._stop = threading.Event()
            self._thread = threading.Thread(target=self._first, args=(cfg, self._stop),
                                            name="fanscut-marcarr-register", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._started = False
            self._wanted = None
            self._halt()

    def _halt(self) -> None:
        self._stop.set()
        h, self._handle = self._handle, None
        if h is not None:
            h.stop()

    # -- the registration ----------------------------------------------------------
    def _first(self, cfg: Config, stop: threading.Event) -> None:
        """Register once, retrying until it works or the settings change."""
        m = cfg.marcarr
        client = MarcarrClient(m.url, m.register_key or m.api_key or None,
                               timeout=min(float(m.timeout), REGISTER_TIMEOUT),
                               user_agent=f"fanscut/{__version__}", max_retries=0)
        wait = 0.0
        while not stop.wait(wait):
            try:
                # This loop owns backoff. Cancel old registrations on settings changes.
                handle = register_app(NAME, needs(cfg), url=m.url, client=client,
                                      version=__version__, base_url=m.app_url, heartbeat=True,
                                      retries=0, stop=stop)
            except Exception as exc:  # noqa: BLE001 - FansCut runs without the registry
                msg = refusal(exc)
                with self._lock:
                    if stop.is_set():
                        return
                    again = msg == self._error  # say it once; the status keeps showing it
                    self._error, self._refused = msg, refused(exc)
                wait = RETRY_FIRST if wait == 0 else min(wait * 2, RETRY_MAX)
                log.log(logging.DEBUG if again else logging.WARNING,
                        "could not register with Marcarr at %s (trying again in %.0fs): %s",
                        m.url, wait, msg)
                continue
            with self._lock:
                if stop.is_set():
                    handle.stop()
                    return
                self._handle, self._error, self._refused, self._pending = handle, "", False, False
                self._beaten = time.monotonic()
            log.info("registered with Marcarr at %s as %r (needs %s)", m.url, NAME,
                     ", ".join(needs(cfg)))
            return

    def _refresh(self, handle: AppHandle) -> None:
        """Ask again now: the person may have allowed a module since the last heartbeat."""
        try:
            handle.beat()
            self._beaten = time.monotonic()
        except Exception as exc:  # noqa: BLE001 - the old reply stays
            handle.last_error = exc
            self._beaten = time.monotonic()

    # -- what the pages show -------------------------------------------------------
    def reply(self) -> Registration | None:
        with self._lock:
            h = self._handle
        return h.reply if h is not None else None

    def status(self, *, refresh: bool = True) -> dict[str, Any]:
        """{state: off|pending|registered|failed, error, modules: {name: {enabled, state,
        detail}}}. state "failed" is a registration that has not worked yet or a
        heartbeat that stopped working (the last reply's modules are still given)."""
        with self._lock:
            h, error, wanted = self._handle, self._error, self._wanted
            no = self._refused
        out: dict[str, Any] = {"state": "off", "error": "", "refused": False, "modules": {}}
        if not wanted or not wanted[0]:
            return out  # off: marcarr.register is false, no Marcarr address, or not started
        if h is None:
            out["state"] = "failed" if error else "pending"
            out["error"], out["refused"] = error, no
            return out
        waiting = any(not m.enabled for m in h.reply.modules.values())
        if refresh and waiting and time.monotonic() - self._beaten >= REFRESH:
            self._refresh(h)
        err = h.last_error
        out["state"] = "failed" if err is not None else "registered"
        out["error"] = refusal(err) if err is not None else ""
        out["refused"] = refused(err)
        out["modules"] = {k: {"enabled": bool(v.enabled), "state": v.state, "detail": v.detail,
                              "status": v.status, "effective": v.effective or v.state,
                              "reason": v.reason or v.detail}
                          for k, v in h.reply.modules.items()}
        return out
