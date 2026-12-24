import re


from app.models import SearchResult
from app.pipeline.results import _card
from app.youtube_links import watch_url


def test_search_page_is_served(client):
    page = client.get("/")
    assert page.status_code == 200 and "What do you want to learn?" in page.text
    assert client.get("/style.css").status_code == 200


def test_every_script_the_page_loads_is_served(client):
    scripts = re.findall(r'<script src="([^"]+)"', client.get("/").text)
    assert len(scripts) > 1  # the page script is split into several files
    for name in scripts:
        assert client.get("/" + name).status_code == 200, name


def test_the_page_loads_the_saved_list_script_after_the_results_script(client):
    scripts = re.findall(r'<script src="([^"]+)"', client.get("/").text)
    assert scripts.index("saved.js") > scripts.index("results.js")  # results.js calls syncSaved()
    assert 'id="my-list"' in client.get("/").text and client.get("/saved.js").status_code == 200


def test_the_page_loads_the_compare_script_after_the_saved_list_script(client):
    scripts = re.findall(r'<script src="([^"]+)"', client.get("/").text)
    assert scripts.index("compare.js") > scripts.index("saved.js")  # cards.js calls compareButton()
    assert 'id="compare"' in client.get("/").text and client.get("/compare.js").status_code == 200


def test_the_page_loads_the_path_script_after_the_compare_script(client):
    scripts = re.findall(r'<script src="([^"]+)"', client.get("/").text)
    assert scripts.index("path.js") > scripts.index("compare.js")  # results.js calls buildPath()
    assert 'id="path-toggle"' in client.get("/").text and client.get("/path.js").status_code == 200


def test_api_routes_still_win_over_the_page(client):
    assert client.get("/api/health").json()["ok"] is True


def _row(video_id, jump):
    return SearchResult(search_id=1, video_id=video_id, rank=1, score=1, relevance=1, trust=1, recommenders=1,
                        sites=[], why="", quotes=[], warnings=[], jump_to_s=jump)


def test_card_link_starts_at_the_known_minute():
    assert _card(_row("aaaaaaaaaaa", 90), None)["url"] == "https://youtu.be/aaaaaaaaaaa?t=90"
    assert _card(_row("aaaaaaaaaaa", None), None)["url"] == watch_url("aaaaaaaaaaa")
    playlist = "PLabcdefghijklmnopqrstuvwxyz012345"
    assert _card(_row(playlist, 90), None)["url"] == watch_url(playlist)
