import time

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import Settings, get_settings
from app.db import Base
from app.main import app, get_db, get_http, get_relevance_embedder, get_sources
from app.models import MentionScore, Search, SearchResult
from app.sources.base import RawMention, Source, Tier
from app.youtube_links import watch_url

GIT = "aaaaaaaaaaa"  # a relevant video, recommended twice
CAT = "bbbbbbbbbbb"  # a popular video about something else
OLD = "ccccccccccc"  # relevant but people say it's outdated
GONE = "ddddddddddd"  # deleted from YouTube
COURSE = "PLabcdefghijklmnopqrstuvwxyz012345"  # a playlist

YOUTUBE = {
    GIT: {"title": "Undo a git commit: git reset vs git revert", "channelTitle": "Git Guide", "duration": "PT9M"},
    CAT: {"title": "Funny cats compilation", "channelTitle": "Cats", "duration": "PT20M"},
    OLD: {"title": "Undo git commit (old way)", "channelTitle": "Old Tutorials", "duration": "PT5M"},
}


def mention(video_id, author, text, tier=Tier.VOTED, source="hackernews"):
    return RawMention(video_id=video_id, source=source, site=f"{source}.example", tier=tier,
                      url=f"https://{source}.example/{video_id}/{author}", text_snippet=text, author=author)


class Fake(Source):
    name, tier = "fake", Tier.VOTED

    def __init__(self):
        self.calls = 0

    async def search(self, query, topic):
        self.calls += 1
        return [
            mention(GIT, "ann", "This git video is great, explains how to undo a commit with reset and revert"),
            mention(GIT, "ann", "Seriously, this git undo commit video is great"),  # same person again
            mention(GIT, "bob", "Highly recommend for undoing a git commit", source="stackexchange"),
            *[mention(CAT, f"fan{i}", "great cats, love it") for i in range(8)],
            mention(OLD, "cy", "this undo git commit video is outdated, avoid it"),
            mention(OLD, "di", "outdated, git changed since, don't follow it"),
            mention(GONE, "ed", "great video on how to undo a git commit"),
            mention(COURSE, "fay", "Full git course, undo commit chapter is great", tier=Tier.CURATED),
        ]


def youtube_handler(request: httpx.Request) -> httpx.Response:
    ids = request.url.params["id"].split(",")
    if request.url.path.endswith("/playlists"):
        items = [{"id": i, "snippet": {"title": "Git course: commits, undo and branches", "channelTitle": "Uni"},
                  "contentDetails": {"itemCount": 12}} for i in ids]
    else:
        items = [{"id": i, "snippet": {"title": YOUTUBE[i]["title"], "channelTitle": YOUTUBE[i]["channelTitle"],
                                       "publishedAt": "2025-01-01T00:00:00Z"},
                  "contentDetails": {"duration": YOUTUBE[i]["duration"], "caption": "true"},
                  "statistics": {"viewCount": "1000"}} for i in ids if i in YOUTUBE]
    return httpx.Response(200, json={"items": items})


@pytest.fixture
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    fake = Fake()
    settings = Settings(_env_file=None, youtube_api_key="test-key", transcript_jumps=False)

    def db():
        with Session(engine, expire_on_commit=False) as s:
            yield s

    async def http():
        async with httpx.AsyncClient(transport=httpx.MockTransport(youtube_handler)) as c:
            yield c

    app.dependency_overrides.update({
        get_settings: lambda: settings, get_db: db, get_http: http,
        get_sources: lambda: [fake], get_relevance_embedder: lambda: None,
    })
    yield TestClient(app), fake, engine, settings
    app.dependency_overrides.clear()


