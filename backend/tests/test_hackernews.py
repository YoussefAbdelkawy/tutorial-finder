import asyncio
import json
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import ApiCache
from app.sources.base import Tier
from app.sources.hackernews import HackerNewsSource
from app.topics import load_topics

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "hackernews_git_merge_conflict.json").read_text())
TOPIC = load_topics().get("devops")


def run_search(handler, query="git merge conflict", cache=None):
    """Run the source against a fake HTTP server: no network is used."""

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await HackerNewsSource(client, cache).search(query, TOPIC)

    return asyncio.run(go())


def saved_response(request):
    return httpx.Response(200, json=FIXTURE)


def test_finds_mentions_in_comments_and_story_links():
    mentions = run_search(saved_response)
    assert [(m.video_id, m.url.rsplit("=", 1)[1]) for m in mentions] == [
        ("dQw4w9WgXcQ", "38001"),
        ("kJQP7kiw5Fk", "38002"),
        ("dQw4w9WgXcQ", "38004"),
        ("abcdefghijk", "38004"),
    ]
    first = mentions[0]
    assert first.start_s == 95
    assert first.tier is Tier.VOTED and first.site == "news.ycombinator.com"
    assert first.author == "alice" and first.posted_at.year == 2023
    assert first.text_snippet.startswith("[Ask HN: How did you finally understand git?] This talk")
    assert "<a" not in first.text_snippet and "&#x2F;" not in first.text_snippet
    assert mentions[1].upvotes == 212


def test_same_post_from_both_queries_is_counted_once():
    # The fake server returns the same hits for "query" and "query youtube".
    assert len(run_search(saved_response)) == 4


def test_sends_both_queries_with_stories_and_comments():
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"hits": []})

    run_search(handler)
    assert sorted(p["query"] for p in seen) == ["git merge conflict", "git merge conflict youtube"]
    assert all(p["tags"] == "(story,comment)" for p in seen)


def test_no_results_returns_empty_list():
    assert run_search(lambda r: httpx.Response(200, json={"hits": []}), "zxqv nonsense query") == []


def test_blank_query_makes_no_request():
    def handler(request):
        raise AssertionError("should not be called")

    assert run_search(handler, "   ") == []


def test_server_error_is_raised_for_the_orchestrator_to_skip():
    with pytest.raises(httpx.HTTPStatusError):
        run_search(lambda r: httpx.Response(503))


def test_cached_search_makes_no_second_request():
    engine = create_engine("sqlite://")
    ApiCache.__table__.create(engine)
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=FIXTURE)

    with Session(engine) as session:
        first = run_search(handler, cache=session)
        second = run_search(handler, cache=session)
    assert len(calls) == 2  # two queries the first time, none the second
    assert len(first) == len(second) == 4


def test_repos_and_books_in_comments_count_but_a_show_hn_link_does_not():
    import httpx as _httpx

    source = HackerNewsSource(_httpx.AsyncClient())
    comment = {"objectID": "1", "author": "pat", "story_title": "Ask HN: learning Rust?",
               "comment_text": 'Read <a href="https://doc.rust-lang.org/book/">the book</a> and '
                               'do <a href="https://github.com/rust-lang/rustlings">rustlings</a>'}
    assert [(m.video_id, m.title) for m in source._mentions_from_hit(comment)] == [
        ("book:doc.rust-lang.org/book", "The Rust Programming Language"), ("repo:github.com/rust-lang/rustlings", "rustlings")]
    show = {"objectID": "2", "author": "me", "title": "Show HN: my Rust course", "url": "https://github.com/me/rust-course"}
    assert source._mentions_from_hit(show) == []
