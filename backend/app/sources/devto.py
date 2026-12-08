"""dev.to articles, through its free public API (no key needed).

Docs: https://developers.forem.com/api/v1
dev.to has no search endpoint, so we:
  1. pick up to MAX_TAGS tags from the query words (dev.to tags are single
     lowercase words like "python", "docker", "git") plus the topic name;
  2. list each tag's most-liked articles from the last year;
  3. keep the articles whose title, description or tags share the most words
     with the query, and read the full text of the top MAX_ARTICLES;
  4. turn every YouTube link in an article into a RawMention.
Reactions (likes) are kept as the article's votes.
"""

import asyncio
import logging
import re
from datetime import datetime
from urllib.parse import urlsplit

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch
from app.sources.base import RawMention, Source, Tier
from app.sources.text import has_word, html_to_text, query_words, trim_partial_tags
from app.topics import DEFAULT, Topic
from app.resources import context_around, find_links
from app.youtube_links import watch_url

log = logging.getLogger(__name__)

API = "https://dev.to/api"
MAX_TAGS = 2
ARTICLES_PER_TAG = 30
MAX_ARTICLES = 4
SNIPPET_CHARS = 500
MAX_PARALLEL = 1  # article reads at once (dev.to rate-limits per IP)
MAX_RETRY_WAIT = 3.0  # seconds


def tags_for(query: str, topic: Topic) -> list[str]:
    """dev.to tags to look in: query words first, then the topic name."""
    tags = [re.sub(r"[^a-z0-9]", "", w) for w in sorted(query_words(query), key=query.lower().find)]
    if topic.name != DEFAULT:
        tags.append(topic.name)
    unique = []
    for tag in tags:
        if tag and tag not in unique:
            unique.append(tag)
    return unique[:MAX_TAGS]


class DevToSource(Source):
    name = "devto"
    tier = Tier.ARTICLE

    def __init__(self, client: httpx.AsyncClient, cache: Session | None = None):
        self.client = client
        self.cache = cache

    async def search(self, query: str, topic: Topic) -> list[RawMention]:
        if not topic.tech:  # a tech community: for golf or ramen it only finds coding videos
            return []
        words = query_words(query)
        tags = tags_for(query, topic)
        if not words or not tags:
            return []

        # One tag at a time: dev.to answers bursts of requests with 429 Too Many Requests.
        listings = []
        for tag in tags:
            try:
                listings.append(await self._get("/articles", {"tag": tag, "top": 365, "per_page": ARTICLES_PER_TAG}))
            except httpx.HTTPStatusError as error:
                listings.append(error)
                if error.response.status_code == 429:
                    log.warning("devto: rate limited, skipping the remaining tags")
                    break
            except Exception as error:  # noqa: BLE001 - one bad tag must not stop the others
                listings.append(error)
        articles: dict[int, dict] = {}
        for tag, listing in zip(tags, listings):  # zip stops early if we gave up after a 429
            if isinstance(listing, Exception):
                log.warning("devto: skipped tag %s: %r", tag, listing)
                continue
            for article in listing:
                articles.setdefault(article["id"], article)

        best = sorted(
            (a for a in articles.values() if _overlap(a, words) > 0),
            key=lambda a: (_overlap(a, words), a.get("public_reactions_count") or 0),
            reverse=True,
        )[:MAX_ARTICLES]
        limit = asyncio.Semaphore(MAX_PARALLEL)

        async def read(article_id: int):
            async with limit:
                return await self._get(f"/articles/{article_id}", {})

        bodies = await asyncio.gather(*(read(a["id"]) for a in best), return_exceptions=True)

        mentions: list[RawMention] = []
        for summary, full in zip(best, bodies):
            if isinstance(full, Exception):
                log.warning("devto: couldn't read article %s: %r", summary["id"], full)
                continue
            mentions += self._mentions(full)
        log.info("devto: %d mentions for %r from tags %s", len(mentions), query, tags)
        return mentions

    async def _get(self, path: str, params: dict):
        async def call():
            response = await self.client.get(API + path, params=params, timeout=15)
            if response.status_code == 429:  # rate limited: wait as asked (at most a few seconds) and try once more
                await asyncio.sleep(_retry_after(response))
                response = await self.client.get(API + path, params=params, timeout=15)
            response.raise_for_status()
            return response.json()

        if self.cache is None:
            return await call()
        return await cached_fetch(self.cache, self.name, {"path": path, **params}, call)

    def _mentions(self, article: dict) -> list[RawMention]:
        body = article.get("body_html") or ""
        user = article.get("user") or {}
        posted_at = None
        if article.get("published_at"):
            posted_at = datetime.fromisoformat(article["published_at"].replace("Z", "+00:00"))
        mentions = []
        for link in find_links(body, skip_host=article.get("url")):
            context = html_to_text(trim_partial_tags(context_around(body, link.item_id) or ""))
            mentions.append(
                RawMention(
                    video_id=link.item_id,
                    source=self.name,
                    site=urlsplit(article.get("url", "https://dev.to")).netloc,
                    tier=self.tier,
                    url=article.get("url", ""),
                    text_snippet=f"[{article.get('title', '')}] {context}"[:SNIPPET_CHARS],
                    author=user.get("username"),
                    upvotes=article.get("public_reactions_count"),
                    posted_at=posted_at,
                    start_s=link.start_s,
                    title=link.title,
                    owners=[n for n in (user.get("name"), user.get("username")) if n],
                )
            )
        return mentions


def _retry_after(response: httpx.Response) -> float:
    try:
        return min(float(response.headers.get("retry-after", 1)), MAX_RETRY_WAIT)
    except ValueError:
        return 1.0


def _overlap(article: dict, words: set[str]) -> int:
    """How many query words appear in the article's title, description or tags."""
    tags = article.get("tag_list") or []
    text = " ".join([article.get("title") or "", article.get("description") or "",
                     " ".join(tags) if isinstance(tags, list) else str(tags)])
    return sum(1 for w in words if has_word(text, {w}))


async def _main(query: str) -> None:
    """Live check: python -m app.sources.devto "learn docker" """
    from app.topics import load_topics

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    topic = load_topics().detect(query)
    async with httpx.AsyncClient(follow_redirects=True) as client:
        mentions = await DevToSource(client).search(query, topic)
    for m in mentions:
        print(f"{watch_url(m.video_id)}  {m.upvotes or 0:>5}  {m.url}")
    print(f"{len(mentions)} mentions from {len({m.url for m in mentions})} articles (tags: {tags_for(query, topic)})")


if __name__ == "__main__":
    import sys

    asyncio.run(_main(" ".join(sys.argv[1:]) or "learn docker"))
