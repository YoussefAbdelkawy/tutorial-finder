"""Hacker News, searched through the free Algolia API (no key needed).

Docs: https://hn.algolia.com/api
We search stories and comments for the query, and a second time for the query
plus "youtube" (that finds comments that link a video). Every YouTube link in a
story URL, story text or comment becomes one RawMention.
"""

import asyncio
import logging
from datetime import UTC, datetime

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch
from app.sources.base import RawMention, Source, Tier
from app.sources.text import html_to_text
from app.topics import Topic
from app.resources import find_links
from app.youtube_links import watch_url

log = logging.getLogger(__name__)

API_URL = "https://hn.algolia.com/api/v1/search"
ITEM_URL = "https://news.ycombinator.com/item?id={}"
HITS_PER_PAGE = 100
SNIPPET_CHARS = 500


class HackerNewsSource(Source):
    name = "hackernews"
    tier = Tier.VOTED

    def __init__(self, client: httpx.AsyncClient, cache: Session | None = None):
        self.client = client
        self.cache = cache  # a DB session; None means no caching (used in tests)

    async def search(self, query: str, topic: Topic) -> list[RawMention]:
        if not topic.tech:  # a tech community: for golf or ramen it only finds coding videos
            return []
        query = query.strip()
        if not query:
            return []
        responses = await asyncio.gather(self._fetch(query), self._fetch(f"{query} youtube"))

        mentions: list[RawMention] = []
        seen: set[tuple[str, str]] = set()  # (video_id, post url): one mention per video per post
        for response in responses:
            for hit in response.get("hits", []):
                for mention in self._mentions_from_hit(hit):
                    key = (mention.video_id, mention.url)
                    if key not in seen:
                        seen.add(key)
                        mentions.append(mention)
        log.info("hackernews: %d mentions for %r", len(mentions), query)
        return mentions

    async def _fetch(self, query: str) -> dict:
        params = {"query": query, "tags": "(story,comment)", "hitsPerPage": HITS_PER_PAGE}

        async def call() -> dict:
            response = await self.client.get(API_URL, params=params, timeout=15)
            response.raise_for_status()
            return response.json()

        if self.cache is None:
            return await call()
        return await cached_fetch(self.cache, self.name, params, call)

    def _mentions_from_hit(self, hit: dict) -> list[RawMention]:
        # A story can link a video directly (its url) or in its text. A comment has comment_text.
        text = " ".join(filter(None, [hit.get("url"), hit.get("story_text"), hit.get("comment_text")]))
        # A "Show HN" story is the author showing their own project: its link isn't a recommendation.
        own_story = (hit.get("title") or "").lower().startswith("show hn")
        text = text if not own_story else " ".join(filter(None, [hit.get("story_text"), hit.get("comment_text")]))
        links = find_links(text)
        if not links:
            return []

        snippet = html_to_text(hit.get("comment_text") or hit.get("story_text") or hit.get("title") or "")
        if hit.get("comment_text") and hit.get("story_title"):
            snippet = f"[{hit['story_title']}] {snippet}"  # the thread title gives the comment context
        posted_at = datetime.fromtimestamp(hit["created_at_i"], UTC) if hit.get("created_at_i") else None

        return [
            RawMention(
                video_id=link.item_id,
                source=self.name,
                site="news.ycombinator.com",
                tier=self.tier,
                url=ITEM_URL.format(hit["objectID"]),
                text_snippet=snippet[:SNIPPET_CHARS],
                author=hit.get("author"),
                upvotes=hit.get("points"),  # stories have points; Algolia doesn't give comment points
                posted_at=posted_at,
                start_s=link.start_s,
                title=link.title,
            )
            for link in links
        ]


async def _main(query: str) -> None:
    """Live check: python -m app.sources.hackernews "git merge conflict" """
    from app.topics import load_topics

    async with httpx.AsyncClient() as client:
        mentions = await HackerNewsSource(client).search(query, load_topics().detect(query))
    for m in mentions:
        print(f"{watch_url(m.video_id)}  {m.upvotes or '-':>5}  {m.url}  {m.text_snippet[:70]}")
    print(f"{len(mentions)} mentions")


if __name__ == "__main__":
    import sys

    asyncio.run(_main(" ".join(sys.argv[1:]) or "git merge conflict"))
