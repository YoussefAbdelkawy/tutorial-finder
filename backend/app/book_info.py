"""Who wrote a book, when, what it is about, and what readers think of it.

A book result starts as a bare title from a link ("The Men's Hair Book"). This
fills in its card from Google Books (free, no key), with Open Library (free,
no key) as the fallback:

  - author(s) and the year it came out,
  - a short description (the first sentences of the publisher's blurb), which
    also lets the level check read "for beginners" or "for professionals",
  - pages,
  - the average reader rating and how many people rated it, and a plain
    verdict from those two numbers (verdict()).

Looked up once per book and kept on its `videos` row (info), so a repeat
search makes no calls. Lookups run in parallel within TOTAL_TIMEOUT_S; a
book that doesn't answer in time keeps its bare card and is tried again
next search.
"""

import asyncio
import logging
import re
from datetime import UTC, datetime

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch
from app.models import Video
from app.resources import kind_of
from app.sources.text import query_words

log = logging.getLogger(__name__)

GOOGLE_BOOKS_URL = "https://www.googleapis.com/books/v1/volumes"
OPEN_LIBRARY_URL = "https://openlibrary.org/search.json"
OPEN_LIBRARY_WORK_URL = "https://openlibrary.org{key}.json"
TOTAL_TIMEOUT_S = 4.0
CALL_TIMEOUT_S = 3.5
CACHE_TTL_S = 30 * 24 * 3600
MAX_BOOKS = 15
TITLE_MATCH = 0.6  # share of our title's words the found book's title must have
BLURB_SENTENCES = 2
BLURB_CHARS = 220

_ASIN_ISBN = re.compile(r"^book:amazon\.com/dp/(\d{9}[\dX])$", re.I)
_OL_WORK = re.compile(r"^book:openlibrary\.org(/works/OL\w+W)$")


def verdict(rating: float | None, count: int | None) -> str:
    """A plain reading of the reader rating: how much to trust that the book helps."""
    count = count or 0
    if rating is None or count < 5:
        return "Too few ratings to judge"
    if rating >= 4.3 and count >= 20:
        return "Readers rate it highly"
    if rating >= 3.8:
        return "Readers mostly like it"
    if rating >= 3.3:
        return "Mixed reviews"
    return "Readers mostly didn't like it"


def blurb(description: str | None) -> list[str]:
    """The first sentences of a publisher's blurb, without HTML: what the card shows under the title."""
    text = re.sub(r"<[^>]+>", " ", description or "")
    text = re.sub(r"\s+", " ", text).strip()
    out = []
    for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z\"“])", text):
        sentence = sentence.strip()
        if len(sentence) < 15:
            continue
        out.append(sentence if len(sentence) <= BLURB_CHARS else sentence[:BLURB_CHARS].rsplit(" ", 1)[0] + "…")
        if len(out) >= BLURB_SENTENCES:
            break
    return out


def _same_title(ours: str, theirs: str) -> bool:
    wanted = query_words(ours.split(":")[0])  # "X: A Guide To ..." -> X; subtitles differ between editions
    return bool(wanted) and len(wanted & query_words(theirs)) >= TITLE_MATCH * len(wanted)


def _google_info(item: dict) -> dict:
    v = item.get("volumeInfo") or {}
    year = re.match(r"\d{4}", v.get("publishedDate") or "")
    thumb = (v.get("imageLinks") or {}).get("thumbnail")
    return {
        "authors": (v.get("authors") or [])[:3],
        "year": int(year.group(0)) if year else None,
        "pages": v.get("pageCount") or None,
        "rating": v.get("averageRating"),
        "ratings": v.get("ratingsCount") or 0,
        "about": blurb(v.get("description")),
        "categories": (v.get("categories") or [])[:3],
        "cover": thumb.replace("http://", "https://") if thumb else None,
        "rated_on": "Google Books",
    }


