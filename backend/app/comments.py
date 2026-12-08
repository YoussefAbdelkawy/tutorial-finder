"""What viewers say in a video's YouTube comments, as recommendations and warnings.

Stack Exchange, Hacker News and forums rarely link videos about cookies, guitar
or taxes, so most everyday searches had no recommendations at all. The people
who already watched each video are a signal for every topic: "made these
twice, came out perfect" or "finally understood recursion" says the video did
its job, and "didn't work for me" or "outdated" says it didn't.

For the best candidates we read the top 100 comments (YouTube's own "top" order,
commentThreads.list, 1 quota unit per video, cached a week) and keep the ones
where the viewer says it worked for them ("worked for me", "came out great",
"finally understood", "got the job") or warns ("didn't work", "too fast").
Enthusiasm alone ("fantastic sharing"), requests ("please make a pumpkin one")
and people describing their own plans don't count.
Each viewer counts once, with a small weight (Tier.VIEWER): many viewers saying
it worked count, a single comment doesn't outweigh a community pick. The
creator's own replies and very short comments ("first!", "nice") are ignored.
"""

import asyncio
import logging
import re
from datetime import UTC, datetime

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch
from app.ranker import MentionIn
from app.sources.base import Tier
from app.youtube_meta import API, decode_text

log = logging.getLogger(__name__)

SOURCE = "youtube_comments"
SITE = "YouTube comments"
COMMENTS_PER_VIDEO = 100  # the most one call returns; 30 cost the same 1 quota unit
MIN_WORDS = 4  # "nice", "first!" and "love it" say nothing about whether it worked
TOTAL_TIMEOUT_S = 3.0
CACHE_TTL_S = 7 * 24 * 3600
QUOTA_ERRORS = ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded")

# A viewer counts only when they say the video worked for them: they tried it,
# it helped, they finally got it. General enthusiasm ("great", "love this",
# "fantastic sharing") and requests ("please make a pumpkin one") don't count.
VIEWER_FOR = re.compile(
    r"\b(worked (?:for me|perfectly|great|like a charm|so well)|it worked|this worked|works (?:perfectly|great)|"
    r"came out (?:great|perfect|perfectly|amazing|so good|delicious|really good)|"
    r"turned out (?:great|perfect|perfectly|amazing|so good|delicious|really good)|"
    r"(?:i |we )?(?:made|tried|baked|cooked|followed) (?:this|these|it|them|your|the|along)\b"
    r".{0,60}\b(?:delicious|perfect|amazing|loved|so good|great|worked|turned out|came out|easy)|"
    r"thank you so much|thanks so much|thank you for (?:this|explaining|the|making|sharing this)|"
    r"(?:this |really |it )?helped (?:me|a lot|so much)|saved (?:me|my)|life ?saver|"
    r"easy to follow|so easy to (?:make|follow|understand)|"
    r"finally (?:understand|understood|got|learned|get it|able to|made|nailed|managed|succeeded|came to your)|"
    r"explain(?:s|ed)? it (?:perfectly|so well|clearly|better)|(?:always|still) (?:work|works|come out|comes out)|"
    r"(?:it |everything )?(?:clicked|makes sense now)|"
    r"best (?:recipe|tutorial|explanation|video|guide|lesson|course)|highly recommend|"
    r"(?:learned|learnt) (?:more|so much)|better than my (?:teacher|professor|class|textbook)|"
    r"got (?:the job|an offer|a raise|the offer|a higher)|passed (?:my|the) (?:exam|test|interview))",
    re.IGNORECASE,
)
VIEWER_AGAINST = re.compile(
    # "failed" only about this video or what the viewer made from it: "lots of failed attempts until I found
    # your channel" and "I always failed at baking until..." are about their past, which the video fixed
    r"\b(didn'?t work|did not work|doesn'?t work|not working|(?:it|this|mine|recipe|bread|dough|loaf|method) failed|"
    r"failed for me|confusing|too fast|hard to follow|"
    r"came out (?:bad|terrible|dry|burnt|flat|wrong)|turned out (?:bad|terrible|dry|burnt|flat)|"
    r"(?:missing|skipped) (?:a )?steps?|clickbait|waste of time|outdated|doesn'?t explain)",
    re.IGNORECASE,
)
REQUEST = re.compile(r"\b(would love (?:to see|if)|please (?:make|do|show)|you should (?:do|make)|can you (?:make|do)|"
                     r"next video|i wish you)", re.IGNORECASE)


# "never failed", "hasn't failed me", "isn't confusing": the complaint word, said the other way round
NEGATED = re.compile(r"\b(?:never|not|no|n'?t|hasn'?t|haven'?t|isn'?t|wasn'?t)\s+(?:\w+\s+)?$", re.IGNORECASE)


