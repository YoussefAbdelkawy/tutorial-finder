import asyncio

import httpx

from app.config import Settings
from app.sources.github_lists import GitHubListsSource
from app.topics import Topic

README = """# Awesome Chess
## Learn
* [Chess Fundamentals](https://www.youtube.com/watch?v=dQw4w9WgXcQ) - free video course
* [Logical Chess](https://www.amazon.com/Logical-Chess-Move-Irving-Chernev/dp/0713484640) - classic book
## Openings
* [Opening principles](https://www.youtube.com/watch?v=kJQP7kiw5Fk)
## Engines
* [Stockfish](https://github.com/official-stockfish/Stockfish)
"""
SEARCH = {"items": [
    {"full_name": "someone/awesome-chess", "stargazers_count": 500, "fork": False, "archived": False},
    {"full_name": "someone/chess-engine", "stargazers_count": 900, "fork": False, "archived": False},  # code, not a list
    {"full_name": "known/awesome-chess-list", "stargazers_count": 300, "fork": False, "archived": False},  # in topics.yaml
    {"full_name": "other/awesome-python", "stargazers_count": 9000, "fork": False, "archived": False},  # mentions chess
]}


def run(query, tech=False, token="", seen=None):
    seen = [] if seen is None else seen

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "api.github.com":
            return httpx.Response(200, json=SEARCH)
        if "someone/awesome-chess" in str(request.url):
            return httpx.Response(200, text=README)
        return httpx.Response(404)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            source = GitHubListsSource(client, Settings(_env_file=None, github_token=token))
            return await source.search(query, Topic("chess", tech=tech, awesome_lists=("known/awesome-chess-list",)))

    return asyncio.run(go())


def test_reads_lists_named_after_the_subject_and_keeps_every_kind():
    found = run("learn chess")
    assert [(m.video_id, m.source) for m in found] == [
        ("dQw4w9WgXcQ", "github_lists"),
        ("book:amazon.com/dp/0713484640", "github_lists"),
        ("kJQP7kiw5Fk", "github_lists"),
    ]  # the engine repo is left out: chess isn't a tech topic
    assert found[1].title == "Logical Chess" and found[0].site == "github.com/someone/awesome-chess"


def test_words_the_list_name_doesnt_cover_must_match_the_line_or_heading():
    assert [m.video_id for m in run("chess openings")] == ["kJQP7kiw5Fk"]


def test_search_asks_for_starred_lists_and_sends_the_token():
    seen = []
    run("chess", tech=True, token="ghp_test", seen=seen)
    searches = [r for r in seen if r.url.host == "api.github.com"]
    assert len(searches) == 3 and all("stars:>=20" in r.url.params["q"] for r in searches)  # awesome, resources, the subject alone
    assert searches[0].headers["Authorization"] == "Bearer ghp_test"
    assert not any("chess-engine" in str(r.url) or "awesome-python" in str(r.url) or "known/" in str(r.url) for r in seen)


def test_nothing_to_search_for():
    assert run("how to learn") == []


def test_rate_limit_means_no_lists_not_a_failed_search():
    def handler(request):
        return httpx.Response(403, json={"message": "API rate limit exceeded"})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await GitHubListsSource(client).search("chess", Topic("chess"))

    assert asyncio.run(go()) == []


RAG_README = """# RAG All-in-one
## Courses
* [RAG course](https://www.coursera.org/learn/retrieval-augmented-generation-rag)
## Videos
* [RAG from scratch](https://www.youtube.com/watch?v=sVcwVQRHIc8)
"""


def test_the_web_finds_lists_github_search_misses_and_code_repos_join_the_repos_tab():
    # Seen live: "how to build a rag app" searched GitHub for "app build rag awesome" and found nothing,
    # while a web search finds github.com/lehoanglong95/rag-all-in-one.
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "google.serper.dev":
            asked.append(request.content.decode())
            return httpx.Response(200, json={"organic": [
                {"link": "https://github.com/lehoanglong95/rag-all-in-one", "title": "rag-all-in-one", "snippet": "A guide"},
                {"link": "https://github.com/topics/rag", "title": "rag topic", "snippet": ""},
            ]})
        if request.url.host == "api.github.com":
            asked.append(request.url.params["q"])
            return httpx.Response(200, json={"items": [
                {"full_name": "infiniflow/ragflow", "stargazers_count": 60000, "description": "RAG engine"},
            ]})
        if "lehoanglong95/rag-all-in-one" in str(request.url):
            return httpx.Response(200, text=RAG_README)
        return httpx.Response(404)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            source = GitHubListsSource(client, Settings(_env_file=None, serper_api_key="k", tavily_api_key=""))
            return await source.search("how to build a rag app", Topic("programming", tech=True))

    found = asyncio.run(go())
    ids = [m.video_id for m in found]
    assert "course:coursera.org/learn/retrieval-augmented-generation-rag" in ids and "sVcwVQRHIc8" in ids
    assert "repo:github.com/infiniflow/ragflow" in ids  # a popular RAG repo for the Repos tab
    assert all("build" not in q and "app" not in q for q in asked)  # searched for "rag", not "app build rag"
