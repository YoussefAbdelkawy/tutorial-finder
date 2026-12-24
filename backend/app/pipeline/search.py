"""Run every source for one query and save what they find.

    outcome = await run_search(session, "how to undo a git commit", client=client, settings=settings)

Steps:
  1. Save a `searches` row (status "pending") and detect the topic.
  2. Skip sources that aren't configured (e.g. no web search key).
  3. Run the rest in parallel, each with a time limit. A source that fails or
     times out is listed in `sources_skipped` with the reason; the others still return.
  4. Save each mention once (the same post found again is reused, not duplicated),
     link it to the search, and mark the search "done".
"""

import asyncio
import re
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Mention, Search, SearchMention, Video
from app.sources.awesome_lists import AwesomeListsSource
from app.sources.base import RawMention, Source
from app.sources.devto import DevToSource
from app.sources.discourse import DiscourseSource
from app.sources.github_lists import GitHubListsSource
from app.sources.hackernews import HackerNewsSource
from app.sources.resourcesearch import ResourceSearchSource
from app.sources.stackexchange import StackExchangeSource
from app.sources.videosearch import VideoSearchSource
from app.sources.youtubesearch import YouTubeSearchSource
from app.sources.websearch import WebSearchSource
from app.resources import is_resource_id
from app.spelling import fix_query
from app.topics import load_topics
from app.youtube_links import watch_url

log = logging.getLogger(__name__)

SOURCE_TIMEOUT_SECONDS = 10  # a source still running after this is skipped; its finished calls stay cached
# Web and video search read whole pages and take 2-6 s; the others usually answer within 2 s.
SLOW_SOURCES = {"websearch", "videosearch"}
EARLY_SECONDS = 2.5  # show first results once the quick sources answer, or after this long at most


@dataclass
class SearchOutcome:
    search_id: int
    query: str
    topic: str
    mentions: list[RawMention] = field(default_factory=list)
    sources_used: dict[str, int] = field(default_factory=dict)  # source name -> mentions found
    sources_skipped: dict[str, str] = field(default_factory=dict)  # source name -> reason


def build_sources(client: httpx.AsyncClient, settings: Settings, cache: Session | None) -> list[Source]:
    """Every source we have. Reddit joins here once its API access is approved."""
    return [
        AwesomeListsSource(client, cache),
        GitHubListsSource(client, settings, cache),
        HackerNewsSource(client, cache),
        StackExchangeSource(client, key=settings.stackexchange_key or None, cache=cache),
        DiscourseSource(client, cache),
        WebSearchSource(client, settings, cache),
        VideoSearchSource(client, settings, cache),
        ResourceSearchSource(client, settings, cache),
        YouTubeSearchSource(client, settings, cache),
        DevToSource(client, cache),
    ]


def normalise(query: str) -> str:
    """Lowercase, single spaces and obvious typos fixed ("pyhton" -> "python")."""
    return fix_query(query)


async def run_search(
    session: Session,
    query: str,
    *,
    client: httpx.AsyncClient,
    settings: Settings,
    sources: list[Source] | None = None,
    timeout: float = SOURCE_TIMEOUT_SECONDS,
    on_early: Callable[[list[RawMention]], None] | None = None,
    early_after: float = EARLY_SECONDS,
) -> SearchOutcome:
    """on_early, if given, gets the mentions found so far once every quick source has answered
    (or early_after seconds have passed), while the slow sources are still running.
    It isn't called when everything finished by then: the full results are as quick."""
    query_fixed = normalise(query)
    topic = load_topics().detect(query_fixed)
    search = Search(query_text=query, query_fixed=query_fixed, topic=topic.name, status="pending", sources_used=[])
    session.add(search)
    session.commit()
    outcome = SearchOutcome(search_id=search.id, query=query, topic=topic.name)

    if sources is None:
        sources = build_sources(client, settings, cache=session)
    ready = []
    for source in sources:
        if source.is_configured(settings):
            ready.append(source)
        else:
            outcome.sources_skipped[source.name] = "not configured (missing key in .env)"

    seconds: dict[str, float] = {}

    async def run_one(source: Source) -> list[RawMention]:
        start = time.perf_counter()
        try:
            return await asyncio.wait_for(source.search(query_fixed, topic), timeout)
        finally:
            seconds[source.name] = round(time.perf_counter() - start, 1)

    tasks = [asyncio.ensure_future(run_one(s)) for s in ready]
    if on_early is not None and tasks:
        quick = [t for t, s in zip(tasks, ready) if s.name not in SLOW_SOURCES]
        await asyncio.wait(quick or tasks, timeout=early_after)
        if not all(t.done() for t in tasks):
            so_far = [m for t in tasks if t.done() and not t.cancelled() and t.exception() is None for m in t.result()]
            if so_far:
                on_early(so_far)
    results = await asyncio.gather(*tasks, return_exceptions=True)
    for source, result in zip(ready, results):
        if isinstance(result, BaseException):
            reason = "timed out" if isinstance(result, TimeoutError) else f"{type(result).__name__}: {result}"
            outcome.sources_skipped[source.name] = reason[:300]
            log.warning("search %s: skipped %s: %s", search.id, source.name, reason)
            continue
        outcome.sources_used[source.name] = len(result)
        outcome.mentions.extend(result)

    _save_mentions(session, search, outcome.mentions)
    search.status = "done"
    search.sources_used = [{"name": n, "mentions": c, "seconds": seconds.get(n)} for n, c in outcome.sources_used.items()] + [
        {"name": n, "skipped": r, **({"seconds": seconds[n]} if n in seconds else {})}
        for n, r in outcome.sources_skipped.items()
    ]
    session.commit()
    log.info("search %s %r: %d mentions, used %s, skipped %s", search.id, query, len(outcome.mentions),
             outcome.sources_used, list(outcome.sources_skipped))
    return outcome


