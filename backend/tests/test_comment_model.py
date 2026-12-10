import asyncio
import math
import time

import pytest

import httpx

from app import comment_model
pytest.importorskip("numpy")  # installed with the model (requirements-ml.txt)

from app.comment_model import EXAMPLES, classify, classify_until
from app.comments import viewer_mentions

FOR = ("worked", "helped", "understand", "great", "perfect", "clearly", "taught", "passed", "success", "able",
       "learned", "best", "bubbling", "nailed")
AGAINST = ("not", "failed", "confusing", "fast", "outdated", "bad", "wrong", "error", "flat")


class FakeModel:
    """Words stand in for meaning: a vector of (for, against, chat) word counts, normalised."""

    calls = 0

    def encode(self, texts):
        FakeModel.calls += 1
        out = []
        for text in texts:
            words = text.lower().split()
            v = [sum(w.strip(",.!") in FOR for w in words), sum(w.strip(",.!") in AGAINST for w in words), 0.0]
            if not any(v):
                v[2] = 1.0
            norm = math.sqrt(sum(x * x for x in v))
            out.append([x / norm for x in v])
        return out


def test_only_it_worked_counts_complaints_stay_with_the_word_rules():
    votes = classify(["my starter is bubbling after day five, nailed it", "the bread came out flat and wrong",
                      "hello from brazil, nice kitchen"], FakeModel())
    assert votes == ["for", "none", "none"]


def test_questions_and_requests_are_chat():
    votes = classify(["it worked great but why did mine crack?", "how do I understand step two",
                      "please make one about pies, this helped"], FakeModel())
    assert votes == ["none", "none", "none"]


def test_time_limit_keeps_what_was_judged_and_says_unfinished():
    texts = ["this helped, nailed it"] * 600
    votes, finished = classify_until(texts, FakeModel(), deadline=time.monotonic() - 1)
    assert not finished and votes == [None] * 600  # not reached, so not saved as "none"
    votes, finished = classify_until(texts, FakeModel(), deadline=time.monotonic() + 60)
    assert finished and votes == ["for"] * 600


def test_no_model_means_no_votes():
    assert classify(["this helped"], None) == ["none"]


def test_every_group_has_examples():
    assert set(EXAMPLES) == {"for", "against", "chat"} and all(len(v) >= 6 for v in EXAMPLES.values())


def thread(cid, text, replies=()):
    def snip(t, c):
        return {"textDisplay": t, "likeCount": 3, "authorDisplayName": c, "authorChannelId": {"value": "UC" + c}}
    return {"id": cid, "snippet": {"topLevelComment": {"id": cid, "snippet": snip(text, cid)}},
            "replies": {"comments": [{"id": f"{cid}.{i}", "snippet": snip(r, f"{cid}r{i}")} for i, r in enumerate(replies)]}}


def test_reads_several_pages_and_replies_and_the_model_judges_what_rules_leave():
    pages = {
        None: {"items": [thread("a", "This worked for me, thank you so much",
                                replies=["same here, my starter is bubbling after day five"])],
               "nextPageToken": "p2"},
        "p2": {"items": [thread("b", "Honestly the bread came out flat and wrong twice"),
                         thread("c", "Hello from Brazil, lovely kitchen you have")]},
    }
    seen = []

    def handler(request):
        token = request.url.params.get("pageToken")
        seen.append((request.url.params["part"], token))
        return httpx.Response(200, json=pages[token])

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await viewer_mentions(None, client, "key", ["aaaaaaaaaaa"], read_counts=read, embedder=FakeModel())

    read = {}
    mentions = asyncio.run(go())
    assert seen == [("snippet,replies", None), ("snippet,replies", "p2")]
    assert read == {"aaaaaaaaaaa": 4}  # 3 comments and 1 reply
    by_author = {m.author: m.vote for m in mentions}
    assert by_author == {"a": "for", "ar0": "for", "b": "against"}  # the reply by the model, "came out flat" by the word rules


def test_examples_are_encoded_once_per_model(monkeypatch):
    model = FakeModel()
    FakeModel.calls = 0
    monkeypatch.setattr(comment_model._Examples, "matrix", None)
    classify(["it helped"], model)
    classify(["it helped"], model)
    assert FakeModel.calls == 3  # examples once, then each call


def test_comments_judged_once_are_not_judged_again(monkeypatch):
    """The first results judge their best matches' comments; the full list then reuses those votes."""
    from app import comments

    monkeypatch.setattr(comments, "_judged", {})
    judged: list[str] = []
    real = comment_model.classify_until

    def counting(texts, embedder, deadline):
        judged.extend(texts)
        return real(texts, embedder, deadline)

    monkeypatch.setattr(comment_model, "classify_until", counting)
    page = {"items": [thread("x1", "my starter is bubbling after day five, so happy"),
                      thread("x2", "Hello from Brazil, lovely kitchen you have")]}

    async def go(ids):
        handler = lambda request: httpx.Response(200, json=page)  # noqa: E731
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await viewer_mentions(None, client, "key", ids, embedder=FakeModel())

    first = asyncio.run(go(["aaaaaaaaaaa"]))
    assert len(judged) == 2
    again = asyncio.run(go(["aaaaaaaaaaa"]))
    assert len(judged) == 2  # nothing new to judge
    assert [(m.author, m.vote) for m in again] == [(m.author, m.vote) for m in first]


def test_short_comments_are_judged_first_within_a_window_and_votes_stay_in_place():
    texts = ["this helped, nailed it " * 20, "it helped"]
    votes, finished = classify_until(texts, FakeModel(), deadline=None)
    assert finished and len(votes) == 2 and votes == classify(texts, FakeModel())


def test_a_run_cut_short_keeps_its_none_votes_so_the_next_run_carries_on(monkeypatch):
    from app import comments

    monkeypatch.setattr(comments, "_judged", {})
    monkeypatch.setattr(comments, "MODEL_BUDGET_S", -1)  # out of time before the first chunk
    page = {"items": [thread("y1", "my starter is bubbling after day five, so happy")]}

    async def go():
        handler = lambda request: httpx.Response(200, json=page)  # noqa: E731
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await viewer_mentions(None, client, "key", ["bbbbbbbbbbb"], embedder=FakeModel())

    asyncio.run(go())
    assert comments._judged == {}  # nothing reached: nothing remembered as "none"
    monkeypatch.setattr(comments, "MODEL_BUDGET_S", 60)
    asyncio.run(go())
    assert "y1" in comments._judged