def test_results_are_ranked_and_saved(env):
    client, fake, engine, _ = env
    body = client.get("/api/search", params={"q": "how to undo a git commit"}).json()
    order = [r["video_id"] for r in body["results"]]
    assert body["cached"] is False and fake.calls == 1
    assert order[0] in (GIT, COURSE)
    assert GONE not in order  # deleted videos never show
    assert CAT not in order or order.index(CAT) > order.index(GIT)  # popular but off topic
    assert order.index(OLD) > order.index(GIT)  # criticized
    git = next(r for r in body["results"] if r["video_id"] == GIT)
    assert git["recommenders"] == 2  # ann counted once
    assert git["url"] == watch_url(GIT)
    assert git["title"].startswith("Undo a git commit") and git["duration_s"] == 540
    assert git["view_count"] == 1000  # shown on the card as "1K views"
    assert git["why"].startswith("Recommended by 2 people") and git["quotes"]
    old = next(r for r in body["results"] if r["video_id"] == OLD)
    assert old["warnings"]
    course = next(r for r in body["results"] if r["video_id"] == COURSE)
    assert course["is_playlist"] and course["item_count"] == 12 and "curated list" in course["why"]
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(SearchResult)) == len(order)
        assert s.scalar(select(func.count()).select_from(MentionScore)) > 0


def test_repeat_query_is_answered_from_cache_fast(env):
    client, fake, engine, _ = env
    first = client.get("/api/search", params={"q": "how to undo a git commit"}).json()
    start = time.perf_counter()
    again = client.get("/api/search", params={"q": "How to undo a  GIT commit"}).json()  # same after normalising
    assert time.perf_counter() - start < 1.0
    assert again["cached"] is True and fake.calls == 1
    assert [r["video_id"] for r in again["results"]] == [r["video_id"] for r in first["results"]]
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(Search)) == 1


def test_fresh_flag_searches_again(env):
    client, fake, _, _ = env
    client.get("/api/search", params={"q": "undo git commit"})
    body = client.get("/api/search", params={"q": "undo git commit", "fresh": "true"}).json()
    assert body["cached"] is False and fake.calls == 2


def test_old_cache_is_not_used(env):
    client, fake, _, settings = env
    settings.cache_ttl_seconds = 0
    client.get("/api/search", params={"q": "undo git commit"})
    client.get("/api/search", params={"q": "undo git commit"})
    assert fake.calls == 2


@pytest.mark.parametrize("q", ["", " ", "a", "   b  "])
def test_too_short_query_is_rejected(env, q):
    client, fake, _, _ = env
    assert client.get("/api/search", params={"q": q}).status_code == 422
    assert fake.calls == 0


def test_works_without_youtube_key(env):
    client, _, _, settings = env
    settings.youtube_api_key = ""
    body = client.get("/api/search", params={"q": "how to undo a git commit"}).json()
    assert body["results"] and body["results"][0]["title"] is None
    assert {"name": "youtube", "skipped": "no YouTube key in .env"} in body["sources"]


def test_youtube_failure_still_returns_results(env):
    client, _, _, _ = env

    async def broken():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(403))) as c:
            yield c

    app.dependency_overrides[get_http] = broken
    body = client.get("/api/search", params={"q": "how to undo a git commit"}).json()
    assert body["results"]
    assert any(s.get("name") == "youtube" and "skipped" in s for s in body["sources"])


def test_search_with_a_failed_source_is_not_reused(env):
    client, fake, _, _ = env

    class Down(Source):
        name, tier = "hackernews", Tier.VOTED

        async def search(self, query, topic):
            raise httpx.ConnectError("down")

    app.dependency_overrides[get_sources] = lambda: [fake, Down()]
    first = client.get("/api/search", params={"q": "undo git commit"}).json()
    assert any(s.get("name") == "hackernews" and "skipped" in s for s in first["sources"])
    again = client.get("/api/search", params={"q": "undo git commit"}).json()
    assert again["cached"] is False and fake.calls == 2


def test_claude_mode_labels_are_used(env):
    from tests.test_claude_mode import fake

    from app.main import get_claude_client

    client, _, engine, settings = env
    settings.ai_mode, settings.anthropic_api_key = "claude", "test-key"
    # Claude says the "outdated" video is fine and the cats video is advanced.
    answer = {"mentions": [{"id": i, "vote": "for"} for i in range(16)], "videos": [{"id": 2, "level": "advanced"}]}
    claude = fake(answer=answer)
    app.dependency_overrides[get_claude_client] = lambda: claude
    body = client.get("/api/search", params={"q": "how to undo a git commit"}).json()
    old = next(r for r in body["results"] if r["video_id"] == OLD)
    assert old["warnings"] == [] and old["recommenders"] == 2
    assert len(claude.messages.calls) == 1
    with Session(engine) as s:
        assert set(s.scalars(select(MentionScore.model))) == {"claude-haiku-5-5"}


