import asyncio

import httpx
import pytest

from app.sources.base import Tier
from app.sources.discourse import DiscourseSource
from app.topics import Topic

FCC = "https://forum.freecodecamp.org"
PY = "https://discuss.python.org"
DOWN = "https://forum.down.example"

# Shaped like real Discourse responses (fields trimmed).
SEARCH = {
    FCC: {"topics": [{"id": 101, "title": "Best JS videos?"}, {"id": 102, "title": "No videos here"}],
          "posts": [{"id": 1, "topic_id": 101}]},
    PY: {"topics": [{"id": 7, "title": "Async tutorial"}]},
}
TOPICS = {
    (FCC, 101): {
        "id": 101, "slug": "best-js-videos", "title": "Best JS videos?",
        "post_stream": {"posts": [
            {"post_number": 1, "username": "newbie", "created_at": "2024-03-01T10:00:00.000Z",
             "cooked": "<p>Which videos helped you learn JavaScript?</p>", "actions_summary": []},
            {"post_number": 2, "username": "camperbot", "created_at": "2024-03-01T12:00:00.000Z",
             "cooked": '<p>This one is great:</p><aside class="onebox"><a href="https://www.youtube.com/watch?v=PkZNo7MFNFg&amp;t=1h2m">'
                       "Learn JavaScript - Full Course</a></aside>",
             "actions_summary": [{"id": 2, "count": 14}]},
        ]},
    },
    (FCC, 102): {"id": 102, "slug": "no-videos", "title": "No videos here",
                 "post_stream": {"posts": [{"post_number": 1, "username": "x", "cooked": "<p>Read MDN.</p>"}]}},
    (PY, 7): {"id": 7, "slug": "async-tutorial", "title": "Async tutorial",
              "post_stream": {"posts": [{"post_number": 3, "username": "guido_fan", "like_count": 5,
                                         "created_at": "2023-01-01T00:00:00Z",
                                         "cooked": '<p>See <a href="https://youtu.be/kJQP7kiw5Fk">this talk</a></p>'}]}},
}


def fake_forums(request: httpx.Request) -> httpx.Response:
    base = f"{request.url.scheme}://{request.url.host}"
    if base == DOWN:
        raise httpx.ConnectError("forum is down")
    if request.url.path == "/search.json":
        return httpx.Response(200, json=SEARCH.get(base, {"topics": []}))
    topic_id = int(request.url.path.split("/")[2].removesuffix(".json"))
    return httpx.Response(200, json=TOPICS[(base, topic_id)])


def run(forums, query="learn javascript", handler=fake_forums):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await DiscourseSource(client).search(query, Topic("web", discourse_forums=tuple(forums)))

    return asyncio.run(go())


def test_returns_results_from_freecodecamp_forum():
    mentions = run([FCC])
    assert len(mentions) == 1
    m = mentions[0]
    assert (m.video_id, m.site, m.tier) == ("PkZNo7MFNFg", "forum.freecodecamp.org", Tier.VOTED)
    assert m.url == "https://forum.freecodecamp.org/t/best-js-videos/101/2"
    assert m.author == "camperbot" and m.upvotes == 14 and m.start_s == 3720
    assert m.posted_at.year == 2024
    assert m.text_snippet.startswith("[Best JS videos?] This one is great:")


def test_one_connector_works_for_every_forum():
    mentions = run([FCC, PY])
    assert {m.site for m in mentions} == {"forum.freecodecamp.org", "discuss.python.org"}
    assert next(m for m in mentions if m.site == "discuss.python.org").upvotes == 5  # like_count field


def test_a_forum_that_is_down_does_not_stop_the_others(caplog):
    mentions = run([DOWN, FCC])
    assert [m.site for m in mentions] == ["forum.freecodecamp.org"]
    assert "skipped https://forum.down.example" in caplog.text


def test_a_broken_topic_is_skipped_but_the_rest_of_the_forum_is_used():
    def handler(request):
        if request.url.path.startswith("/t/102"):
            return httpx.Response(404)
        return fake_forums(request)

    assert len(run([FCC], handler=handler)) == 1


def test_reads_at_most_five_topics_per_forum():
    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path == "/search.json":
            return httpx.Response(200, json={"topics": [{"id": i} for i in range(1, 20)]})
        return httpx.Response(200, json={"id": 1, "post_stream": {"posts": []}})

    run([FCC], handler=handler)
    assert len([p for p in paths if p.startswith("/t/")]) == 5


def test_trailing_slash_in_forum_url_is_handled():
    assert len(run([FCC + "/"])) == 1


@pytest.mark.parametrize(("forums", "query"), [([], "learn javascript"), ([FCC], "  ")])
def test_no_forums_or_blank_query_makes_no_request(forums, query):
    def handler(request):
        raise AssertionError("should not be called")

    assert run(forums, query=query, handler=handler) == []
