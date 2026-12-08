import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models import Video
from app.youtube_meta import fetch_metadata, is_watchable, parse_duration

VIDEO = "dQw4w9WgXcQ"
DELETED = "aaaaaaaaaaa"
PLAYLIST = "PL4cUxeGkcC9goXbgTDQ0n_4TBzOO0ocPR"

# Shaped like real YouTube Data API v3 responses (fields trimmed).
VIDEO_ITEM = {
    "id": VIDEO,
    "snippet": {"title": "Git in 1 hour", "channelId": "UC1", "channelTitle": "Mosh",
                "publishedAt": "2019-05-01T12:00:00Z", "thumbnails": {"medium": {"url": "https://i.ytimg.com/m.jpg"}}},
    "contentDetails": {"duration": "PT1H2M3S", "caption": "true", "regionRestriction": {"blocked": ["DE"]}},
    "statistics": {"viewCount": "1234567"},
}
PLAYLIST_ITEM = {
    "id": PLAYLIST,
    "snippet": {"title": "Git & GitHub for beginners", "channelId": "UC2", "channelTitle": "Net Ninja",
                "publishedAt": "2020-01-01T00:00:00Z", "thumbnails": {"default": {"url": "https://i.ytimg.com/d.jpg"}}},
    "contentDetails": {"itemCount": 12},
}


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def youtube(calls):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        ids = request.url.params["id"].split(",")
        known = {VIDEO: VIDEO_ITEM, PLAYLIST: PLAYLIST_ITEM}
        if request.url.path.endswith("/videos"):
            items = [known[i] if i in known else {**VIDEO_ITEM, "id": i} for i in ids if i != DELETED]
        else:
            items = [known[i] for i in ids if i in known]
        return httpx.Response(200, json={"items": items})

    return handler


def fetch(session, ids, calls=None, force=False):
    calls = [] if calls is None else calls

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(youtube(calls))) as client:
            return await fetch_metadata(session, client, "test-key", ids, force=force)

    return asyncio.run(go())


def test_video_fields_are_saved(session):
    v = fetch(session, [VIDEO])[VIDEO]
    assert (v.status, v.title, v.channel, v.duration_s, v.view_count) == ("ok", "Git in 1 hour", "Mosh", 3723, 1234567)
    assert v.has_captions is True and v.region_restriction == {"blocked": ["DE"]}
    assert v.thumbnail_url == "https://i.ytimg.com/m.jpg" and v.published_at.year == 2019


def test_deleted_video_is_marked_removed(session):
    rows = fetch(session, [VIDEO, DELETED])
    assert rows[DELETED].status == "removed" and rows[VIDEO].status == "ok"


def test_playlists_use_the_playlists_endpoint(session):
    calls = []
    p = fetch(session, [PLAYLIST, VIDEO], calls)[PLAYLIST]
    assert sorted(c.url.path.rsplit("/", 1)[1] for c in calls) == ["playlists", "videos"]
    assert (p.status, p.item_count, p.title, p.duration_s) == ("ok", 12, "Git & GitHub for beginners", None)


def test_sixty_ids_use_two_calls(session):
    calls = []
    ids = [f"vid{i:08d}" for i in range(60)]
    rows = fetch(session, ids, calls)
    assert len(calls) == 2 and len(rows) == 60
    assert [len(c.url.params["id"].split(",")) for c in calls] == [50, 10]


def test_fresh_rows_are_not_fetched_again(session):
    fetch(session, [VIDEO])
    calls = []
    fetch(session, [VIDEO], calls)
    assert calls == []


def test_old_rows_are_refreshed(session):
    fetch(session, [VIDEO])
    session.get(Video, VIDEO).meta_fetched_at = datetime.now(UTC) - timedelta(days=30)
    session.commit()
    calls = []
    fetch(session, [VIDEO], calls)
    assert len(calls) == 1


def test_api_key_and_parts_are_sent(session):
    calls = []
    fetch(session, [VIDEO], calls)
    params = calls[0].url.params
    assert calls[0].headers["X-Goog-Api-Key"] == "test-key" and params["part"] == "snippet,contentDetails,statistics"
    assert "test-key" not in str(calls[0].url)  # never in the URL, which httpx logs and errors print


def test_empty_list_makes_no_call(session):
    calls = []
    assert fetch(session, [], calls) == {} and calls == []


def test_quota_error_is_raised(session):
    async def go():
        transport = httpx.MockTransport(lambda r: httpx.Response(403, json={"error": {"message": "quotaExceeded"}}))
        async with httpx.AsyncClient(transport=transport) as client:
            await fetch_metadata(session, client, "k", [VIDEO])

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(go())


@pytest.mark.parametrize(
    ("iso", "seconds"), [("PT1H2M3S", 3723), ("PT45S", 45), ("PT10M", 600), ("P1DT1S", 86401), ("P0D", None), ("", None)]
)
def test_parse_duration(iso, seconds):
    assert parse_duration(iso) == seconds


def test_is_watchable_respects_removed_and_region_blocks():
    ok = Video(video_id=VIDEO, status="ok", region_restriction={"blocked": ["DE"]})
    only_us = Video(video_id=VIDEO, status="ok", region_restriction={"allowed": ["US"]})
    assert is_watchable(ok) and is_watchable(ok, "eg") and not is_watchable(ok, "de")
    assert is_watchable(only_us, "US") and not is_watchable(only_us, "EG")
    assert not is_watchable(Video(video_id=DELETED, status="removed"))


def test_escaped_titles_are_decoded(session):
    item = {**VIDEO_ITEM, "id": "esc00000000",
            "snippet": {**VIDEO_ITEM["snippet"], "title": "Kotlin &amp; XML Full Tutorial", "channelTitle": "Tom &#39;s"}}

    def handler(request):
        return httpx.Response(200, json={"items": [item]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await fetch_metadata(session, client, "test-key", ["esc00000000"])

    v = asyncio.run(go())["esc00000000"]
    assert (v.title, v.channel) == ("Kotlin & XML Full Tutorial", "Tom 's")


def test_titles_escaped_twice_are_fully_decoded():
    from app.youtube_meta import decode_text

    assert decode_text("Salary Negotiation: More Money &amp;amp; A Better Offer") == "Salary Negotiation: More Money & A Better Offer"
    assert decode_text("Tom &amp; Jerry") == "Tom & Jerry"
    assert decode_text(None) is None


def test_rows_saved_before_summaries_are_fetched_again_once(session):
    fetch(session, [VIDEO])
    assert session.get(Video, VIDEO).summary is not None  # [] or bullets, never None after a fetch
    session.get(Video, VIDEO).summary = None  # as saved before this column existed
    session.commit()
    calls = []
    fetch(session, [VIDEO], calls)
    assert len(calls) == 1


def test_rows_saved_before_like_counts_are_fetched_again(session):
    fetch(session, [VIDEO])
    row = session.get(Video, VIDEO)
    row.meta_fetched_at = datetime(2026, 12, 7, tzinfo=UTC)
    session.commit()
    calls = []
    fetch(session, [VIDEO], calls)
    assert len(calls) == 1
