import asyncio

import httpx

from app.named_books import NamedBook, look_up, named_books


def test_named_books_in_bold_lists_quotes_and_markdown():
    page = """<p><b>Tartine Bread, by Chad Robertson</b></p><li>Modernist Bread</li>
    <p>I learned from "Figure Drawing for All It's Worth" by Andrew Loomis.</p>
    <p><em>Photo by John Smith</em></p><li>Video tutorial by Proko Studios</li>"""
    assert named_books(page) == [NamedBook("Tartine Bread", "Chad Robertson"),
                                 NamedBook("Figure Drawing for All It's Worth", "Andrew Loomis")]
    md = "- Genki: An Integrated Course in Elementary Japanese by Eri Banno\n- Remembering the Kanji by James Heisig"
    assert [b.title for b in named_books(md)] == ["Genki: An Integrated Course in Elementary Japanese",
                                                  "Remembering the Kanji"]
    assert named_books(None) == [] and named_books("plain text with no books") == []


def test_open_library_must_agree_on_title_and_author():
    answers = {
        "Tartine Bread": {"docs": [{"key": "/works/OL1W", "title": "Tartine Bread", "author_name": ["Chad Robertson"]}]},
        "Some Blog Series": {"docs": [{"key": "/works/OL2W", "title": "Unrelated Book", "author_name": ["Chad Robertson"]}]},
        "Bread Basics": {"docs": [{"key": "/works/OL3W", "title": "Bread Basics", "author_name": ["Someone Else"]}]},
        "Missing Book": {"docs": []},
    }

    def handler(request):
        return httpx.Response(200, json=answers[request.url.params["title"]])

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await look_up(None, client, [NamedBook(t, "Chad Robertson") for t in answers])

    assert asyncio.run(go()) == {NamedBook("Tartine Bread", "Chad Robertson"): ("book:openlibrary.org/works/OL1W", "Tartine Bread")}
