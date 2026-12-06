"""Find the moment in a video's captions that answers the query.

    moments = await find_moments(session, "git revert a pushed commit", ["aaaaaaaaaaa"])
    -> {"aaaaaaaaaaa": 754}   # the link opens at 12:34

Only used for the top few results that no one linked with a time already,
fetched in parallel with a 3-second limit. Captions come from
youtube-transcript-api (free, no key) and are cached for 30 days. The video is split into overlapping 30-second windows; the window
that contains the most of the query's words wins, if it has at least 2 of
them and most of them. If no window matches well, or the captions can't be
loaded, the video simply starts at the beginning.

When YouTube blocks this network's caption requests (common on home and cloud
IPs), every video fails the same way, so captions are paused for an hour
instead of making each new search wait for the same refusal.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from time import monotonic

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cache import cache_key, cached_fetch
from app.models import ApiCache
from app.sources.text import has_word, query_words

log = logging.getLogger(__name__)

WINDOW_S = 30
MIN_WORDS = 2  # a one-word query ("python") matches everywhere, so no jump
MIN_SHARE = 0.6  # share of the query's words the window must contain
SKIP_START_S = 20  # a match in the first seconds isn't worth a jump
PER_VIDEO_TIMEOUT_S = 3
TOTAL_TIMEOUT_S = 3  # the videos are fetched in parallel, so this is the most a search waits
CACHE_TTL_S = 30 * 24 * 3600
BLOCKED_PAUSE_S = 3600  # after YouTube blocks us, skip captions for this long
BLOCKED_MARKER = "captions-blocked"  # saved in api_cache too, so a server restart remembers the pause
_paused_until = 0.0


class CaptionsBlocked(Exception):
    """YouTube refused caption requests from this network (not a problem with one video)."""

Segments = list[dict]  # [{"s": start second, "t": text}, ...]


def fetch_transcript(video_id: str) -> Segments:
    """English captions as segments, or [] when the video has none (that answer is cached too)."""
    from youtube_transcript_api import RequestBlocked, YouTubeTranscriptApi, YouTubeTranscriptApiException

    try:
        fetched = YouTubeTranscriptApi().fetch(video_id, languages=("en", "en-US", "en-GB"))
    except RequestBlocked as error:  # raised, not cached: the video may well have captions
        raise CaptionsBlocked(video_id) from error
    except YouTubeTranscriptApiException as error:  # disabled, none in English, private...
        log.info("transcript %s: %s", video_id, type(error).__name__)
        return []
    return [{"s": int(snippet.start), "t": snippet.text} for snippet in fetched]


def best_moment(query: str, segments: Segments) -> int | None:
    words = query_words(query)
    if len(words) < MIN_WORDS or not segments:
        return None
    best: tuple[float, int] | None = None
    for i, first in enumerate(segments):
        start = first["s"]
        text = " ".join(seg["t"] for seg in segments[i:] if seg["s"] < start + WINDOW_S)
        found = sum(1 for w in words if has_word(text, {w}))
        share = found / len(words)
        if found >= MIN_WORDS and share >= MIN_SHARE and (best is None or share > best[0]):
            best = (share, start)
    if best is None or best[1] < SKIP_START_S:
        return None
    return best[1]


def _blocked_recently(session: Session) -> bool:
    key = cache_key(BLOCKED_MARKER, {})
    return session.scalar(select(ApiCache.key).where(ApiCache.key == key, ApiCache.expires_at > datetime.now(UTC))) is not None


async def _remember_blocked(session: Session) -> None:
    async def blocked() -> dict:
        return {"blocked": True}

    await cached_fetch(session, BLOCKED_MARKER, {}, blocked, ttl_seconds=BLOCKED_PAUSE_S)


async def find_moments(
    session: Session,
    query: str,
    video_ids: list[str],
    fetcher: Callable[[str], Segments] | None = None,
) -> dict[str, int]:
    global _paused_until
    if monotonic() < _paused_until:
        return {}
    if _blocked_recently(session):  # paused before the server restarted
        _paused_until = monotonic() + BLOCKED_PAUSE_S
        return {}
    fetcher = fetcher or fetch_transcript
    deadline = monotonic() + TOTAL_TIMEOUT_S

    async def one(video_id: str) -> Segments | None:
        left = deadline - monotonic()
        if left <= 0:
            return None
        return await cached_fetch(
            session, "transcript", {"id": video_id},
            lambda: asyncio.wait_for(asyncio.to_thread(fetcher, video_id), min(PER_VIDEO_TIMEOUT_S, left)),
            ttl_seconds=CACHE_TTL_S,
        )

    # All videos at once: the wait is the slowest video, not the sum of them.
    results = await asyncio.gather(*(one(v) for v in video_ids), return_exceptions=True)
    moments: dict[str, int] = {}
    for video_id, result in zip(video_ids, results):
        if isinstance(result, ImportError):
            log.warning("transcripts: youtube-transcript-api isn't installed, no jumps")
            return {}
        if isinstance(result, CaptionsBlocked):
            log.warning("transcripts: YouTube is blocking caption requests, pausing them for %d s", BLOCKED_PAUSE_S)
            _paused_until = monotonic() + BLOCKED_PAUSE_S
            await _remember_blocked(session)
            continue
        if isinstance(result, BaseException):  # network, timeout, YouTube changes: never break a search
            log.warning("transcript %s skipped: %s", video_id, type(result).__name__)
            continue
        moment = best_moment(query, result or [])
        if moment is not None:
            moments[video_id] = moment
    return moments
