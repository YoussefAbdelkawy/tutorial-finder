"""Who wrote a book, when, what it is about, and what readers think of it.

A book result starts as a bare title from a link ("The Men's Hair Book"). This
fills in its card from Google Books, with Open Library (free, no key) as the
fallback. Google Books is free but its keyless quota is shared by everyone and
often used up, so the YouTube key is sent along: it is a Google Cloud key, and
works once the Books API is turned on for its project (free). Without it, or
when Google says no, Open Library answers alone.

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
OPEN_LIBRARY_COVER_URL = "https://covers.openlibrary.org/b/id/{id}-M.jpg"
OPEN_LIBRARY_WORK_URL = "https://openlibrary.org{key}.json"
TOTAL_TIMEOUT_S = 6.0  # runs alongside the comments step (8 s or more), so this costs no extra wait
CALL_TIMEOUT_S = 3.5
CACHE_TTL_S = 30 * 24 * 3600
MAX_BOOKS = 15
TITLE_MATCH = 0.6  # share of our title's words the found book's title must have more than
BLURB_SENTENCES = 2
BLURB_CHARS = 220
INFO_VERSION = 3  # bump to look every book up again (version 1 could take a same-named book's details)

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


# Shop and Goodreads titles carry extras that no catalogue has in the title itself.
_TITLE_EXTRAS = [
    re.compile(r"\s*(?:\.\.\.|…)\s*$"),  # a shop's cut-off title
    re.compile(r"\s*[(\[][^)\]]*[)\]]"),  # "(5 book series)", "[Paperback]", "(Lord of Mysteries, #1)"
    re.compile(r"\s+by\s+[^:]+$", re.I),  # "... by Cuttlefish That Loves Diving"
    re.compile(r"[\s:,\-–—]+$"),  # a dangling "Book1 -"
]
# Words that say which volume, not which book: left out when comparing titles.
_VOLUME_WORDS = re.compile(r"^(?:vol|volume|book\d+|part|edition|ed|\d+(?:st|nd|rd|th)?|[ivx]+)$", re.I)


def clean_title(title: str) -> str:
    """The title as a catalogue would have it: "Lord of Mysteries (5 book series)" -> "Lord of Mysteries"."""
    for extra in _TITLE_EXTRAS:
        title = extra.sub("", title)
    return title.strip() or title


def search_title(title: str) -> str:
    """What to ask a catalogue for: the main title without volume words, since catalogue search wants
    every word to match: "Lord of Mysteries, Vol. 1: The Clown" -> "Lord of Mysteries"."""
    main = clean_title(title).split(":")[0]
    main = re.split(r",?\s+(?:vol\.?|volume|book\s*\d+|part)\b", main, maxsplit=1, flags=re.I)[0]
    words = [w for w in re.findall(r"[^\s,]+", main) if not _VOLUME_WORDS.match(w.strip(".").lower())]
    return " ".join(words) or clean_title(title)


def _same_title(ours: str, theirs: str) -> bool:
    """Most of our title's words, subtitle included, are in theirs: "The Men's Hair Book: A Male's Guide To
    Hair Care" is not the 1974 "The Men's Hair Book", though the main titles match."""
    wanted = {w for w in query_words(clean_title(ours)) if not _VOLUME_WORDS.match(w.strip("."))}
    return bool(wanted) and len(wanted & query_words(theirs)) > TITLE_MATCH * len(wanted)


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
    def __init__(self, session: Session | None, client: httpx.AsyncClient, google_key: str = ""):
        self.session = session
        self.client = client
        self.google_key = google_key

    async def _get(self, source: str, url: str, params: dict, key: str = "") -> dict:
        async def call() -> dict:  # the key is sent but never part of the cache entry
            # The key goes in a header, never the URL: URLs end up in logs and in error messages.
            response = await self.client.get(url, params=params, headers={"X-Goog-Api-Key": key} if key else None,
                                             timeout=CALL_TIMEOUT_S)
            if response.is_error:  # status only: the request line could still carry details we don't want logged
                raise httpx.HTTPStatusError(f"{source}: HTTP {response.status_code}",
                                            request=response.request, response=response)
            return response.json()

        if self.session is None:
            return await call()
        return await cached_fetch(self.session, source, {"url": url, **params}, call, ttl_seconds=CACHE_TTL_S)

    async def look_up(self, item_id: str, title: str) -> dict | None:
        """What we can find about one book, or None."""
        isbn = _ASIN_ISBN.match(item_id)
        query = f"isbn:{isbn.group(1)}" if isbn else f'intitle:"{search_title(title)}"'
        found = None
        try:
            data = await self._get("googlebooks", GOOGLE_BOOKS_URL,
                                   {"q": query, "maxResults": 3, "printType": "books"}, self.google_key)
            for item in data.get("items") or []:
                v = item.get("volumeInfo") or {}
                if isbn or _same_title(title, " ".join(filter(None, [v.get("title"), v.get("subtitle")]))):
                    found = _google_info(item)
                    break
        except (httpx.HTTPError, ValueError) as error:
            log.info("book info: Google Books skipped for %s: %r", item_id, error)
        if found is None or not found["authors"] or found["rating"] is None:
            ol = await self._open_library(item_id, title, isbn.group(1) if isbn else None)
            if ol and found:  # keep Google's blurb, take what it lacked from Open Library
                found.update({k: v for k, v in ol.items() if v and not found.get(k)})
                if found["rating"] is None and ol.get("rating") is not None:
                    found.update(rating=ol["rating"], ratings=ol["ratings"], rated_on="Open Library")
            found = found or ol
        if found:
            found["verdict"] = verdict(found.get("rating"), found.get("ratings"))
        return found

    async def _open_library(self, item_id: str, title: str, isbn: str | None = None) -> dict | None:
        work = _OL_WORK.match(item_id)
        q = f"key:{work.group(1)}" if work else f"isbn:{isbn}" if isbn else search_title(title)
        params = {"q": q, "limit": 3,
                  "fields": "key,title,subtitle,author_name,first_publish_year,number_of_pages_median,"
                            "ratings_average,ratings_count,subject,already_read_count,want_to_read_count,cover_i"}
        try:
            data = await self._get("openlibrary_book", OPEN_LIBRARY_URL, params)
        except (httpx.HTTPError, ValueError) as error:
            log.info("book info: Open Library skipped for %s: %r", item_id, error)
            return None
        for doc in data.get("docs") or []:
            if not (work or isbn) and not _same_title(title, f"{doc.get('title') or ''} {doc.get('subtitle') or ''}"):
                continue
            about = []
            work_key = work.group(1) if work else doc.get("key")
            if work_key:  # the work page has the description, whichever shop the book came from
                try:
                    data = await self._get("openlibrary_work", OPEN_LIBRARY_WORK_URL.format(key=work_key), {})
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
                "cover": OPEN_LIBRARY_COVER_URL.format(id=doc["cover_i"]) if doc.get("cover_i") else None,
                "rated_on": "Open Library",
                # how many Open Library readers marked it read / want to read: a signal when ratings are few
                "readers": doc.get("already_read_count") or 0,
                "want": doc.get("want_to_read_count") or 0,
            }
        return None


