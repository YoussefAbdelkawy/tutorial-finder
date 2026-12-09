"""Turn short shop links (amzn.to/abc, a.co/d/xyz) into the full links they stand for.

Book lists link Amazon through short links far more often than through
amazon.com/dp/... ones (thesourdoughjourney.com/books: 9 amzn.to, 7 a.co, no
full links), and a short link doesn't say which book it is. Asking the short
link where it goes (one request, redirects not followed) gives the full
address with the book's ASIN, which app/resources.py recognises.

Each answer is cached for a month. Lookups run in parallel within
TOTAL_TIMEOUT_S; a link that doesn't answer in time is left as it was.
"""

import asyncio
import logging
import re

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch

log = logging.getLogger(__name__)

SHORT_HOSTS = ("amzn.to", "a.co", "amzn.eu", "amzn.asia")
SHORT_RE = re.compile(r"https?://(?:www\.)?(?:amzn\.to|a\.co|amzn\.eu|amzn\.asia)/[\w/-]+", re.IGNORECASE)
MAX_LINKS = 40  # per search: a list of 300 short links can't hold the search up
TOTAL_TIMEOUT_S = 1.5
CACHE_TTL_S = 30 * 24 * 3600
USER_AGENT = "TutorialFinder/0.1 (student hackathon project)"


def short_links(text: str | None) -> list[str]:
    return list(dict.fromkeys(SHORT_RE.findall(text or "")))


async def expand(session: Session | None, client: httpx.AsyncClient, urls: list[str]) -> dict[str, str]:
    """short link -> full link, for those that answered in time. Never raises."""
    urls = list(dict.fromkeys(urls))[:MAX_LINKS]
    if not urls:
        return {}

    async def one(url: str) -> str | None:
        async def call() -> dict:
            response = await client.get(url, headers={"User-Agent": USER_AGENT}, follow_redirects=False,
                                        timeout=TOTAL_TIMEOUT_S)
            return {"to": response.headers.get("location") if response.is_redirect else None}

        data = await (cached_fetch(session, "shortlink", {"url": url}, call, ttl_seconds=CACHE_TTL_S)
                      if session else call())
        return data.get("to")

    tasks = {asyncio.ensure_future(one(u)): u for u in urls}
    done, pending = await asyncio.wait(tasks, timeout=TOTAL_TIMEOUT_S)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    found = {}
    for task in done:
        if task.exception() is None and task.result():
            found[tasks[task]] = task.result()
    log.info("shortlinks: %d of %d expanded", len(found), len(urls))
    return found


def replace(text: str | None, full: dict[str, str]) -> str | None:
    """The text with each expanded short link swapped for its full link."""
    if not text or not full:
        return text
    return SHORT_RE.sub(lambda m: full.get(m.group(0), m.group(0)), text)
