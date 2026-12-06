import asyncio
import time

import pytest
from sqlalchemy import create_engine, delete
from sqlalchemy.orm import Session

from app import transcripts
from app.db import Base
from app.models import ApiCache
from app.transcripts import best_moment, find_moments


def segs(*pairs):
    return [{"s": s, "t": t} for s, t in pairs]


TALK = segs((0, "hi everyone welcome back"), (15, "today we look at git"), (60, "first the basics of commits"),
            (300, "now if you pushed a bad commit"), (310, "you can use git revert to undo it safely"),
            (400, "thanks for watching"))


def test_finds_the_window_with_the_query_words():
    assert best_moment("git revert a pushed commit", TALK) == 300


def test_one_word_query_never_jumps():
    assert best_moment("git", TALK) is None


def test_weak_match_or_start_of_video_gives_no_jump():
    assert best_moment("docker compose volumes", TALK) is None
    assert best_moment("welcome git", segs((0, "welcome to git"), (100, "other"))) is None


def test_empty_transcript():
    assert best_moment("git revert", []) is None


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def test_find_moments_caches_and_survives_failures(session):
    calls = []

    def fetcher(video_id):
        calls.append(video_id)
        if video_id == "broken00000":
            raise ConnectionError("blocked")
        return TALK if video_id == "talk0000000" else []

    ids = ["talk0000000", "broken00000", "nocaption00"]
    assert asyncio.run(find_moments(session, "git revert pushed commit", ids, fetcher)) == {"talk0000000": 300}
    assert asyncio.run(find_moments(session, "git revert pushed commit", ids, fetcher)) == {"talk0000000": 300}
    assert calls.count("talk0000000") == 1 and calls.count("nocaption00") == 1  # cached, even "no captions"
    assert calls.count("broken00000") == 2  # failures aren't cached, so they're retried


def test_slow_video_is_skipped(session, monkeypatch):
    monkeypatch.setattr(transcripts, "PER_VIDEO_TIMEOUT_S", 0.2)

    def slow(video_id):
        time.sleep(1)
        return TALK

    start = time.perf_counter()
    assert asyncio.run(find_moments(session, "git revert pushed commit", ["slow0000000"], slow)) == {}
    assert time.perf_counter() - start < 1.5


def test_videos_are_fetched_in_parallel(session):
    talk = segs((0, "intro"), (120, "to revert a pushed git commit run git revert"))

    def slow(video_id):
        time.sleep(0.5)
        return talk

    ids = ["par00000001", "par00000002", "par00000003"]
    start = time.perf_counter()
    moments = asyncio.run(find_moments(session, "git revert pushed commit", ids, slow))
    assert time.perf_counter() - start < 1.2  # 3 x 0.5 s one after another would take 1.5 s
    assert moments == dict.fromkeys(ids, 120)


def test_blocked_network_pauses_captions(session, monkeypatch):
    monkeypatch.setattr(transcripts, "_paused_until", 0.0)
    calls = []

    def blocked(video_id):
        calls.append(video_id)
        raise transcripts.CaptionsBlocked(video_id)

    assert asyncio.run(find_moments(session, "git revert pushed commit", ["aaaaaaaaaaa"], blocked)) == {}
    assert asyncio.run(find_moments(session, "git revert pushed commit", ["bbbbbbbbbbb"], blocked)) == {}
    assert calls == ["aaaaaaaaaaa"]  # the second search didn't ask YouTube again

    monkeypatch.setattr(transcripts, "_paused_until", 0.0)  # a server restart forgets the pause in memory...
    assert asyncio.run(find_moments(session, "git revert pushed commit", ["ccccccccccc"], blocked)) == {}
    assert calls == ["aaaaaaaaaaa"]  # ...but the database still remembers it

    monkeypatch.setattr(transcripts, "_paused_until", 0.0)  # the hour is over
    session.execute(delete(ApiCache).where(ApiCache.source == transcripts.BLOCKED_MARKER))
    assert asyncio.run(find_moments(session, "git revert pushed commit", ["aaaaaaaaaaa"], lambda v: TALK)) == {
        "aaaaaaaaaaa": 300}  # the blocked answer wasn't cached as "no captions"
