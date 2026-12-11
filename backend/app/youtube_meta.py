"""Fetch titles, length, channel and availability from the YouTube Data API.

Sources only give us IDs. Before ranking, every ID gets a `videos` row:
  - videos:    videos.list    (part=snippet,contentDetails,statistics)
  - playlists: playlists.list (part=snippet,contentDetails)
Both take up to 50 IDs per call and cost 1 quota unit per call (10,000 a day free).

An ID the API doesn't return is deleted or private, so it's saved with status
"removed" and later dropped from results. Rows fetched in the last REFRESH_DAYS
are reused without calling the API, so a repeat search costs no quota.
"""

import html
import logging
import re
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Video
from app.summary import summarize
from app.youtube_links import is_playlist

log = logging.getLogger(__name__)

API = "https://www.googleapis.com/youtube/v3"
BATCH = 50
REFRESH_DAYS = 7

_DURATION_RE = re.compile(r"P(?:(?P<d>\d+)D)?(?:T(?:(?P<h>\d+)H)?(?:(?P<m>\d+)M)?(?:(?P<s>\d+)S)?)?")


def parse_duration(iso: str | None) -> int | None:
    """'PT1H2M3S' -> 3723 seconds. Live streams report 'P0D' -> None."""
    match = _DURATION_RE.fullmatch(iso or "")
    if not match:
        return None
    d, h, m, s = (int(match.group(g) or 0) for g in "dhms")
    total = d * 86400 + h * 3600 + m * 60 + s
    return total or None


def _parse_time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def _thumbnail(snippet: dict) -> str | None:
    thumbs = snippet.get("thumbnails") or {}
    for size in ("medium", "high", "default"):
        if size in thumbs:
            return thumbs[size].get("url")
    return None


async def fetch_metadata(
    session: Session, client: httpx.AsyncClient, api_key: str, ids: list[str], *, force: bool = False
) -> dict[str, Video]:
    """Make sure every ID has a fresh `videos` row, and return them all by ID."""
    ids = list(dict.fromkeys(ids))  # unique, keep order
    rows = {v.video_id: v for v in session.scalars(select(Video).where(Video.video_id.in_(ids)))} if ids else {}
    fresh_after = datetime.now(UTC) - timedelta(days=REFRESH_DAYS)
    stale = [i for i in ids if force or i not in rows or not _is_fresh(rows[i], fresh_after)]

    videos = [i for i in stale if not is_playlist(i)]
    playlists = [i for i in stale if is_playlist(i)]
    calls = 0
    for kind, batch_ids in [("videos", videos), ("playlists", playlists)]:
        for start in range(0, len(batch_ids), BATCH):
            chunk = batch_ids[start:start + BATCH]
            items = await _list(client, api_key, kind, chunk)
            calls += 1
            by_id = {item["id"]: item for item in items}
            for youtube_id in chunk:
                row = rows.get(youtube_id) or Video(video_id=youtube_id)
                _fill(row, by_id.get(youtube_id), kind)
                # merge() returns the copy the session saves; keep that one, or later changes to the
                # row (the level found while ranking) are made on a copy nobody saves.
                rows[youtube_id] = session.merge(row)
    session.commit()
    if stale:
        log.info("youtube: refreshed %d of %d IDs in %d calls", len(stale), len(ids), calls)
    return {i: rows[i] for i in ids}


COUNTS_SINCE = datetime(2026, 12, 8, 13, 0, tzinfo=UTC)  # when like_count and comment_count started being saved
SUMMARY_SINCE = datetime(2026, 12, 9, 14, 0, tzinfo=UTC)  # when summaries stopped quoting socials and channel blurbs


def _is_fresh(row: Video, fresh_after: datetime) -> bool:
    fetched = row.meta_fetched_at
    if fetched is None or (row.status == "ok" and row.summary is None):  # saved before summaries existed
        return False
    if fetched.tzinfo is None:  # SQLite drops the timezone
        fetched = fetched.replace(tzinfo=UTC)
    if fetched < COUNTS_SINCE and len(row.video_id) == 11 and row.like_count is None and row.comment_count is None:
        return False  # saved before likes and comment totals were kept
    if fetched < SUMMARY_SINCE and row.status == "ok" and row.summary:
        return False  # its "what's in it" may be sales talk: read the description again (1 unit per 50 videos)
    return fetched > fresh_after


