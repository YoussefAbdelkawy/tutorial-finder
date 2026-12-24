"""Books and courses on the query's subject, looked for directly, for any topic.

Recommendation pages only name books and courses for some topics, so for many
searches ("how to make sand art") the Books and Courses tabs stayed at 0 even
though shops and libraries have plenty. This source asks for them by name,
every search, whatever the topic:

  1. Open Library's search (free, no key) for the subject: books whose title
     shares most of the subject's words.
  2. One web search limited to book shops ("<subject> book" on Amazon,
     Goodreads, Barnes & Noble, Bookshop).
  3. One plain web search for "<subject> online course", keeping each page that
     is one course on any site, and at the same time one search on each big
     course site (Udemy, Skillshare, Coursera, Domestika, edX, LinkedIn Learning).
  4. Web searches for the query as typed and for "<subject> guide for beginners":
     their guides and posts are article candidates. Forums, social sites,
     YouTube, shops and home pages are left out.

A long subject finds little on its own ("male hair dresser"), so when a step
finds fewer than ENOUGH it tries again with the last two words ("hair
dresser"), which name the thing itself. A title spelling the words as one
("Hairdresser") counts as naming them.

Like videos a search engine matches, these are candidates (Tier.SEARCH): they
count for relevance but add no trust, so a book people recommend still ranks
above one nobody mentioned, and the card says nobody has recommended it yet.
"""

import asyncio
import logging
import os
import re

import httpx

from app.cache import cached_fetch
from app.resources import classify, page_as_article, page_as_course
from app.sources.base import RawMention, Tier
from app.sources.text import core_words, query_words
from app.sources.websearch import (NO_DOWNLOAD_HOSTS, SKIP_HOSTS, SOCIAL_HOSTS, VOTED_HOSTS, WebSearchSource,
                                   _host, _matches, _page_title)
from app.topics import Topic

log = logging.getLogger(__name__)

OPEN_LIBRARY_URL = "https://openlibrary.org/search.json"
GOOGLE_BOOKS_URL = "https://www.googleapis.com/books/v1/volumes"
OPEN_LIBRARY_TIMEOUT_S = 3.0
MAX_BOOKS = 6
MAX_SHOP_RESULTS = 8
SERPER_PAGE = 10  # a search anywhere keeps the whole page: fewer of its results are courses
NOT_ARTICLES = SKIP_HOSTS + VOTED_HOSTS + SOCIAL_HOSTS + NO_DOWNLOAD_HOSTS
TITLE_MATCH = 0.6  # share of the subject's words a book title must have
ENOUGH = 3  # fewer than this from one step: try again with the shorter subject
SNIPPET_CHARS = 500
CACHE_TTL_S = 7 * 24 * 3600
BOOK_SHOPS = ("amazon.com", "goodreads.com", "barnesandnoble.com", "bookshop.org")
# Course sites searched one by one, all at once, besides the open web. "site:a OR site:b" comes back
# empty for most topics, so each has its own search.
COURSE_SITES_EACH = ("udemy.com", "skillshare.com", "coursera.org", "domestika.org", "edx.org", "linkedin.com")
COURSE_SITES = ("udemy.com", "coursera.org", "skillshare.com", "domestika.org", "edx.org", "classcentral.com",
                "masterclass.com", "futurelearn.com", "khanacademy.org")


def subject_of(query: str) -> str:
    """"how to make sand art" -> "sand art"; "learn python for beginners" -> "python"."""
    words = [w for w in re.findall(r"[\w+#.']+", query.lower()) if w in query_words(query)]
    return " ".join(words) or query.strip()


# Blank books sold under a subject's name: "Hair Dresser's Notebook", "Hair Dresser Gift Idea Lined Journal".
_BLANK_BOOK = re.compile(r"\b(note ?books?|journals?|colou?ring|log ?books?|planners?|diary|diaries|sketch ?books?|"
                         r"composition book|appointment book|calendars?|gift ideas?|lined|blank|puzzles?|word search|stickers?)\b", re.I)


