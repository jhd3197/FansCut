"""Rate-limited, SQLite-cached JSON fetching for the catalogues.

Offline-safe: a network failure serves a stale cache entry if there is one,
otherwise raises ClientError; callers treat that as "no data", never a crash.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Callable
from typing import Any

import requests
from marcarr.common.db import Database
from marcarr.common.errors import ClientError
from requests.adapters import HTTPAdapter
from urllib3.exceptions import ProtocolError


class _OnceMore(HTTPAdapter):
    """A connection kept open from before can be gone when the next question goes out, and that
    question then fails although the site is fine. Asks it once more over a new connection.
    Only what changes nothing: something sent may have arrived before the connection broke."""

    def send(self, request: requests.PreparedRequest, *args: Any, **kwargs: Any
             ) -> requests.Response:
        try:
            return super().send(request, *args, **kwargs)
        except requests.ConnectionError as exc:
            broke = bool(exc.args) and isinstance(exc.args[0], ProtocolError)
            if not broke or request.method not in ("GET", "HEAD"):
                raise
            self.poolmanager.clear()  # the others kept open are as old
            return super().send(request, *args, **kwargs)


def new_session() -> requests.Session:
    session = requests.Session()
    for scheme in ("https://", "http://"):
        session.mount(scheme, _OnceMore())
    return session


class RateLimiter:
    def __init__(self, min_interval: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.min_interval = min_interval
        self._clock, self._sleep = clock, sleep
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = self._clock()
            if now < self._next:
                self._sleep(self._next - now)
                now = self._next
            self._next = now + self.min_interval


class CachedHttp:
    def __init__(self, db: Database, min_interval: float, ttl_days: int = 14,
                 offline: bool = False, session: requests.Session | None = None,
                 limiter: RateLimiter | None = None):
        self.db = db
        self.ttl = ttl_days * 86400
        self.offline = offline
        self.session = session or new_session()
        self.limiter = limiter or RateLimiter(min_interval)

    @staticmethod
    def _key(method: str, url: str, params: Any) -> str:
        blob = json.dumps([method, url, params], sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def request(self, method: str, url: str, *, params: dict[str, Any] | None = None,
                body: dict[str, Any] | None = None, ttl: float | None = None,
                transform: Callable[[Any], Any] | None = None) -> Any:
        """Cached JSON. `ttl` (seconds) overrides the default; 0 always refetches (a
        stale copy is still the fallback). `transform` trims the reply before it is
        stored, so the cache keeps only what callers read."""
        key = self._key(method, url, [params, body])
        row = self.db.one("SELECT body, fetched_at FROM http_cache WHERE key = ?", (key,))
        max_age = self.ttl if ttl is None else ttl
        fresh = row is not None and time.time() - row["fetched_at"] < max_age
        if row and (fresh or self.offline):
            return json.loads(row["body"])
        if self.offline:
            raise ClientError("offline mode and nothing cached")
        try:
            data = self._fetch(method, url, params, body)
            if transform is not None:
                data = transform(data)
        except ClientError:
            if row:  # stale beats nothing
                return json.loads(row["body"])
            raise
        self.db.execute(
            "INSERT OR REPLACE INTO http_cache (key, body, fetched_at) VALUES (?,?,?)",
            (key, json.dumps(data), time.time()),
        )
        return data

    def _fetch(self, method: str, url: str, params: Any, body: Any) -> Any:
        for attempt in range(3):
            self.limiter.wait()
            try:
                resp = self.session.request(method, url, params=params, json=body, timeout=20)
            except requests.RequestException as exc:
                raise ClientError(f"{url} unreachable: {exc.__class__.__name__}") from exc
            if resp.status_code == 429 and attempt < 2:
                time.sleep(min(float(resp.headers.get("Retry-After", 2) or 2), 10))
                continue
            if resp.status_code >= 400:
                raise ClientError(f"{url} returned HTTP {resp.status_code}", resp.status_code)
            try:
                return resp.json()
            except ValueError as exc:
                raise ClientError(f"{url} sent a non-JSON reply") from exc
        raise ClientError(f"{url} kept rate-limiting us", 429)  # pragma: no cover
