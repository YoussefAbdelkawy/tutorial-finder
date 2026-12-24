import asyncio
import json

import httpx

from app.config import Settings
from app.sources.resourcesearch import COURSE_SITES_EACH, ResourceSearchSource, shop_title, subject_of
from app.topics import Topic


def test_subject_drops_the_how_to_words():
    assert subject_of("how to make sand art") == "sand art"
    assert subject_of("learn python for beginners") == "python"


def test_shop_titles_lose_the_shop_author_and_isbn():
    assert shop_title("Sand Art For Beginners: Step-by-Step Guide: Jordan, Barry: 9798376543210: Amazon.com: Books") \
        == "Sand Art For Beginners: Step-by-Step Guide"
    assert shop_title("Amazon.com: Sand Art For Beginners eBook : Jordan, Barry: Kindle Store") == "Sand Art For Beginners"
    assert shop_title("Making Art with Sand and Earth by Gillian Chapman | Goodreads") == "Making Art with Sand and Earth"


def run(settings, handler, query="how to make sand art"):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await ResourceSearchSource(client, settings).search(query, Topic(name="art"))
    return asyncio.run(go())


def test_books_and_courses_come_from_the_library_and_the_shops():
    asked = []

    def handler(request):
        if request.url.host == "openlibrary.org":
            return httpx.Response(200, json={"docs": [
                {"key": "/works/OL1W", "title": "Sand Art", "author_name": ["Anna Smith"], "first_publish_year": 2001},
                {"key": "/works/OL2W", "title": "Making Art with Sand and Earth"},
                {"key": "/works/OL3W", "title": "Beach Holidays"},  # doesn't name the subject
            ]})
        body = json.loads(request.content)
        asked.append((body["query"], tuple(body.get("include_domains", ()))))
        if body["query"] == "how to make sand art":  # the query as typed: guides and posts
            return httpx.Response(200, json={"results": [
                {"url": "https://www.artsy-crafts.com/projects/how-to-make-sand-art", "title": "How to Make Sand Art | Artsy", "content": "steps"},
                {"url": "https://www.reddit.com/r/crafts/comments/1/sand_art/", "title": "Sand art?", "content": ""},  # a forum
                {"url": "https://www.artsy-crafts.com/", "title": "Artsy", "content": ""},  # a home page
            ]})
        if body["query"] == "sand art book":
            return httpx.Response(200, json={"results": [
                {"url": "https://www.amazon.com/dp/B0BXYZ1234", "title": "Amazon.com: Sand Art For Beginners eBook : Jordan, Barry: Kindle Store", "content": "a starter guide"},
                {"url": "https://www.amazon.com/s?k=sand+art", "title": "Amazon search", "content": ""},  # not one book
            ]})
        return httpx.Response(200, json={"results": [
            {"url": "https://www.domestika.org/en/courses/1234-sand-painting", "title": "Sand Painting | Domestika", "content": "learn"},
        ]})

    mentions = run(Settings(_env_file=None, youtube_api_key="", google_books_key="", tavily_api_key="k"), handler)
    by_id = {m.video_id: m for m in mentions}
    assert set(by_id) == {"book:openlibrary.org/works/OL1W", "book:openlibrary.org/works/OL2W",
                          "book:amazon.com/dp/B0BXYZ1234", "course:domestika.org/courses/1234-sand-painting",
                          "article:artsy-crafts.com/projects/how-to-make-sand-art"}
    assert by_id["article:artsy-crafts.com/projects/how-to-make-sand-art"].title == "How to Make Sand Art"
    assert by_id["book:amazon.com/dp/B0BXYZ1234"].title == "Sand Art For Beginners"
    assert all(m.tier == 4 for m in mentions)  # candidates, not recommendations
    assert {q for q, _ in asked} == {"sand art book", "sand art online course", "sand art course", "how to make sand art",
                                     "sand art guide for beginners"}
    assert {d for q, d in asked if q == "sand art course"} == {(site,) for site in COURSE_SITES_EACH}