# Seasonal activity books: "How to Draw Pixel Art Christmas", "... Halloween", "... Birthday".
_ACTIVITY_BOOK = re.compile(r"\b(christmas|halloween|birthday|valentine'?s?|easter|thanksgiving|holiday)\b", re.I)


def is_blank_book(title: str | None, query: str = "") -> bool:
    """A notebook, journal, coloring book, gift or seasonal activity book, not a book to learn from (unless asked for)."""
    found = _BLANK_BOOK.search(title or "") or _ACTIVITY_BOOK.search(title or "")
    return bool(found) and found.group(0).lower() not in query.lower()


# A story or a life, not a book to learn from: "Who was Claude Monet?" (Juvenile, Biography) for "how to use
# claude", "Lava Cake and Lies" (a cozy mystery) for "how to make a molten cake". Kept when the query asks for one.
_NOT_A_GUIDE = re.compile(r"(?<![-\w])(?<!non )(fiction|(?:a|the) novel|novels|biograph(?:y|ies)|autobiograph(?:y|ies)|memoirs?|juvenile|"
                          r"children's|picture books?|(?:cozy|murder) myster(?:y|ies)|mystery (?:book|series|novel)s?|romance|thrillers?|"
                          r"criticism and interpretation|poetry|comics?|graphic novels?)\b", re.I)


# In a shop's snippet only plain statements count: the snippets of Goodreads' pages carry its menu
# ("Fiction, Nonfiction, Romance..."), so a bare genre word there says nothing about the book.
_A_STORY = re.compile(r"\b(?:a|an) (?:\w+ ){0,2}(?:novel|mystery|romance|thriller|memoir|biography|picture book)\b|"
                      r"\b(?:cozy|murder) myster(?:y|ies)\b", re.I)


def is_a_story(title: str | None, snippet: str | None, query: str = "") -> bool:
    """A shop result for a novel or a biography: said in its title, or plainly in its snippet."""
    if is_not_a_guide(title, query):
        return True
    found = _A_STORY.search(snippet or "")
    return bool(found) and not any(w in query.lower() for w in re.findall(r"[a-z]+", found.group(0).lower())[-1:])


def is_not_a_guide(text: str | None, query: str = "") -> bool:
    """A novel, biography or children's book: about the subject's word, not a way to learn it."""
    found = _NOT_A_GUIDE.search(text or "")
    return bool(found) and found.group(0).lower() not in query.lower()


def rating_note(result: dict) -> str:
    """The shop's reader rating that the search engine shows next to the result: " [rated 4.4 from 120 ratings]"."""
    rating, count = result.get("rating"), result.get("ratingCount")
    if not isinstance(rating, (int, float)) or not isinstance(count, int) or count <= 0:
        return ""
    return f" [rated {rating:g} from {count} ratings]"


def subject_variants(query: str) -> list[str]:
    """The subject, then its core without words of building ("build rag app" -> "rag"), then its last two words
    when it is longer: "male hair dresser" -> ["male hair dresser", "hair dresser"]."""
    subject = subject_of(query)
    words = subject.split()
    core = " ".join(w for w in words if w in core_words(subject))
    variants = [subject, core] + ([" ".join(words[-2:])] if len(words) > 2 else [])
    return list(dict.fromkeys(v for v in variants if v))


def same_word(a: str, b: str) -> bool:
    """The same word in another form: "animate" and "animation", "paint" and "painting"."""
    if a == b:
        return True
    common = len(os.path.commonprefix([a, b]))
    return common >= max(4, min(len(a), len(b)) - 3)


