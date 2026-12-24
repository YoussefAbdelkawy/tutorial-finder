import asyncio

import httpx

from app.book_info import add_book_info, blurb, verdict
from app.models import Video
from app.ranker import VideoIn, find_reuploads


def test_verdict_reads_the_rating_and_how_many_rated():
    assert verdict(4.6, 1200) == "Readers rate it highly"
    assert verdict(4.0, 40) == "Readers mostly like it"
    assert verdict(3.5, 40) == "Mixed reviews"
    assert verdict(2.4, 40) == "Readers mostly didn't like it"
    assert verdict(5.0, 2) == "Too few ratings to judge"  # two fans don't make a verdict
    assert verdict(None, 0) == "Too few ratings to judge"


def test_blurb_keeps_the_first_sentences_without_html():
    text = "<p>A <b>complete</b> guide for new barbers. Covers clippers, fades and hygiene.</p> Third one here."
    assert blurb(text) == ["A complete guide for new barbers.", "Covers clippers, fades and hygiene."]
    assert blurb(None) == []


GOOGLE = {"items": [{"volumeInfo": {
    "title": "The Men's Hair Book", "authors": ["Rogelio Samson"], "publishedDate": "2013-04-02",
    "pageCount": 112, "averageRating": 4.5, "ratingsCount": 31, "categories": ["Health & Fitness"],
    "description": "A male's guide to hair care and styles. Written for complete beginners.",
    "imageLinks": {"thumbnail": "http://books.google.com/x.jpg"}}}]}


def run(handler, rows):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await add_book_info(None, client, rows)
    return asyncio.run(go())


def test_a_book_gets_author_year_blurb_and_rating():
    asked = []

    def handler(request):
        asked.append(str(request.url))
        return httpx.Response(200, json=GOOGLE)

    row = Video(video_id="book:amazon.com/dp/1482783339", status="ok", title="The Men's Hair Book: A Male's Guide")
    video = Video(video_id="abcdefghijk", status="ok", title="A video")
    assert run(handler, {row.video_id: row, video.video_id: video}) == 1
    assert "isbn%3A1482783339" in asked[0]  # a digits-only ASIN is the ISBN
    assert row.channel == "Rogelio Samson" and row.published_at.year == 2013
    assert row.summary[0]["text"] == "A male's guide to hair care and styles."
    assert row.info["rating"] == 4.5 and row.info["ratings"] == 31 and row.info["pages"] == 112
    assert row.info["verdict"] == "Readers rate it highly" and row.info["rated_on"] == "Google Books"
    assert row.thumbnail_url == "https://books.google.com/x.jpg"
    assert video.info is None  # videos are left alone


def test_open_library_fills_in_when_google_has_nothing():
    def handler(request):
        if request.url.host == "www.googleapis.com":
            return httpx.Response(200, json={"totalItems": 0})
        if request.url.path == "/search.json":
            return httpx.Response(200, json={"docs": [{"key": "/works/OL1W", "title": "Hair Dressers Marketing",
                                                       "author_name": ["Ann Lee"], "first_publish_year": 2001,
                                                       "ratings_average": 3.91, "ratings_count": 12}]})
        return httpx.Response(200, json={"description": {"value": "How salons find clients. With examples from real shops."}})

    row = Video(video_id="book:openlibrary.org/works/OL1W", status="ok", title="Hair Dressers Marketing")
    assert run(handler, {row.video_id: row}) == 1
    assert row.channel == "Ann Lee" and row.info["rating"] == 3.9 and row.info["rated_on"] == "Open Library"
    assert row.info["about"] == ["How salons find clients.", "With examples from real shops."]


def test_a_failing_service_leaves_the_card_bare():
    row = Video(video_id="book:amazon.com/dp/B00C6UZPIO", status="ok", title="Some Book")
    assert run(lambda request: httpx.Response(503), {row.video_id: row}) == 0
    assert row.info is None and row.channel is None


def test_two_listings_of_one_book_are_one_result():
    books = {"book:amazon.com/dp/1482783339": VideoIn("book:amazon.com/dp/1482783339", title="The Men's Hair Book"),
             "book:amazon.com/dp/B00C6UZPIO": VideoIn("book:amazon.com/dp/B00C6UZPIO", title="The Men's Hair Book")}
    assert find_reuploads(books, {"book:amazon.com/dp/1482783339": 2}) == {
        "book:amazon.com/dp/B00C6UZPIO": "book:amazon.com/dp/1482783339"}


def test_a_title_match_must_include_the_subtitle():
    from app.book_info import _same_title
    ours = "The Men's Hair Book: A Male's Guide To Hair Care, Hair Styles ..."
    assert not _same_title(ours, "The men's hair book")  # a 1974 book with the same main title
    assert _same_title(ours, "The Men's Hair Book A Male's Guide To Hair Care, Hair Styles, Hair Grooming")


def test_the_key_is_sent_but_an_isbn_goes_to_open_library_by_isbn_when_google_refuses():
    asked = []

    def handler(request):
        asked.append(request)
        if request.url.host == "www.googleapis.com":
            return httpx.Response(429)
        return httpx.Response(200, json={"docs": [{"key": "/works/OL5W", "title": "Anything",
                                                   "author_name": ["Rogelio Samson"], "first_publish_year": 2013}]})

    row = Video(video_id="book:amazon.com/dp/1482783339", status="ok", title="The Men's Hair Book")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await add_book_info(None, client, {row.video_id: row}, google_key="k123")
    assert asyncio.run(go()) == 1
    assert asked[0].headers["X-Goog-Api-Key"] == "k123"
    assert "k123" not in str(asked[0].url)  # never in the URL, which ends up in logs
    assert asked[1].url.params["q"] == "isbn:1482783339"
    assert row.channel == "Rogelio Samson"


def test_books_are_looked_up_best_first_and_only_those_in_the_order():
    rows = {i: Video(video_id=i, status="ok", title=t) for i, t in
            [("book:amazon:B0001", "Parchment Paper Sheets"), ("book:amazon:B0002", "Flour Water Salt Yeast")]}
    asked = []

    def handler(request):
        asked.append(request.url.params.get("q"))
        return httpx.Response(404)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await add_book_info(None, client, rows, order=["book:amazon:B0002"])

    asyncio.run(run())
    assert asked and all("Parchment" not in (q or "") for q in asked)


def test_shop_titles_are_cleaned_before_they_are_matched():
    from app.book_info import _same_title, clean_title

    assert clean_title("Lord of Mysteries (5 book series)") == "Lord of Mysteries"
    assert clean_title("Lord of Mysteries: Book1 -") == "Lord of Mysteries: Book1"
    assert clean_title("Lord of Mysteries, Vol. 1: The Clown by Cuttlefish That Loves Diving") == \
        "Lord of Mysteries, Vol. 1: The Clown"
    assert _same_title("Lord of the Mysteries Volume 1: Clown by Ai Qianshui de Wuzei", "Lord of the Mysteries")
    assert not _same_title("The Men's Hair Book: A Male's Guide To Hair Care", "The Men's Hair Book")


def test_catalogues_are_asked_for_the_main_title_without_volume_words():
    from app.book_info import search_title

    assert search_title("Lord of Mysteries, Vol. 1: The Clown, Part I by Someone") == "Lord of Mysteries"
    assert search_title("Lord of Mysteries: Book1 -") == "Lord of Mysteries"
    assert search_title("Python Crash Course, 3rd Edition") == "Python Crash Course"
    assert search_title("The Men's Hair Book: A Male's Guide") == "The Men's Hair Book"
