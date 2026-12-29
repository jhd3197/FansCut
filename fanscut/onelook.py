"""One look at each file while one question is answered.

A cut's page asks about the same few films again and again: whether they are there, whether
they changed, how big they are. On a network drive that a build reads from, each look can take
a second. Inside `once()` the first answer counts for the others.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_seen: ContextVar[dict[str, os.stat_result | OSError] | None] = ContextVar("seen", default=None)


@contextmanager
def once() -> Iterator[None]:
    """For something that only answers, never for a job: a film replaced meanwhile is still the
    old one here. One in another is the same look."""
    if _seen.get() is not None:
        yield
        return
    token = _seen.set({})
    try:
        yield
    finally:
        _seen.reset(token)


def stat(path: str) -> os.stat_result:
    """os.stat, remembered inside `once()`. So is that a file isn't there: a drive that is
    gone takes longest to say so."""
    seen = _seen.get()
    if seen is None:
        return os.stat(path)
    if path not in seen:
        try:
            seen[path] = os.stat(path)
        except OSError as exc:
            seen[path] = exc
    found = seen[path]
    if isinstance(found, OSError):
        raise found.with_traceback(None)
    return found
