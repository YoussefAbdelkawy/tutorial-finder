"""Discourse forums (freeCodeCamp, Python, Docker, Blender Artists...).

Many communities run Discourse, and every Discourse forum has the same public
JSON API, so one connector covers every forum in the topic map.
Docs: https://docs.discourse.org

For each forum (up to MAX_FORUMS, in parallel):
  1. GET {forum}/search.json?q=<query> to find matching topics;
  2. GET {forum}/t/{id}.json for the top MAX_TOPICS topics, which includes each
     post's HTML ("cooked"), its author, likes and date.
Every YouTube link in a post becomes one RawMention. A forum that is down or
returns an error is skipped and the others still return.
"""

import asyncio
import logging
from datetime import datetime
from urllib.parse import urlsplit

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch
from app.sources.base import RawMention, Source, Tier
from app.sources.text import html_to_text
from app.topics import Topic
from app.resources import find_links
from app.youtube_links import watch_url

log = logging.getLogger(__name__)

MAX_FORUMS = 3
MAX_TOPICS = 5
SNIPPET_CHARS = 500
LIKE_ACTION_ID = 2  # Discourse's id for the "like" action in actions_summary


class DiscourseSource(Source):
    name = "discourse"
    tier = Tier.VOTED

    def __init__(self, client: httpx.AsyncClient, cache: Session | None = None):
        self.client = client
        self.cache = cache

    async def search(self, query: str, topic: Topic) -> list[RawMention]:
        query = query.strip()
        forums = [f.rstrip("/") for f in topic.discourse_forums][:MAX_FORUMS]
        if not query or not forums:
            return []

        results = await asyncio.gather(*(self._search_forum(f, query) for f in forums), return_exceptions=True)
        mentions: list[RawMention] = []
        for forum, result in zip(forums, results):
            if isinstance(result, Exception):
                log.warning("discourse: skipped %s: %r", forum, result)
                continue
            mentions.extend(result)
        log.info("discourse: %d mentions for %r from %s", len(mentions), query, forums)
        return mentions

    async def _search_forum(self, forum: str, query: str) -> list[RawMention]:
        found = await self._get(f"{forum}/search.json", {"q": query})
        topic_ids = [t["id"] for t in found.get("topics", [])][:MAX_TOPICS]
        threads = await asyncio.gather(*(self._get(f"{forum}/t/{tid}.json", {}) for tid in topic_ids),
                                       return_exceptions=True)

        mentions = []
        for thread in threads:
            if isinstance(thread, Exception):
                log.info("discourse: couldn't read a topic on %s: %r", forum, thread)
                continue
            mentions += self._mentions_from_thread(forum, thread)
        return mentions

    async def _get(self, url: str, params: dict) -> dict:
        async def call() -> dict:
            response = await self.client.get(url, params=params, timeout=15, headers={"Accept": "application/json"})
            response.raise_for_status()
            return response.json()

        if self.cache is None:
            return await call()
        return await cached_fetch(self.cache, self.name, {"url": url, **params}, call)

    def _mentions_from_thread(self, forum: str, thread: dict) -> list[RawMention]:
        title = html_to_text(thread.get("title") or thread.get("fancy_title"))
        slug, topic_id = thread.get("slug", "topic"), thread.get("id")
        mentions = []
        for post in (thread.get("post_stream") or {}).get("posts", []):
            links = find_links(post.get("cooked"), skip_host=forum)
            if not links:
                continue
            mentions += [
                RawMention(
                    video_id=link.item_id,
                    source=self.name,
                    site=urlsplit(forum).netloc,
                    tier=self.tier,
                    url=f"{forum}/t/{slug}/{topic_id}/{post.get('post_number', 1)}",
                    text_snippet=f"[{title}] {html_to_text(post.get('cooked'))}"[:SNIPPET_CHARS],
                    author=post.get("username"),
                    upvotes=_likes(post),
                    posted_at=_parse_time(post.get("created_at")),
                    start_s=link.start_s,
                    title=link.title,
                )
                for link in links
            ]
        return mentions


def _likes(post: dict) -> int | None:
    if post.get("like_count") is not None:
        return post["like_count"]
    for action in post.get("actions_summary") or []:
        if action.get("id") == LIKE_ACTION_ID:
            return action.get("count", 0)
    return None


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


async def _main(query: str) -> None:
    """Live check: python -m app.sources.discourse "learn javascript" """
    from app.topics import load_topics

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")  # show skipped forums
    topic = load_topics().detect(query)
    async with httpx.AsyncClient(follow_redirects=True) as client:
        mentions = await DiscourseSource(client).search(query, topic)
    for m in mentions:
        print(f"{watch_url(m.video_id)}  {m.upvotes or 0:>4}  {m.url}")
    print(f"{len(mentions)} mentions from {sorted({m.site for m in mentions})} (topic: {topic.name})")


if __name__ == "__main__":
    import sys

    asyncio.run(_main(" ".join(sys.argv[1:]) or "learn javascript"))
