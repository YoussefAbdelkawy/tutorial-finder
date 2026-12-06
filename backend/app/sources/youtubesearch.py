"""YouTube's own search results, from the YouTube Data API (search.list).

The community sources find what people recommend; this source adds what YouTube
itself shows first for the query, so a popular video like "Super Easy HEALTHY
Oatmeal Cookies" (1.9M views) is in the running too. They are candidates only
(Tier.SEARCH): they count for relevance and popularity but add no trust.

It also costs no Tavily credits. Each call costs 100 of the key's 10,000 daily
YouTube quota units, so about 100 new searches a day; answers are cached for
24 hours like every API call. When the quota is used up the source returns
nothing instead of failing, so the search still works and is still cached.
"""

import logging

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch
from app.config import Settings
from app.sources.base import RawMention, Source, Tier
from app.topics import Topic
from app.youtube_links import watch_url
from app.youtube_meta import API, decode_text

log = logging.getLogger(__name__)

MAX_VIDEOS = 15
SNIPPET_CHARS = 500
QUOTA_ERRORS = ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded")


class YouTubeSearchSource(Source):
    name = "youtubesearch"
    tier = Tier.SEARCH
    required_settings = ("youtube_api_key",)

    def __init__(self, client: httpx.AsyncClient, settings: Settings, cache: Session | None = None):
        self.client = client
        self.settings = settings
        self.cache = cache  # a DB session; None means no caching (used in tests)

    async def search(self, query: str, topic: Topic) -> list[RawMention]:
        query = query.strip()
        if not query:
            return []
        try:
            data = await self._fetch(query)
        except httpx.HTTPStatusError as error:
            if error.response.status_code == 403 and any(e in error.response.text for e in QUOTA_ERRORS):
                log.warning("youtubesearch: daily YouTube quota used up, skipping")
                return []
            raise
        mentions = []
        for item in data.get("items", []):
            video_id = (item.get("id") or {}).get("videoId")
            if not video_id:
                continue
            snippet = item.get("snippet") or {}
            title = decode_text(snippet.get("title")) or ""
            description = decode_text(snippet.get("description")) or ""
            mentions.append(RawMention(
                video_id=video_id, source=self.name, site="youtube search", tier=Tier.SEARCH, url=watch_url(video_id),
                text_snippet=f"[{title}] {description}"[:SNIPPET_CHARS],
            ))
        log.info("youtubesearch: %d videos for %r", len(mentions), query)
        return mentions

    async def _fetch(self, query: str) -> dict:
        params = {"part": "snippet", "q": query, "type": "video", "maxResults": MAX_VIDEOS,
                  "relevanceLanguage": "en", "safeSearch": "moderate"}

        async def call() -> dict:
            response = await self.client.get(
                f"{API}/search", params=params, timeout=10,
                headers={"X-Goog-Api-Key": self.settings.youtube_api_key},  # a header, so the key stays out of logs
            )
            response.raise_for_status()
            return response.json()

        if self.cache is None:
            return await call()
        return await cached_fetch(self.cache, self.name, params, call)