def _save_mentions(session: Session, search: Search, mentions: list[RawMention]) -> None:
    # One query for every post we already know, instead of one per mention (hundreds per search).
    urls = list({raw.url for raw in mentions})
    known: dict[tuple, Mention] = {}
    for start in range(0, len(urls), 500):
        for row in session.scalars(select(Mention).where(Mention.url.in_(urls[start:start + 500]))):
            known[(row.video_id, row.source, row.author, row.url)] = row
    used: list[Mention] = []
    for raw in mentions:
        author = (raw.author or raw.site)[:128]  # a web page with no author counts as its own author
        key = (raw.video_id, raw.source, author, raw.url)
        row = known.get(key)
        if row is None:
            row = known[key] = Mention(video_id=raw.video_id, source=raw.source, author=author, url=raw.url)
            session.add(row)
        used.append(row)
        # Refresh what may have changed since we last saw this post (votes, snippet...).
        row.site = raw.site[:128]
        row.tier = int(raw.tier)
        row.author_reputation = raw.author_reputation
        row.text_snippet = raw.text_snippet
        row.upvotes = raw.upvotes
        row.posted_at = raw.posted_at
        row.start_s = raw.start_s
        row.owners = raw.owners or None
    session.flush()  # one flush gives every new row its id
    for mention_id in dict.fromkeys(row.id for row in used):
        session.add(SearchMention(search_id=search.id, mention_id=mention_id))
    _save_resource_titles(session, mentions)


def _save_resource_titles(session: Session, mentions: list[RawMention]) -> None:
    """Books, courses, articles and repos get no details from YouTube: their title is the words they were linked with.

    The first title seen is kept; a later search only fills one in where we had none.
    """
    titles: dict[str, str | None] = {}
    for raw in mentions:
        if is_resource_id(raw.video_id) and not titles.get(raw.video_id):
            titles[raw.video_id] = raw.title
    if not titles:
        return
    rows = {v.video_id: v for v in session.scalars(select(Video).where(Video.video_id.in_(list(titles))))}
    for item_id, title in titles.items():
        row = rows.get(item_id)
        if row is None:
            session.add(Video(video_id=item_id, status="ok", title=title))
        elif title and (not row.title or re.match(r"get a copy of |.+ a book by ", row.title, re.I)):
            row.title = title  # (a shop title saved before "Get a copy of" or "a book by X" was cut off)
    session.flush()

async def _main(query: str) -> None:
    """Live check (needs Postgres running and migrated):
    python -m app.pipeline.search "how to undo a git commit"
    """
    from collections import Counter

    from app.config import get_settings
    from app.db import SessionLocal

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    async with httpx.AsyncClient(follow_redirects=True) as client:
        with SessionLocal() as session:
            outcome = await run_search(session, query, client=client, settings=get_settings())
    videos = Counter(m.video_id for m in outcome.mentions)
    print(f"search {outcome.search_id}  topic={outcome.topic}")
    print(f"mentions: {len(outcome.mentions)}  unique videos: {len(videos)}")
    print(f"used: {outcome.sources_used}")
    print(f"skipped: {outcome.sources_skipped}")
    for video_id, count in videos.most_common(5):
        print(f"  {watch_url(video_id)}  mentioned {count}x")


if __name__ == "__main__":
    import sys

    asyncio.run(_main(" ".join(sys.argv[1:]) or "how to undo a git commit"))
