"""Books that a page names without linking them: "Tartine Bread, by Chad Robertson".

People recommend books by name far more often than by link, above all in
forum answers and in lists that link shops through affiliate redirects. A
title followed by "by" and an author's name, in bold, italics, a heading, a
list item or quotes, is looked up in Open Library (free, no key); when Open
Library has a book with that title by that author, it becomes the same kind
of book resource as a linked one (book:openlibrary.org/works/OL...W).

Only clear shapes count: a title of 2+ words, an author of 2-4 capitalised
words, and Open Library's answer must share most of the title's words and
the author's last name. "Video by John Smith" or "Photo by ..." never count.
Lookups run in parallel within TOTAL_TIMEOUT_S, at most MAX_LOOKUPS per
search, each cached for a month.
"""

import asyncio
import html
import logging
import re
from dataclasses import dataclass

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch

log = logging.getLogger(__name__)

SEARCH_URL = "https://openlibrary.org/search.json"
MAX_LOOKUPS = 20
TOTAL_TIMEOUT_S = 2.0
CACHE_TTL_S = 30 * 24 * 3600
TITLE_MATCH = 0.6  # share of the named title's words Open Library's title must have

_AUTHOR = r"((?:[A-Z](?:\.|[\w'’-]+)\s+){1,3}[A-Z][\w'’-]+)"  # "Andrew Loomis", "J. R. R. Tolkien"
_NAMED_RE = re.compile(rf"^\W*[\"“”']?([^\"“”\n]{{3,100}}?)[\"“”']?\s*[,–—-]?\s+by\s+{_AUTHOR}\b")
_EMPHASIS_RE = re.compile(r"<(b|strong|em|i|h[2-5]|li|cite)\b[^>]*>(.*?)</\1\s*>", re.IGNORECASE | re.S)
_MARKDOWN_RE = re.compile(r"(?:\*\*|__|\*|_)([^*_\n]{3,160}?)(?:\*\*|__|\*|_)|^\s*(?:[-*•]|\d+[.)])\s+(.+)$", re.M)
_QUOTED_RE = re.compile(r"[\"“]([^\"”\n]{3,100})[\"”]\s*,?\s+by\s+" + _AUTHOR)
_NOT_A_BOOK = re.compile(r"\b(video|photo|photos|image|post|posted|written|picture|channel|episode|podcast|song|"
                         r"artwork|thumbnail|edited|produced|hosted|presented)\b", re.IGNORECASE)


@dataclass(frozen=True)
class NamedBook:
    title: str
    author: str


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()


def named_books(text: str | None) -> list[NamedBook]:
    """Title + author pairs named in emphasis, list items or quotes."""
    if not text:
        return []
    candidates = [_clean(m.group(2)) for m in _EMPHASIS_RE.finditer(text)]
    candidates += [_clean(a or b) for a, b in _MARKDOWN_RE.findall(text)]
    found: dict[tuple[str, str], NamedBook] = {}
    for candidate in candidates:
        match = _NAMED_RE.match(candidate)
        if match:
            _add(found, match.group(1), match.group(2))
    for match in _QUOTED_RE.finditer(_clean(text)):
        _add(found, match.group(1), match.group(2))
    return list(found.values())


def _add(found: dict, title: str, author: str) -> None:
    title, author = title.strip(" :,.-–—*_\"“”'"), author.strip()
    if len(title.split()) < 2 or _NOT_A_BOOK.search(title) or len(title) > 100:
        return
    found.setdefault((title.lower(), author.lower()), NamedBook(title, author))


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower())) - {"the", "a", "an", "of", "and", "to", "for", "in", "on"}


async def look_up(session: Session | None, client: httpx.AsyncClient, books: list[NamedBook]) -> dict[NamedBook, tuple[str, str]]:
    """NamedBook -> (resource id, title) for those Open Library knows. Never raises."""
    books = list(dict.fromkeys(books))[:MAX_LOOKUPS]
    if not books:
        return {}

    async def one(book: NamedBook) -> dict:
        params = {"title": book.title, "author": book.author, "limit": 1, "fields": "key,title,author_name"}

        async def call() -> dict:
            response = await client.get(SEARCH_URL, params=params, timeout=TOTAL_TIMEOUT_S)
            response.raise_for_status()
            docs = response.json().get("docs") or []
            return {"doc": docs[0] if docs else None}

        return await (cached_fetch(session, "openlibrary", params, call, ttl_seconds=CACHE_TTL_S)
                      if session else call())

    tasks = {asyncio.ensure_future(one(b)): b for b in books}
    done, pending = await asyncio.wait(tasks, timeout=TOTAL_TIMEOUT_S)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    out = {}
    for task in done:
        if task.exception() is not None:
            continue
        book, doc = tasks[task], task.result().get("doc")
        if not doc or not str(doc.get("key", "")).startswith("/works/"):
            continue
        named = _words(book.title)
        same_title = named and len(named & _words(doc.get("title", ""))) >= TITLE_MATCH * len(named)
        last_name = book.author.split()[-1].lower()
        same_author = any(last_name in a.lower() for a in doc.get("author_name") or [])
        if same_title and same_author:
            out[book] = (f"book:openlibrary.org{doc['key']}", doc.get("title") or book.title)
    log.info("named books: %d of %d found in Open Library", len(out), len(books))
    return out


ISBN_URL = "https://openlibrary.org/isbn/{isbn}.json"
_ISBN_ASIN = re.compile(r"^book:amazon\.[a-z.]+/dp/(\d{9}[\dX])$")


async def isbn_titles(session: Session | None, client: httpx.AsyncClient, item_ids: list[str]) -> dict[str, str]:
    """Titles for Amazon book links that came with no words (a cover picture as the link).

    A paper book's Amazon number (ASIN) is its ISBN-10, which Open Library knows. Never raises.
    """
    wanted = {i: m.group(1) for i in dict.fromkeys(item_ids) if (m := _ISBN_ASIN.match(i))}
    wanted = dict(list(wanted.items())[:MAX_LOOKUPS])
    if not wanted:
        return {}

    async def one(isbn: str) -> dict:
        params = {"isbn": isbn}

        async def call() -> dict:
            response = await client.get(ISBN_URL.format(isbn=isbn), timeout=TOTAL_TIMEOUT_S, follow_redirects=True)
            if response.status_code == 404:
                return {"title": None}  # remembered: Open Library doesn't know it
            response.raise_for_status()
            return {"title": response.json().get("title")}

        return await (cached_fetch(session, "openlibrary_isbn", params, call, ttl_seconds=CACHE_TTL_S)
                      if session else call())

    tasks = {asyncio.ensure_future(one(isbn)): item_id for item_id, isbn in wanted.items()}
    done, pending = await asyncio.wait(tasks, timeout=TOTAL_TIMEOUT_S)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    out = {}
    for task in done:
        if task.exception() is None and (title := task.result().get("title")):
            out[tasks[task]] = html.unescape(str(title)).strip()
    return out
