import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from app import claude_mode
from app.config import Settings

ON = Settings(_env_file=None, ai_mode="claude", anthropic_api_key="test-key")


class FakeMessages:
    def __init__(self, answer=None, stop="end_turn", error=None):
        self.answer, self.stop, self.error, self.calls = answer, stop, error, []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(stop_reason=self.stop, content=[SimpleNamespace(type="text", text=json.dumps(self.answer))])


def fake(**kw):
    return SimpleNamespace(messages=FakeMessages(**kw))


def label(settings=ON, client=None, mentions=("great video", "outdated, avoid"), videos=None):
    videos = videos if videos is not None else {"aaaaaaaaaaa": "Git basics", "bbbbbbbbbbb": "Git internals"}
    return asyncio.run(claude_mode.label("git", list(mentions), videos, settings=settings, client=client))


ANSWER = {"mentions": [{"id": 0, "vote": "for"}, {"id": 1, "vote": "against"}],
          "videos": [{"id": 0, "level": "beginner"}, {"id": 1, "level": "advanced"}]}


def test_off_by_default_makes_no_call():
    client = fake(answer=ANSWER)
    assert label(Settings(_env_file=None), client) is None
    assert client.messages.calls == []


def test_on_without_key_falls_back():
    client = fake(answer=ANSWER)
    assert label(Settings(_env_file=None, ai_mode="claude"), client) is None
    assert client.messages.calls == []


def test_on_returns_votes_and_levels():
    client = fake(answer=ANSWER)
    out = label(client=client)
    assert out.votes == {0: "for", 1: "against"}
    assert out.levels == {"aaaaaaaaaaa": "beginner", "bbbbbbbbbbb": "advanced"}
    call = client.messages.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert "[1] outdated, avoid" in call["messages"][0]["content"]


def test_api_error_falls_back():
    anthropic = pytest.importorskip("anthropic")  # only installed with requirements-ai.txt
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    client = fake(error=anthropic.APIConnectionError(request=request))
    assert label(client=client) is None


def test_refusal_or_cut_off_answer_falls_back():
    assert label(client=fake(answer=ANSWER, stop="refusal")) is None
    assert label(client=fake(answer=ANSWER, stop="max_tokens")) is None


def test_bad_ids_and_values_are_ignored():
    answer = {"mentions": [{"id": 7, "vote": "for"}, {"id": 0, "vote": "maybe"}, {"id": 1, "vote": "none"}],
              "videos": [{"id": -1, "level": "beginner"}]}
    out = label(client=fake(answer=answer))
    assert out.votes == {1: "none"} and out.levels == {}


def test_empty_search_makes_no_call():
    client = fake(answer=ANSWER)
    assert label(client=client, mentions=(), videos={}) is None
    assert client.messages.calls == []