def _complaints(text: str) -> list[re.Match]:
    return [m for m in VIEWER_AGAINST.finditer(text) if not NEGATED.search(text[:m.start()])]


def viewer_vote(text: str) -> str:
    """for / against / none for one comment.

    When a comment has both, the outcome it ends on wins: "failed until I followed your
    directions, both loaves came out perfect" worked; "thank you so much but it didn't
    work" didn't.
    """
    if len(text.split()) < MIN_WORDS:
        return "none"
    against = _complaints(text)
    praise = [] if REQUEST.search(text) else list(VIEWER_FOR.finditer(text))
    if against and (not praise or against[-1].start() > praise[-1].start()):
        return "against"
    return "for" if praise else "none"


QUOTE_LEAD = 60  # characters kept before the words that say it worked


def _around_outcome(text: str, vote: str) -> str:
    """A long comment, starting just before the part that says it worked (or didn't), so the card quote shows it."""
    matches = list(VIEWER_FOR.finditer(text)) if vote == "for" else _complaints(text)
    match = matches[-1] if matches else None
    if match is None or match.start() <= QUOTE_LEAD:
        return text
    start = text.rfind(" ", 0, match.start() - QUOTE_LEAD) + 1
    return "…" + text[start:]


def to_mentions(video_id: str, items: list[dict], channel_id: str | None = None) -> list[MentionIn]:
    """Comments that clearly praise or warn, as mentions from viewers."""
    mentions = []
    for item in items:
        top = ((item.get("snippet") or {}).get("topLevelComment") or {})
        snippet = top.get("snippet") or {}
        author_channel = (snippet.get("authorChannelId") or {}).get("value")
        if channel_id and author_channel == channel_id:
            continue  # the creator praising their own video
        text = decode_text(snippet.get("textDisplay") or snippet.get("textOriginal") or "") or ""
        text = re.sub(r"\s+", " ", text).strip()
        vote = viewer_vote(text)
        if vote == "none":
            continue
        text = _around_outcome(text, vote)
        mentions.append(MentionIn(
            video_id=video_id, source=SOURCE, site=SITE, tier=Tier.VIEWER,
            url=f"https://www.youtube.com/watch?v={video_id}&lc={top.get('id', '')}",
            text=text, vote=vote, author=snippet.get("authorDisplayName") or author_channel or top.get("id"),
            upvotes=snippet.get("likeCount"), posted_at=_time(snippet.get("publishedAt")),
        ))
    return mentions


def _time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None


async def viewer_mentions(
    session: Session | None,
    client: httpx.AsyncClient,
    api_key: str,
    video_ids: list[str],
    channel_ids: dict[str, str | None] | None = None,
    read_counts: dict[str, int] | None = None,
) -> list[MentionIn]:
    """Praise and warnings from the top comments of each video. Never raises: no comments, no mentions.

    read_counts, when given, is filled with how many comments were read per video, so a card can say
    "8 of 100 comments" instead of hiding how small the sample was.
    """
    if not api_key or not video_ids:
        return []
    channel_ids = channel_ids or {}

    async def one(video_id: str) -> list[dict]:
        params = {"part": "snippet", "videoId": video_id, "order": "relevance",
                  "maxResults": COMMENTS_PER_VIDEO, "textFormat": "plainText"}

        async def call() -> dict:
            response = await client.get(f"{API}/commentThreads", params=params, timeout=TOTAL_TIMEOUT_S,
                                        headers={"X-Goog-Api-Key": api_key})
            if response.status_code == 403 and "commentsDisabled" in response.text:
                return {"items": []}  # remembered: comments are off for this video
            response.raise_for_status()
            return response.json()

        data = await (cached_fetch(session, SOURCE, params, call, ttl_seconds=CACHE_TTL_S) if session else call())
        return data.get("items", [])

    tasks = {asyncio.ensure_future(one(v)): v for v in video_ids}
    done, pending = await asyncio.wait(tasks, timeout=TOTAL_TIMEOUT_S)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    mentions: list[MentionIn] = []
    for task in done:
        video_id = tasks[task]
        error = task.exception()
        if error is not None:
            quota = isinstance(error, httpx.HTTPStatusError) and any(q in error.response.text for q in QUOTA_ERRORS)
            log.warning("comments %s skipped: %s", video_id, "YouTube quota used up" if quota else type(error).__name__)
            continue
        items = task.result()
        if read_counts is not None:
            read_counts[video_id] = len(items)
        mentions.extend(to_mentions(video_id, items, channel_ids.get(video_id)))
    log.info("comments: %d praise/warnings from %d of %d videos", len(mentions), len(done), len(video_ids))
    return mentions
