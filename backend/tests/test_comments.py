import asyncio
from datetime import UTC, datetime

import httpx
import pytest

from app.comments import to_mentions, viewer_mentions, viewer_vote
from app.ranker import MentionIn, VideoIn, rank
from app.sources.base import Tier

NOW = datetime(2026, 12, 6, tzinfo=UTC)


def thread(cid, text, likes=0, author="viewer", channel="UCviewer"):
    return {"id": cid, "snippet": {"topLevelComment": {"id": cid, "snippet": {
        "textDisplay": text, "likeCount": likes, "authorDisplayName": author,
        "authorChannelId": {"value": channel}, "publishedAt": "2026-10-01T00:00:00Z"}}}}


@pytest.mark.parametrize(("text", "vote"), [
    ("Made these twice this week, came out perfect every time", "for"),
    ("I finally understand recursion after this video", "for"),
    ("Thank you so much, this saved my exam", "for"),
    ("Followed every step and it didn't work for me", "against"),
    ("Way too fast and hard to follow for beginners", "against"),
    ("nice", "none"),
    ("first!", "none"),
    ("Who is watching this in 2026?", "none"),
])
def test_viewer_votes(text, vote):
    assert viewer_vote(text) == vote


def test_only_clear_praise_and_warnings_become_mentions_and_the_creator_is_ignored():
    items = [
        thread("c1", "Made these twice, came out perfect", likes=312, author="Ann"),
        thread("c2", "What oven temperature did you use?", author="Bob"),
        thread("c3", "Thanks everyone, so glad this recipe helped you all", author="Chef", channel="UCchef"),
    ]
    mentions = to_mentions("aaaaaaaaaaa", items, channel_id="UCchef")
    assert [(m.author, m.vote, m.upvotes) for m in mentions] == [("Ann", "for", 312)]
    assert mentions[0].tier == Tier.VIEWER and mentions[0].url.endswith("watch?v=aaaaaaaaaaa&lc=c1")


def viewer(video_id, author, vote="for", text="worked for me, thank you so much"):
    return MentionIn(video_id=video_id, source="youtube_comments", site="YouTube comments", tier=Tier.VIEWER,
                     url=f"https://y/{video_id}/{author}", text=text, vote=vote, author=author)


def test_many_happy_viewers_lift_a_video_and_say_so():
    search = [MentionIn(video_id=v, source="youtubesearch", site="youtube search", tier=Tier.SEARCH, url=v,
                        text="", vote="none") for v in ("praised", "silent")]
    praise = [viewer("praised", f"v{i}") for i in range(8)]
    out = rank({"praised": 0.75, "silent": 0.8}, search + praise, {}, now=NOW)
    assert [r.video_id for r in out] == ["praised", "silent"]
    assert out[0].why == "8 viewers say it worked or helped"
    assert out[0].quotes and out[0].quotes[0]["site"] == "YouTube comments"


def test_one_unhappy_viewer_is_not_shown_as_a_warning_but_two_are():
    one = rank({"v": 0.8}, [viewer("v", "a"), viewer("v", "b", vote="against", text="didn't work")], {}, now=NOW)
    assert one[0].warnings == []
    two = rank({"v": 0.8}, [viewer("v", "b", vote="against", text="didn't work"),
                            viewer("v", "c", vote="against", text="did not work at all")], {}, now=NOW)
    assert len(two[0].warnings) == 2


def test_community_picks_still_count_more_than_a_few_viewers():
    hn = MentionIn(video_id="picked", source="hackernews", site="news.ycombinator.com", tier=Tier.VOTED,
                   url="https://hn/1", text="best explanation of this", vote="for", author="ann")
    out = rank({"picked": 0.8, "liked": 0.8}, [hn] + [viewer("liked", f"v{i}") for i in range(3)], {}, now=NOW)
    assert [r.video_id for r in out] == ["picked", "liked"]
    assert out[0].why.startswith("Recommended by 1 person on news.ycombinator.com")


def test_viewers_are_not_capped_like_one_site():
    from app.ranker import spread_out

    results = rank({f"v{i}": 0.8 for i in range(4)}, [viewer(f"v{i}", "a") for i in range(4)], {}, now=NOW)
    assert len(spread_out(results, {})) == 4 and [r.video_id for r in spread_out(results, {})] == [
        r.video_id for r in results]


def test_fetch_reads_top_comments_and_survives_disabled_comments():
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.params["videoId"] == "bbbbbbbbbbb":
            return httpx.Response(403, json={"error": {"errors": [{"reason": "commentsDisabled"}]}})
        return httpx.Response(200, json={"items": [thread("c1", "This worked perfectly, thank you so much")]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await viewer_mentions(None, client, "test-key", ["aaaaaaaaaaa", "bbbbbbbbbbb"], read_counts=read)

    read = {}
    mentions = asyncio.run(go())
    assert [m.video_id for m in mentions] == ["aaaaaaaaaaa"]
    assert read == {"aaaaaaaaaaa": 1, "bbbbbbbbbbb": 0}  # how many comments each card's counts come from
    assert seen[0].url.params["maxResults"] == "100"
    assert seen[0].url.params["order"] == "relevance" and seen[0].headers["X-Goog-Api-Key"] == "test-key"


def test_no_key_means_no_calls():
    assert asyncio.run(viewer_mentions(None, httpx.AsyncClient(), "", ["aaaaaaaaaaa"])) == []


@pytest.mark.parametrize("text", [
    "I would love to see a gluten free, dairy free pumpkin cookie or muffin please",
    "I still think you should do your pumpkin hummus recipe, it's SO good!!",
    "like 17 fantastic sharing outstanding tasty",
    "My negotiation will be like this: my expected salary is a to b",
    "These cookies look delicious, can't wait to try them",
])
def test_enthusiasm_requests_and_plans_are_not_recommendations(text):
    assert viewer_vote(text) == "none"


@pytest.mark.parametrize("text", [
    "I made this recipe twice this week, and it turned out great!!",
    "I used your advice on asking questions and got the job offer",
    "Tried the almond butter version and loved the cookies",
    "This helped me so much with my calculus exam",
])
def test_people_who_say_it_worked_are_recommendations(text):
    assert viewer_vote(text) == "for"


def test_a_long_story_is_quoted_from_where_it_says_it_worked():
    story = ("Hi Jeff, I recently went through a very intensive interview process for my dream job with four "
             "rounds and a take-home test, and I was so nervous. I used your script and got the job offer at 20% more!")
    quote = to_mentions("aaaaaaaaaaa", [thread("c1", story)])[0].text
    assert quote.startswith("…") and "got the job offer" in quote[:120]


@pytest.mark.parametrize(
    ("text", "vote"),
    [
        ("I failed until I followed your directions. Both loaves came out perfect", "for"),  # ends happy
        ("I always failed at bread. Followed this and it came out great", "for"),
        ("Thank you so much but it didn't work for me", "against"),  # ends unhappy
        ("This recipe has never failed me, made it ten times", "none"),  # "never failed" is no complaint
        # "failed" about the viewer's past, which the video fixed (laptop check, Preppy Kitchen sourdough)
        ("lots of failed attempts and lots of tears! I finally came to your channel and you explain it perfectly!!", "for"),
        ("a novice baker who has failed at baking until I started watching your videos, they always come out great!", "for"),
        ("recreating their recipes almost always failed. Your videos always work.", "for"),
        ("My bread failed twice following this", "against"),
    ],
)
def test_a_comment_with_praise_and_a_complaint_counts_as_how_it_ends(text, vote):
    assert viewer_vote(text) == vote
