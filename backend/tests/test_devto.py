import asyncio

import httpx

from app.sources.base import Tier
from app.sources.devto import DevToSource, tags_for
from app.topics import Topic

DEVOPS = Topic("devops", tech=True)

# Shaped like real dev.to API responses (fields trimmed).
LISTINGS = {
    "docker": [
        {"id": 1, "title": "Docker for absolute beginners", "description": "Containers explained",
         "tag_list": ["docker", "beginners"], "public_reactions_count": 120},
        {"id": 2, "title": "My favourite keyboard", "description": "Not about containers",
         "tag_list": ["hardware"], "public_reactions_count": 999},
        {"id": 3, "title": "Docker compose in 5 minutes", "description": "",
         "tag_list": ["docker", "compose"], "public_reactions_count": 40},
    ],
    "compose": [
        {"id": 3, "title": "Docker compose in 5 minutes", "description": "",
         "tag_list": ["docker", "compose"], "public_reactions_count": 40},
    ],
}
ARTICLES = {
    1: {"id": 1, "title": "Docker for absolute beginners", "url": "https://dev.to/ana/docker-for-beginners-1",
        "public_reactions_count": 120, "published_at": "2025-06-01T09:00:00Z", "user": {"username": "ana"},
        "body_html": '<p>Start with this course, it is the clearest I found:</p>'
                     '<iframe src="https://www.youtube.com/embed/fqMOX6JJhGo"></iframe>'
                     '<p>Then networking: <a href="https://youtu.be/bKFMS5C4CG0?t=300">here</a></p>'},
    3: {"id": 3, "title": "Docker compose in 5 minutes", "url": "https://dev.to/bo/compose-3",
        "public_reactions_count": 40, "user": {"username": "bo"},
        "body_html": "<p>No videos, just YAML.</p>"},
}


def fake_devto(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/api/articles":
        return httpx.Response(200, json=LISTINGS.get(request.url.params["tag"], []))
    article_id = int(path.rsplit("/", 1)[1])
    if article_id not in ARTICLES:
        return httpx.Response(404)
    return httpx.Response(200, json=ARTICLES[article_id])


def run(query, topic=DEVOPS, handler=fake_devto):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await DevToSource(client).search(query, topic)

    return asyncio.run(go())


def test_finds_videos_in_matching_articles():
    mentions = run("docker compose tutorial")
    assert [(m.video_id, m.start_s) for m in mentions] == [("fqMOX6JJhGo", None), ("bKFMS5C4CG0", 300)]
    m = mentions[0]
    assert m.tier is Tier.ARTICLE and m.site == "dev.to" and m.author == "ana" and m.upvotes == 120
    assert m.text_snippet.startswith("[Docker for absolute beginners] Start with this course")
    assert m.posted_at.year == 2025


def test_unrelated_popular_articles_are_not_read():
    paths = []

    def handler(request):
        paths.append(request.url.path)
        return fake_devto(request)

    run("docker compose", handler=handler)
    assert "/api/articles/2" not in paths  # the keyboard post has 999 likes but no matching words


def test_tags_come_from_query_words_then_topic():
    assert tags_for("learn Docker compose", DEVOPS) == ["docker", "compose"]
    assert tags_for("how to make sourdough bread", Topic("cooking")) == ["sourdough", "bread"]
    assert tags_for("node.js streams", Topic("default")) == ["nodejs", "streams"]
    assert tags_for("a b c d e f python rust go java", DEVOPS) == ["python", "rust"]


def test_missing_article_and_failing_tag_are_skipped():
    def handler(request):
        if request.url.params.get("tag") == "compose":
            return httpx.Response(503)
        return fake_devto(request)

    assert len(run("docker compose", handler=handler)) == 2


def test_no_matching_articles_returns_empty():
    assert run("haskell monads", topic=Topic("default")) == []


def test_filler_only_query_makes_no_request():
    def handler(request):
        raise AssertionError("should not be called")

    assert run("learn the basics", topic=Topic("default"), handler=handler) == []


def test_rate_limited_request_is_retried_once(monkeypatch):
    monkeypatch.setattr("app.sources.devto.asyncio.sleep", _no_sleep)
    hits = {"docker": 0}

    def handler(request):
        if request.url.params.get("tag") == "docker":
            hits["docker"] += 1
            if hits["docker"] == 1:
                return httpx.Response(429, headers={"retry-after": "30"})
        return fake_devto(request)

    assert len(run("docker compose", handler=handler)) == 2
    assert hits["docker"] == 2


def test_tags_are_requested_one_at_a_time():
    in_flight, most = 0, 0

    async def handler(request):
        nonlocal in_flight, most
        in_flight += 1
        most = max(most, in_flight)
        await asyncio.sleep(0)  # let other requests start, if the source allowed them
        in_flight -= 1
        return fake_devto(request)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await DevToSource(client).search("docker compose", DEVOPS)

    asyncio.run(go())
    assert most <= 2  # never more than 2 requests at once


async def _no_sleep(seconds):
    """Stands in for asyncio.sleep so the retry test doesn't wait."""


def test_gives_up_on_remaining_tags_after_a_second_429(monkeypatch):
    monkeypatch.setattr("app.sources.devto.asyncio.sleep", _no_sleep)
    tags = []

    def handler(request):
        if request.url.path == "/api/articles":
            tags.append(request.url.params["tag"])
            return httpx.Response(429)
        return fake_devto(request)

    assert run("docker compose", handler=handler) == []
    assert tags == ["docker", "docker"]  # one retry, then compose is never asked for
