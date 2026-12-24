import asyncio
import json

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import benchmark
from app.config import Settings
from app.db import Base
from app.pipeline.results import ResultsPage
from app.relevance import keyword_relevance


def test_fifty_queries_in_ten_topics():
    assert len(benchmark.QUERIES) == 10
    queries = [q for qs in benchmark.QUERIES.values() for q in qs]
    assert len(queries) == 50 and len(set(queries)) == 50


def test_audit_set_has_75_queries_in_15_groups():
    assert len(benchmark.AUDIT) == 15
    queries = [q for qs in benchmark.AUDIT.values() for q in qs]
    assert len(queries) == 75 and len(set(queries)) == 75


def test_run_compares_both_sides_and_writes_a_report(monkeypatch, tmp_path):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    youtube_calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        youtube_calls.append(request)
        assert "key=" not in str(request.url)  # the key goes in a header
        return httpx.Response(200, json={"items": [
            {"id": {"videoId": "yyyyyyyyyyy"}, "snippet": {"title": "Golf swing basics &amp; drills", "channelTitle": "Pro"}},
            {"id": {"kind": "youtube#channel"}, "snippet": {"title": "A channel"}},
        ]})

    real_client = httpx.AsyncClient

    async def fake_find(session, query, *, client, settings, use_cache):
        cards = [{"title": "Golf swing basics", "video_id": "aaaaaaaaaaa", "url": "https://youtu.be/aaaaaaaaaaa",
                  "why": "Recommended by 2 people", "recommenders": 2},
                 {"title": "Funny cats", "video_id": "bbbbbbbbbbb", "url": "https://youtu.be/bbbbbbbbbbb",
                  "why": "Recommended by 1 person", "recommenders": 1}]
        return ResultsPage(1, query, query, "golf", False, cards, [])

    monkeypatch.setattr(benchmark, "find_videos", fake_find)
    monkeypatch.setattr(benchmark, "SessionLocal", lambda: Session(engine))
    monkeypatch.setattr(benchmark, "get_settings", lambda: Settings(_env_file=None, youtube_api_key="k"))
    monkeypatch.setattr(benchmark, "score_relevance", lambda q, texts: [keyword_relevance(q, t) for t in texts])
    monkeypatch.setattr(benchmark.httpx, "AsyncClient",
                        lambda **kw: real_client(transport=httpx.MockTransport(handler)))

    rows = asyncio.run(benchmark.run({"golf": ["golf swing basics"]}, fresh=False))
    rows += asyncio.run(benchmark.run({"golf": ["golf swing basics"]}, fresh=False))  # YouTube answer is cached
    assert len(youtube_calls) == 1
    row = rows[0]
    assert row.on_topic("ours") == 1 and row.on_topic("youtube") == 1
    assert row.youtube == [{"title": "Golf swing basics & drills", "channel": "Pro",
                            "url": "https://youtu.be/yyyyyyyyyyy", "relevance": 1.0}]
    assert benchmark.summary(rows)[-1].split()[:2] == ["all", "2/10"]
    assert (row.fixed, row.detected_topic) == ("golf swing basics", "golf")

    out = tmp_path / "report.html"
    benchmark.write_html(rows, out)
    page = out.read_text(encoding="utf-8")
    assert "Funny cats" in page and "class=off" in page and "Golf swing basics &amp; drills" in page


def test_offline_scores_have_not_dropped_below_the_baseline():
    baseline = json.loads(benchmark.BASELINE.read_text(encoding="utf-8"))
    scores = benchmark.offline_scores()
    dropped = {k: (baseline[k], scores[k]) for k in baseline if scores[k] < baseline[k] - 2}
    assert not dropped, (
        f"Search quality dropped more than 2 points below the baseline (baseline, now): {dropped}. "
        "If ranking was meant to change, refresh the baseline on purpose: "
        "python -m app.benchmark --offline --write-baseline, and commit benchmark_baseline.json."
    )
