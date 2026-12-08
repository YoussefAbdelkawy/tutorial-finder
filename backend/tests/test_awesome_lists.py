import asyncio
from pathlib import Path

import httpx
import pytest

from app.sources.awesome_lists import AwesomeListsSource
from app.sources.text import query_words
from app.sources.base import Tier
from app.topics import Topic

# A real excerpt of free-programming-books/courses/free-courses-en.md, plus a Django and a Rust line.
EXCERPT = (Path(__file__).parent / "fixtures" / "awesome_free_courses_excerpt.md").read_text(encoding="utf-8")
LIST = "EbookFoundation/free-programming-books/courses/free-courses-en.md"
RAW = "https://raw.githubusercontent.com/EbookFoundation/free-programming-books/HEAD/courses/free-courses-en.md"


def fake_github(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url == RAW:
        return httpx.Response(200, text=EXCERPT)
    if url == "https://raw.githubusercontent.com/someone/awesome-x/HEAD/readme.md":
        return httpx.Response(200, text="## Xylophone\n- [Xylophone basics](https://youtu.be/kJQP7kiw5Fk)\n")
    if "awesome-x" in url or "missing" in url:
        return httpx.Response(404)
    if "down" in url:
        return httpx.Response(503)
    raise AssertionError(f"unexpected request to {url}")


def run(query, lists=(LIST,), handler=fake_github, tech=True):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await AwesomeListsSource(client).search(query, Topic("t", awesome_lists=tuple(lists), tech=tech))

    return asyncio.run(go())


def test_learn_python_finds_videos_from_the_python_section():
    mentions = [m for m in run("learn python") if ":" not in m.video_id]  # videos only; courses below
    assert [m.video_id for m in mentions] == ["PXMJ6FS7llk", "f79MRyMsjrQ", "e1IyzVyrLSU"]
    first = mentions[0]
    assert first.tier is Tier.CURATED and first.site == "github.com/EbookFoundation/free-programming-books"
    assert first.text_snippet == "[Python] Automate with Python - Full course for Beginners - FreeCodeCamp"
    assert first.url.startswith("https://github.com/EbookFoundation/free-programming-books/blob/HEAD/courses/")
    assert first.url.endswith("#L16")


def test_courses_on_the_list_count_too_with_their_names():
    courses = [m for m in run("learn python") if m.video_id.startswith("course:")]
    assert [(m.video_id, m.title) for m in courses] == [
        ("course:coursera.org/learn/interactive-python-1", "An Introduction to Interactive Programming in Python (Part 1)"),
        ("course:coursera.org/learn/interactive-python-2", "An Introduction to Interactive Programming in Python (Part 2)"),
        ("course:bento.io/topic/python", "Bento Python Learning Track"),  # a course list: any site counts
    ]
    assert courses[0].tier is Tier.CURATED


def test_other_repos_on_the_list_count():
    text = "### Python\n* [Requests](https://github.com/psf/requests) - learn python HTTP\n"
    found = run("python", lists=("owner/list",), handler=lambda request: httpx.Response(200, text=text))
    assert [(m.video_id, m.title) for m in found] == [("repo:github.com/psf/requests", "Requests")]


def test_repos_are_left_out_of_non_tech_topics():
    text = "### Guitar\n* [SciTuner](https://github.com/k/scituner) guitar tuner\n* [Justin Guitar](https://www.justinguitar.com)\n"
    found = run("guitar", lists=("owner/list",), handler=lambda request: httpx.Response(200, text=text), tech=False)
    assert [m.video_id for m in found] == ["course:justinguitar.com"]


def test_the_lists_own_repo_is_not_a_pick():
    text = "### Python\n* [Contribute](https://github.com/EbookFoundation/free-programming-books) to this python list\n"
    assert run("python", handler=lambda request: httpx.Response(200, text=text)) == []


def test_sub_headings_keep_the_parent_heading():
    django = run("python")[-1]
    assert django.text_snippet == "[Python > Django] Django Crash Course - Traversy Media"
    assert django.start_s == 120


def test_word_in_the_line_matches_outside_its_section():
    assert [m.video_id for m in run("django")] == ["e1IyzVyrLSU"]


def test_playlists_count_and_other_sections_are_left_out():
    ids = [m.video_id for m in run("git merge conflict") if ":" not in m.video_id]  # videos and playlists
    assert ids == [
        "apGV9Kg7ics",
        "PLErOmyzRKOCoLfGDg91NbuGlRahF5mElq",  # a whole course (playlist)
        "PLFBirL3MAv29Vy_L7MmV2QaZLvAadFPHR",
        "8JJ101D3knE",
    ]
    assert "5C_HPTJg5ek" not in ids  # Rust


def test_filler_words_alone_match_nothing():
    assert query_words("learn the best tutorial for beginners") == set()
    assert run("learn the best tutorial for beginners") == []


def test_word_match_is_whole_word():
    assert run("rus") == []  # not "Rust"
    assert query_words("C++ and C#") == {"c++", "c#"}


def test_repo_without_path_reads_its_readme_trying_lowercase_names():
    assert [m.video_id for m in run("xylophone", lists=["someone/awesome-x"])] == ["kJQP7kiw5Fk"]


def test_missing_or_broken_list_is_skipped(caplog):
    mentions = run("python", lists=["nobody/missing", "nobody/down/list.md", LIST])
    assert len(mentions) == 6  # 3 videos and 3 courses
    assert "skipped nobody/missing" in caplog.text and "skipped nobody/down/list.md" in caplog.text


@pytest.mark.parametrize("lists", [(), ("nobody/missing",)])
def test_no_lists_returns_empty(lists):
    assert run("python", lists=lists) == []


def test_html_entities_in_entries_are_decoded():
    text = "### JavaScript\n* [Unit Testing &amp; BDD](https://youtu.be/u5cLK1UrFyQ) - Traversy Media\n"
    mentions = run("javascript", handler=lambda r: httpx.Response(200, text=text))
    assert mentions[0].text_snippet == "[JavaScript] Unit Testing & BDD - Traversy Media"


@pytest.mark.parametrize("path, kind", [
    ("books/free-programming-books-langs.md", "book"),
    ("courses/free-courses-en.md", "course"),
    ("README.md", None),
    ("docs/books-i-like.md", None),  # only a folder named for the kind counts
])
def test_list_kind_comes_from_the_folder(path, kind):
    from app.sources.awesome_lists import list_kind

    assert list_kind(path) == kind
