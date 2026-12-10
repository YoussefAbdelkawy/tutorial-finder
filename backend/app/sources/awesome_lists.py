"""Curated GitHub lists (awesome lists, free course lists).

People maintain big Markdown lists of the best free courses on GitHub, and the
lists are reviewed through pull requests, so a video on one is a strong,
hand-picked recommendation (tier: curated).

Each entry in the topic map's `awesome_lists` is either "owner/repo" (its
README is read) or "owner/repo/path/to/file.md".

Books, courses, articles and repos on a list count as well as videos. A file
whose path names what it lists ("books/...", "courses/...") makes every link
on it that kind, so a free book hosted on someone's own site counts as a book. Files are read from
raw.githubusercontent.com, which needs no key.

A list can hold hundreds of videos on many subjects, so only lines that match
the query are kept: a line matches when a query word appears in the line itself
or in the headings above it (so every line under "### Python" matches "python").
"""

import asyncio
import html
import logging
import re

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch
from app.sources.base import RawMention, Source, Tier
from app.sources.text import has_word, core_words, query_words
from app.topics import Topic
from app.resources import find_links
from app.youtube_links import watch_url

log = logging.getLogger(__name__)

RAW_URL = "https://raw.githubusercontent.com/{repo}/HEAD/{path}"
BLOB_URL = "https://github.com/{repo}/blob/HEAD/{path}#L{line}"
README_NAMES = ("README.md", "readme.md", "Readme.md")
MAX_LISTS = 4
SNIPPET_CHARS = 500

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_LINK_TEXT_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")  # [text](url) -> text


def _clean(markdown: str) -> str:
    text = _LINK_TEXT_RE.sub(r"\1", markdown)
    text = re.sub(r"<[^>]+>|[*_`\\]", "", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip(" -")


class AwesomeListsSource(Source):
    name = "awesome_lists"
    tier = Tier.CURATED

    def __init__(self, client: httpx.AsyncClient, cache: Session | None = None):
        self.client = client
        self.cache = cache

    async def search(self, query: str, topic: Topic) -> list[RawMention]:
        words = core_words(query)
        lists = list(topic.awesome_lists)[:MAX_LISTS]
        if not words or not lists:
            return []

        files = await asyncio.gather(*(self._read_list(entry) for entry in lists), return_exceptions=True)
        mentions: list[RawMention] = []
        for entry, result in zip(lists, files):
            if isinstance(result, Exception):
                log.warning("awesome_lists: skipped %s: %r", entry, result)
                continue
            repo, path, text = result
            found = self._mentions_from_file(repo, path, text, words, list_kind(path))
            if not topic.tech:  # on a guitar list a repo is a tuner app, not something to learn from
                found = [m for m in found if not m.video_id.startswith("repo:")]
            mentions += found
        log.info("awesome_lists: %d mentions for %r from %s", len(mentions), query, lists)
        return mentions

    async def _read_list(self, entry: str) -> tuple[str, str, str]:
        parts = entry.strip("/").split("/")
        repo = "/".join(parts[:2])
        paths = ["/".join(parts[2:])] if len(parts) > 2 else list(README_NAMES)
        for path in paths:
            text = await self._get(RAW_URL.format(repo=repo, path=path))
            if text is not None:
                return repo, path, text
        raise FileNotFoundError(f"no list file found in {entry}")

    async def _get(self, url: str) -> str | None:
        async def call() -> dict:
            response = await self.client.get(url, timeout=8)
            if response.status_code == 404:
                return {"text": None}
            response.raise_for_status()
            return {"text": response.text}

        data = await (cached_fetch(self.cache, self.name, {"url": url}, call) if self.cache else call())
        return data["text"]

    def _mentions_from_file(
        self, repo: str, path: str, text: str, words: set[str] | None, kind: str | None = None
    ) -> list[RawMention]:
        headings: list[str] = []  # current heading at each level, e.g. ["Courses", "Python", "Django"]
        seen: set[str] = set()
        mentions = []
        for number, line in enumerate(text.splitlines(), start=1):
            heading = _HEADING_RE.match(line)
            if heading:
                level = len(heading.group(1))
                headings = headings[: level - 1] + [""] * max(0, level - 1 - len(headings)) + [_clean(heading.group(2))]
                continue
            links = find_links(line, kind=kind)
            if not links:
                continue
            section = " > ".join(h for h in headings if h)
            if words and not (has_word(line, words) or has_word(section, words)):  # empty: the whole list fits
                continue
            for link in links:
                if link.item_id in seen or link.item_id.split(":", 1)[-1] == f"github.com/{repo}".lower():
                    continue  # the same item listed twice in one file counts once; the list's own repo isn't a pick
                seen.add(link.item_id)
                mentions.append(
                    RawMention(
                        video_id=link.item_id,
                        source=self.name,
                        site=f"github.com/{repo}",
                        tier=self.tier,
                        url=BLOB_URL.format(repo=repo, path=path, line=number),
                        text_snippet=f"[{section}] {_clean(line)}"[:SNIPPET_CHARS],
                        start_s=link.start_s,
                        title=link.title,
                    )
                )
        return mentions


def list_kind(path: str) -> str | None:
    """'books/free-programming-books-langs.md' -> 'book'; None when the path doesn't say."""
    folders = path.lower().split("/")[:-1]
    for folder, kind in (("books", "book"), ("courses", "course")):
        if folder in folders:
            return kind
    return None


async def _main(query: str) -> None:
    """Live check: python -m app.sources.awesome_lists "learn python" """
    from app.topics import load_topics

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    topic = load_topics().detect(query)
    async with httpx.AsyncClient(follow_redirects=True) as client:
        mentions = await AwesomeListsSource(client).search(query, topic)
    for m in mentions[:15]:
        print(f"{watch_url(m.video_id)}  {m.site:<45} {m.text_snippet[:70]}")
    print(f"{len(mentions)} mentions from {sorted({m.site for m in mentions})} (topic: {topic.name})")


if __name__ == "__main__":
    import sys

    asyncio.run(_main(" ".join(sys.argv[1:]) or "learn python"))
