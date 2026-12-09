"""Drop GitHub repos written in another programming language than the one searched for.

"advanced python decorators" found tc39/proposal-decorators, the JavaScript
decorators proposal: the words match, the language doesn't. When the search
names a programming language, each repo's main language is read from GitHub
(repos/{owner}/{name}, cached a month) and a repo in a different programming
language is left out. Repos with no main language, or one that isn't a
programming language (Markdown lists, Jupyter notebooks), stay.

Never raises: a repo we couldn't read stays in.
"""

import asyncio
import logging
import re

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch

log = logging.getLogger(__name__)

API = "https://api.github.com/repos/{repo}"
SOURCE = "github_repo"
CACHE_TTL_S = 30 * 24 * 3600
TOTAL_TIMEOUT_S = 2.0
MAX_REPOS = 20

# Search words -> the GitHub language names that count as the same language.
FAMILIES = {
    "python": ({"python", "django", "flask", "fastapi", "pandas", "numpy"}, {"Python", "Cython"}),
    "javascript": ({"javascript", "js", "typescript", "ts", "node", "nodejs", "react", "vue", "angular", "nextjs"},
                   {"JavaScript", "TypeScript", "Vue", "Svelte"}),
    "java": ({"java", "spring"}, {"Java", "Kotlin"}),
    "csharp": ({"c#", "csharp", ".net", "dotnet"}, {"C#"}),
    "cpp": ({"c++", "cpp"}, {"C++", "C"}),
    "go": ({"golang"}, {"Go"}),
    "rust": ({"rust"}, {"Rust"}),
    "ruby": ({"ruby", "rails"}, {"Ruby"}),
    "php": ({"php", "laravel"}, {"PHP"}),
    "swift": ({"swift", "swiftui"}, {"Swift", "Objective-C"}),
    "kotlin": ({"kotlin"}, {"Kotlin", "Java"}),
}
PROGRAMMING = set().union(*(langs for _, langs in FAMILIES.values())) | {"Dart", "Scala", "Elixir", "Haskell", "Lua"}


def asked_language(query: str) -> set[str] | None:
    """The GitHub language names that fit a search, or None when it names no (or more than one) language."""
    words = set(re.findall(r"[a-z#+.]+", query.lower()))
    found = [langs for names, langs in FAMILIES.values() if words & names]
    return found[0] if len(found) == 1 else None


def other_language(language: str | None, wanted: set[str]) -> bool:
    return bool(language) and language in PROGRAMMING and language not in wanted


async def wrong_language_repos(session: Session | None, client: httpx.AsyncClient, token: str, query: str,
                               repo_ids: list[str]) -> set[str]:
    """repo resource ids ("repo:github.com/owner/name") written in another language than the search names."""
    wanted = asked_language(query)
    repos = {i: i.split("github.com/", 1)[1] for i in repo_ids if "github.com/" in i}
    repos = dict(list(repos.items())[:MAX_REPOS])
    if wanted is None or not repos:
        return set()
    headers = {"Accept": "application/vnd.github+json"} | ({"Authorization": f"Bearer {token}"} if token else {})

    async def one(repo: str) -> dict:
        params = {"repo": repo}

        async def call() -> dict:
            response = await client.get(API.format(repo=repo), headers=headers, timeout=TOTAL_TIMEOUT_S)
            if response.status_code == 404:
                return {"language": None}
            response.raise_for_status()
            return {"language": response.json().get("language")}

        return await (cached_fetch(session, SOURCE, params, call, ttl_seconds=CACHE_TTL_S) if session else call())

    tasks = {asyncio.ensure_future(one(repo)): item_id for item_id, repo in repos.items()}
    done, pending = await asyncio.wait(tasks, timeout=TOTAL_TIMEOUT_S)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    wrong = {tasks[t] for t in done if t.exception() is None and other_language(t.result().get("language"), wanted)}
    if wrong:
        log.info("repos in another language left out: %s", sorted(wrong))
    return wrong
