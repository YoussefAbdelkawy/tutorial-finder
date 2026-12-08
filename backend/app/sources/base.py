"""What every source looks like, and what it hands back.

A source (Hacker News, Stack Exchange, a forum...) takes a query and returns
RawMention objects: one per YouTube video, book, course, article or repo
someone linked (video_id holds a resource ID for those, see app/resources.py). The search
orchestrator (step 2.10) runs every configured source the same way, so adding
a source means writing one subclass and nothing else.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum

from app.config import Settings
from app.topics import Topic


class Tier(IntEnum):
    """How much we trust a kind of source. Higher weight counts more in ranking."""

    CURATED = 1  # hand-picked lists: subreddit wikis, awesome lists, .edu pages
    VOTED = 2  # community votes: Stack Exchange, Hacker News, Reddit, forums
    ARTICLE = 3  # articles and blog posts found through web search
    SEARCH = 4  # a video a search engine matched to the query: a candidate, not a recommendation
    VIEWER = 5  # someone who watched it, in its YouTube comments (app/comments.py): many count, one barely

    @property
    def weight(self) -> float:
        return {Tier.CURATED: 3.0, Tier.VOTED: 1.5, Tier.ARTICLE: 1.0, Tier.SEARCH: 0.0, Tier.VIEWER: 0.25}[self]

    @property
    def recommends(self) -> bool:
        """False for search matches: nobody vouched for the video, so it adds no trust, quote or count."""
        return self is not Tier.SEARCH


@dataclass
class RawMention:
    """One link to one video, as a source found it, before any scoring.

    It's saved to the `mentions` table later; this is the plain Python version.
    """

    video_id: str
    source: str  # which Source found it, e.g. "hackernews"
    site: str  # where it was posted, e.g. "news.ycombinator.com"
    tier: Tier
    url: str  # link to the post or comment, so users can read it
    text_snippet: str  # the words around the link (used later for relevance and quotes)
    author: str | None = None
    author_reputation: int | None = None
    upvotes: int | None = None
    posted_at: datetime | None = None
    start_s: int | None = None  # start time from the link, e.g. &t=90s
    title: str | None = None  # a book, course, article or repo: the words it was linked with (app/resources.py)
    owners: list[str] = field(default_factory=list)  # who the page says it belongs to (app/ownership.page_owners)


class Source(ABC):
    """Base class for every source."""

    name: str  # short id, also used as the cache key prefix
    tier: Tier
    required_settings: tuple[str, ...] = ()  # .env fields that must be set, e.g. ("tavily_api_key",)

    def is_configured(self, settings: Settings) -> bool:
        """False when a required key is missing, so the source is skipped instead of failing."""
        return all(getattr(settings, field, None) for field in self.required_settings)

    @abstractmethod
    async def search(self, query: str, topic: Topic) -> list[RawMention]:
        """Return every video mention found for this query. Return [] when nothing matches."""
