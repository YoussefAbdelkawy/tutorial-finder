"""What a YouTube channel says about itself: its description and handle.

A channel's description names the sites and the company behind it ("Eye on Tech
is TechTarget's channel", "articles at theserverside.com"). A page on one of
those sites, or published by that company, is the channel promoting itself, even
when the page's byline is hidden from us. app/ownership.is_self_promotion uses
this text.

channels.list (part=snippet), 1 quota unit per call, one call per channel so each
answer is cached on its own for a month (descriptions rarely change). Never
raises: a channel we couldn't read just has no text.
"""

import asyncio
import logging

import httpx
from sqlalchemy.orm import Session

from app.cache import cached_fetch
from app.youtube_meta import API

log = logging.getLogger(__name__)

SOURCE = "youtube_channels"
CACHE_TTL_S = 30 * 24 * 3600
TOTAL_TIMEOUT_S = 2.5


async def channel_about(
    session: Session | None, client: httpx.AsyncClient, api_key: str, channel_ids: list[str]
) -> dict[str, str]:
    """Channel ID -> its handle and description (lowercase)."""
    ids = sorted({c for c in channel_ids if c})
    if not api_key or not ids:
        return {}

    async def one(channel_id: str) -> dict:
        params = {"part": "snippet", "id": channel_id}

        async def call() -> dict:
            response = await client.get(f"{API}/channels", params=params, timeout=TOTAL_TIMEOUT_S,
                                        headers={"X-Goog-Api-Key": api_key})
            response.raise_for_status()
            return response.json()

        return await (cached_fetch(session, SOURCE, params, call, ttl_seconds=CACHE_TTL_S) if session else call())

    tasks = {asyncio.ensure_future(one(c)): c for c in ids}
    done, pending = await asyncio.wait(tasks, timeout=TOTAL_TIMEOUT_S)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    about: dict[str, str] = {}
    for task in done:
        if task.exception() is not None:
            log.warning("channel %s skipped: %s", tasks[task], type(task.exception()).__name__)
            continue
        for item in task.result().get("items", []):
            snippet = item.get("snippet") or {}
            about[item.get("id", tasks[task])] = " ".join(
                [snippet.get("customUrl") or "", snippet.get("title") or "", snippet.get("description") or ""]
            ).lower()
    return about
