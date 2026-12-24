import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import limits
from app.config import Settings, get_settings
from app.main import app, get_db
from app.models import Base, Search, SearchResult, Video

GIT = "aaaaaaaaaaa"
OTHER = "bbbbbbbbbbb"
UNKNOWN = "ccccccccccc"


def result(search_id, video_id, score, why="Recommended by 3 people", **kw):
    quote = {"text": "Made git click", "author": "hal", "site": "news.ycombinator.com", "url": "https://x/1"}
    return SearchResult(search_id=search_id, video_id=video_id, rank=1, score=score, relevance=0.9, trust=0.5,
                        recommenders=kw.get("recommenders", 3), sites=kw.get("sites", ["a.com", "b.com"]), why=why,
                        quotes=kw.get("quotes", [quote]), warnings=kw.get("warnings", []))


@pytest.fixture
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add_all([Search(id=1, query_text="learn git", query_fixed="learn git", status="done"),
                   Search(id=2, query_text="git undo commit", query_fixed="git undo commit", status="done"),
                   Video(video_id=GIT, level="beginner"), Video(video_id=OTHER)])
        s.flush()
        s.add_all([result(1, GIT, 0.4, why="weak row"),
                   result(2, GIT, 0.8, why="best row",
                          warnings=[{"text": "Outdated for v3", "author": "ivy", "site": "reddit.com", "url": "https://x/2"}]),
                   result(1, OTHER, 0.5, quotes=[], sites=[])])
        s.commit()
    settings = Settings(_env_file=None, youtube_api_key="k", lookups_per_minute=3)

    def db():
        with Session(engine, expire_on_commit=False) as s:
            yield s

    app.dependency_overrides.update({get_settings: lambda: settings, get_db: db})
    yield TestClient(app), engine
    app.dependency_overrides.clear()


def test_known_video_returns_its_best_saved_row(env):
    client, _ = env
    response = client.get("/api/why", params={"ids": GIT})
    assert response.status_code == 200
    [row] = response.json()["results"]
    assert row == {
        "id": GIT, "why": "best row", "recommenders": 3, "sites": 2, "level": "beginner",
        "search_query": "git undo commit",
        "best_quote": {"text": "Made git click", "author": "hal", "site": "news.ycombinator.com", "url": "https://x/1"},
        "warning": {"text": "Outdated for v3", "author": "ivy", "site": "reddit.com", "url": "https://x/2"},
    }


def test_unknown_ids_are_left_out_and_order_is_kept(env):
    client, _ = env
    body = client.get("/api/why", params={"ids": f"{OTHER},{UNKNOWN},{GIT},{OTHER}"}).json()
    assert [r["id"] for r in body["results"]] == [OTHER, GIT]
    assert body["results"][0]["best_quote"] is None and body["results"][0]["warning"] is None
    assert body["results"][0]["level"] == "unclear"
    assert client.get("/api/why", params={"ids": UNKNOWN}).json() == {"results": []}


@pytest.mark.parametrize("ids", ["", "short", f"{GIT},bad id!", f"{GIT};{OTHER}", "a" * 12, ","])
def test_bad_ids_are_422(env, ids):
    assert env[0].get("/api/why", params={"ids": ids}).status_code == 422


def test_missing_ids_is_422(env):
    assert env[0].get("/api/why").status_code == 422


def test_more_than_30_ids_is_422_and_30_is_fine(env):
    client, _ = env
    ids = [f"{i:011d}" for i in range(31)]
    assert client.get("/api/why", params={"ids": ",".join(ids)}).status_code == 422
    assert client.get("/api/why", params={"ids": ",".join(ids[:30])}).status_code == 200


def test_the_lookup_limit_returns_429_per_visitor(env):
    client, _ = env
    for _ in range(3):
        assert client.get("/api/why", params={"ids": GIT}).status_code == 200
    blocked = client.get("/api/why", params={"ids": GIT})
    assert blocked.status_code == 429 and "retry-after" in blocked.headers
    assert client.get("/api/why", params={"ids": GIT}, headers={"x-real-ip": "9.9.9.9"}).status_code == 200


def test_bad_requests_do_not_use_up_the_limit(env):
    client, _ = env
    for _ in range(5):
        client.get("/api/why", params={"ids": "bad"})
    assert client.get("/api/why", params={"ids": GIT}).status_code == 200


def test_cors_only_for_youtube_and_headers_kept(env):
    client, _ = env
    ok = client.get("/api/why", params={"ids": GIT}, headers={"origin": "https://www.youtube.com"})
    assert ok.headers["access-control-allow-origin"] == "https://www.youtube.com"
    assert ok.headers["cache-control"] == "public, max-age=300" and "origin" in ok.headers["vary"].lower()
    assert ok.headers["x-content-type-options"] == "nosniff" and "content-security-policy" in ok.headers
    for origin in ("https://evil.example", "https://youtube.com", "http://www.youtube.com"):
        other = client.get("/api/why", params={"ids": GIT}, headers={"origin": origin})
        assert "access-control-allow-origin" not in other.headers
    assert "access-control-allow-origin" not in client.get("/api/why", params={"ids": GIT}).headers


def test_lookup_writes_nothing(env):
    client, engine = env
    writes = []
    event.listen(engine, "before_cursor_execute",
                 lambda c, cur, statement, *a: writes.append(statement) if not statement.lstrip().upper().startswith("SELECT") else None)
    client.get("/api/why", params={"ids": f"{GIT},{OTHER}"})
    assert writes == []
    with Session(engine) as s:
        assert s.scalar(select(func.count(Search.id))) == 2