def test_claude_mode_off_uses_rules(env):
    from tests.test_claude_mode import fake

    from app.main import get_claude_client

    client, _, engine, _ = env
    claude = fake(answer={"mentions": [], "videos": []})
    app.dependency_overrides[get_claude_client] = lambda: claude
    client.get("/api/search", params={"q": "how to undo a git commit"})
    assert claude.messages.calls == []
    with Session(engine) as s:
        assert set(s.scalars(select(MentionScore.model))) == {"rules-v1"}


def test_shared_timestamp_becomes_the_start_time(env):
    client, fake, _, _ = env

    class Timed(Source):
        name, tier = "timed", Tier.VOTED

        async def search(self, query, topic):
            raw = mention(GIT, "gus", "This part at 2:05 explains git revert well, great", source="timed")
            raw.start_s = 125
            return [raw]

    app.dependency_overrides[get_sources] = lambda: [fake, Timed()]
    body = client.get("/api/search", params={"q": "how to undo a git commit"}).json()
    git = next(r for r in body["results"] if r["video_id"] == GIT)
    assert git["jump_to_s"] == 125 and git["url"] == f"https://youtu.be/{GIT}?t=125"
    course = next(r for r in body["results"] if r["video_id"] == COURSE)
    assert course["jump_to_s"] is None


def test_caption_moment_sets_the_start_time(env, monkeypatch):
    from app import transcripts

    client, _, _, settings = env
    settings.transcript_jumps = True
    talk = [{"s": 0, "t": "intro"}, {"s": 95, "t": "to undo a git commit use git revert"}]
    monkeypatch.setattr(transcripts, "fetch_transcript", lambda vid: talk if vid == GIT else [])
    body = client.get("/api/search", params={"q": "how to undo a git commit"}).json()
    git = next(r for r in body["results"] if r["video_id"] == GIT)
    assert git["jump_to_s"] == 95 and git["url"].endswith("?t=95")
    assert all(r["jump_to_s"] is None for r in body["results"] if r["video_id"] != GIT)


def test_youtube_failure_alone_still_reuses_the_saved_search(env):
    client, fake, _, _ = env

    async def broken():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(403))) as c:
            yield c

    app.dependency_overrides[get_http] = broken
    client.get("/api/search", params={"q": "undo git commit"})
    again = client.get("/api/search", params={"q": "undo git commit"}).json()
    assert again["cached"] is True and fake.calls == 1


def test_books_and_courses_are_ranked_next_to_videos(env):
    client, fake, engine, _ = env
    book = "book:amazon.com/dp/1593275099"

    class Picks(Source):
        name, tier = "picks", Tier.VOTED

        async def search(self, query, topic):
            return [
                RawMention(video_id=book, source="picks", site="reddit.com/r/git", tier=Tier.VOTED,
                           url=f"https://reddit.example/{author}", author=author, title="Pro Git: undo a commit and more",
                           text_snippet="Pro Git explains how to undo a git commit better than any video")
                for author in ("hal", "ivy", "jo")
            ]

    app.dependency_overrides[get_sources] = lambda: [fake, Picks()]
    body = client.get("/api/search", params={"q": "how to undo a git commit"}).json()
    card = next(r for r in body["results"] if r["video_id"] == book)
    assert card["kind"] == "book" and card["url"] == "https://amazon.com/dp/1593275099"
    assert card["title"] == "Pro Git: undo a commit and more" and card["recommenders"] == 3
    assert not card["is_playlist"] and card["jump_to_s"] is None
    git = next(r for r in body["results"] if r["video_id"] == GIT)
    assert git["kind"] == "video"


