import asyncio

import httpx
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import Base
from app.models import Mention, Search, SearchMention
from app.pipeline.search import build_sources, normalise, run_search
from app.sources.base import RawMention, Source, Tier

SETTINGS = Settings(_env_file=None)


def mention(video_id, source, url, author="someone", upvotes=1):
    return RawMention(video_id=video_id, source=source, site="example.com", tier=Tier.VOTED, url=url,
                      text_snippet="snippet", author=author, upvotes=upvotes)


class Fixed(Source):
    def __init__(self, name, mentions):
        self.name, self.tier, self._mentions = name, Tier.VOTED, mentions

    async def search(self, query, topic):
        return list(self._mentions)


class Broken(Source):
    name, tier = "broken", Tier.VOTED

    async def search(self, query, topic):
        raise httpx.ConnectError("api is down")


class Slow(Source):
    name, tier = "slow", Tier.VOTED

    async def search(self, query, topic):
        await asyncio.sleep(5)
        return []


class NeedsKey(Source):
    name, tier, required_settings = "needskey", Tier.ARTICLE, ("tavily_api_key",)

    async def search(self, query, topic):
        raise AssertionError("should not run without its key")


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def search(session, sources, query="How to undo a  Git commit", timeout=1.0):
    async def go():
        async with httpx.AsyncClient() as client:
            return await run_search(session, query, client=client, settings=SETTINGS, sources=sources, timeout=timeout)

    return asyncio.run(go())


GOOD = Fixed("hackernews", [mention("dQw4w9WgXcQ", "hackernews", "https://hn/1"),
                            mention("kJQP7kiw5Fk", "hackernews", "https://hn/2")])
ALSO_GOOD = Fixed("stackexchange", [mention("dQw4w9WgXcQ", "stackexchange", "https://so/a/1", upvotes=50)])


def test_one_failing_source_is_skipped_and_the_others_return(session):
    outcome = search(session, [GOOD, Broken(), ALSO_GOOD])
    assert len(outcome.mentions) == 3
    assert outcome.sources_used == {"hackernews": 2, "stackexchange": 1}
    assert outcome.sources_skipped == {"broken": "ConnectError: api is down"}


def test_slow_source_times_out_without_holding_up_the_rest(session):
    outcome = search(session, [Slow(), GOOD], timeout=0.2)
    assert outcome.sources_skipped == {"slow": "timed out"}
    assert outcome.sources_used == {"hackernews": 2}


def test_source_without_its_key_is_skipped_not_run(session):
    outcome = search(session, [NeedsKey(), GOOD])
    assert outcome.sources_skipped == {"needskey": "not configured (missing key in .env)"}


def test_search_and_mentions_are_saved(session):
    outcome = search(session, [GOOD, Broken(), ALSO_GOOD])
    row = session.get(Search, outcome.search_id)
    assert row.status == "done" and row.query_fixed == "how to undo a git commit" and row.topic == "devops"
    assert any(e["name"] == "broken" and e["skipped"] == "ConnectError: api is down" for e in row.sources_used)
    assert session.scalar(select(func.count()).select_from(Mention)) == 3
    assert session.scalar(select(func.count()).where(SearchMention.search_id == outcome.search_id)) == 3


def test_same_post_found_again_is_reused_and_updated(session):
    search(session, [GOOD])
    newer = Fixed("hackernews", [mention("dQw4w9WgXcQ", "hackernews", "https://hn/1", upvotes=99)])
    second = search(session, [newer])
    assert session.scalar(select(func.count()).select_from(Mention)) == 2  # not 3
    assert session.scalar(select(Mention.upvotes).where(Mention.url == "https://hn/1")) == 99
    assert session.scalar(select(func.count()).where(SearchMention.search_id == second.search_id)) == 1


def test_duplicate_mention_in_one_search_is_linked_once(session):
    twice = Fixed("x", [mention("dQw4w9WgXcQ", "x", "https://a/1")] * 2)
    outcome = search(session, [twice])
    assert session.scalar(select(func.count()).where(SearchMention.search_id == outcome.search_id)) == 1


def test_page_without_author_uses_its_site_as_author(session):
    page = Fixed("websearch", [mention("dQw4w9WgXcQ", "websearch", "https://blog/x", author=None)])
    search(session, [page])
    assert session.scalar(select(Mention.author)) == "example.com"


def test_every_source_failing_still_finishes(session):
    outcome = search(session, [Broken()])
    assert outcome.mentions == [] and session.get(Search, outcome.search_id).status == "done"


def test_build_sources_has_every_source_once():
    names = [s.name for s in build_sources(httpx.AsyncClient(), SETTINGS, cache=None)]
    assert sorted(names) == sorted(set(names))
    assert {"hackernews", "stackexchange", "websearch", "videosearch", "youtubesearch", "discourse", "awesome_lists",
            "devto", "github_lists", "resourcesearch"} == set(names)


def test_normalise():
    assert normalise("  How to   UNDO a git commit ") == "how to undo a git commit"