def apply_info(row: Video, info: dict) -> None:
    ours = row.info is not None  # these fields came from an older lookup: replace them
    row.info = {**info, "v": INFO_VERSION}
    if info.get("authors") and (ours or not row.channel):
        row.channel = ", ".join(info["authors"][:2])
    if ours or not row.published_at:
        row.published_at = datetime(info["year"], 1, 1, tzinfo=UTC) if info.get("year") else row.published_at
    if info.get("about") and (ours or not row.summary):
        row.summary = [{"text": s, "at": None} for s in info["about"]]
    if info.get("cover") and not row.thumbnail_url:  # the shop's own picture is kept when there is one
        row.thumbnail_url = info["cover"]


async def add_book_info(session: Session | None, client: httpx.AsyncClient, rows: dict[str, Video],
                        google_key: str = "", order: list[str] | None = None) -> int:
    """Fill in author, year, blurb and reader rating on book rows that don't have them yet. Returns how many.
    order: the IDs to look at, best first (so the books that will be shown are looked up, not shop leftovers)."""
    candidates = [rows[i] for i in order if i in rows] if order is not None else list(rows.values())
    todo = [r for r in candidates if kind_of(r.video_id) == "book" and r.title
            and (r.info or {}).get("v") != INFO_VERSION][:MAX_BOOKS]
    if not todo:
        return 0
    finder = BookInfo(session, client, google_key)
    tasks = {asyncio.ensure_future(finder.look_up(r.video_id, r.title)): r for r in todo}
    done, pending = await asyncio.wait(tasks, timeout=TOTAL_TIMEOUT_S)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    filled = 0
    for task in done:
        if task.exception() is None and (info := task.result()):
            apply_info(tasks[task], info)
            filled += 1
    return filled