def test_comments_and_captions_wait_together_not_one_after_the_other(env, monkeypatch):
    import asyncio

    from app import transcripts

    client, _, _, settings = env
    settings.transcript_jumps = True

    def slow_captions(vid):
        time.sleep(0.4)  # YouTube taking its time on the captions
        return [{"s": 95, "t": "to undo a git commit use git revert"}] if vid == GIT else []

    async def slow_youtube(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/commentThreads"):
            await asyncio.sleep(0.4)  # ...and on the comments
            return httpx.Response(200, json={"items": []})
        return youtube_handler(request)

    async def http():
        async with httpx.AsyncClient(transport=httpx.MockTransport(slow_youtube)) as c:
            yield c

    monkeypatch.setattr(transcripts, "fetch_transcript", slow_captions)
    app.dependency_overrides[get_http] = http
    body = client.get("/api/search", params={"q": "how to undo a git commit"}).json()
    assert 0.4 <= body["timings"]["comments_and_captions"] < 0.75  # the slower of the two, not 0.8
    git = next(r for r in body["results"] if r["video_id"] == GIT)
    assert git["jump_to_s"] == 95


@pytest.fixture
def stream(env):
    """env, plus the session and web client makers the streaming search uses."""
    import contextlib

    from app.main import get_http_maker, get_session_maker

    client, fake, engine, settings = env

    @contextlib.contextmanager
    def session():
        with Session(engine, expire_on_commit=False) as s:
            yield s

    app.dependency_overrides[get_session_maker] = lambda: session
    app.dependency_overrides[get_http_maker] = lambda: lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(youtube_handler))
    return client, fake, engine, settings


def pages(client, q):
    import json

    response = client.get("/api/search/stream", params={"q": q})
    assert response.status_code == 200 and response.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in response.text.splitlines() if line]


class SlowWeb(Source):
    """Named like the real web search, which is slow; answers after the quick sources."""
    name, tier = "websearch", Tier.ARTICLE

    async def search(self, query, topic):
        import asyncio

        await asyncio.sleep(0.5)
        return [mention(OLD, "web", "a good undo git commit tutorial", source="websearch")]


def test_stream_sends_quick_results_first_then_the_full_list(stream):
    client, fake, _, _ = stream
    app.dependency_overrides[get_sources] = lambda: [fake, SlowWeb()]
    first, full = pages(client, "how to undo a git commit")
    assert first["final"] is False and full["final"] is True
    assert GIT in [r["video_id"] for r in first["results"]]  # from the quick source
    assert first["results"][0]["title"]  # YouTube details already there
    sites = lambda page: {site for r in page["results"] for site in r["sites"]}  # noqa: E731
    assert "websearch.example" not in sites(first) and "websearch.example" in sites(full)
    assert full["timings"]["sources"] >= 0.5


def test_stream_sends_one_page_when_every_source_is_quick(stream):
    client, _, _, _ = stream
    only = pages(client, "how to undo a git commit")
    assert len(only) == 1 and only[0]["final"] is True and only[0]["results"]


def test_stream_of_a_saved_search_is_one_full_page(stream):
    client, fake, _, _ = stream
    app.dependency_overrides[get_sources] = lambda: [fake, SlowWeb()]
    pages(client, "how to undo a git commit")
    again = pages(client, "how to undo a git commit")
    assert len(again) == 1 and again[0]["cached"] is True and again[0]["final"] is True


def test_stream_reports_a_failed_search_on_its_last_line(stream):
    from app.main import get_session_maker

    client, _, _, _ = stream

    def broken():
        raise RuntimeError("database down")

    app.dependency_overrides[get_session_maker] = lambda: broken
    assert pages(client, "how to undo a git commit") == [{"error": "RuntimeError"}]


def test_level_found_on_a_new_video_reaches_the_card(env, monkeypatch):
    # a video seen for the first time: its row is new, and the level must still be saved
    monkeypatch.setitem(YOUTUBE, GIT, {**YOUTUBE[GIT], "title": "Undo a git commit for beginners"})
    client, *_ = env
    body = client.get("/api/search", params={"q": "how to undo a git commit"}).json()
    git = next(r for r in body["results"] if r["video_id"] == GIT)
    assert git["level"] == "beginner"


