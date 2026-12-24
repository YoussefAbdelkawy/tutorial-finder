import asyncio
import json

import httpx
import pytest

from app.config import Settings
from app.sources.base import Tier
from app.sources.websearch import WebSearchSource, query_variants, tier_for
from app.topics import Topic

TOPIC = Topic("python")

TAVILY_RESPONSE = {
    "results": [
        {"url": "https://realpython.com/best-python-videos/", "title": "Best Python videos",
         "content": "Our favourite free courses for beginners."},
        {"url": "https://www.reddit.com/r/learnpython/comments/abc/best_video/", "title": "Best video to learn Python?",
         "content": "Corey Schafer, start here: https://youtu.be/kJQP7kiw5Fk"},
        {"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "title": "A video, not a recommendation",
         "content": ""},
        {"url": "https://cs.stanford.edu/python-notes", "title": "CS notes", "content": "Lecture notes."},
        {"url": "https://broken.example.com/post", "title": "Down", "content": ""},
    ]
}
SERPER_RESPONSE = {
    "organic": [
        {"link": "https://realpython.com/best-python-videos/", "title": "Best Python videos", "snippet": "Free courses."}
    ]
}
REALPYTHON_HTML = """<html><body><h1>Best Python videos</h1>
<p>For complete beginners, this course is the one we recommend most:
<a href="https://www.youtube.com/watch?v=rfscVS0vtbw&amp;t=60s">Python for Beginners</a></p>
<iframe src="https://www.youtube.com/embed/8JJ101D3knE"></iframe>
<p>Same course again: https://youtu.be/rfscVS0vtbw</p>
<script type="application/ld+json">{"@type":"VideoObject","embedUrl":"https://www.youtube.com/embed/AAAAAAAAAAA"}</script>
</body></html>"""
STANFORD_HTML = '<p>Lecture 1: <a href="https://youtu.be/SWYqp7iY_Tc">watch</a></p>'


def fake_web(requests_seen):
    def handler(request: httpx.Request) -> httpx.Response:
        requests_seen.append(request)
        url = str(request.url)
        if url.startswith("https://api.tavily.com"):
            return httpx.Response(200, json=TAVILY_RESPONSE)
        if url.startswith("https://google.serper.dev"):
            return httpx.Response(200, json=SERPER_RESPONSE)
        if "realpython.com" in url:
            return httpx.Response(200, text=REALPYTHON_HTML, headers={"content-type": "text/html"})
        if "stanford.edu" in url:
            return httpx.Response(200, text=STANFORD_HTML, headers={"content-type": "text/html; charset=utf-8"})
        if "broken.example.com" in url:
            return httpx.Response(500)
        raise AssertionError(f"unexpected request to {url}")

    return handler


def run(settings, query="learn python", seen=None, pages_too=False):
    """The mentions found; pages_too keeps the result pages themselves as article candidates too."""
    seen = [] if seen is None else seen

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_web(seen))) as client:
            return await WebSearchSource(client, settings).search(query, TOPIC)

    return [m for m in asyncio.run(go()) if pages_too or not is_page_itself(m)]


def is_page_itself(m):
    return m.video_id.startswith("article:") and m.tier == Tier.SEARCH


TAVILY = Settings(_env_file=None, tavily_api_key="tvly-test")
SERPER = Settings(_env_file=None, serper_api_key="serper-test")
NO_KEYS = Settings(_env_file=None)


def test_returns_article_and_forum_mentions():
    mentions = run(TAVILY)
    got = [(m.video_id, m.site, m.tier) for m in mentions]
    assert got == [
        ("rfscVS0vtbw", "realpython.com", Tier.ARTICLE),
        ("8JJ101D3knE", "realpython.com", Tier.ARTICLE),
        ("kJQP7kiw5Fk", "reddit.com", Tier.VOTED),
        ("SWYqp7iY_Tc", "cs.stanford.edu", Tier.CURATED),
    ]


BOOK_HTML = """<p>Prefer reading? The best beginner book is
<a href="https://www.amazon.com/Python-Crash-Course-3rd-Ed/dp/1718502702/ref=x">Python Crash Course</a>.
Our own <a href="https://realpython.com/blog/python-first-steps-guide/">first steps guide</a> is free too.</p>"""


