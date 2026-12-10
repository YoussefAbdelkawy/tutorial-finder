"""Resource lists on GitHub for any topic, found by searching GitHub.

People keep "awesome" lists and "resources to learn X" repos for almost
everything (chess, Figma, linear algebra, Japanese...), full of the books,
courses, videos and tools they recommend. The topic map (topics.yaml) names a
few hand-checked lists per topic; this source finds the rest on the fly:

  1. Search GitHub repositories for the query's subject plus "awesome" or
     "resources", most-starred first, with at least MIN_STARS stars (stars are
     the community's vote that the list is good). The subject is the query's
     core words ("rag" for "how to build a rag app"): all words together found
     nothing.
  2. Search the web the way a person would ("rag awesome list resources github"):
     it finds the lists GitHub's own search misses, such as "rag-all-in-one".
  3. Read the README of the top MAX_LISTS that the topic map doesn't already read.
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
from app.sources.websearch import WebSearchSource
from app.sources.text import core_words
from app.topics import Topic

log = logging.getLogger(__name__)

SEARCH_URL = "https://api.github.com/search/repositories"
MIN_STARS = 20
MAX_LISTS = 3
MAX_REPOS = 6  # the most-starred repos on the subject, as candidates for the Repos tab (code topics)
MAX_PER_LIST = 80  # a huge list can't flood the results
LIST_WORDS = ("awesome", "resources")  # one search each: GitHub search has no OR between phrases
CACHE_TTL_S = 7 * 24 * 3600
# A repo is a list only if its name says so; "cfn-wrapper-python" is code, not recommendations.
LIST_NAME_WORDS = frozenset("awesome resources resource learn learning list lists books courses guide guides "
                            "roadmap tutorials tutorial curated free study all handbook cookbook notes papers "
                            "collection hub zero hero course bootcamp path reading materials techniques".split())
# Or its description says so: "A curated list of...", "all-in-one guide", "collection of resources".
LIST_DESCRIPTION = re.compile(r"\b(curated|awesome|resources|all[- ]in[- ]one|collection of|list of|roadmap|"
                              r"learning path|everything you need)\b", re.I)
_GITHUB_REPO = re.compile(r"^https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+)/?(?:$|[#?]|blob/|tree/)")
_NOT_OWNERS = frozenset("topics orgs features marketplace collections sponsors search trending about".split())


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
        # The web search finds lists GitHub's own search misses (one search, cached like the others).
        self.web = WebSearchSource(client, settings, cache) if settings else None
        if self.web is not None:
            self.web.name = "github_lists_web"

    async def search(self, query: str, topic: Topic) -> list[RawMention]:
        words = core_words(query)
        if not words:
            return []
        repos, code = await self._find_lists(" ".join(sorted(words)), topic)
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
        if topic.tech:  # a chess engine's repo is not a way to learn chess
            mentions += [self._repo_candidate(item) for item in code]
        log.info("github_lists: %d mentions for %r from %s (+%d repos)", len(mentions), query, repos, len(code))
        return mentions

    def _repo_candidate(self, item: dict) -> RawMention:
        """A popular repo on the subject: a candidate for the Repos tab, not a recommendation."""
        name = item["full_name"]
        return RawMention(
            video_id=f"repo:github.com/{name}".lower(), source=self.name, site="github.com", tier=Tier.SEARCH,
            url=f"https://github.com/{name}", title=name,
            text_snippet=f"[{name}] {item.get('description') or ''} ({item.get('stargazers_count') or 0} stars)"[:500],
        )

    async def _find_lists(self, subject: str, topic: Topic) -> tuple[list[str], list[dict]]:
        """The lists to read (best first) and, separately, the most-starred code repos on the subject."""
        known = {"/".join(entry.strip("/").split("/")[:2]).lower() for entry in topic.awesome_lists}
        wanted = set(subject.split())
        searches = [self._search_repos(f"{subject} {word}") for word in LIST_WORDS]
        searches.append(self._search_repos(subject))  # the subject alone: its most-starred repos and lists
        results = await asyncio.gather(*searches, self._web_lists(subject), return_exceptions=True)
        *github, web = results
        found: dict[str, int] = {}
        code: dict[str, dict] = {}
        for result in github:
            if isinstance(result, Exception):
                log.warning("github_lists: search failed: %r", result)
                continue
            for item in result:
                name = item.get("full_name") or ""
                if item.get("fork") or item.get("archived") or name.lower() in known:
                    continue
                own = _name_words(name)
                if not own & wanted and not wanted <= set(re.findall(r"[a-z0-9+#]+", (item.get("description") or "").lower())):
                    continue  # not named after the subject, and its description doesn't name it either
                listy = bool(own & LIST_NAME_WORDS) or bool(LIST_DESCRIPTION.search(item.get("description") or ""))
                if listy and own & wanted:  # named after the subject ("awesome-chess"), and a list
                    found.setdefault(name, item.get("stargazers_count") or 0)
                elif not listy and (item.get("stargazers_count") or 0) >= MIN_STARS:
                    code.setdefault(name.lower(), item)
        if isinstance(web, Exception):
            log.warning("github_lists: web search failed: %r", web)
            web = []
        failures = [r for r in github if isinstance(r, Exception)]
        if len(failures) == len(github) and not web and not all(_rate_limited(f) for f in failures):
            raise failures[0]  # GitHub down: let the orchestrator say so
        # Only rate-limited (10 searches a minute without a token): no lists this time, but not an error,
        # so the rest of the search can still be saved and reused.
        best = sorted(found, key=lambda n: -found[n])
        # What the web search ranks first goes first: it is how a person finds "rag-all-in-one".
        lists = list(dict.fromkeys([n for n in web if n.lower() not in known] + best))[:MAX_LISTS]
        repos = sorted(code.values(), key=lambda i: -(i.get("stargazers_count") or 0))[:MAX_REPOS]
        return lists, repos

    async def _web_lists(self, subject: str) -> list[str]:
        """Resource lists on GitHub that a web search finds for the subject: "owner/repo", best first."""
        if self.web is None or self.web.provider is None:
            return []
        results = await self.web._search_web(f"{subject} awesome OR all-in-one resources list", max_results=10, only=("github.com",))
        wanted = set(subject.split())
        out = []
        for r in results:
            match = _GITHUB_REPO.match(r.get("url") or "")
            if not match or match.group(1).lower() in _NOT_OWNERS:
                continue
            name = f"{match.group(1)}/{match.group(2)}"
            own = _name_words(name)
            listy = bool(own & LIST_NAME_WORDS) or bool(LIST_DESCRIPTION.search(f"{r.get('title')} {r.get('snippet')}"))
            if own & wanted and listy and name not in out:
                out.append(name)
        log.info("github_lists: web search found lists %s", out)
        return out

    async def _search_repos(self, q: str) -> list[dict]:
        params = {"q": f"{q} in:name,description stars:>={MIN_STARS}", "sort": "stars", "per_page": 8}
        headers = {"Accept": "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        async def call() -> dict:
            response = await self.client.get(SEARCH_URL, params=params, headers=headers, timeout=6)
            response.raise_for_status()
            return {"items": [{k: i.get(k) for k in ("full_name", "stargazers_count", "fork", "archived", "description")}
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