def test_first_results_carry_the_same_level_guesses_as_the_full_list(stream, monkeypatch):
    """Levels used to show 0 on the first results and jump to their counts when the full list came."""
    from app.pipeline import results

    class SameForAll:  # a stand-in model: every text matches the query
        def encode(self, texts):
            return [[1.0] for _ in texts]

    client, fake, _, _ = stream
    app.dependency_overrides[get_sources] = lambda: [fake, SlowWeb()]
    app.dependency_overrides[get_relevance_embedder] = lambda: SameForAll()
    monkeypatch.setattr(results, "guess_levels", lambda texts, model: {i: "beginner" for i in texts})
    first, full = pages(client, "how to undo a git commit")
    assert first["final"] is False
    git = next(r for r in first["results"] if r["video_id"] == GIT)
    assert git["level"] == "beginner" and git["level_basis"] == "guessed"


def test_comments_are_read_while_web_search_is_still_running(stream):
    """The first results' best matches get their comments read during the web search wait,
    so the full list doesn't wait for YouTube comments again."""
    import asyncio

    from app.main import get_http_maker

    client, fake, _, _ = stream
    asked: list[str] = []

    class SlowerWeb(SlowWeb):
        async def search(self, query, topic):
            await asyncio.sleep(1.0)
            return await super().search(query, topic)

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/commentThreads"):
            asked.append(request.url.params["videoId"])
            await asyncio.sleep(0.4)  # YouTube comments are slow
            return httpx.Response(200, json={"items": []})
        return youtube_handler(request)

    app.dependency_overrides[get_sources] = lambda: [fake, SlowerWeb()]
    app.dependency_overrides[get_http_maker] = lambda: lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))
    first, full = pages(client, "how to undo a git commit")
    assert first["final"] is False
    assert full["timings"]["comments_and_captions"] < 0.3  # already read while web search ran
    assert GIT in asked and asked.count(GIT) == 1  # read once, then reused from the cache


def test_new_searches_are_limited_per_visitor_but_saved_ones_are_free(env):
    client, _, _, settings = env
    settings.new_searches_per_visitor = 2
    assert client.get("/api/search", params={"q": "how to undo a git commit"}).status_code == 200
    assert client.get("/api/search", params={"q": "git rebase"}).status_code == 200
    refused = client.get("/api/search", params={"q": "git stash"})
    assert refused.status_code == 429 and "already ran" in refused.json()["detail"]
    assert int(refused.headers["Retry-After"]) > 0
    for _ in range(5):  # asked before: answered from the saved results, never refused
        assert client.get("/api/search", params={"q": "git rebase"}).status_code == 200
    assert client.get("/api/search", params={"q": "git rebase", "fresh": "true"}).status_code == 429
    other = client.get("/api/search", params={"q": "git stash"}, headers={"x-real-ip": "203.0.113.9"})
    assert other.status_code == 200  # someone else still can


def test_the_whole_site_has_an_hourly_ceiling(env):
    client, _, _, settings = env
    settings.new_searches_per_hour = 1
    assert client.get("/api/search", params={"q": "how to undo a git commit"}).status_code == 200
    second = client.get("/api/search", params={"q": "git stash"}, headers={"x-real-ip": "203.0.113.9"})
    assert second.status_code == 429


def test_stream_refuses_over_the_limit_before_streaming(stream):
    client, _, _, settings = stream
    settings.new_searches_per_visitor = 1
    pages(client, "how to undo a git commit")
    refused = client.get("/api/search/stream", params={"q": "git stash"})
    assert refused.status_code == 429 and refused.json()["detail"].startswith("Lots of new searches")
    assert len(pages(client, "how to undo a git commit")) == 1  # the saved one still opens


def test_country_must_be_two_letters(env):
    client, _, _, _ = env
    assert client.get("/api/search", params={"q": "git stash", "country": "<s"}).status_code == 422