def test_books_on_a_page_count_with_their_name_and_nearby_text_but_not_its_own_posts(monkeypatch):
    monkeypatch.setitem(globals(), "REALPYTHON_HTML", REALPYTHON_HTML + BOOK_HTML)
    books = [m for m in run(TAVILY) if ":" in m.video_id]
    assert [(m.video_id, m.title, m.site) for m in books] == [
        ("book:amazon.com/dp/1718502702", "Python Crash Course", "realpython.com"),
    ]
    assert "best beginner book" in books[0].text_snippet


def test_page_mentions_keep_start_time_and_nearby_text():
    first = run(TAVILY)[0]
    assert first.start_s == 60
    assert first.text_snippet.startswith("[Best Python videos]")
    assert "recommend most" in first.text_snippet


def test_skips_youtube_results_and_never_downloads_reddit():
    seen = []
    mentions = run(TAVILY, seen=seen)
    assert "dQw4w9WgXcQ" not in {m.video_id for m in mentions}
    downloaded = [str(r.url) for r in seen if r.method == "GET"]
    assert not any("reddit.com" in u or "youtube.com" in u for u in downloaded)


def test_a_broken_page_does_not_stop_the_others():
    assert len(run(TAVILY)) == 4  # broken.example.com returned 500


def test_tavily_request_shape():
    seen = []
    run(TAVILY, seen=seen)
    search = seen[0]
    assert search.headers["authorization"] == "Bearer tvly-test"
    body = json.loads(search.content)
    assert body["query"] == "learn python youtube tutorial recommended"
    assert "youtube.com" in body["exclude_domains"]


def test_uses_serper_when_only_serper_key_is_set():
    seen = []
    mentions = run(SERPER, seen=seen)
    assert str(seen[0].url) == "https://google.serper.dev/search"
    assert seen[0].headers["x-api-key"] == "serper-test"
    assert {m.video_id for m in mentions} == {"rfscVS0vtbw", "8JJ101D3knE"}


def test_tavily_wins_when_both_keys_are_set():
    both = Settings(_env_file=None, tavily_api_key="t", serper_api_key="s")
    seen = []
    run(both, seen=seen)
    assert str(seen[0].url).startswith("https://api.tavily.com")


def test_without_keys_source_is_skipped_not_an_error():
    source = WebSearchSource(httpx.AsyncClient(), NO_KEYS)
    assert not source.is_configured(NO_KEYS)
    assert run(NO_KEYS) == []  # and it makes no request (the fake server would fail on one)


def test_search_service_error_is_raised_for_the_orchestrator():
    async def go():
        transport = httpx.MockTransport(lambda r: httpx.Response(401))
        async with httpx.AsyncClient(transport=transport) as client:
            return await WebSearchSource(client, TAVILY).search("x", TOPIC)

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(go())


@pytest.mark.parametrize(
    ("url", "tier"),
    [
        ("https://www.reddit.com/r/x", Tier.VOTED),
        ("https://forum.freecodecamp.org/t/1", Tier.VOTED),
        ("https://math.stackexchange.com/q/1", Tier.VOTED),
        ("https://ocw.mit.edu/courses", Tier.CURATED),
        ("https://www.ox.ac.uk/notes", Tier.CURATED),
        ("https://dev.to/someone/post", Tier.ARTICLE),
        ("https://notreddit.com/x", Tier.ARTICLE),
    ],
)
def test_tier_for(url, tier):
    assert tier_for(url) is tier


def test_sends_three_phrasings_and_reads_each_page_once():
    seen = []
    run(TAVILY, seen=seen)
    queries = sorted(json.loads(r.content)["query"] for r in seen if r.method == "POST")
    assert queries == [
        "best resources to learn python books courses videos",
        "learn python youtube reddit",
        "learn python youtube tutorial recommended",
    ]
    page_reads = [str(r.url) for r in seen if r.method == "GET"]
    assert len(page_reads) == len(set(page_reads))  # 3 searches returned the same pages, each downloaded once


