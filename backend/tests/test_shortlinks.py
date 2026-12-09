import asyncio

import httpx

from app import shortlinks
from app.resources import find_resources

PAGE = """<h2>Best bread books</h2>
<p><b>Tartine Bread, by Chad Robertson</b> <a href="https://amzn.to/3xYzAbc">buy</a></p>
<p><b>Flour Water Salt Yeast</b> <a href="https://a.co/d/9QwErTy">buy</a></p>
<p><b>Slow link</b> <a href="https://amzn.to/slow123">buy</a></p>"""


def handler(request):
    if request.url.path == "/3xYzAbc":
        return httpx.Response(301, headers={"location": "https://www.amazon.com/dp/0811870413?tag=aff-20"})
    if request.url.path == "/d/9QwErTy":
        return httpx.Response(302, headers={"location": "https://www.amazon.com/Flour-Water-Salt-Yeast/dp/160774273X"})
    return httpx.Response(404)


def test_short_amazon_links_become_books():
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await shortlinks.expand(None, client, shortlinks.short_links(PAGE))

    full = asyncio.run(go())
    assert set(full) == {"https://amzn.to/3xYzAbc", "https://a.co/d/9QwErTy"}  # the 404 stays as it was
    books = {r.id for r in find_resources(shortlinks.replace(PAGE, full))}
    assert books == {"book:amazon.com/dp/0811870413", "book:amazon.com/dp/160774273X"}


def test_nothing_to_expand():
    assert asyncio.run(shortlinks.expand(None, httpx.AsyncClient(), [])) == {}
    assert shortlinks.replace("no links", {}) == "no links"
