"""Find the moment in a video's captions that answers the query.

    moments = await find_moments(session, "git revert a pushed commit", ["aaaaaaaaaaa"])
    -> {"aaaaaaaaaaa": 754}   # the link opens at 12:34

Only used for the top few results that no one linked with a time already.
Captions come from youtube-transcript-api (free, no key) and are cached for
30 days. The video is split into overlapping 30-second windows; the window
that contains the most of the query's words wins, if it has at least 2 of
them and most of them. If no window matches well, or the captions can't be
loaded, the video simply starts at the beginning.
"""

import asyncio
import logging
from collections.abc import Callable
from time import monotonic

from sqlalchemy.orm import Session

from app.cache import cached_fetch
from app.sources.text import has_word, query_words

log = logging.getLogger(__name__)

WINDOW_S = 30
MIN_WORDS = 2  # a one-word query ("python") matches everywhere, so no jump
MIN_SHARE = 0.6  # share of the query's words the window must contain
SKIP_START_S = 20  # a match in the first seconds isn't worth a jump
PER_VIDEO_TIMEOUT_S = 6
TOTAL_TIMEOUT_S = 12
CACHE_TTL_S = 30 * 24 * 3600

Segments = list[dict]  # [{"s": start second, "t": text}, ...]


def fetch_transcript(video_id: str) -> Segments:
    """English captions as segments, or [] when the video has none (that answer is cached too)."""
    from youtube_transcript_api import YouTubeTranscriptApi, YouTubeTranscriptApiException

    try:
        fetched = YouTubeTranscriptApi().fetch(video_id, languages=("en", "en-US", "en-GB"))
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


async def find_moments(
    session: Session,
    query: str,
    video_ids: list[str],
    fetcher: Callable[[str], Segments] | None = None,
) -> dict[str, int]:
    fetcher = fetcher or fetch_transcript
    deadline = monotonic() + TOTAL_TIMEOUT_S
    moments: dict[str, int] = {}
    for video_id in video_ids:
        left = deadline - monotonic()
        if left <= 0:
            break
        try:
            segments = await cached_fetch(
                session, "transcript", {"id": video_id},
                lambda vid=video_id: asyncio.wait_for(asyncio.to_thread(fetcher, vid), min(PER_VIDEO_TIMEOUT_S, left)),
                ttl_seconds=CACHE_TTL_S,
            )
        except ImportError:
            log.warning("transcripts: youtube-transcript-api isn't installed, no jumps")
            return moments
        except Exception as error:  # noqa: BLE001 - network, timeout, YouTube changes: never break a search
            log.warning("transcript %s skipped: %s", video_id, type(error).__name__)
            continue
        moment = best_moment(query, segments or [])
        if moment is not None:
            moments[video_id] = moment
    return moments