def test_one_failing_phrasing_does_not_stop_the_others():
    calls = {"n": 0}
    base = fake_web([])

    def handler(request):
        if request.method == "POST":
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(429)
        return base(request)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await WebSearchSource(client, TAVILY).search("learn python", TOPIC)

    assert len([m for m in asyncio.run(go()) if not is_page_itself(m)]) == 4


def test_reddit_phrasing_names_the_topics_subreddit():
    cooking = Topic("cooking", subreddits=("Breadit", "Cooking"))
    assert query_variants("sourdough bread", cooking)[-1] == "sourdough bread youtube reddit r/Breadit"
    assert len(query_variants("sourdough bread", cooking)) == 3  # same number of searches as before


def test_topic_without_subreddits_keeps_the_plain_phrasing():
    assert query_variants("learn python", Topic("python"))[-1] == "learn python youtube reddit"


def test_links_inside_page_scripts_are_not_mentions():
    assert "AAAAAAAAAAA" not in {m.video_id for m in run(TAVILY)}


def test_video_search_finds_videos_on_youtube_only():
    from app.sources.videosearch import VideoSearchSource

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"results": [
            {"url": "https://www.youtube.com/watch?v=aaaaaaaaaaa", "title": "Make a chess app in Python",
             "content": "Build a chess game with pygame"},
            {"url": "https://www.youtube.com/watch?v=aaaaaaaaaaa&t=30", "title": "Same video", "content": ""},
            {"url": "https://www.youtube.com/@somechannel", "title": "A channel page", "content": ""},
        ]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await VideoSearchSource(client, TAVILY).search("how to make chess app", TOPIC)

    found = asyncio.run(go())
    body = json.loads(seen[0].content)
    assert len(seen) == 1 and body["include_domains"] == ["youtube.com", "youtu.be"] and "exclude_domains" not in body
    assert [m.video_id for m in found] == ["aaaaaaaaaaa"]
    assert found[0].tier is Tier.SEARCH and found[0].text_snippet.startswith("[Make a chess app in Python]")


def test_video_search_with_serper_adds_site_filter():
    from app.sources.videosearch import VideoSearchSource

    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"organic": [{"link": "https://youtu.be/bbbbbbbbbbb", "title": "t", "snippet": ""}]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await VideoSearchSource(client, SERPER).search("golf putting tips", TOPIC)

    assert [m.video_id for m in asyncio.run(go())] == ["bbbbbbbbbbb"]
    assert json.loads(seen[0].content)["q"] == "golf putting tips site:youtube.com"


def test_a_slow_page_is_skipped_and_the_rest_are_kept(monkeypatch):
    import time

    from app.sources import websearch

    monkeypatch.setattr(websearch, "PAGES_TOTAL_S", 0.3)
    monkeypatch.setattr(websearch, "LAST_PAGES_S", 0.3)
    fast = fake_web([])

    async def handler(request):
        if "stanford.edu" in str(request.url):
            await asyncio.sleep(2)  # a page that keeps the search waiting
        return fast(request)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await WebSearchSource(client, TAVILY).search("learn python", TOPIC)

    start = time.perf_counter()
    ids = {m.video_id for m in asyncio.run(go())}
    assert time.perf_counter() - start < 1.5
    assert "rfscVS0vtbw" in ids and "8JJ101D3knE" in ids  # read from the fast page
    assert "SWYqp7iY_Tc" not in ids  # only on the slow page


def test_social_pages_are_candidates_not_recommendations():
    assert tier_for("https://www.pinterest.com/pin/123") == Tier.SEARCH
    assert tier_for("https://facebook.com/somebrand/videos") == Tier.SEARCH


