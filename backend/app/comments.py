"""What viewers say in a video's YouTube comments, as recommendations and warnings.

Stack Exchange, Hacker News and forums rarely link videos about cookies, guitar
or taxes, so most everyday searches had no recommendations at all. The people
who already watched each video are a signal for every topic: "made these
twice, came out perfect" or "finally understood recursion" says the video did
its job, and "didn't work for me" or "outdated" says it didn't.

For the best candidates we read the top comments in YouTube's own "top" order
(commentThreads.list with replies, 100 per page, 1 quota unit per page, cached a
week): up to 500 for the 8 best matches, 100 for the rest. A comment counts when
the viewer says it worked for them ("worked for me", "came out great", "finally
understood", "got the job") or warns ("didn't work", "too fast"): first by word
rules, then, for what the rules leave undecided, by the free local model
(app/comment_model.py).
Enthusiasm alone ("fantastic sharing"), requests ("please make a pumpkin one")
and people describing their own plans don't count.
Each viewer counts once, with a small weight (Tier.VIEWER): many viewers saying
it worked count, a single comment doesn't outweigh a community pick. The
creator's own replies and very short comments ("first!", "nice") are ignored.
"""

import asyncio
import hashlib
import logging
import re
import time
from datetime import UTC, datetime

import httpx
from sqlalchemy.orm import Session

from app import comment_model
from app.cache import cache_get, cache_put, cached_fetch
from app.ranker import MentionIn
from app.sources.base import Tier
from app.youtube_meta import API, decode_text

log = logging.getLogger(__name__)

SOURCE = "youtube_comments"
SITE = "YouTube comments"
COMMENTS_PER_VIDEO = 100  # the most one call returns; 30 cost the same 1 quota unit
DEEP_VIDEOS = 8  # the best matches get more pages...
DEEP_PAGES = 5  # ...up to 500 comments plus replies (1 quota unit per page, each cached a week)
MODEL_PER_VIDEO = 300  # comments per video the local model judges...
MODEL_TOTAL = 2000  # ...and per search (about 1.5 s on a laptop CPU), best matches first
MODEL_BUDGET_S = 2.5  # the model stops here; what it judged by then still counts
MODEL_MAX_WORDS = 120  # longer comments are stories; the rules quote them when they say it worked
MODEL_SOURCE = "youtube_comment_votes"
MIN_WORDS = 4  # "nice", "first!" and "love it" say nothing about whether it worked
TOTAL_TIMEOUT_S = 3.5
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


def comments_of(items: list[dict]) -> list[tuple[str, dict]]:
    """(comment id, snippet) for every top-level comment and the replies YouTube sends with it."""
    out = []
    for item in items:
        top = ((item.get("snippet") or {}).get("topLevelComment") or {})
        out.append((top.get("id") or item.get("id") or "", top.get("snippet") or {}))
        for reply in ((item.get("replies") or {}).get("comments") or []):
            out.append((reply.get("id") or "", reply.get("snippet") or {}))
    return out


def _clean(snippet: dict) -> str:
    text = decode_text(snippet.get("textDisplay") or snippet.get("textOriginal") or "") or ""
    return re.sub(r"\s+", " ", text).strip()


