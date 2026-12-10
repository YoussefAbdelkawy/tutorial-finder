import asyncio

import httpx

from app.repo_language import asked_language, other_language, wrong_language_repos


def test_the_search_names_one_language_or_none():
    assert asked_language("advanced python decorators") == {"Python", "Cython"}
    assert "TypeScript" in asked_language("react hooks tutorial")
    assert asked_language("how to draw a horse") is None
    assert asked_language("python vs javascript") is None  # two languages: nothing is "another" one


def test_lists_and_notebooks_are_not_another_language():
    wanted = asked_language("python decorators")
    assert other_language("JavaScript", wanted)
    assert not other_language("Python", wanted)
    assert not other_language(None, wanted)
    assert not other_language("Jupyter Notebook", wanted)
    assert not other_language("Markdown", wanted)


def test_a_javascript_repo_is_left_out_of_a_python_search():
    languages = {"/repos/tc39/proposal-decorators": "JavaScript", "/repos/GrahamDumpleton/wrapt": "Python",
                 "/repos/lord63/awesome-python-decorator": None}

    def handler(request):
        if request.url.path == "/repos/gone/away":
            return httpx.Response(404)
        return httpx.Response(200, json={"language": languages[request.url.path]})

    async def go(query):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await wrong_language_repos(None, client, "", query, [
                "repo:github.com/tc39/proposal-decorators", "repo:github.com/GrahamDumpleton/wrapt",
                "repo:github.com/lord63/awesome-python-decorator", "repo:github.com/gone/away"])

    assert asyncio.run(go("advanced python decorators")) == {"repo:github.com/tc39/proposal-decorators"}
    assert asyncio.run(go("how to bake bread")) == set()  # no language named: GitHub isn't asked