def test_video_search_adds_trusted_channels_for_health_searches():
    from app.sources.videosearch import VideoSearchSource

    queries = []

    def handler(request):
        q = json.loads(request.content)["query"]
        queries.append(q)
        vid = "mmmmmmmmmmm" if "Mayo" in q else "ppppppppppp"
        return httpx.Response(200, json={"results": [{"url": f"https://youtu.be/{vid}", "title": "t", "content": ""}]})

    async def go(query):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await VideoSearchSource(client, TAVILY).search(query, TOPIC)

    found = asyncio.run(go("how to lower blood pressure"))
    assert sorted(queries) == ["how to lower blood pressure", "how to lower blood pressure Mayo Clinic OR NHS OR Cleveland Clinic OR Red Cross"]
    assert {m.video_id for m in found} == {"mmmmmmmmmmm", "ppppppppppp"}
    queries.clear()
    asyncio.run(go("golf putting tips"))
    assert queries == ["golf putting tips"]  # one call for everything else


def test_switches_to_serper_when_tavily_is_out_of_credits(monkeypatch):
    from app.sources import websearch

    monkeypatch.setattr(websearch, "_tavily_out_of_credits", False)
    calls = []

    def handler(request):
        url = str(request.url)
        calls.append(url.split("/")[2])
        if url.startswith("https://api.tavily.com"):
            return httpx.Response(432, json={"detail": {"error": "usage limit"}})
        if url.startswith("https://google.serper.dev"):
            return httpx.Response(200, json=SERPER_RESPONSE)
        return httpx.Response(200, text=REALPYTHON_HTML, headers={"content-type": "text/html"})

    both = Settings(_env_file=None, tavily_api_key="t", serper_api_key="s")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            first = await WebSearchSource(client, both).search("learn python", TOPIC)
            calls.clear()
            await WebSearchSource(client, both).search("learn rust", TOPIC)
            return first

    assert {m.video_id for m in asyncio.run(go())} >= {"rfscVS0vtbw"}  # served by Serper
    assert "api.tavily.com" not in calls  # later searches skip Tavily


def test_parallel_calls_all_fall_back_to_serper(monkeypatch):
    """Searches sent to Tavily together all switch to Serper, not just the first one to hear 432."""
    from app.sources import websearch

    monkeypatch.setattr(websearch, "_tavily_out_of_credits", False)
    both = Settings(_env_file=None, tavily_api_key="t", serper_api_key="s")

    async def handler(request):
        if str(request.url).startswith("https://api.tavily.com"):
            await asyncio.sleep(0.05 if b"second" in request.content else 0)  # answers one after the other
            return httpx.Response(432, json={"detail": {"error": "usage limit"}})
        return httpx.Response(200, json=SERPER_RESPONSE)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            source = WebSearchSource(client, both)
            return await asyncio.gather(source._search_web("first"), source._search_web("second"))

    first, second = asyncio.run(go())
    assert first and second  # both served by Serper


def test_tavily_out_of_credits_without_serper_is_reported(monkeypatch):
    from app.sources import websearch

    monkeypatch.setattr(websearch, "_tavily_out_of_credits", False)

    async def go():
        transport = httpx.MockTransport(lambda r: httpx.Response(432))
        async with httpx.AsyncClient(transport=transport) as client:
            return await WebSearchSource(client, TAVILY).search("learn python", TOPIC)

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(go())


def test_pages_download_while_slower_phrasings_are_still_searching(monkeypatch):
    """A page from the first answer is read during the wait for the slowest phrasing, not after it."""
    import time

    from app.sources import websearch

    monkeypatch.setattr(websearch, "PAGES_TOTAL_S", 0.3)
    monkeypatch.setattr(websearch, "LAST_PAGES_S", 0.1)
    fast = fake_web([])
    started = {}

    async def handler(request):
        if request.url.host == "api.tavily.com" and "reddit" in json.loads(request.content)["query"]:
            await asyncio.sleep(1.0)  # the slowest phrasing
        elif request.url.host != "api.tavily.com":
            started.setdefault(str(request.url), time.perf_counter())
            await asyncio.sleep(0.5)  # every page takes 0.5 s
        return fast(request)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await WebSearchSource(client, TAVILY).search("learn python", TOPIC)

    start = time.perf_counter()
    ids = {m.video_id for m in asyncio.run(go())}
    assert time.perf_counter() - start < 1.4  # 1.0 s search + 0.1 s, not 1.0 + 0.5
    assert min(started.values()) - start < 0.5  # first pages started before the slow phrasing answered
    assert "rfscVS0vtbw" in ids  # its page finished while the slow phrasing was still running