def to_mentions(video_id: str, items: list[dict], channel_id: str | None = None,
                model_votes: dict[str, str] | None = None) -> list[MentionIn]:
    """Comments that clearly praise or warn, as mentions from viewers.

    The word rules decide first; model_votes (comment id -> vote, app/comment_model.py) decides
    the comments the rules left undecided.
    """
    mentions = []
    for comment_id, snippet in comments_of(items):
        author_channel = (snippet.get("authorChannelId") or {}).get("value")
        if channel_id and author_channel == channel_id:
            continue  # the creator praising their own video
        text = _clean(snippet)
        vote = viewer_vote(text)
        if vote == "none" and model_votes:
            vote = model_votes.get(comment_id, "none")
        if vote == "none":
            continue
        text = _around_outcome(text, vote)
        mentions.append(MentionIn(
            video_id=video_id, source=SOURCE, site=SITE, tier=Tier.VIEWER,
            url=f"https://www.youtube.com/watch?v={video_id}&lc={comment_id}",
            text=text, vote=vote, author=snippet.get("authorDisplayName") or author_channel or comment_id,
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
    embedder=None,
) -> list[MentionIn]:
    """Praise and warnings from the top comments of each video. Never raises: no comments, no mentions.

    The first DEEP_VIDEOS videos (the best matches) get up to DEEP_PAGES pages of 100 comments, the
    rest one page; each page also brings a few replies. Pages are fetched until TOTAL_TIMEOUT_S, and
    whatever arrived by then is used. read_counts, when given, is filled with how many comments were
    read per video, so a card can say "40 of the top 500 comments" instead of hiding the sample size.
    embedder, when given, sorts the comments the word rules leave undecided (app/comment_model.py).
    """
    if not api_key or not video_ids:
        return []
    channel_ids = channel_ids or {}
    pages: dict[str, list[dict]] = {v: [] for v in video_ids}

    async def page(video_id: str, token: str | None) -> dict:
        params = {"part": "snippet,replies", "videoId": video_id, "order": "relevance",
                  "maxResults": COMMENTS_PER_VIDEO, "textFormat": "plainText"}
        if token:
            params["pageToken"] = token

        async def call() -> dict:
            response = await client.get(f"{API}/commentThreads", params=params, timeout=TOTAL_TIMEOUT_S,
                                        headers={"X-Goog-Api-Key": api_key})
            if response.status_code == 403 and "commentsDisabled" in response.text:
                return {"items": []}  # remembered: comments are off for this video
            response.raise_for_status()
            return response.json()

        return await (cached_fetch(session, SOURCE, params, call, ttl_seconds=CACHE_TTL_S) if session else call())

    async def one(video_id: str, max_pages: int) -> None:
        token = None
        for _ in range(max_pages):
            data = await page(video_id, token)
            pages[video_id].extend(data.get("items", []))
            token = data.get("nextPageToken")
            if not token:
                break

    tasks = {asyncio.ensure_future(one(v, DEEP_PAGES if i < DEEP_VIDEOS else 1)): v
             for i, v in enumerate(video_ids)}
    done, pending = await asyncio.wait(tasks, timeout=TOTAL_TIMEOUT_S)
    for task in pending:
        task.cancel()  # a deep video still reading: keep the pages it already has
    await asyncio.gather(*pending, return_exceptions=True)
    usable = []
    for task, video_id in tasks.items():
        error = None if task.cancelled() or task in pending else task.exception()
        if error is not None and not pages[video_id]:
            quota = isinstance(error, httpx.HTTPStatusError) and any(q in error.response.text for q in QUOTA_ERRORS)
            log.warning("comments %s skipped: %s", video_id, "YouTube quota used up" if quota else type(error).__name__)
            continue
        if task in pending and not pages[video_id]:
            continue
        usable.append(video_id)

    model_votes = await _model_votes(session, {v: pages[v] for v in usable}, embedder)
    mentions: list[MentionIn] = []
    for video_id in usable:
        items = pages[video_id]
        if read_counts is not None:
            read_counts[video_id] = len(comments_of(items))
        mentions.extend(to_mentions(video_id, items, channel_ids.get(video_id), model_votes.get(video_id)))
    log.info("comments: %d praise/warnings from %d of %d videos", len(mentions), len(usable), len(video_ids))
    return mentions


# comment id -> the model's vote, for this server's lifetime (cleared when it grows too big).
_judged: dict[str, str] = {}
_JUDGED_MAX = 200_000


def _remember(comment_id: str, vote: str) -> None:
    if len(_judged) >= _JUDGED_MAX:
        _judged.clear()
    _judged[comment_id] = vote


class _Unfinished(Exception):
    """The model ran out of time: use these votes, but don't save them."""

    def __init__(self, votes: dict) -> None:
        super().__init__("comment model ran out of time")
        self.votes = votes


async def _model_votes(session: Session | None, pages: dict[str, list[dict]], embedder) -> dict[str, dict[str, str]]:
    """video -> comment id -> 'for', for comments the word rules leave undecided.

    All videos go through the model in one batch (MODEL_PER_VIDEO each, MODEL_TOTAL in all, in
    ranking order) with a MODEL_BUDGET_S time limit. A finished answer is saved, so a repeat
    search doesn't run the model again; an unfinished one is used once and not saved.
    """
    if embedder is None:
        return {}
    found: list[tuple[str, str, str]] = []  # (video, comment id, text)
    for video_id, items in pages.items():
        undecided = [(video_id, cid, text) for cid, snippet in comments_of(items)
                     if MIN_WORDS <= len((text := _clean(snippet)).split()) <= MODEL_MAX_WORDS
                     and viewer_vote(text) == "none"]
        found.extend(undecided[:MODEL_PER_VIDEO])
    found = found[:MODEL_TOTAL]
    if not found:
        return {}
    key = {"comments": hashlib.sha1("|".join(f"{v}/{c}" for v, c, _ in found).encode()).hexdigest(),
           "model": comment_model.MODEL_VERSION}

    # What an earlier, unfinished run of the same comments got through: this run carries on from there,
    # so a repeat search finishes the job instead of starting over against the same time limit.
    partial_key = {**key, "partial": True}
    if session is not None:
        for cid, vote in (cache_get(session, MODEL_SOURCE, partial_key) or {}).items():
            _judged.setdefault(cid, vote)

    async def run() -> dict:
        deadline = time.monotonic() + MODEL_BUDGET_S
        # Comments judged earlier (e.g. while web search was still running) aren't judged again.
        todo = [(v, c, t) for v, c, t in found if c not in _judged]
        votes, finished = await asyncio.to_thread(comment_model.classify_until, [t for *_, t in todo],
                                                  embedder, deadline)
        for (_, cid, _), vote in zip(todo, votes):
            if vote is not None:  # None: not reached before the time limit
                _remember(cid, vote)
        out: dict[str, dict[str, str]] = {}
        for video_id, cid, _ in found:
            if _judged.get(cid, "none") != "none":
                out.setdefault(video_id, {})[cid] = _judged[cid]
        if not finished:
            raise _Unfinished(out)
        return {"votes": out}

    try:
        data = await (cached_fetch(session, MODEL_SOURCE, key, run, ttl_seconds=CACHE_TTL_S) if session else run())
        return data["votes"]
    except _Unfinished as partial:
        log.info("comment model: time limit reached, %d videos judged in part", len(partial.votes))
        if session is not None:
            cache_put(session, MODEL_SOURCE, partial_key,
                      {c: _judged[c] for _, c, _ in found if c in _judged}, CACHE_TTL_S)
        return partial.votes
    except Exception as error:  # noqa: BLE001 - the word rules still count
        log.warning("comment model skipped: %r", error)
        return {}
