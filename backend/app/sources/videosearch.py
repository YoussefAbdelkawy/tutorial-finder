"""Videos a web search engine matches to the query (Tavily or Serper, youtube.com only).

Community sources only know the videos people linked, and for many topics (golf,
anime, chess apps...) few of those are about the exact question, so off-topic
videos filled the list. This source adds the videos that match the question
itself, as candidates: they count for relevance but add no trust (Tier.SEARCH),
so a video people recommend still ranks above an equally relevant one nobody
mentioned. One search call per query, cached for 24 hours like every API call.

Health and money searches make a second call with trusted channel names added
("... Mayo Clinic OR NHS"), so those channels are candidates that
app/quality.py can then prefer.
"""

import asyncio

import logging

from app.quality import authority_hint
from app.sources.base import RawMention, Tier
from app.sources.websearch import WebSearchSource
from app.topics import Topic
from app.youtube_links import extract_youtube_links

log = logging.getLogger(__name__)

MAX_VIDEOS = 15
SNIPPET_CHARS = 500


class VideoSearchSource(WebSearchSource):
    name = "videosearch"
    tier = Tier.SEARCH

    async def search(self, query: str, topic: Topic) -> list[RawMention]:
        query = query.strip()
        if not query or self.provider is None:
            return []
        phrasings = [query] + ([f"{query} {hint}"] if (hint := authority_hint(query)) else [])
        batches = await asyncio.gather(
            *(self._search_web(q, youtube_only=True, max_results=MAX_VIDEOS) for q in phrasings), return_exceptions=True
        )
        if isinstance(batches[0], BaseException):
            raise batches[0]  # the main search failed: let the orchestrator report why
        found = [r for batch in batches if not isinstance(batch, BaseException) for r in batch]
        mentions, seen = [], set()
        for r in found:
            links = extract_youtube_links(r["url"])
            if not links or links[0][0] in seen:
                continue
            video_id, start_s = links[0]
            seen.add(video_id)
            mentions.append(RawMention(
                video_id=video_id, source=self.name, site="web search", tier=Tier.SEARCH, url=r["url"],
                text_snippet=f"[{r['title']}] {r['snippet']}"[:SNIPPET_CHARS], start_s=start_s,
            ))
        log.info("videosearch (%s): %d videos for %r", self.provider, len(mentions), query)
        return mentions
