"""Web search (Tavily or Serper) for articles and forum posts that link videos.

Which service is used depends on .env: TAVILY_API_KEY first, else SERPER_API_KEY.
With neither key the source reports itself as not configured and is skipped.

Steps:
  1. Search the web for the query plus "youtube tutorial", leaving out youtube.com
     itself (we want pages that recommend videos, not the videos).
  2. Look for YouTube links in each result's snippet. A result that is itself a
     book, course or article page is a candidate of that kind.
  3. Download the top pages and look for links in their HTML. Reddit pages are not
     downloaded: their terms forbid scraping, so for Reddit we only use the snippet
     that the search service returns.
"""

import asyncio
import re
import logging
from dataclasses import replace
from urllib.parse import urlsplit

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch
from app.config import Settings
from app.sources.base import RawMention, Source, Tier
from app.sources.text import html_to_text, strip_scripts, trim_partial_tags
from app.topics import Topic
from app.ownership import page_owners
from app import shortlinks
from app.named_books import isbn_titles, look_up, named_books
from app.resources import classify, context_around, find_links, page_as_article
from app.youtube_links import watch_url

log = logging.getLogger(__name__)

TAVILY_URL = "https://api.tavily.com/search"
SERPER_URL = "https://google.serper.dev/search"
SERPER_NUM = 10  # the only page size Serper accepts here
# Tavily answers 432 (plan limit), 433 (pay-as-you-go limit) or 429 (rate limit) when we're out of credits.
TAVILY_OUT_OF_CREDITS = {429, 432, 433}
_tavily_out_of_credits = False  # once Tavily says so, use Serper (if there's a key) until the server restarts
MAX_RESULTS = 10
PAGES_TO_DOWNLOAD = 12

# Different phrasings find different pages: "best resources" finds roundup
# articles that list books, courses and videos together, "reddit" finds forum
# threads, and "youtube tutorial" finds pages that embed videos.
QUERY_VARIANTS = (
    "{q} youtube tutorial recommended",
    "best resources to learn {q} books courses videos",
    "{q} youtube reddit",
)
# When the topic names a subreddit, the reddit phrasing asks for it by name
# ("r/Breadit"), which finds the threads where that community recommends videos.
# Same number of searches, so it costs nothing extra.
SUBREDDIT_VARIANT = "{q} youtube reddit r/{sub}"


def query_variants(query: str, topic: Topic) -> list[str]:
    """The phrasings to search for, the reddit one aimed at the topic's main subreddit if it has one."""
    # "to learn python", not "to learn learn python"; "to learn to draw a horse", not "to learn how to draw..."
    subject = re.sub(r"^(?:learn|how to)\s+", "", query, flags=re.IGNORECASE)
    subject = ("to " + subject) if query.lower().startswith("how to ") else subject
    variants = [v.format(q=subject if "to learn {q}" in v else query) for v in QUERY_VARIANTS]
    if topic.subreddits:
        variants[-1] = SUBREDDIT_VARIANT.format(q=query, sub=topic.subreddits[0])
    return variants
MAX_PAGE_BYTES = 2_000_000
PAGE_TIMEOUT_S = 4  # a slow page is skipped so the whole search stays fast
PAGES_TOTAL_S = 3.0  # httpx's timeout is per read, so a page that trickles in also needs an overall limit
LAST_PAGES_S = 1.5  # pages found by the slowest phrasing still get this long
SNIPPET_CHARS = 500
USER_AGENT = "TutorialFinder/0.1 (student hackathon project)"

# Results on these sites are skipped: they are the videos themselves.
SKIP_HOSTS = ("youtube.com", "youtu.be")
# Never downloaded (terms of service). Their snippets are still used.
NO_DOWNLOAD_HOSTS = ("reddit.com",)
# Community sites where posts are voted on, so they count as "voted", not "article".
VOTED_HOSTS = ("reddit.com", "stackexchange.com", "stackoverflow.com", "news.ycombinator.com", "lobste.rs", "quora.com")