def names_subject(title: str, subject: str) -> bool:
    """True when the title has most of the subject's words, or all of them run together ("Hairdresser")."""
    wanted = core_words(subject)  # "build rag app": a RAG course names RAG, not building an app
    if not wanted:
        return False
    have = query_words(title)
    if sum(any(same_word(w, h) for h in have) for w in wanted) >= TITLE_MATCH * len(wanted):
        return True
    joined = "".join(w for w in re.findall(r"[a-z0-9+#]+", subject.lower()) if w in wanted)
    return len(wanted) > 1 and joined in re.sub(r"[^a-z0-9+#]", "", title.lower())


def shop_title(title: str | None) -> str | None:
    """A shop page's title without the shop: "Sand Art For Beginners: Jordan, Barry: 9798...: Amazon.com: Books"."""
    title = re.sub(r"^Amazon\.[a-z.]+\s*:\s*", "", title or "", flags=re.I)
    title = re.sub(r"^Get a copy of\s+", "", title, flags=re.I)  # Goodreads' "get a copy" page
    title = re.sub(r"\s+a book by [^|]{2,60}$", "", title, flags=re.I)  # bookshop.org: "X a book by Mhdi Ali"  # "Amazon.com: X eBook : ..."
    title = re.split(r"\s+(?:eBook|Kindle Edition|Paperback|Hardcover)\b", title, maxsplit=1, flags=re.I)[0]
    title = re.split(r"\s*[:|-]\s*Amazon\.[a-z.]+\b", title, maxsplit=1, flags=re.I)[0]
    title = re.sub(r"(?:\s*:\s*(?:[\w.'-]+, [\w. '-]+|\d{9,13}[\dX]?))+$", "", title)  # ": Jordan, Barry: 979..."
    title = re.sub(r"\s+by [^|]{2,60}\|\s*Goodreads$", "", title, flags=re.I)
    return _page_title(title)


def _readers(doc: dict) -> tuple[int, int]:
    """How widely read an Open Library book is: people who logged it, rated it, and how many editions."""
    return (doc.get("readinglog_count") or 0) + 10 * (doc.get("ratings_count") or 0), doc.get("edition_count") or 0