class BookInfo:
    def __init__(self, session: Session | None, client: httpx.AsyncClient):
        self.session = session
        self.client = client

    async def _get(self, source: str, url: str, params: dict) -> dict:
        async def call() -> dict:
            response = await self.client.get(url, params=params, timeout=CALL_TIMEOUT_S)
            response.raise_for_status()
            return response.json()

        if self.session is None:
            return await call()
        return await cached_fetch(self.session, source, {"url": url, **params}, call, ttl_seconds=CACHE_TTL_S)

    async def look_up(self, item_id: str, title: str) -> dict | None:
        """What we can find about one book, or None."""
        isbn = _ASIN_ISBN.match(item_id)
        query = f"isbn:{isbn.group(1)}" if isbn else f'intitle:"{title.split(":")[0].strip()}"'
        found = None
        try:
            data = await self._get("googlebooks", GOOGLE_BOOKS_URL,
                                   {"q": query, "maxResults": 3, "printType": "books"})
            for item in data.get("items") or []:
                if isbn or _same_title(title, (item.get("volumeInfo") or {}).get("title") or ""):
                    found = _google_info(item)
                    break
        except (httpx.HTTPError, ValueError) as error:
            log.info("book info: Google Books skipped for %s: %r", item_id, error)
        if found is None or not found["authors"] or found["rating"] is None:
            ol = await self._open_library(item_id, title)
            if ol and found:  # keep Google's blurb, take what it lacked from Open Library
                found.update({k: v for k, v in ol.items() if v and not found.get(k)})
                if found["rating"] is None and ol.get("rating") is not None:
                    found.update(rating=ol["rating"], ratings=ol["ratings"], rated_on="Open Library")
            found = found or ol
        if found:
            found["verdict"] = verdict(found.get("rating"), found.get("ratings"))
        return found

    async def _open_library(self, item_id: str, title: str) -> dict | None:
        work = _OL_WORK.match(item_id)
        params = {"q": f"key:{work.group(1)}" if work else title.split(":")[0], "limit": 3,
                  "fields": "key,title,author_name,first_publish_year,number_of_pages_median,"
                            "ratings_average,ratings_count,subject"}
        try:
            data = await self._get("openlibrary_book", OPEN_LIBRARY_URL, params)
        except (httpx.HTTPError, ValueError) as error:
            log.info("book info: Open Library skipped for %s: %r", item_id, error)
            return None
        for doc in data.get("docs") or []:
            if not work and not _same_title(title, doc.get("title") or ""):
                continue
            about = []
            if work:
                try:
                    data = await self._get("openlibrary_work", OPEN_LIBRARY_WORK_URL.format(key=work.group(1)), {})
                    description = data.get("description")
                    about = blurb(description.get("value") if isinstance(description, dict) else description)
                except (httpx.HTTPError, ValueError):
                    pass
            rating = doc.get("ratings_average")
            return {
                "authors": (doc.get("author_name") or [])[:3],
                "year": doc.get("first_publish_year"),
                "pages": doc.get("number_of_pages_median"),
                "rating": round(rating, 1) if rating else None,
                "ratings": doc.get("ratings_count") or 0,
                "about": about,
                "categories": (doc.get("subject") or [])[:3],
                "cover": None,
                "rated_on": "Open Library",
            }
        return None


def _apply(row: Video, info: dict) -> None:
    row.info = info
    if info.get("authors") and not row.channel:
        row.channel = ", ".join(info["authors"][:2])
    if info.get("year") and not row.published_at:
        row.published_at = datetime(info["year"], 1, 1, tzinfo=UTC)
    if info.get("about") and not row.summary:
        row.summary = [{"text": s, "at": None} for s in info["about"]]
    if info.get("cover") and not row.thumbnail_url:
        row.thumbnail_url = info["cover"]


async def add_book_info(session: Session | None, client: httpx.AsyncClient, rows: dict[str, Video]) -> int:
    """Fill in author, year, blurb and reader rating on book rows that don't have them yet. Returns how many."""
    todo = [r for r in rows.values() if kind_of(r.video_id) == "book" and r.info is None and r.title][:MAX_BOOKS]
    if not todo:
        return 0
    finder = BookInfo(session, client)
    tasks = {asyncio.ensure_future(finder.look_up(r.video_id, r.title)): r for r in todo}
    done, pending = await asyncio.wait(tasks, timeout=TOTAL_TIMEOUT_S)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    filled = 0
    for task in done:
        if task.exception() is None and (info := task.result()):
            _apply(tasks[task], info)
            filled += 1
    return filled
