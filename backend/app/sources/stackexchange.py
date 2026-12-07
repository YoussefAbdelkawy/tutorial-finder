"""Stack Exchange (Stack Overflow, Math, Cooking, Music...) through API v2.3.

Docs: https://api.stackexchange.com/docs
Sites come from the topic map, plus the sites whose name matches the query
(see match_sites: "gardening tips" finds Gardening & Landscaping even though no
topic lists it). The list of every site is fetched once and cached for a day.
For each site (up to MAX_SITES), we:
  1. search questions that match the query, best-voted first, with their bodies;
  2. fetch the answers to those questions, with their bodies.
Every YouTube link in a question or answer becomes one RawMention. Votes and the
author's reputation are kept, because they tell us how much to trust the link.

A key (STACKEXCHANGE_KEY) is optional: without one the daily quota is 300
requests per IP, with one it's 10,000. When a site fails or the quota runs out
(error 502, throttle_violation), that site is skipped and the others still return.
"""

import asyncio
import logging
import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch
from app.sources.base import RawMention, Source, Tier
from app.sources.text import html_to_text, query_words
from app.topics import Topic
from app.resources import find_links
from app.youtube_links import watch_url

log = logging.getLogger(__name__)

API = "https://api.stackexchange.com/2.3"
MAX_SITES = 3
QUESTIONS_PER_SITE = 30
SNIPPET_CHARS = 500
MATCHED_SITES = 2  # sites picked from the query itself, on top of the topic's
SITES_TTL_S = 24 * 3600


def _stem(word: str) -> str:
    """Enough stemming to match 'bicycle' with 'Bicycles' and 'gardens' with 'Gardening'."""
    for end in ("ing", "s"):
        if word.endswith(end) and len(word) - len(end) >= 4:
            word = word[: -len(end)]
            break
    return word[:-1] if word.endswith("e") and len(word) > 4 else word


def match_sites(query: str, sites: list[dict], limit: int = MATCHED_SITES) -> list[str]:
    """Sites whose name shares a subject word with the query, best match first.

    Only the name counts: audience lines are too generic ("professionals and
    enthusiasts") and matched almost everything.
    """
    words = {_stem(w) for w in query_words(query)}
    scored = []
    for site in sites:
        param = site.get("api_site_parameter") or ""
        # Meta sites are about the site itself; "pt.stackoverflow" and the like aren't in English.
        if site.get("site_type") != "main_site" or not param or "." in param:
            continue
        name_words = {_stem(w) for w in re.findall(r"[a-z0-9+#]+", html_to_text(site.get("name", "")).lower())}
        hits = len(words & name_words)
        if hits:
            scored.append((-hits, len(name_words), site["api_site_parameter"]))
    return [param for *_, param in sorted(scored)[:limit]]


class StackExchangeError(Exception):
    """The API returned an error object, e.g. throttle_violation (502)."""