async def _list(client: httpx.AsyncClient, api_key: str, kind: str, ids: list[str]) -> list[dict]:
    part = "snippet,contentDetails,statistics" if kind == "videos" else "snippet,contentDetails"
    response = await client.get(
        f"{API}/{kind}",
        params={"part": part, "id": ",".join(ids), "maxResults": BATCH},
        headers={"X-Goog-Api-Key": api_key},  # in a header, not the URL, so the key never shows up in logs or errors
        timeout=20,
    )
    response.raise_for_status()
    return response.json().get("items", [])


def decode_text(value: str | None) -> str | None:
    """Some titles arrive HTML-escaped ("Kotlin &amp; XML"), some twice ("&amp;amp;");
    the page shows text as-is, so decode until nothing changes."""
    for _ in range(3):
        if not value or "&" not in value:
            break
        decoded = html.unescape(value)
        if decoded == value:
            break
        value = decoded
    return value


def _fill(row: Video, item: dict | None, kind: str) -> None:
    row.meta_fetched_at = datetime.now(UTC)
    if item is None:
        row.status = "removed"  # deleted, private, or a mistyped ID: the API leaves these out
        return
    snippet = item.get("snippet") or {}
    details = item.get("contentDetails") or {}
    row.status = "ok"
    row.title = decode_text(snippet.get("title"))
    row.channel_id = snippet.get("channelId")
    row.channel = decode_text(snippet.get("channelTitle"))
    row.published_at = _parse_time(snippet.get("publishedAt"))
    row.thumbnail_url = _thumbnail(snippet)
    row.summary = summarize(decode_text(snippet.get("description")), row.title)
    if kind == "videos":
        row.duration_s = parse_duration(details.get("duration"))
        row.has_captions = details.get("caption") == "true"
        row.region_restriction = details.get("regionRestriction")
        stats = item.get("statistics") or {}
        row.view_count = _count(stats.get("viewCount"))
        row.like_count = _count(stats.get("likeCount"))  # missing when the creator hides likes
        row.comment_count = _count(stats.get("commentCount"))  # missing when comments are off
    else:
        row.item_count = details.get("itemCount")
        if row.item_count == 0:
            row.status = "removed"  # an empty playlist has nothing to watch


def _count(value) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def is_watchable(video: Video, country: str | None = None) -> bool:
    """False for removed videos and, when a country is given, videos blocked there."""
    if video.status != "ok":
        return False
    restriction = video.region_restriction or {}
    if country:
        country = country.upper()
        if country in (restriction.get("blocked") or []):
            return False
        if "allowed" in restriction and country not in restriction["allowed"]:
            return False
    return True


async def _main(ids: list[str]) -> None:
    """Live check: python -m app.youtube_meta dQw4w9WgXcQ PL4cUxeGkcC9goXbgTDQ0n_4TBzOO0ocPR"""
    from app.config import get_settings
    from app.db import SessionLocal

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    settings = get_settings()
    if not settings.youtube_api_key:
        print("skipped: set YOUTUBE_API_KEY in .env")
        return
    async with httpx.AsyncClient() as client:
        with SessionLocal() as session:
            try:
                rows = await fetch_metadata(session, client, settings.youtube_api_key, ids, force=True)
            except httpx.HTTPStatusError as error:
                try:
                    reason = error.response.json().get("error", {}).get("message", "")
                except ValueError:
                    reason = ""
                print(f"YouTube said {error.response.status_code}: {reason}")
                print("403 usually means YouTube Data API v3 isn't enabled for this key's Google Cloud project.")
                return
            for video_id, v in rows.items():
                size = f"{v.item_count} videos" if v.item_count is not None else f"{v.duration_s}s"
                print(f"{video_id:<36} {v.status:<8} {size:<12} captions={v.has_captions} {v.channel!s:<20} {v.title}")


if __name__ == "__main__":
    import asyncio
    import sys

    asyncio.run(_main(sys.argv[1:] or ["dQw4w9WgXcQ", "PL4cUxeGkcC9goXbgTDQ0n_4TBzOO0ocPR", "aaaaaaaaaaa"]))
