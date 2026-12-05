import asyncio

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import ApiCache
from app.sources.stackexchange import StackExchangeSource
from app.topics import Topic

# Responses shaped like the real API (fields trimmed).
QUESTIONS = {
    "stackoverflow": [
        {
            "question_id": 927358,
            "title": "How do I undo the most recent local commits in Git?",
            "link": "https://stackoverflow.com/questions/927358/how-do-i-undo-the-most-recent-local-commits-in-git",
            "score": 26000,
            "creation_date": 1243620554,
            "owner": {"display_name": "Hamza Yerlikaya", "reputation": 1500},
            "body": "<p>I accidentally committed the wrong files.</p>",
        }
    ],
    "unix": [
        {
            "question_id": 5000,
            "title": "Git reset vs revert",
            "link": "https://unix.stackexchange.com/questions/5000/git-reset-vs-revert",
            "score": 40,
            "creation_date": 1500000000,
            "owner": {"display_name": "kim &amp; co", "reputation": 300},
            "body": '<p>This video explains it: <a href="https://youtu.be/kJQP7kiw5Fk?t=60">link</a></p>',
        }
    ],
}
ANSWERS = {
    "stackoverflow": [
        {
            "answer_id": 927386,
            "question_id": 927358,
            "score": 31000,
            "is_accepted": True,
            "creation_date": 1243621000,
            "owner": {"display_name": "Esko Luontola", "reputation": 90000},
            "body": '<p>Use <code>git reset HEAD~</code>. Great walkthrough: '
            '<a href="https://www.youtube.com/watch?v=dQw4w9WgXcQ&amp;t=2m">video</a></p>',
        },
        {
            "answer_id": 927387,
            "question_id": 927358,
            "score": 5,
            "creation_date": 1243622000,
            "owner": {"display_name": "someone", "reputation": 10},
            "body": "<p>No video, just read the docs.</p>",
        },
    ],
    "unix": [],
}
TOPIC = Topic("devops", stackexchange_sites=("stackoverflow", "unix", "serverfault", "superuser"))
SITES = [
    {"name": "Stack Overflow", "api_site_parameter": "stackoverflow", "site_type": "main_site"},
    {"name": "Bicycles", "api_site_parameter": "bicycles", "site_type": "main_site"},
    {"name": "Gardening &amp; Landscaping", "api_site_parameter": "gardening", "site_type": "main_site"},
    {"name": "Meta Bicycles", "api_site_parameter": "meta.bicycles", "site_type": "meta_site"},
    {"name": "Stack Overflow em Português", "api_site_parameter": "pt.stackoverflow", "site_type": "main_site"},
    {"name": "Music: Practice &amp; Theory", "api_site_parameter": "music", "site_type": "main_site"},
]
THROTTLED = {"error_id": 502, "error_name": "throttle_violation", "error_message": "too many requests from this IP"}


def fake_api(request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("/sites"):
        return httpx.Response(200, json={"items": SITES})
    site = request.url.params["site"]
    if site == "serverfault":
        return httpx.Response(400, json=THROTTLED)
    if request.url.path.endswith("/search/advanced"):
        return httpx.Response(200, json={"items": QUESTIONS[site], "quota_remaining": 250})
    return httpx.Response(200, json={"items": ANSWERS[site], "quota_remaining": 249})


def run(handler=fake_api, query="how to undo a git commit", topic=TOPIC, key=None, cache=None):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await StackExchangeSource(client, key=key, cache=cache).search(query, topic)

    return asyncio.run(go())


def test_returns_mentions_from_two_sites():
    mentions = run()
    assert {m.site for m in mentions} == {"stackoverflow.com", "unix.stackexchange.com"}
    assert [(m.video_id, m.url) for m in mentions] == [
        ("dQw4w9WgXcQ", "https://stackoverflow.com/a/927386"),
        ("kJQP7kiw5Fk", "https://unix.stackexchange.com/questions/5000/git-reset-vs-revert"),
    ]


def test_keeps_votes_reputation_and_context():
    answer = run()[0]
    assert answer.upvotes == 31000 and answer.author_reputation == 90000
    assert answer.author == "Esko Luontola" and answer.start_s == 120
    assert answer.text_snippet.startswith("[How do I undo the most recent local commits in Git?] Use git reset HEAD~")
    question = run()[1]
    assert question.author == "kim & co" and question.start_s == 60


def test_quota_error_skips_that_site_only(caplog):
    mentions = run()  # serverfault answers with error 502
    assert len(mentions) == 2
    assert "skipped serverfault" in caplog.text and "throttle_violation" in caplog.text


def test_uses_at_most_three_sites():
    sites = []

    def handler(request):
        sites.append(request.url.params["site"])
        return fake_api(request)

    run(handler)
    assert "superuser" not in sites


def test_every_site_failing_returns_empty_list():
    assert run(lambda r: httpx.Response(400, json=THROTTLED)) == []


def test_network_error_on_one_site_is_skipped():
    def handler(request):
        if request.url.params["site"] == "unix":
            raise httpx.ConnectError("down")
        return fake_api(request)

    assert {m.site for m in run(handler)} == {"stackoverflow.com"}


def test_no_questions_means_no_answers_request():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"items": []})

    assert run(handler, topic=Topic("x", stackexchange_sites=("stackoverflow",))) == []
    assert calls == ["/2.3/sites", "/2.3/search/advanced"]


def test_blank_query_makes_no_request():
    def handler(request):
        raise AssertionError("should not be called")

    assert run(handler, query="  ", topic=TOPIC) == []


def test_no_topic_site_and_no_matching_site_searches_nothing():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return fake_api(request)

    assert run(handler, query="standup jokes", topic=Topic("comedy")) == []
    assert calls == ["/2.3/sites"]


def test_match_sites_by_name():
    from app.sources.stackexchange import match_sites

    assert match_sites("how to fix a bicycle chain", SITES) == ["bicycles"]  # meta sites never
    assert match_sites("vegetable garden for beginners", SITES) == ["gardening"]
    assert match_sites("standup jokes", SITES) == []
    assert match_sites("music theory basics", SITES) == ["music"]  # punctuation in names is ignored
    assert match_sites("full stack site", SITES) == ["stackoverflow"]  # not the Portuguese one


def test_site_named_after_the_query_is_searched_first():
    searched = []

    def handler(request):
        if not request.url.path.endswith("/sites"):
            searched.append(request.url.params["site"])
        return fake_api(request) if request.url.path.endswith("/sites") else httpx.Response(200, json={"items": []})

    run(handler, query="bicycle gear repair", topic=Topic("x", stackexchange_sites=("stackoverflow",)))
    assert searched == ["bicycles", "stackoverflow"]


def test_site_list_failing_still_searches_the_topics_sites():
    def handler(request):
        if request.url.path.endswith("/sites"):
            return httpx.Response(500)
        return fake_api(request)

    assert run(handler, topic=Topic("x", stackexchange_sites=("stackoverflow",)))


def test_key_is_sent_but_not_part_of_the_cache_key():
    engine = create_engine("sqlite://")
    ApiCache.__table__.create(engine)
    keys = []

    def handler(request):
        keys.append(request.url.params.get("key"))
        return fake_api(request)

    topic = Topic("x", stackexchange_sites=("stackoverflow",))
    with Session(engine) as session:
        run(handler, topic=topic, key="secret", cache=session)
        run(handler, topic=topic, key=None, cache=session)  # same request without a key: cache hit
    assert keys == ["secret", "secret", "secret"]  # site list, search, answers; none the second time
