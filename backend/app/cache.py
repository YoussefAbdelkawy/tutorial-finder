"""Cache raw API responses in the api_cache table.

Sources call cached_fetch() instead of hitting an API directly. The first call
stores the response; identical calls before it expires read it back, so a repeat
search costs no API quota and no waiting.
"""

import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import ApiCache

log = logging.getLogger(__name__)


def without_nul(value: Any) -> Any:
    """The same data with NUL characters removed from every string.

    Postgres refuses \u0000 in JSON columns, and some web pages contain it.
    """
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {without_nul(k): without_nul(v) for k, v in value.items()}
    if isinstance(value, list):
        return [without_nul(v) for v in value]
    return value


def cache_key(source: str, request: dict) -> str:
    """A stable 64-character key for one request to one source.

    The request dict is written with sorted keys, so {"a": 1, "b": 2} and
    {"b": 2, "a": 1} give the same key.
    """
    raw = source + "\n" + json.dumps(request, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def cache_get(session: Session, source: str, request: dict) -> Any:
    """The stored response for this request, or None (missing or expired)."""
    key = cache_key(source, request)
    row = session.scalar(select(ApiCache).where(ApiCache.key == key, ApiCache.expires_at > datetime.now(UTC)))
    return row.response if row is not None else None


def cache_put(session: Session, source: str, request: dict, response: Any, ttl_seconds: int) -> None:
    """Store (or replace) the response for this request. A failure is logged, never raised."""
    try:
        session.merge(ApiCache(key=cache_key(source, request), source=source, response=without_nul(response),
                               expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds)))
        session.commit()
    except Exception as error:  # noqa: BLE001 - not caching is fine; breaking the search's session isn't
        session.rollback()
        log.warning("cache: couldn't save %s: %s", source, type(error).__name__)


async def cached_fetch(
    session: Session,
    source: str,
    request: dict,
    fetch: Callable[[], Awaitable[Any]],
    ttl_seconds: int | None = None,
) -> Any:
    """Return the cached response for this request, or call fetch() and store it.

    - ttl_seconds defaults to CACHE_TTL_SECONDS from .env (24 hours).
    - If fetch() raises, nothing is stored and the error goes to the caller,
      so a failed call is retried next time instead of being remembered.
    - A None response isn't stored either.
    """
    key = cache_key(source, request)
    now = datetime.now(UTC)

    row = session.scalar(select(ApiCache).where(ApiCache.key == key, ApiCache.expires_at > now))
    if row is not None:
        log.info("cache hit: %s %s", source, request)
        return row.response

    log.info("cache miss: %s %s", source, request)
    response = await fetch()
    if response is None:
        return None

    ttl = ttl_seconds if ttl_seconds is not None else get_settings().cache_ttl_seconds
    response = without_nul(response)
    # merge() inserts a new row, or replaces an expired one with the same key.
    try:
        session.merge(ApiCache(key=key, source=source, response=response, expires_at=now + timedelta(seconds=ttl)))
        session.commit()
    except Exception as error:  # noqa: BLE001 - not caching is fine; breaking the search's session isn't
        session.rollback()
        log.warning("cache: couldn't save %s: %s", source, type(error).__name__)
    return response
