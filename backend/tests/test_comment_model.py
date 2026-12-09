import asyncio
import math

import httpx

from app import comment_model
from app.comment_model import EXAMPLES, classify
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


def test_close_to_a_group_gets_its_vote_and_chat_never_counts():
    votes = classify(["my starter is bubbling after day five, nailed it", "the bread came out flat and wrong",
                      "hello from brazil, nice kitchen"], FakeModel())
    assert votes == ["for", "against", "none"]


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
    assert by_author == {"a": "for", "ar0": "for", "b": "against"}  # the reply and "came out flat" by the model


def test_examples_are_encoded_once_per_model(monkeypatch):
    model = FakeModel()
    FakeModel.calls = 0
    monkeypatch.setattr(comment_model._Examples, "vectors", None)
    classify(["it helped"], model)
    classify(["it helped"], model)
    assert FakeModel.calls == 3  # examples once, then each batch