class ResourceSearchSource(WebSearchSource):
    name = "resourcesearch"
    tier = Tier.SEARCH

    def is_configured(self, settings) -> bool:
        return True  # Open Library needs no key; the shop searches run only with a web search key

    async def search(self, query: str, topic: Topic) -> list[RawMention]:
        subjects = [v for v in subject_variants(query) if v]
        if not subjects:
            return []
        jobs = [self._until_enough(self._open_library, subjects)]
        if self.settings.google_books_key or self.settings.youtube_api_key:
            jobs.append(self._until_enough(self._google_books, subjects))
        if self.provider is not None:
            jobs += [self._until_enough(lambda s: self._shops(f"{s} book", BOOK_SHOPS), subjects),
                     self._courses(subjects),
                     self._articles(query)]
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
        log.info("resourcesearch: %d books, courses and articles for %r", len(mentions), subjects)
        return mentions

    @staticmethod
    async def _until_enough(step, subjects: list[str]) -> list[RawMention]:
        """Run one step for each subject in turn, stopping once ENOUGH are found. A failure ends the step."""
        found: dict[str, RawMention] = {}
        for subject in subjects:
            for m in await step(subject):
                found.setdefault(m.video_id, m)
            if len(found) >= ENOUGH:
                break
        return list(found.values())

    async def _open_library(self, subject: str) -> list[RawMention]:
        params = {"q": subject, "limit": 40, "fields": "key,title,subtitle,author_name,first_publish_year,subject,"
                                                     "readinglog_count,ratings_count,edition_count"}

        async def call() -> dict:
            response = await self.client.get(OPEN_LIBRARY_URL, params=params, timeout=OPEN_LIBRARY_TIMEOUT_S)
            response.raise_for_status()
            return {"docs": response.json().get("docs", [])}

        data = await (cached_fetch(self.cache, "openlibrary_search", params, call, ttl_seconds=CACHE_TTL_S)
                      if self.cache else call())
        out = []
        # The books most people read first: a library's best match for a word is often an obscure book
        # nobody rated, and a well-read book is both the safer pick and the one its card has numbers for.
        for doc in sorted(data["docs"], key=_readers, reverse=True):
            title = " ".join(filter(None, [doc.get("title"), doc.get("subtitle")]))
            if not str(doc.get("key", "")).startswith("/works/") or not names_subject(title, subject):
                continue
            if is_blank_book(title, subject):
                continue
            subjects = [str(x) for x in (doc.get("subject") or [])[:12]]
            if is_not_a_guide(" ".join([title, *subjects]), subject):
                continue
            authors = ", ".join((doc.get("author_name") or [])[:2])
            out.append(RawMention(
                video_id=f"book:openlibrary.org{doc['key']}", source=self.name, site="openlibrary.org",
                tier=Tier.SEARCH, url=f"https://openlibrary.org{doc['key']}",
                text_snippet=f"[{doc.get('title')}] {title}" + (f" by {authors}" if authors else "")
                             + (f" ({doc['first_publish_year']})" if doc.get("first_publish_year") else "")
                             + (f". About: {', '.join(subjects[:5])}" if subjects else ""),
                title=doc.get("title"),
            ))
            if len(out) >= MAX_BOOKS:
                break
        return out

    async def _google_books(self, subject: str) -> list[RawMention]:
        """Google Books' catalogue for the subject, most-rated first: the well-known books on it, with their ratings."""
        params = {"q": subject, "printType": "books", "orderBy": "relevance", "maxResults": 40}
        key = self.settings.google_books_key or self.settings.youtube_api_key

        async def call() -> dict:
            # The key goes in a header, never the URL, and is not part of the cache entry.
            response = await self.client.get(GOOGLE_BOOKS_URL, params=params, headers={"X-Goog-Api-Key": key},
                                             timeout=OPEN_LIBRARY_TIMEOUT_S)
            if response.is_error:
                raise httpx.HTTPStatusError(f"googlebooks: HTTP {response.status_code}",
                                            request=response.request, response=response)
            return {"items": response.json().get("items") or []}

        try:
            data = await (cached_fetch(self.cache, "googlebooks_search", params, call, ttl_seconds=CACHE_TTL_S)
                          if self.cache else call())
        except (httpx.HTTPError, ValueError) as error:
            log.info("resourcesearch: Google Books skipped: %s", error)
            return []
        out, titles = [], set()
        items = sorted(data["items"], key=lambda i: -((i.get("volumeInfo") or {}).get("ratingsCount") or 0))
        for item in items:
            v = item.get("volumeInfo") or {}
            title = " ".join(filter(None, [v.get("title"), v.get("subtitle")]))
            if not item.get("id") or not names_subject(title, subject) or is_blank_book(title, subject):
                continue
            categories = [str(c) for c in (v.get("categories") or [])]
            if is_not_a_guide(" ".join([title, *categories]), subject) or (v.get("title") or "").lower() in titles:
                continue
            titles.add((v.get("title") or "").lower())  # one card per book, not one per edition
            authors = ", ".join((v.get("authors") or [])[:2])
            year = (v.get("publishedDate") or "")[:4]
            rated = (f" [rated {v['averageRating']} from {v['ratingsCount']} ratings]"
                     if v.get("averageRating") and v.get("ratingsCount") else "")
            out.append(RawMention(
                video_id=f"book:books.google.com/books?id={item['id']}", source=self.name, site="books.google.com",
                tier=Tier.SEARCH, url=f"https://books.google.com/books?id={item['id']}",
                text_snippet=f"[{v.get('title')}] {title}" + (f" by {authors}" if authors else "")
                             + (f" ({year})" if year.isdigit() else "") + rated
                             + (f". About: {', '.join(categories[:3])}" if categories else "")
                             + (f". {v['description'][:SNIPPET_CHARS]}" if v.get("description") else ""),
                title=v.get("title"),
            ))
            if len(out) >= MAX_BOOKS:
                break
        return out

    async def _courses(self, subjects: list[str]) -> list[RawMention]:
        """The open web and each big course site at once, for the subject; shorter subjects only if that finds few.

        A course site's own search would list hundreds, but only a web search is free of logins and keys:
        one search per site ("site:a OR site:b" comes back empty), all in parallel, so it costs no time.
        """
        main = subjects[0]
        jobs = [self._shops(f"{main} online course", (), main)]
        jobs += [self._shops(f"{main} course", (site,), main) for site in COURSE_SITES_EACH]
        found: dict[str, RawMention] = {}
        for batch in await asyncio.gather(*jobs, return_exceptions=True):
            if isinstance(batch, BaseException):
                log.warning("resourcesearch: a course search failed: %r", batch)
                continue
            for m in batch:
                found.setdefault(m.video_id, m)
        if len(found) < ENOUGH and len(subjects) > 1:
            async def shorter(s: str) -> list[RawMention]:  # the open web and the biggest shop
                web, udemy = await asyncio.gather(self._shops(f"{s} online course", (), s),
                                                  self._shops(f"{s} course", ("udemy.com",), s))
                return web + udemy
            for m in await self._until_enough(shorter, subjects[1:]):
                found.setdefault(m.video_id, m)
        return list(found.values())

    async def _shops(self, q: str, sites: tuple[str, ...], subject: str = "") -> list[RawMention]:
        """sites=(): anywhere on the web, keeping course pages that name the subject (courses only)."""
        results = await self._search_web(q, max_results=MAX_SHOP_RESULTS if sites else SERPER_PAGE, only=sites or None)
        log.info("resourcesearch: %d results for %r: %s", len(results), q, [r["url"] for r in results][:10])
        out = []
        for r in results:
            if sites:
                found = classify(r["url"])
            elif _matches(_host(r["url"]), NOT_ARTICLES):
                continue
            else:
                found = page_as_course(r["url"])
                if found is not None and not names_subject(f"{r['title']} {found.title or ''}", subject):
                    log.info("resourcesearch: skipped %s (a course on something else)", r["url"])
                    continue
            if found is None or found.kind not in ("book", "course"):
                log.info("resourcesearch: skipped %s (not one book or course)", r["url"])
                continue  # a search page, a category, an author page
            if found.kind == "book" and (is_blank_book(r["title"], q) or is_a_story(r["title"], r["snippet"], q)):
                log.info("resourcesearch: skipped %s (not a book to learn from)", r["url"])
                continue
            out.append(RawMention(
                video_id=found.id, source=self.name, site="web search", tier=Tier.SEARCH, url=r["url"],
                text_snippet=(f"[{r['title']}] {r['snippet']}"[:SNIPPET_CHARS] + rating_note(r)),
                title=shop_title(r["title"]) or found.title,
            ))
        return out

    async def _articles(self, query: str) -> list[RawMention]:
        """Guides for the query as typed, and for "<subject> guide for beginners": two searches at once."""
        subject = subject_of(query)
        asks = [query.strip()] + ([f"{subject} guide for beginners"] if subject and subject != query.strip() else [])
        pages = await asyncio.gather(*(self._search_web(q, max_results=MAX_SHOP_RESULTS + 2) for q in asks),
                                     return_exceptions=True)
        results = [r for page in pages if not isinstance(page, BaseException) for r in page]
        out, seen = [], set()
        for r in results:
            if r["url"] in seen:
                continue
            seen.add(r["url"])
            if _matches(_host(r["url"]), NOT_ARTICLES):
                continue
            found = page_as_article(r["url"], loose=True)
            if found is None or found.kind != "article":
                continue
            out.append(RawMention(
                video_id=found.id, source=self.name, site="web search", tier=Tier.SEARCH, url=r["url"],
                text_snippet=f"[{r['title']}] {r['snippet']}"[:SNIPPET_CHARS],
                title=_page_title(r["title"]) or found.title,
            ))
        return out
