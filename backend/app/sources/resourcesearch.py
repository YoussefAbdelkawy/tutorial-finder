"""Books and courses on the query's subject, looked for directly, for any topic.

Recommendation pages only name books and courses for some topics, so for many
searches ("how to make sand art") the Books and Courses tabs stayed at 0 even
though shops and libraries have plenty. This source asks for them by name,
every search, whatever the topic:

  1. Open Library's search (free, no key) for the subject: books whose title
     shares most of the subject's words.
  2. One web search limited to book shops ("<subject> book" on Amazon,
     Goodreads, Barnes & Noble, Bookshop).
  3. One web search limited to course sites ("<subject> online course" on
     Udemy, Coursera, Skillshare, Domestika, edX, Class Central, ...).

Like videos a search engine matches, these are candidates (Tier.SEARCH): they
count for relevance but add no trust, so a book people recommend still ranks
above one nobody mentioned, and the card says nobody has recommended it yet.
"""

import asyncio
import logging
import re

from app.cache import cached_fetch
from app.resources import classify
from app.sources.base import RawMention, Tier
from app.sources.text import query_words
from app.sources.websearch import WebSearchSource, _page_title
from app.topics import Topic

log = logging.getLogger(__name__)

OPEN_LIBRARY_URL = "https://openlibrary.org/search.json"
OPEN_LIBRARY_TIMEOUT_S = 3.0
MAX_BOOKS = 6
MAX_SHOP_RESULTS = 8
TITLE_MATCH = 0.6  # share of the subject's words a book title must have
SNIPPET_CHARS = 500
CACHE_TTL_S = 7 * 24 * 3600
BOOK_SHOPS = ("amazon.com", "goodreads.com", "barnesandnoble.com", "bookshop.org")
COURSE_SITES = ("udemy.com", "coursera.org", "skillshare.com", "domestika.org", "edx.org", "classcentral.com",
                "masterclass.com", "khanacademy.org", "futurelearn.com")


def subject_of(query: str) -> str:
    """"how to make sand art" -> "sand art"; "learn python for beginners" -> "python"."""
    words = [w for w in re.findall(r"[\w+#.']+", query.lower()) if w in query_words(query)]
    return " ".join(words) or query.strip()


def shop_title(title: str | None) -> str | None:
    """A shop page's title without the shop: "Sand Art For Beginners: Jordan, Barry: 9798...: Amazon.com: Books"."""
    title = re.sub(r"^Amazon\.[a-z.]+\s*:\s*", "", title or "", flags=re.I)  # "Amazon.com: X eBook : ..."
    title = re.split(r"\s+(?:eBook|Kindle Edition|Paperback|Hardcover)\b", title, maxsplit=1, flags=re.I)[0]
    title = re.split(r"\s*[:|-]\s*Amazon\.[a-z.]+\b", title, maxsplit=1, flags=re.I)[0]
    title = re.sub(r"(?:\s*:\s*(?:[\w.'-]+, [\w. '-]+|\d{9,13}[\dX]?))+$", "", title)  # ": Jordan, Barry: 979..."
    title = re.sub(r"\s+by [^|]{2,60}\|\s*Goodreads$", "", title, flags=re.I)
    return _page_title(title)


class ResourceSearchSource(WebSearchSource):
    name = "resourcesearch"
    tier = Tier.SEARCH

    def is_configured(self, settings) -> bool:
        return True  # Open Library needs no key; the shop searches run only with a web search key

    async def search(self, query: str, topic: Topic) -> list[RawMention]:
        subject = subject_of(query)
        if not subject:
            return []
        jobs = [self._open_library(subject)]
        if self.provider is not None:
            jobs += [self._shops(f"{subject} book", BOOK_SHOPS), self._shops(f"{subject} online course", COURSE_SITES)]
        batches = await asyncio.gather(*jobs, return_exceptions=True)
        mentions, seen = [], set()
        for batch in batches:
            if isinstance(batch, BaseException):
                log.warning("resourcesearch: one part skipped: %r", batch)
                continue
            for m in batch:
                if m.video_id not in seen:
                    seen.add(m.video_id)
                    mentions.append(m)
        log.info("resourcesearch: %d books and courses for %r", len(mentions), subject)
        return mentions

    async def _open_library(self, subject: str) -> list[RawMention]:
        params = {"q": subject, "limit": 20, "fields": "key,title,subtitle,author_name,first_publish_year"}

        async def call() -> dict:
            response = await self.client.get(OPEN_LIBRARY_URL, params=params, timeout=OPEN_LIBRARY_TIMEOUT_S)
            response.raise_for_status()
            return {"docs": response.json().get("docs", [])}

        data = await (cached_fetch(self.cache, "openlibrary_search", params, call, ttl_seconds=CACHE_TTL_S)
                      if self.cache else call())
        wanted = query_words(subject)
        out = []
        for doc in data["docs"]:
            title = " ".join(filter(None, [doc.get("title"), doc.get("subtitle")]))
            if not str(doc.get("key", "")).startswith("/works/") or not wanted:
                continue
            if len(wanted & query_words(title)) < TITLE_MATCH * len(wanted):
                continue
            authors = ", ".join((doc.get("author_name") or [])[:2])
            out.append(RawMention(
                video_id=f"book:openlibrary.org{doc['key']}", source=self.name, site="openlibrary.org",
                tier=Tier.SEARCH, url=f"https://openlibrary.org{doc['key']}",
                text_snippet=f"[{doc.get('title')}] {title}" + (f" by {authors}" if authors else "")
                             + (f" ({doc['first_publish_year']})" if doc.get("first_publish_year") else ""),
                title=doc.get("title"),
            ))
            if len(out) >= MAX_BOOKS:
                break
        return out

    async def _shops(self, q: str, sites: tuple[str, ...]) -> list[RawMention]:
        results = await self._search_web(q, max_results=MAX_SHOP_RESULTS, only=sites)
        out = []
        for r in results:
            found = classify(r["url"])
            if found is None or found.kind not in ("book", "course"):
                continue  # a search page, a category, an author page
            out.append(RawMention(
                video_id=found.id, source=self.name, site="web search", tier=Tier.SEARCH, url=r["url"],
                text_snippet=f"[{r['title']}] {r['snippet']}"[:SNIPPET_CHARS],
                title=shop_title(r["title"]) or found.title,
            ))
        return out