def test_page_owner_travels_with_its_mentions(monkeypatch):
    monkeypatch.setitem(globals(), "REALPYTHON_HTML", '<meta property="og:site_name" content="Real Python">' + REALPYTHON_HTML)
    first = run(TAVILY)[0]
    assert first.site == "realpython.com" and first.owners == ["Real Python"]


def test_how_to_questions_ask_for_resources_to_learn_the_skill():
    assert query_variants("how to draw a horse", Topic("art"))[1] == "best resources to learn to draw a horse books courses videos"
    assert query_variants("learn python", Topic("python"))[1] == "best resources to learn python books courses videos"


def test_raw_pages_social_pages_and_result_pages_that_are_courses(monkeypatch):
    response = {"results": [
        # too slow to download (500 here), but Tavily sent its text: its links are still read
        {"url": "https://broken.example.com/best-bread-books", "title": "Best bread books", "content": "Our picks.",
         "raw_content": "1. [Tartine Bread](https://www.amazon.com/Tartine-Bread/dp/0811870413) by Chad Robertson"},
        # social pages are never downloaded and their raw text isn't read
        {"url": "https://www.facebook.com/groups/bread/posts/1", "title": "Bread group", "content": "",
         "raw_content": "[x](https://www.amazon.com/dp/B000000001)"},
        # the result is itself a course page: a candidate, not a recommendation
        {"url": "https://www.udemy.com/course/sourdough-masterclass/", "title": "Sourdough Masterclass", "content": ""},
    ]}
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.host == "api.tavily.com":
            assert json.loads(request.content)["include_raw_content"] == "markdown"
            return httpx.Response(200, json=response)
        return httpx.Response(500)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await WebSearchSource(client, TAVILY).search("sourdough bread", TOPIC)

    mentions = asyncio.run(go())
    got = {(m.video_id, m.tier) for m in mentions}
    assert ("book:amazon.com/dp/0811870413", Tier.ARTICLE) in got
    assert ("course:udemy.com/course/sourdough-masterclass", Tier.SEARCH) in got
    assert not any("B000000001" in m.video_id for m in mentions)
    assert not any("facebook.com" in url for url in seen)


def test_a_result_titled_with_its_own_address_takes_the_title_from_the_link():
    from app.sources.websearch import _page_title
    assert _page_title("https://www.udemy.com/course/complete-python-bootcamp/") is None
    assert _page_title("udemy.com/course/complete-python-bootcamp") is None
    assert _page_title("2024 Complete Python Bootcamp: From Zero to Hero") == "2024 Complete Python Bootcamp: From Zero to Hero"


def test_course_titles_lose_page_clutter():
    from app.sources.websearch import _page_title
    assert _page_title("Online Course: Python 3 Decorators from Pluralsight | Class Central") == \
        "Python 3 Decorators from Pluralsight"
    assert _page_title('"Chord Chemistry"') == "Chord Chemistry"


def test_serper_is_always_asked_for_ten_results():
    """Serper rejects num=8, 15 or 20 with 400 Bad Request; extra results are dropped here."""
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append(body["num"])
        organic = [{"link": f"https://youtu.be/{i:011d}", "title": "t", "snippet": "s"} for i in range(body["num"])]
        return httpx.Response(200, json={"organic": organic})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            source = WebSearchSource(client, SERPER)
            return [await source._search_web("q", youtube_only=True, max_results=15),
                    await source._search_web("q", max_results=8, only=("oreilly.com",))]

    fifteen, eight = asyncio.run(go())
    assert sent == [10, 10]
    assert len(fifteen) == 10 and len(eight) == 8


def test_result_pages_are_article_candidates_for_any_topic():
    # Seen live: "how to become a male hair dresser" had 0 articles though the search found career guides.
    pages = [m for m in run(TAVILY, pages_too=True) if is_page_itself(m)]
    assert [(m.video_id, m.title) for m in pages] == [
        ("article:realpython.com/best-python-videos", "Best Python videos"),
        ("article:cs.stanford.edu/python-notes", "CS notes"),
    ]  # not the reddit thread (a forum) and not the YouTube video