def test_without_a_web_search_key_the_library_still_answers_and_errors_are_skipped():
    def handler(request):
        return httpx.Response(500)

    assert run(Settings(_env_file=None, youtube_api_key="", google_books_key="", tavily_api_key="", serper_api_key=""), handler) == []


def test_a_long_subject_is_tried_again_with_its_last_two_words():
    # Seen live: "how to become a male hair dresser" found no books or courses at all.
    asked = []

    def handler(request):
        if request.url.host == "openlibrary.org":
            q = request.url.params["q"]
            asked.append(("library", q))
            docs = [{"key": "/works/OL9W", "title": "The Hairdresser's Handbook"}] if q == "hair dresser" else []
            return httpx.Response(200, json={"docs": docs})
        body = json.loads(request.content)
        asked.append(("web", body["query"]))
        if body["query"] == "hair dresser course":
            return httpx.Response(200, json={"results": [
                {"url": "https://www.udemy.com/course/barbering-basics/", "title": "Barbering Basics", "content": ""}]})
        return httpx.Response(200, json={"results": []})

    mentions = run(Settings(_env_file=None, youtube_api_key="", google_books_key="", tavily_api_key="k"), handler, query="how to become a male hair dresser")
    assert {m.video_id for m in mentions} == {"book:openlibrary.org/works/OL9W", "course:udemy.com/course/barbering-basics"}
    assert ("library", "male hair dresser") in asked and ("library", "hair dresser") in asked
    assert ("web", "male hair dresser book") in asked and ("web", "hair dresser book") in asked


def test_a_short_subject_is_searched_once():
    asked = []

    def handler(request):
        asked.append(request.url.host)
        if request.url.host == "openlibrary.org":
            return httpx.Response(200, json={"docs": []})
        return httpx.Response(200, json={"results": []})

    run(Settings(_env_file=None, youtube_api_key="", google_books_key="", tavily_api_key="k"), handler)
    # books, courses (the open web and each course site at once), articles (as typed and as a guide)
    assert sorted(asked) == ["api.tavily.com"] * 10 + ["openlibrary.org"]


def test_blank_books_are_left_out_unless_asked_for():
    from app.sources.resourcesearch import is_blank_book
    assert is_blank_book("Hair Dresser's Notebook")
    assert is_blank_book("Hair Dresser Gift Idea Lined Journal")
    assert is_blank_book("Little Big Hair Dresser Coloring Book")
    assert not is_blank_book("The Men's Hair Book: A Male's Guide To Hair Care")
    assert not is_blank_book("Bullet Journal Method", "bullet journal method")


def test_the_most_read_library_books_come_first():
    def handler(request):
        if request.url.host == "openlibrary.org":
            assert "readinglog_count" in request.url.params["fields"]
            return httpx.Response(200, json={"docs": [
                {"key": f"/works/OL{n}W", "title": f"Sand Art {n}", "readinglog_count": n} for n in range(10)]})
        return httpx.Response(200, json={"results": []})

    mentions = run(Settings(_env_file=None, youtube_api_key="", google_books_key="", tavily_api_key="", serper_api_key=""), handler)
    assert [m.video_id for m in mentions][:3] == [f"book:openlibrary.org/works/OL{n}W" for n in (9, 8, 7)]

