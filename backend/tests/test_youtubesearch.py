import asyncio

import httpx

from app.config import Settings
from app.sources.base import Tier
from app.sources.youtubesearch import YouTubeSearchSource
from app.topics import load_topics

SETTINGS = Settings(_env_file=None, youtube_api_key="test-key")
TOPIC = load_topics().default
ITEMS = {"items": [
    {"id": {"kind": "youtube#video", "videoId": "aaaaaaaaaaa"},
     "snippet": {"title": "Super Easy HEALTHY Oatmeal Cookies", "description": "Recipe &amp; tips"}},
    {"id": {"kind": "youtube#channel", "channelId": "UCxyz"}, "snippet": {"title": "A channel"}},
]}


def run(handler, settings=SETTINGS):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await YouTubeSearchSource(client, settings).search("healthy cookies", TOPIC)

    return asyncio.run(go())


def test_youtube_results_become_candidates():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=ITEMS)

    mentions = run(handler)
    assert [m.video_id for m in mentions] == ["aaaaaaaaaaa"]  # the channel result is skipped
    assert mentions[0].tier == Tier.SEARCH
    assert mentions[0].text_snippet == "[Super Easy HEALTHY Oatmeal Cookies] Recipe & tips"
    assert seen[0].url.path.endswith("/search") and seen[0].url.params["q"] == "healthy cookies"
    assert seen[0].headers["X-Goog-Api-Key"] == "test-key" and "key" not in seen[0].url.params


def test_used_up_quota_returns_nothing_instead_of_failing():
    def handler(request):
        return httpx.Response(403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}})

    assert run(handler) == []


def test_needs_a_youtube_key():
    assert not YouTubeSearchSource(httpx.AsyncClient(), Settings(_env_file=None)).is_configured(
        Settings(_env_file=None, youtube_api_key=""))
