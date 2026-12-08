"""Resource lists on GitHub for any topic, found by searching GitHub.

People keep "awesome" lists and "resources to learn X" repos for almost
everything (chess, Figma, linear algebra, Japanese...), full of the books,
courses, videos and tools they recommend. The topic map (topics.yaml) names a
few hand-checked lists per topic; this source finds the rest on the fly:

  1. Search GitHub repositories for the query's subject plus "awesome" or
     "resources", most-starred first, with at least MIN_STARS stars (stars are
     the community's vote that the list is good).
  2. Read the README of the top MAX_LISTS that the topic map doesn't already read.
  3. Every video, book, course, article and repo linked there is a curated pick,
     read the same way as the hand-picked lists (app/sources/awesome_lists.py).
     Only lists named after the subject count ("awesome-chess" for chess, not a
     list that mentions chess in its description). Every line counts, except
     that query words the name doesn't cover ("openings" in "chess openings")
     must appear in the line or its heading.

GitHub's search API needs no key (10 searches a minute); GITHUB_TOKEN raises
that to 30. Searches and READMEs are cached like every other call.
"""

import asyncio
import logging
import re

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch
from app.config import Settings
from app.sources.awesome_lists import AwesomeListsSource
from app.sources.base import RawMention, Tier
from app.sources.text import query_words
from app.topics import Topic

log = logging.getLogger(__name__)

SEARCH_URL = "https://api.github.com/search/repositories"
MIN_STARS = 20
MAX_LISTS = 2
MAX_PER_LIST = 80  # a huge list can't flood the results
LIST_WORDS = ("awesome", "resources")  # one search each: GitHub search has no OR between phrases
CACHE_TTL_S = 7 * 24 * 3600
# A repo is a list only if its name says so; "cfn-wrapper-python" is code, not recommendations.
LIST_NAME_WORDS = frozenset("awesome resources resource learn learning list lists books courses guide guides "
                            "roadmap tutorials curated free study".split())


def _rate_limited(error: BaseException) -> bool:
    return isinstance(error, httpx.HTTPStatusError) and error.response.status_code in (403, 429)


def _name_words(full_name: str) -> set[str]:
    """'hkirat/awesome-chess' -> {'awesome', 'chess'}: the words of the repo's own name."""
    return set(re.findall(r"[a-z0-9+#]+", full_name.split("/")[-1].lower()))


class GitHubListsSource(AwesomeListsSource):
    name = "github_lists"
    tier = Tier.CURATED

    def __init__(self, client: httpx.AsyncClient, settings: Settings | None = None, cache: Session | None = None):
        super().__init__(client, cache)
        self.token = settings.github_token if settings else ""

    async def search(self, query: str, topic: Topic) -> list[RawMention]:
        words = query_words(query)
        if not words:
            return []
        repos = await self._find_lists(" ".join(sorted(words)), topic)
        files = await asyncio.gather(*(self._read_list(repo) for repo in repos), return_exceptions=True)
        mentions: list[RawMention] = []
        for repo, result in zip(repos, files):
            if isinstance(result, Exception):
                log.warning("github_lists: skipped %s: %r", repo, result)
                continue
            repo, path, text = result
            found = self._mentions_from_file(repo, path, text, words - _name_words(repo))
            if not topic.tech:
                found = [m for m in found if not m.video_id.startswith("repo:")]
            mentions += found[:MAX_PER_LIST]
        log.info("github_lists: %d mentions for %r from %s", len(mentions), query, repos)
        return mentions

    async def _find_lists(self, subject: str, topic: Topic) -> list[str]:
        known = {"/".join(entry.strip("/").split("/")[:2]).lower() for entry in topic.awesome_lists}
        results = await asyncio.gather(*(self._search_repos(f"{subject} {word}") for word in LIST_WORDS),
                                       return_exceptions=True)
        found: dict[str, int] = {}
        for result in results:
            if isinstance(result, Exception):
                log.warning("github_lists: search failed: %r", result)
                continue
            for item in result:
                name = item.get("full_name") or ""
                # named after the subject ("awesome-chess"), not a list that only mentions it in its description
                own = _name_words(name)
                about = bool(own & set(subject.split())) and bool(own & LIST_NAME_WORDS)
                if about and name.lower() not in known and not item.get("fork") and not item.get("archived"):
                    found.setdefault(name, item.get("stargazers_count") or 0)
        failures = [r for r in results if isinstance(r, Exception)]
        if len(failures) == len(results) and not all(_rate_limited(f) for f in failures):
            raise failures[0]  # GitHub down: let the orchestrator say so
        # Only rate-limited (10 searches a minute without a token): no lists this time, but not an error,
        # so the rest of the search can still be saved and reused.
        return sorted(found, key=lambda n: -found[n])[:MAX_LISTS]

    async def _search_repos(self, q: str) -> list[dict]:
        params = {"q": f"{q} in:name,description stars:>={MIN_STARS}", "sort": "stars", "per_page": 5}
        headers = {"Accept": "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        async def call() -> dict:
            response = await self.client.get(SEARCH_URL, params=params, headers=headers, timeout=6)
            response.raise_for_status()
            return {"items": [{k: i.get(k) for k in ("full_name", "stargazers_count", "fork", "archived")}
                              for i in response.json().get("items", [])]}

        data = await (cached_fetch(self.cache, self.name, params, call, ttl_seconds=CACHE_TTL_S)
                      if self.cache else call())
        return data["items"]


async def _main(query: str) -> None:
    """Live check: python -m app.sources.github_lists "learn chess" """
    from collections import Counter

    from app.config import get_settings
    from app.topics import load_topics

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    topic = load_topics().detect(query)
    async with httpx.AsyncClient(follow_redirects=True) as client:
        mentions = await GitHubListsSource(client, get_settings()).search(query, topic)
    print(Counter(m.video_id.split(":")[0] if ":" in m.video_id else "video" for m in mentions))
    for m in mentions[:15]:
        print(f"{m.video_id:<60} {m.site:<40} {(m.title or '')[:40]}")


if __name__ == "__main__":
    import sys

    asyncio.run(_main(" ".join(sys.argv[1:]) or "learn chess"))
