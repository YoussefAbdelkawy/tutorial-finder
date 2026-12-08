import asyncio

import httpx
import pytest

from app.channel_about import channel_about
from app.ownership import is_self_promotion, named_in_about
from app.ranker import MentionIn, VideoIn, rank

EYE_ON_TECH = "@eyeontech eye on tech eye on tech is techtarget's video channel for it news and explainers."
CAMERON = "@cameronmckenzie cameron mckenzie i write about git and java at theserverside.com."


def test_reads_each_channel_once_and_survives_errors():
    seen = []

    def handler(request):
        seen.append(request.url.params["id"])
        if request.url.params["id"] == "UCbad":
            return httpx.Response(500)
        return httpx.Response(200, json={"items": [{"id": "UCgood", "snippet": {
            "title": "Eye on Tech", "customUrl": "@eyeontech", "description": "TechTarget's video channel"}}]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await channel_about(None, client, "key", ["UCgood", "UCgood", "UCbad", None])

    assert asyncio.run(go()) == {"UCgood": "@eyeontech eye on tech techtarget's video channel"}
    assert sorted(seen) == ["UCbad", "UCgood"]


def test_no_key_means_no_calls():
    assert asyncio.run(channel_about(None, httpx.AsyncClient(), "", ["UCgood"])) == {}


@pytest.mark.parametrize(
    ("site", "owners", "about", "own"),
    [
        ("theserverside.com", [], CAMERON, True),  # the description links the site
        ("www.theserverside.com", ["TechTarget"], EYE_ON_TECH, True),  # the description names the publisher
        ("theserverside.com", [], EYE_ON_TECH, False),  # nothing ties this page to the channel
        ("medium.com", ["Medium"], "read my posts on medium.com/@jane", False),  # a platform, not their site
        ("python.org", ["Python"], "learn python with me", False),  # a plain word isn't a brand
        ("realpython.com", ["Real Python"], "", False),
    ],
)
def test_a_site_or_company_the_channel_names_is_its_own(site, owners, about, own):
    assert named_in_about(site, owners, about) is own


def test_ranking_drops_a_page_from_the_channels_own_company():
    video = VideoIn("v", title="Undo a pushed git commit", channel="Eye on Tech", channel_id="UC" + "e" * 22,
                    about=EYE_ON_TECH)
    mention = MentionIn(video_id="v", source="websearch", site="theserverside.com", tier=3, url="https://x",
                        text="how to revert", vote="for", author="theserverside.com", owners=["TechTarget"])
    (r,) = rank({"v": 0.8}, [mention], {"v": video})
    assert r.recommenders == 0
    assert is_self_promotion("theserverside.com", None, ["TechTarget"], "Eye on Tech", None, EYE_ON_TECH)


SERVERSIDE = """<html><meta property="og:site_name" content="TheServerSide.com Java, AI, Spring">
<body><article>How to undo a pushed commit</article>
<footer><div>About | Contact | Privacy</div><p>Cameron McKenzie. The site is not affiliated with Informa TechTarget.</p></footer>
</body></html>"""


def test_a_site_whose_footer_names_the_channel_is_its_own():
    from app.ownership import page_owners
    owners = page_owners(SERVERSIDE)
    assert is_self_promotion("theserverside.com", None, owners, "Cameron McKenzie", "UC" + "c" * 22)
    assert not is_self_promotion("theserverside.com", None, owners, "Eye on Tech", "UC" + "e" * 22)
    assert not is_self_promotion("theserverside.com", None, owners, "Informa", "UC" + "s" * 22)  # too short a name


BANNER = """<html><meta property="og:site_name" content="TheServerSide.com Java, AI, Spring"><body><article>Undo</article>
<script>const messages = ["TheServerSide.com is not affiliated with Informa TechTarget.",
"This site is independently owned &amp; operated by " + "<a href=\\"https://www.youtube.com/@cameronmcnz\\">" + "Cameron McKenzie.</a>"];
</script><p>Watch <a href="https://www.youtube.com/@eyeontech">Eye on Tech</a> too.</p></body></html>"""


def test_a_site_that_says_the_channel_runs_it_is_its_own():
    from app.ownership import page_owners
    owners = page_owners(BANNER)
    assert "@cameronmcnz" in owners
    cameron = "@cameronmcnz the cameron mckenzie developer's channel"
    assert is_self_promotion("theserverside.com", None, owners, "Cameron McKenzie", "UC" + "c" * 22, cameron)
    # a plain link to another channel in the article doesn't make the site theirs
    assert not is_self_promotion("theserverside.com", None, owners, "Eye on Tech", "UC" + "e" * 22, EYE_ON_TECH)