def _host(url: str) -> str:
    host = urlsplit(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _matches(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


# Social pages are mostly a brand sharing its own videos or a bookmark: the link
# makes the video a candidate, but doesn't count as a recommendation.
SOCIAL_HOSTS = ("facebook.com", "pinterest.com", "instagram.com", "tiktok.com", "x.com", "twitter.com", "linkedin.com")


def tier_for(url: str) -> Tier:
    """University pages count as curated, community sites as voted, social pages as search, the rest as articles."""
    host = _host(url)
    if _matches(host, SOCIAL_HOSTS):
        return Tier.SEARCH
    if host.endswith(".edu") or ".edu." in host or ".ac." in host:
        return Tier.CURATED
    if _matches(host, VOTED_HOSTS) or host.startswith("forum.") or host.startswith("discuss."):
        return Tier.VOTED
    return Tier.ARTICLE



def _page_title(title: str | None) -> str | None:
    """The search result's title, unless it is just the address ("https://www.udemy.com/course/...")."""
    title = (title or "").strip()
    if not title or re.match(r"(?:https?://|www\.)", title) or (" " not in title and "/" in title):
        return None
    # Page-title clutter: "Online Course: X from Pluralsight | Class Central" -> "X from Pluralsight"
    title = re.sub(r"^(?:online course|course|book|free course)\s*:\s*", "", title, flags=re.I)
    title = re.sub(r"\s+[|\u2013\u2014-]\s+[^|\u2013\u2014-]{2,40}$", "", title).strip(" \"'\u201c\u201d")
    return title or None

class WebSearchSource(Source):
    name = "websearch"
    tier = Tier.ARTICLE  # default; each mention gets its own tier from tier_for()

    def __init__(self, client: httpx.AsyncClient, settings: Settings, cache: Session | None = None):
        self.client = client
        self.settings = settings
        self.cache = cache

    @property
    def provider(self) -> str | None:
        if self.settings.tavily_api_key and not (_tavily_out_of_credits and self.settings.serper_api_key):
            return "tavily"
        if self.settings.serper_api_key:
            return "serper"
        return None

    def is_configured(self, settings: Settings) -> bool:
        return bool(settings.tavily_api_key or settings.serper_api_key)

    async def search(self, query: str, topic: Topic) -> list[RawMention]:
        query = query.strip()
        if not query or self.provider is None:
            return []

        # Each phrasing's pages start downloading as soon as that phrasing answers,
        # instead of waiting for the slowest phrasing first.
        variants = query_variants(query, topic)
        searches = [asyncio.ensure_future(self._search_web(v)) for v in variants]
        downloads: dict[asyncio.Future, str] = {}
        results, seen_urls, errors = [], set(), []
        loop = asyncio.get_running_loop()
        first_answer = None
        for finished in asyncio.as_completed(searches):
            try:
                batch = await finished
            except Exception as error:  # noqa: BLE001 - one phrasing failing shouldn't lose the others
                log.warning("websearch: one phrasing failed: %r", error)
                errors.append(error)
                continue
            first_answer = first_answer or loop.time()
            for r in batch:
                url = r["url"]
                if url in seen_urls or not url.startswith("http") or _matches(_host(url), SKIP_HOSTS):
                    continue  # the same page from two phrasings is read once
                seen_urls.add(url)
                results.append(r)
                if _matches(_host(url), NO_DOWNLOAD_HOSTS + SOCIAL_HOSTS):
                    continue  # never downloaded; social pages are app code with no links in them anyway
                if len(downloads) < PAGES_TO_DOWNLOAD:
                    downloads[asyncio.ensure_future(self._download(url))] = url
        if len(errors) == len(searches):
            raise errors[0]  # every phrasing failed: let the orchestrator report why
        # Pages get PAGES_TOTAL_S from the first answer, and at least LAST_PAGES_S after the last one.
        wait = max(first_answer + PAGES_TOTAL_S - loop.time(), LAST_PAGES_S) if downloads else 0
        pages = await self._collect(downloads, wait)
        page_html = {url: strip_scripts(p) for url, p in pages.items()}
        # Book lists link Amazon through short links (amzn.to, a.co): find out which book each one is.
        texts = list(page_html.values()) + [r.get("raw") or "" for r in results] + [r["snippet"] for r in results]
        full = await shortlinks.expand(self.cache, self.client, [u for t in texts for u in shortlinks.short_links(t)])
        page_html = {url: shortlinks.replace(p, full) for url, p in page_html.items()}
        for r in results:
            r["raw"], r["snippet"] = shortlinks.replace(r.get("raw"), full), shortlinks.replace(r["snippet"], full)
        owners = {url: page_owners(p) for url, p in pages.items()}  # before scripts go: JSON-LD names the owner

        # Books named without a link ("Tartine Bread, by Chad Robertson"), looked up in Open Library.
        named = {r["url"]: named_books(page_html.get(r["url"]) or r.get("raw")) + named_books(r["snippet"])
                 for r in results}
        known = await look_up(self.cache, self.client, [b for books in named.values() for b in books])

        mentions: list[RawMention] = []
        for r in results:
            seen: set[str] = set()
            host = _host(r["url"])
            # The result is itself a book or course page ("How to Draw Horses Course"): a candidate the
            # search engine found, not a recommendation, so it counts like a video search match.
            itself = classify(r["url"])
            if itself is not None and itself.kind in ("book", "course"):
                seen.add(itself.id)
                mentions.append(RawMention(
                    video_id=itself.id, source=self.name, site=host, tier=Tier.SEARCH, url=r["url"],
                    text_snippet=f"[{r['title']}] {r['snippet']}"[:SNIPPET_CHARS], title=_page_title(r["title"]) or itself.title,
                ))
            # The page itself first (more links, more context): as downloaded, else the copy the search
            # service sent with the result (Tavily's raw_content, Markdown), then the snippet.
            raw = None if _matches(host, NO_DOWNLOAD_HOSTS + SOCIAL_HOSTS) else r.get("raw")
            page = page_html.get(r["url"]) or raw
            for book in named[r["url"]]:
                if book not in known or known[book][0] in seen:
                    continue
                book_id, book_title = known[book]
                seen.add(book_id)
                text = html_to_text(page or r["snippet"])
                at = max(text.find(book.title), 0)
                mentions.append(RawMention(
                    video_id=book_id, source=self.name, site=_host(r["url"]), tier=tier_for(r["url"]), url=r["url"],
                    text_snippet=f"[{r['title']}] {text[max(0, at - 150):at + 250]}"[:SNIPPET_CHARS],
                    title=book_title, owners=owners.get(r["url"], []),
                ))
            for text, is_html in ((page, True), (r["snippet"], False)):
                for link in find_links(text, skip_host=r["url"]):
                    if link.item_id in seen:
                        continue
                    seen.add(link.item_id)
                    context = _context(text, link.item_id) if is_html else r["snippet"]
                    mentions.append(
                        RawMention(
                            video_id=link.item_id,
                            source=self.name,
                            site=_host(r["url"]),
                            tier=tier_for(r["url"]),
                            url=r["url"],
                            text_snippet=f"[{r['title']}] {context}"[:SNIPPET_CHARS],
                            start_s=link.start_s,
                            title=link.title,
                            owners=owners.get(r["url"], []),
                        )
                    )
            # The page itself as an article ("How to become a barber" on a careers site): a candidate,
            # so the Articles tab has something for any topic, not only where pages link blog posts.
            article = None if _matches(host, VOTED_HOSTS + SOCIAL_HOSTS + NO_DOWNLOAD_HOSTS) else page_as_article(r["url"])
            if article is not None and article.id not in seen:
                seen.add(article.id)
                mentions.append(RawMention(
                    video_id=article.id, source=self.name, site=host, tier=Tier.SEARCH, url=r["url"],
                    text_snippet=f"[{r['title']}] {r['snippet']}"[:SNIPPET_CHARS],
                    title=_page_title(r["title"]) or article.title,
                ))
        # A book linked by its cover picture has no words: its ISBN names it.
        titled = {m.video_id for m in mentions if m.title}
        nameless = [m.video_id for m in mentions if not m.title and m.video_id not in titled]
        found = await isbn_titles(self.cache, self.client, nameless) if nameless else {}
        mentions = [replace(m, title=found[m.video_id]) if not m.title and m.video_id in found else m
                    for m in mentions]
        log.info("websearch (%s): %d mentions from %d results", self.provider, len(mentions), len(results))
        return mentions

    async def _search_web(self, q: str, youtube_only: bool = False, max_results: int = MAX_RESULTS,
                          only: tuple[str, ...] | None = None) -> list[dict]:
        """Run the search and return [{url, title, snippet}], the same shape for both services.

        youtube_only=True searches YouTube pages only (the videos themselves) instead of leaving them out.
        If Tavily is out of credits and there's a Serper key, this search and later ones go to Serper.
        """
        global _tavily_out_of_credits
        provider = self.provider  # kept: calls running in parallel may flip the switch while this one waits
        try:
            return await self._search_with(provider, q, youtube_only, max_results, only)
        except httpx.HTTPStatusError as error:
            if (provider != "tavily" or error.response.status_code not in TAVILY_OUT_OF_CREDITS
                    or not self.settings.serper_api_key):
                raise
            log.warning("websearch: Tavily is out of credits (%d), switching to Serper", error.response.status_code)
            _tavily_out_of_credits = True
            return await self._search_with("serper", q, youtube_only, max_results, only)

    async def _search_with(self, provider: str | None, q: str, youtube_only: bool, max_results: int,
                           only: tuple[str, ...] | None = None) -> list[dict]:
        """only: search these sites alone (book and course shops); youtube_only is the same with youtube.com."""
        only = tuple(SKIP_HOSTS) if youtube_only else only
        if provider == "tavily":
            # raw_content brings each page's text with the result, so a page too slow to download in
            # time (most of the best "resources" lists) is still read. Same 1 credit per search.
            request = {"query": q, "max_results": max_results, "search_depth": "basic"}
            if not only or youtube_only:
                request["include_raw_content"] = "markdown"
            request["include_domains" if only else "exclude_domains"] = list(only or SKIP_HOSTS)
            headers = {"Authorization": f"Bearer {self.settings.tavily_api_key}"}
            url = TAVILY_URL
        else:
            sites = "site:youtube.com" if youtube_only else " OR ".join(f"site:{h}" for h in only or ())
            # Serper answers 400 Bad Request to any num but 10 on this plan (seen live with 8, 15 and 20),
            # so always ask for 10 and keep max_results of them below.
            request = {"q": f"{q} {sites}".strip(), "num": SERPER_NUM}
            headers = {"X-API-KEY": self.settings.serper_api_key}
            url = SERPER_URL

        async def call() -> dict:
            response = await self.client.post(url, json=request, headers=headers, timeout=20)
            response.raise_for_status()
            return response.json()

        data = await (cached_fetch(self.cache, f"{self.name}:{provider}", request, call) if self.cache else call())
        if provider == "tavily":
            return [{"url": r.get("url", ""), "title": r.get("title", ""), "snippet": r.get("content", ""),
                     "raw": (r.get("raw_content") or "")[:MAX_PAGE_BYTES]} for r in data.get("results", [])]
        # Shops' results can carry the reader rating Google shows under them (Goodreads, Amazon).
        return [{"url": r.get("link", ""), "title": r.get("title", ""), "snippet": r.get("snippet", ""),
                 **{k: r[k] for k in ("rating", "ratingCount") if k in r}}
                for r in data.get("organic", [])][:max_results]

    async def _download_all(self, urls: list[str]) -> dict[str, str]:
        """Download pages in parallel and keep those that finish within PAGES_TOTAL_S; the rest are skipped."""
        return await self._collect({asyncio.ensure_future(self._download(url)): url for url in urls}, PAGES_TOTAL_S)

    @staticmethod
    async def _collect(tasks: dict[asyncio.Future, str], timeout: float) -> dict[str, str]:
        """The pages whose downloads finish within timeout seconds; the rest are cancelled."""
        if not tasks:
            return {}
        done, pending = await asyncio.wait(tasks, timeout=timeout)
        for task in pending:
            task.cancel()
            log.info("websearch: skipped slow page %s", tasks[task])
        await asyncio.gather(*pending, return_exceptions=True)
        pages = {}
        for task in done:
            if task.exception() is not None:
                log.info("websearch: couldn't read %s: %s", tasks[task], task.exception())
            else:
                pages[tasks[task]] = task.result()
        return pages

    async def _download(self, url: str) -> str:
        """Fetch a page's HTML (cached). Raises on errors so the caller can skip the page."""

        async def call() -> dict:
            response = await self.client.get(url, headers={"User-Agent": USER_AGENT}, timeout=PAGE_TIMEOUT_S, follow_redirects=True)
            response.raise_for_status()
            if "html" not in response.headers.get("content-type", "html"):
                return {"html": ""}
            return {"html": response.text[:MAX_PAGE_BYTES]}

        data = await (cached_fetch(self.cache, "webpage", {"url": url}, call) if self.cache else call())
        return data["html"]


def _context(markup: str, item_id: str, chars: int = 300) -> str:
    """Plain text around the first place the video (or book, course...) is linked in a page."""
    chunk = context_around(markup, item_id, chars * 2, chars)
    return html_to_text(trim_partial_tags(chunk)) if chunk else ""


async def _main(query: str) -> None:
    """Live check: python -m app.sources.websearch "learn python for beginners" """
    from app.config import get_settings
    from app.topics import load_topics

    settings = get_settings()
    async with httpx.AsyncClient() as client:
        source = WebSearchSource(client, settings)
        if not source.is_configured(settings):
            print("skipped: set TAVILY_API_KEY or SERPER_API_KEY in .env")
            return
        mentions = await source.search(query, load_topics().detect(query))
    for m in mentions:
        print(f"{watch_url(m.video_id)}  {m.tier.name:<8} {m.site:<30} {m.url}")
    print(f"{len(mentions)} mentions via {source.provider} from {len({m.url for m in mentions})} pages")


if __name__ == "__main__":
    import sys

    asyncio.run(_main(" ".join(sys.argv[1:]) or "learn python for beginners"))
