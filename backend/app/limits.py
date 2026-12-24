"""Limits on new searches, so nobody can burn the site's search and YouTube credits.

A saved search (asked before, within a day) costs nothing and is never limited. A new search
costs about 16 web searches and many YouTube calls, so each visitor gets a few per window,
and the whole site gets a ceiling per hour and per day. The ceilings count the searches table,
so they hold across every server copy; the per-visitor count lives in each copy's memory,
which is enough to stop one script hammering the site.
"""
import threading
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Search

_lock = threading.Lock()
_recent: dict[str, deque[float]] = defaultdict(deque)
_MAX_VISITORS = 10_000  # forget everyone past this, so the table can't grow without end


def client_ip(request: Request) -> str:
    """The visitor's address. Vercel sets x-real-ip and x-forwarded-for itself, overwriting
    anything the browser sent, so they can't be faked to dodge the limit."""
    real = request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for", "").split(",")[0]
    return real.strip() or (request.client.host if request.client else "unknown")


def _wait_message(minutes: int) -> str:
    when = "in a minute" if minutes <= 1 else f"in {minutes} minutes"
    return f"Lots of new searches right now. Searches people already ran still open at once; try a new one again {when}."


def check_new_search(session: Session, ip: str, settings: Settings, now: float | None = None) -> None:
    """Raise 429 if this new search would go over a limit; otherwise count it."""
    now = time.time() if now is None else now
    window = settings.new_searches_window_s
    with _lock:
        mine = _recent[ip]
        while mine and mine[0] <= now - window:
            mine.popleft()
        if len(mine) >= settings.new_searches_per_visitor:
            raise HTTPException(429, _wait_message(int((mine[0] + window - now) // 60) + 1),
                                headers={"Retry-After": str(int(mine[0] + window - now) + 1)})

    started = datetime.now(UTC)
    for span, ceiling in ((timedelta(hours=1), settings.new_searches_per_hour),
                          (timedelta(days=1), settings.new_searches_per_day)):
        count = session.scalar(select(func.count(Search.id)).where(Search.created_at >= started - span))
        if (count or 0) >= ceiling:
            minutes = 60 if span == timedelta(hours=1) else 24 * 60
            raise HTTPException(429, _wait_message(min(minutes, 30)), headers={"Retry-After": str(minutes * 60)})

    with _lock:
        if len(_recent) > _MAX_VISITORS:
            _recent.clear()
        _recent[ip].append(now)


_lookups: dict[str, deque[float]] = defaultdict(deque)


def check_lookup(ip: str, settings: Settings, now: float | None = None) -> None:
    """Raise 429 if this visitor already made lookups_per_minute saved-result lookups in the last minute."""
    now = time.time() if now is None else now
    with _lock:
        if len(_lookups) > _MAX_VISITORS:
            _lookups.clear()
        mine = _lookups[ip]
        while mine and mine[0] <= now - 60:
            mine.popleft()
        if len(mine) >= settings.lookups_per_minute:
            raise HTTPException(429, "Too many lookups. Try again in a minute.",
                                headers={"Retry-After": str(int(mine[0] + 60 - now) + 1)})
        mine.append(now)


def reset() -> None:
    """Forget every visitor (tests)."""
    with _lock:
        _recent.clear()
        _lookups.clear()
