import asyncio


from app import warmup
from app.pipeline.results import ResultsPage


def test_ten_demo_queries():
    assert len(warmup.DEMO_QUERIES) == 10 and len(set(warmup.DEMO_QUERIES)) == 10


def test_warm_prints_summary(monkeypatch, capsys):
    calls = []

    async def fake_find(session, query, *, client, settings, use_cache):
        calls.append((query, use_cache))
        card = {"rank": 1, "title": "Git basics", "video_id": "aaaaaaaaaaa", "level": "beginner",
                "why": "Recommended by 2 people on 2 sites", "url": "https://youtu.be/aaaaaaaaaaa"}
        return ResultsPage(1, query, query, "git", False, [card],
                           [{"name": "hackernews", "skipped": "timed out"}, {"name": "websearch", "skipped": "not configured"}])

    class NoDb:
        def __enter__(self):
            return None

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(warmup, "find_videos", fake_find)
    monkeypatch.setattr(warmup, "SessionLocal", NoDb)
    summary = asyncio.run(warmup.warm(["git undo"], fresh=True))
    out = capsys.readouterr().out
    assert calls == [("git undo", False)] and summary[0][:2] == ("git undo", 1)
    assert "failed: ['hackernews']" in out and "websearch" not in out and "Git basics" in out


def test_emoji_titles_do_not_crash_a_windows_console(monkeypatch):
    import io
    import sys

    from app import warmup

    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252")  # what Windows cmd uses

    async def fake_warm(queries, fresh):
        print("🎤 How to Write Jokes")
        return [(q, 10, 0.1) for q in queries]

    monkeypatch.setattr(sys, "stdout", console)
    monkeypatch.setattr(sys, "argv", ["warmup", "stand-up"])
    monkeypatch.setattr(warmup, "warm", fake_warm)
    warmup.main()
    console.flush()
    assert "How to Write Jokes" in raw.getvalue().decode("utf-8")