def test_courses_are_first_looked_for_anywhere_on_the_web():
    # Seen live: "claude online course" limited to course shops came back empty.
    asked = []

    def handler(request):
        if request.url.host == "openlibrary.org":
            return httpx.Response(200, json={"docs": []})
        body = json.loads(request.content)
        asked.append((body["query"], tuple(body.get("include_domains", ()))))
        if body["query"] == "claude online course" and not body.get("include_domains"):
            return httpx.Response(200, json={"results": [
                {"url": "https://anthropic.skilljar.com/claude-101", "title": "Claude 101", "content": ""},
                {"url": "https://www.coursera.org/learn/claude-code-in-action", "title": "Claude Code in Action", "content": ""},
                {"url": "https://school.example.com/courses/claude-for-work", "title": "Claude for Work", "content": ""},
                {"url": "https://school.example.com/courses/excel-basics", "title": "Excel Basics", "content": ""},
                {"url": "https://www.instagram.com/p/claude-course/", "title": "Claude course", "content": ""},
            ]})
        return httpx.Response(200, json={"results": []})

    mentions = run(Settings(_env_file=None, youtube_api_key="", google_books_key="", tavily_api_key="k"), handler, query="how to use claude")
    courses = {m.video_id for m in mentions if m.video_id.startswith("course:")}
    assert courses == {"course:anthropic.skilljar.com/claude-101", "course:coursera.org/learn/claude-code-in-action",
                       "course:school.example.com/courses/claude-for-work"}
    assert ("claude online course", ("udemy.com", "coursera.org")) not in asked  # three found: no second search


def test_a_course_names_the_subject_in_another_word_form():
    from app.sources.resourcesearch import names_subject
    assert names_subject("Blender Animation Masterclass", "animate blender")
    assert names_subject("Watercolor Painting For Beginners", "watercolor paint")
    assert not names_subject("Maya Animation Basics", "animate blender")
    assert not names_subject("Art History 101", "artificial intelligence")


def test_seasonal_activity_books_are_left_out_unless_asked_for():
    from app.sources.resourcesearch import is_blank_book
    assert is_blank_book("How to Draw Pixel Art Christmas", "pixel art")
    assert is_blank_book("How to Draw Pixel Art Halloween", "pixel art")
    assert not is_blank_book("Christmas Cookie Decorating Guide", "christmas cookie decorating")


def test_google_books_finds_the_well_rated_books_with_the_key_in_a_header():
    def handler(request):
        if request.url.host == "www.googleapis.com":
            assert request.headers["X-Goog-Api-Key"] == "books-key" and "key" not in request.url.params
            return httpx.Response(200, json={"items": [
                {"id": "a1", "volumeInfo": {"title": "Sand Art Basics", "ratingsCount": 2, "averageRating": 4}},
                {"id": "b2", "volumeInfo": {"title": "Sand Art Masterclass", "authors": ["Ann Lee"],
                                            "ratingsCount": 90, "averageRating": 4.5, "publishedDate": "2019-01-01"}},
                {"id": "b3", "volumeInfo": {"title": "Sand Art Masterclass", "ratingsCount": 1}},  # another edition
                {"id": "c3", "volumeInfo": {"title": "Sand Art Halloween"}},
                {"id": "d4", "volumeInfo": {"title": "The Sand Art Murders", "categories": ["Fiction"]}},
                {"id": "e5", "volumeInfo": {"title": "Cooking Pasta"}},
            ]})
        return httpx.Response(200, json={"docs": []})

    mentions = run(Settings(_env_file=None, tavily_api_key="", serper_api_key="", google_books_key="books-key"), handler)
    assert [m.video_id for m in mentions] == ["book:books.google.com/books?id=b2", "book:books.google.com/books?id=a1"]
    assert "[rated 4.5 from 90 ratings]" in mentions[0].text_snippet and "by Ann Lee (2019)" in mentions[0].text_snippet


def test_google_books_failing_leaves_the_rest():
    def handler(request):
        if request.url.host == "www.googleapis.com":
            return httpx.Response(403, json={})
        return httpx.Response(200, json={"docs": [{"key": "/works/OL1W", "title": "Sand Art"}]})

    mentions = run(Settings(_env_file=None, tavily_api_key="", serper_api_key="", youtube_api_key="yt"), handler)
    assert [m.video_id for m in mentions] == ["book:openlibrary.org/works/OL1W"]