class StackExchangeSource(Source):
    name = "stackexchange"
    tier = Tier.VOTED

    def __init__(self, client: httpx.AsyncClient, key: str | None = None, cache: Session | None = None):
        self.client = client
        self.key = key
        self.cache = cache

    async def search(self, query: str, topic: Topic) -> list[RawMention]:
        query = query.strip()
        if not query:
            return []
        try:
            matched = match_sites(query, await self._all_sites())
        except Exception as error:  # noqa: BLE001 - the topic's own sites still work without the list
            log.warning("stackexchange: couldn't load the site list: %r", error)
            matched = []
        # A site named after the query beats the topic's general ones (Bicycles before Stack Overflow).
        sites = list(dict.fromkeys([*matched, *topic.stackexchange_sites]))[:MAX_SITES]
        if not sites:
            return []

        results = await asyncio.gather(*(self._search_site(query, site) for site in sites), return_exceptions=True)
        mentions: list[RawMention] = []
        for site, result in zip(sites, results):
            if isinstance(result, Exception):
                log.warning("stackexchange: skipped %s: %s", site, result)
                continue
            mentions.extend(result)
        log.info("stackexchange: %d mentions for %r on %s", len(mentions), query, sites)
        return mentions

    async def _search_site(self, query: str, site: str) -> list[RawMention]:
        questions = await self._get(
            "/search/advanced",
            {"q": query, "site": site, "sort": "votes", "order": "desc",
             "pagesize": QUESTIONS_PER_SITE, "filter": "withbody"},
        )
        if not questions:
            return []
        by_id = {q["question_id"]: q for q in questions}

        ids = ";".join(str(i) for i in by_id)
        answers = await self._get(
            f"/questions/{ids}/answers",
            {"site": site, "sort": "votes", "order": "desc", "pagesize": 100, "filter": "withbody"},
        )

        mentions = []
        for q in questions:
            mentions += self._mentions(site, q, q, q["link"])
        for a in answers:
            question = by_id.get(a["question_id"])
            if question:
                mentions += self._mentions(site, a, question, _answer_url(question["link"], a["answer_id"]))
        return mentions

    async def _all_sites(self) -> list[dict]:
        """Every Stack Exchange site (about 180), cached for a day: one request a day at most."""
        return await self._get("/sites", {"pagesize": 500, "filter": "default"}, ttl_seconds=SITES_TTL_S)

    async def _get(self, path: str, params: dict, ttl_seconds: int | None = None) -> list[dict]:
        if self.key:
            params = {**params, "key": self.key}

        async def call() -> dict:
            response = await self.client.get(API + path, params=params, timeout=15)
            data = response.json()
            # Errors come back as JSON with error_id, sometimes with HTTP 400, sometimes 200.
            if "error_id" in data:
                raise StackExchangeError(f"{data['error_id']} {data.get('error_name')}: {data.get('error_message')}")
            response.raise_for_status()
            return data

        # The key isn't part of the cache key, so adding a key later still hits the cache.
        cache_params = {k: v for k, v in params.items() if k != "key"} | {"path": path}
        data = await (cached_fetch(self.cache, self.name, cache_params, call, ttl_seconds=ttl_seconds) if self.cache else call())
        if data.get("quota_remaining") is not None and data["quota_remaining"] < 20:
            log.warning("stackexchange: only %s requests left today", data["quota_remaining"])
        return data.get("items", [])

    def _mentions(self, site: str, post: dict, question: dict, url: str) -> list[RawMention]:
        links = find_links(post.get("body"))
        if not links:
            return []
        owner = post.get("owner") or {}
        snippet = f"[{html_to_text(question.get('title'))}] {html_to_text(post.get('body'))}"
        posted_at = datetime.fromtimestamp(post["creation_date"], UTC) if post.get("creation_date") else None
        return [
            RawMention(
                video_id=link.item_id,
                source=self.name,
                site=urlsplit(question["link"]).netloc,
                tier=self.tier,
                url=url,
                text_snippet=snippet[:SNIPPET_CHARS],
                author=html_to_text(owner.get("display_name")) or None,
                author_reputation=owner.get("reputation"),
                upvotes=post.get("score"),
                posted_at=posted_at,
                start_s=link.start_s,
                title=link.title,
            )
            for link in links
        ]


def _answer_url(question_link: str, answer_id: int) -> str:
    """https://stackoverflow.com/questions/1/title -> https://stackoverflow.com/a/42"""
    parts = urlsplit(question_link)
    return f"{parts.scheme}://{parts.netloc}/a/{answer_id}"


async def _main(query: str) -> None:
    """Live check: python -m app.sources.stackexchange "how to undo a git commit" """
    from app.config import get_settings
    from app.topics import load_topics

    topic = load_topics().detect(query)
    async with httpx.AsyncClient() as client:
        source = StackExchangeSource(client, key=get_settings().stackexchange_key)
        mentions = await source.search(query, topic)
    for m in mentions:
        print(f"{watch_url(m.video_id)}  {m.upvotes:>5}  {m.site:<28} {m.url}")
    print(f"{len(mentions)} mentions from {sorted({m.site for m in mentions})} (topic: {topic.name})")


if __name__ == "__main__":
    import sys

    asyncio.run(_main(" ".join(sys.argv[1:]) or "how to undo a git commit"))
