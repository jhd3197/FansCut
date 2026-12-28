"""The link to Marcarr: the server that analyses the films (shots, subtitles, scenes,
signals, cast, faces and tags). FansCut talks to it over its HTTP API with
Marcarr's own client, ``marcarr.client.MarcarrClient`` (``marcarr.url``, with
``marcarr.api_key`` when it asks for one).

A FansCut film is the Marcarr title ``movie:tmdb:<id>``: Marcarr knows a film once
it has scanned it from Plex. Marcarr keeps the tag list and every tag, FansCut's
cut tags (``fc:``) included. FansCut keeps the frames, contact sheets and clips it
cuts from the file.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any, cast
from urllib.parse import quote

import requests
from marcarr.client import APIError, MarcarrClient
from marcarr.common.errors import AppError, ClientError, NotFoundError

from .. import __version__
from ..config import MarcarrCfg
from . import vocab

TITLES_FOR = 20.0  # seconds a listing of Marcarr's titles is reused
log = logging.getLogger(__name__)


def title_id(film: Any) -> str:
    """The Marcarr title a FansCut film is."""
    if getattr(film, "tmdb_id", None):
        return f"movie:tmdb:{int(film.tmdb_id)}"
    slug = re.sub(r"[^a-z0-9]+", "-", str(film.key).lower()).strip("-")[:80]
    return f"local:fanscut:{slug}"


def quoted(tid: str) -> str:
    return quote(tid, safe="")


class Link:
    """Marcarr's API, called from FansCut through marcarr.client.MarcarrClient."""

    def __init__(self, get_cfg: Any):
        self._get_cfg = get_cfg
        self._http: Any = None  # tests: a client bound to a Marcarr app
        self._client: MarcarrClient | None = None
        self._client_for: tuple[str, str, float, int] | None = None
        self._titles: tuple[float, dict[str, dict[str, Any]]] | None = None
        self._silent = False  # nothing answered the last listing
        self._lock = threading.Lock()

    def use(self, http: Any) -> None:
        """Send requests through *http* instead (tests): a requests-like client
        (``request()``, ``headers``) whose base URL already ends in ``/api/v1``."""
        self._http = http
        self.close()
        self.forget()

    def close(self) -> None:
        with self._lock:
            if self._client is not None and self._http is None:
                self._client.session.close()
            self._client, self._client_for = None, None

    def forget(self) -> None:
        with self._lock:
            self._titles = None
        vocab.forget()

    @property
    def base(self) -> str:
        return str(self._get_cfg().marcarr.url or "").rstrip("/")

    @property
    def absent(self) -> bool:
        """No Marcarr: nobody set one up, and none answers at the address FansCut tries by
        itself. One that was set up and is down is not absent: its errors say so."""
        cfg = self._get_cfg().marcarr
        if self._http is not None or cfg.api_key:
            return False
        if not self.base:
            return True
        if self.base != MarcarrCfg().url:
            return False
        self.titles()
        return self._silent

    def client(self) -> MarcarrClient:
        """The Marcarr client for the current settings (made again when they change)."""
        cfg = self._get_cfg().marcarr
        if self._http is None and not self.base:
            raise AppError("set Marcarr's address in Settings (marcarr.url)")
        want = (self.base, str(cfg.api_key or ""), float(cfg.timeout), id(self._http))
        with self._lock:
            if self._client is not None and self._client_for == want:
                return self._client
            old = self._client if self._http is None else None
            if self._http is not None:
                c = MarcarrClient(str(self._http.base_url), cfg.api_key or None,
                                  timeout=cfg.timeout, session=cast(requests.Session, self._http),
                                  user_agent=f"fanscut/{__version__}", max_retries=0)
            else:
                # no retries: a Marcarr that is down shows as down at once
                c = MarcarrClient(self.base, cfg.api_key or None, timeout=cfg.timeout,
                                  user_agent=f"fanscut/{__version__}", max_retries=0)
            c.session.headers["X-Marcarr-Client"] = "fanscut"  # Marcarr names the source
            self._client, self._client_for = c, want
        if old is not None:
            old.session.close()
        return c

    # -- calls ---------------------------------------------------------------------
    def call(
        self, method: str, path: str, *, params: dict[str, Any] | None = None, json: Any = None
    ) -> Any:
        try:
            return self.client().request(method, path, params=params, json=json)
        except APIError as exc:
            raise self._error(exc, path) from exc

    def _error(self, exc: APIError, path: str) -> Exception:
        """Marcarr's refusal as the FansCut error the routes map onto a status."""
        status, detail = exc.status, exc.detail
        if status is None:
            return ClientError(f"Marcarr at {self.base} did not answer: {exc}")
        if status == 404:
            return NotFoundError(detail or f"Marcarr has no {path}")
        if status == 403 and path.startswith("/tags/mine"):
            # Marcarr 0.2 / dev: My tags is the person's own list (admin key only). FansCut
            # never uses an admin key; the propose scope is meant to cover adding a tag.
            return ClientError(
                "Marcarr does not let FansCut's key add to My tags yet (403): add the tag "
                "in Marcarr's Settings > My tags, or update Marcarr once its propose scope "
                "covers it",
                status,
            )
        if status in (401, 403):
            return ClientError(
                f"Marcarr refused FansCut ({status}): set marcarr.api_key "
                "to a key with the read, propose, review and run scopes",
                status,
            )
        if status >= 500:
            return ClientError(f"Marcarr failed ({status}): {detail}", status)
        return AppError(detail or f"Marcarr said {status}")

    def get(self, path: str, **params: Any) -> Any:
        return self.call("GET", path, params=params)

    def post(self, path: str, body: Any = None) -> Any:
        return self.call("POST", path, json=body if body is not None else {})

    def vocabulary(self) -> dict[str, Any]:
        """The shared tag list as Marcarr serves it."""
        try:
            return self.client().vocabulary()
        except APIError as exc:
            raise self._error(exc, "/tags/vocabulary") from exc

    def run(self, vid: str, steps: list[str]) -> dict[str, Any]:
        """Queue *steps* for a video: {job, queued, steps, position}."""
        try:
            return self.client().run(vid, steps).model_dump()
        except APIError as exc:
            raise self._error(exc, f"/videos/{vid}/run") from exc

    # -- films and videos ----------------------------------------------------------
    def titles(self) -> dict[str, dict[str, Any]]:
        """Marcarr's titles by id (a listing reused for a few seconds). Empty when
        Marcarr can't be reached, so lists show what FansCut has on its own."""
        with self._lock:
            if self._titles and time.monotonic() - self._titles[0] < TITLES_FOR:
                return self._titles[1]
        if self._http is None and not self.base:
            return {}  # no Marcarr set up
        silent = False
        try:
            out = self._list_titles()
        # ValueError: a reply that does not fit marcarr.client's shapes. Remembered too,
        # so a page doesn't wait on it again and again
        except (ClientError, ValueError) as exc:
            log.warning("scene data from Marcarr is not available: %s", exc)
            out = {}
            silent = isinstance(exc, ClientError) and exc.status is None
        with self._lock:
            self._titles, self._silent = (time.monotonic(), out), silent
        return out

    def _list_titles(self) -> dict[str, dict[str, Any]]:
        try:
            return {t.id: t.model_dump() for t in
                    self.client().iter_titles(type="movie", per_page=500)}
        except APIError as exc:
            raise self._error(exc, "/titles") from exc

    def summary(self, film: Any) -> dict[str, Any] | None:
        return self.titles().get(title_id(film))

    def video(self, film: Any) -> str | None:
        """The Marcarr video of a film, or None when Marcarr doesn't have it."""
        t = self.summary(film)
        return t.get("video_id") if t else None

    def video_or_fail(self, film: Any) -> str:
        vid = self.video(film)
        if vid:
            return vid
        self.forget()  # it may have just been scanned
        vid = self.video(film)
        if not vid:
            raise AppError(
                f"Marcarr doesn't have {film.title} yet: it picks films up from Plex "
                "on its next library scan"
            )
        return vid
