import asyncio
import logging

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.cache import cache_key, cached_fetch
from app.models import ApiCache


@pytest.fixture
def session():
    """A throwaway in-memory database with only the api_cache table."""
    engine = create_engine("sqlite://")
    ApiCache.__table__.create(engine)
    with Session(engine) as s:
        yield s


class FakeApi:
    """Counts how often the 'network' is hit."""

    def __init__(self, response=None, error=None):
        self.calls = 0
        self.response = {"items": [1, 2, 3]} if response is None else response
        self.error = error

    async def __call__(self):
        self.calls += 1
        if self.error:
            raise self.error
        return self.response


def fetch(session, api, request=None, ttl=60):
    return asyncio.run(cached_fetch(session, "hackernews", request or {"q": "git"}, api, ttl_seconds=ttl))


def test_second_identical_call_makes_no_request(session, caplog):
    api = FakeApi()
    with caplog.at_level(logging.INFO, logger="app.cache"):
        first = fetch(session, api)
        second = fetch(session, api)
    assert first == second == {"items": [1, 2, 3]}
    assert api.calls == 1
    assert [r.getMessage().split(":")[0] for r in caplog.records] == ["cache miss", "cache hit"]


def test_different_requests_are_cached_separately(session):
    api = FakeApi()
    fetch(session, api, {"q": "git"})
    fetch(session, api, {"q": "docker"})
    assert api.calls == 2


def test_expired_rows_are_fetched_again(session):
    api = FakeApi()
    fetch(session, api, ttl=-1)  # already expired when stored
    fetch(session, api)
    assert api.calls == 2
    assert session.query(ApiCache).count() == 1  # the old row was replaced, not duplicated


def test_failed_fetch_is_not_cached(session):
    broken = FakeApi(error=RuntimeError("API down"))
    with pytest.raises(RuntimeError):
        fetch(session, broken)
    assert session.query(ApiCache).count() == 0

    working = FakeApi()
    assert fetch(session, working) == {"items": [1, 2, 3]}
    assert working.calls == 1


def test_empty_list_is_cached(session):
    api = FakeApi(response=[])
    assert fetch(session, api) == []
    assert fetch(session, api) == []
    assert api.calls == 1


def test_key_ignores_dict_order_and_includes_source():
    assert cache_key("hn", {"a": 1, "b": 2}) == cache_key("hn", {"b": 2, "a": 1})
    assert cache_key("hn", {"a": 1}) != cache_key("stackexchange", {"a": 1})
    assert len(cache_key("hn", {"a": 1})) == 64


def test_nul_characters_are_removed_before_saving(session):
    api = FakeApi(response={"html": "a\x00b", "items": ["c\x00", {"d\x00": 1}]})
    assert fetch(session, api) == {"html": "ab", "items": ["c", {"d": 1}]}
    assert session.scalar(select(ApiCache.response)) == {"html": "ab", "items": ["c", {"d": 1}]}


def test_a_failed_save_leaves_the_session_usable(session, monkeypatch):
    def broken_commit():
        raise RuntimeError("database refused")

    real_commit = session.commit
    monkeypatch.setattr(session, "commit", broken_commit)
    assert fetch(session, FakeApi()) == {"items": [1, 2, 3]}  # the answer still comes back
    monkeypatch.setattr(session, "commit", real_commit)
    assert fetch(session, FakeApi(), request={"q": "other"}) == {"items": [1, 2, 3]}
    assert session.scalar(select(ApiCache.source)) == "hackernews"
