import pytest

from app.ownership import is_same_owner, is_self_promotion, page_owners

UC = "UC" + "a" * 22


def test_page_owners_reads_meta_json_ld_and_the_sites_own_social_links():
    page = f"""<html><head>
    <meta name="author" content="Kevin Stratvert">
    <meta property="og:site_name" content="Howcast">
    <script type="application/ld+json">{{"@type": "Organization", "name": "Acme Learning",
        "sameAs": ["https://www.youtube.com/@acmelearning", "https://x.com/acme"]}}</script>
    </head><body>
    <header><a href="https://www.youtube.com/channel/{UC}">YouTube</a></header>
    <p>Watch <a href="https://www.youtube.com/@SomeoneElse">this other channel</a>, it's great.</p>
    <p><a href="https://youtube.com/user/mybrand?sub_confirmation=1">Subscribe to my channel</a></p>
    <footer><a href="https://www.youtube.com/watch?v=dQw4w9WgXcQ">a video</a></footer>
    </body></html>"""
    assert [o for o in page_owners(page) if not o.startswith("text:")] == [
        "Kevin Stratvert", "Howcast", "Acme Learning", "acmelearning", UC, "mybrand"]


@pytest.mark.parametrize("owner, channel, channel_id, same", [
    ("Howcast", "HowcastSportsFitness", None, True),
    ("howcast", "Howcast", None, True),
    ("Kevin Stratvert", "Kevin Stratvert", None, True),
    (UC, "Anything", UC, True),
    (UC, "Anything", "UC" + "b" * 22, False),
    ("Medium", "Medium Rare Cooking", None, False),  # the platform, not the writer
    ("Python", "Python Simplified", None, False),  # one shared English word
    ("Corey Schafer", "Tech With Tim", None, False),
    ("", "Howcast", None, False),
])
def test_is_same_owner(owner, channel, channel_id, same):
    assert is_same_owner(owner, channel, channel_id) is same


def test_self_promotion_signals():
    # the site's name
    assert is_self_promotion("howcast.com", None, [], "HowcastSportsFitness")
    # the page's owner, on any site
    assert is_self_promotion("medium.com", None, ["Jane Codes"], "JaneCodes")
    # the person posting it
    assert is_self_promotion("reddit.com", "coreyschafer", [], "Corey Schafer")
    # a real recommendation
    assert not is_self_promotion("reddit.com", "pat", ["Reddit"], "Corey Schafer")
    assert not is_self_promotion("realpython.com", None, ["Real Python"], "Corey Schafer")
    # nothing known about the video
    assert not is_self_promotion("howcast.com", None, [], None)


def test_a_blog_posts_byline_names_its_owner():
    page = '<p class="byline">By <a href="/u/cm">Cameron McKenzie</a></p><a rel="author" href="/x">Jane Codes</a>'
    assert page_owners(page) == ["Jane Codes", "Cameron McKenzie"]
    assert is_self_promotion("theserverside.com", None, page_owners(page), "Cameron McKenzie")
