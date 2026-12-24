from datetime import UTC, datetime

import pytest

from app.sources.base import Tier
from app.ranker import QUOTE_CHARS, MentionIn, VideoIn, age_factor, find_reuploads, is_own_site, rank, trust_boost

NOW = datetime(2026, 12, 5, tzinfo=UTC)


def m(video_id, author="alice", vote="for", tier=2, site="news.ycombinator.com", text="great video", **kw):
    return MentionIn(video_id=video_id, source=kw.pop("source", "hackernews"), site=site, tier=tier,
                     url=f"https://x/{video_id}/{author}", text=text, vote=vote, author=author, **kw)


def ids(results):
    return [r.video_id for r in results]


def test_irrelevant_but_popular_ranks_below_relevant():
    mentions = [m("popular", author=f"user{i}") for i in range(30)] + [m("relevant", author="bob")]
    out = rank({"popular": 0.4, "relevant": 0.95}, mentions, {}, now=NOW)
    assert ids(out) == ["relevant"]  # a weak match is dropped however popular it is


def test_weak_match_is_dropped_next_to_strong_ones():
    # 0.4 clears the absolute floor, but is under half of the best match (0.9)
    out = rank({"weak": 0.4, "strong": 0.9}, [m("weak", author="a"), m("strong", author="b")], {}, now=NOW)
    assert ids(out) == ["strong"]


def test_search_match_adds_no_trust_or_recommender():
    found = m("v", author=None, tier=Tier.SEARCH, site="web search", vote="against", text="Avoid slicing")
    out = rank({"v": 0.8}, [found], {}, now=NOW)[0]
    assert out.trust == 0 and out.recommenders == 0 and out.quotes == []
    assert out.why == "Matches your search. Nobody has recommended it yet"


def test_recommended_video_beats_equally_relevant_search_match():
    found = m("found", author=None, tier=Tier.SEARCH)
    out = rank({"found": 0.8, "liked": 0.8}, [found, m("liked", author="bob")], {}, now=NOW)
    assert ids(out) == ["liked", "found"]


def test_off_topic_video_is_dropped():
    out = rank({"a": 0.05}, [m("a")], {}, now=NOW)
    assert out == []


def test_duplicate_votes_from_one_person_count_once():
    spam = [m("a", author="alice") for _ in range(10)]
    one = rank({"a": 0.8}, spam[:1], {}, now=NOW)[0]
    ten = rank({"a": 0.8}, spam, {}, now=NOW)[0]
    assert ten.score == one.score and ten.recommenders == 1


def test_same_name_on_different_sources_are_different_people():
    out = rank({"a": 0.8}, [m("a", source="hackernews"), m("a", source="stackexchange")], {}, now=NOW)[0]
    assert out.recommenders == 2


def test_old_video_gets_lower_weight():
    videos = {"new": VideoIn("new", published_at=datetime(2026, 1, 1, tzinfo=UTC)),
              "old": VideoIn("old", published_at=datetime(2014, 1, 1, tzinfo=UTC))}
    out = rank({"new": 0.8, "old": 0.8}, [m("new"), m("old", author="bob")], videos, now=NOW)
    assert ids(out) == ["new", "old"]
    assert out[1].score >= out[0].score * 0.5 * 0.9  # floor keeps classics in the list


def test_age_factor_halves_every_three_years_with_floor():
    assert age_factor(datetime(2023, 12, 5, tzinfo=UTC), NOW, 0.1) == pytest.approx(0.5, abs=0.01)
    assert age_factor(datetime(2000, 1, 1, tzinfo=UTC), NOW, 0.5) == 0.5
    assert age_factor(None, NOW, 0.5) == 1.0
    assert age_factor(datetime(2026, 1, 1), NOW, 0.5) > 0.5  # naive dates are treated as UTC


def test_criticized_video_drops():
    praised = [m("a", author="alice"), m("b", author="carol")]
    criticized = praised + [m("a", author=n, vote="against", text="this is outdated") for n in ("x", "y", "z")]
    assert ids(rank({"a": 0.8, "b": 0.7}, praised, {}, now=NOW))[0] == "a"
    out = rank({"a": 0.8, "b": 0.7}, criticized, {}, now=NOW)
    assert ids(out) == ["b", "a"]
    assert out[1].warnings and "3 people warn against it" in out[1].why


def test_against_beats_for_from_same_person():
    out = rank({"a": 0.8}, [m("a", vote="for"), m("a", vote="against", text="avoid, outdated")], {}, now=NOW)[0]
    assert out.trust < 0 and out.recommenders == 0


def test_curated_counts_more_than_article():
    out = rank({"a": 0.8, "b": 0.8}, [m("a", tier=1, site="github.com"), m("b", tier=3, site="blog.dev")], {}, now=NOW)
    assert ids(out) == ["a", "b"]
    assert "curated list" in out[0].why


def test_removed_videos_are_dropped():
    videos = {"gone": VideoIn("gone", status="removed"), "ok": VideoIn("ok")}
    assert ids(rank({"gone": 0.9, "ok": 0.5}, [m("gone"), m("ok")], videos, now=NOW)) == ["ok"]


def test_reuploads_are_merged():
    videos = {"orig": VideoIn("orig", title="Git for Beginners!", duration_s=3600),
              "copy": VideoIn("copy", title="git for beginners", duration_s=3603),
              "other": VideoIn("other", title="Git for Beginners", duration_s=600)}
    mentions = [m("orig", author="a"), m("orig", author="b"), m("copy", author="c"), m("other", author="d")]
    out = rank({"orig": 0.8, "copy": 0.8, "other": 0.8}, mentions, videos, now=NOW)
    assert ids(out) == ["orig", "other"]
    assert out[0].recommenders == 3 and out[0].merged_ids == ["copy"]


def test_find_reuploads_keeps_most_mentioned():
    videos = {"x": VideoIn("x", title="SQL joins", duration_s=100), "y": VideoIn("y", title="SQL Joins", duration_s=101)}
    assert find_reuploads(videos, {"y": 5, "x": 1}) == {"x": "y"}


def test_why_line_quotes_and_sites():
    mentions = [m("a", author="a", text="x" * 900, upvotes=3), m("a", author="b", upvotes=40, text="best intro ever"),
                m("a", author="c", site="stackoverflow.com", vote="none", text="see this"),
                m("a", author="d", text="   ")]
    out = rank({"a": 0.9}, mentions, {}, now=NOW)[0]
    assert out.why == "Recommended by 4 people on 2 sites"
    assert out.sites == ["news.ycombinator.com", "stackoverflow.com"]
    assert len(out.quotes) == 2 and out.quotes[0]["text"] == "best intro ever"
    assert len(out.quotes[1]["text"]) <= QUOTE_CHARS + 3 and out.quotes[1]["text"].endswith("...")


@pytest.mark.parametrize("item", ["dQw4w9WgXcQ", "book:amazon.com/dp/0262033844", "course:coursera.org/learn/ml",
                                  "article:example.com/guide", "repo:github.com/a/b"])
def test_every_kind_gets_quote_with_author_count_and_complaint(item):
    mentions = [m(item, author="alice", text="clearest intro I found", upvotes=40),
                m(item, author="bob", site="stackoverflow.com", text="worked for me"),
                m(item, author="alice", site="stackoverflow.com", text="same person again"),  # the same person counts once
                m(item, author="eve", vote="against", text="outdated, broke on v3")]
    out = rank({item: 0.9}, mentions, {}, now=NOW)[0]
    assert out.quotes[0]["text"] == "clearest intro I found" and out.quotes[0]["author"] == "alice"
    assert out.why.startswith("Recommended by 2 people on 2 sites") and "1 person warns" in out.why
    assert out.warnings[0]["text"] == "outdated, broke on v3" and out.warnings[0]["author"] == "eve"


def test_level_comes_from_title_and_mentions():
    videos = {"a": VideoIn("a", title="Python crash course for beginners")}
    (r,) = rank({"a": 0.9}, [m("a")], videos, now=NOW)
    assert r.level == "beginner" and r.details["level"] == "beginner"
    assert r.details["level_reason"] == 'The title says "for beginners"'


def test_a_guessed_level_says_so():
    (r,) = rank({"a": 0.9}, [m("a")], {"a": VideoIn("a", title="Sourdough at home")}, now=NOW,
                guessed_levels={"a": "beginner"})
    assert r.details["level"] == "beginner" and r.details["level_basis"] == "guessed"
    assert r.details["level_reason"].startswith("A guess by the local model")


def test_the_creators_own_description_counts_once():
    # Seen live: the description said "masterclass" and so did the search snippet (the same words), which
    # counted as a person too and made a career intro "advanced".
    snippet = "Here is an expert series on a career in Cosmetology"
    videos = {"a": VideoIn("a", title="Hairdresser Episode 1", summary=[snippet])}
    mentions = [m("a", tier=Tier.SEARCH, vote="none", source="youtubesearch", site="youtube.com", text=snippet)]
    (r,) = rank({"a": 0.9}, mentions, videos, now=NOW)
    assert r.level == "unclear"


def test_a_search_snippet_is_the_description_when_there_is_none():
    mentions = [m("book:x", tier=Tier.SEARCH, vote="none", source="resourcesearch", site="web search",
                  text="An easy introduction for complete beginners"),
                m("book:x", author="bob", text="perfect for beginners")]
    (r,) = rank({"book:x": 0.9}, mentions, {}, now=NOW)
    assert r.level == "beginner"


def test_trust_boost_direction():
    assert trust_boost(0) == 1
    assert trust_boost(5) > trust_boost(1) > 1
    assert trust_boost(-3) < 1


def test_empty_input():
    assert rank({}, [], {}, now=NOW) == []


def test_jump_point_is_the_most_shared_start_time():
    mentions = [m("a", author="x", start_s=90), m("a", author="y", start_s=90), m("a", author="z", start_s=30),
                m("a", author="w", vote="against", start_s=600, text="outdated")]
    assert rank({"a": 0.9}, mentions, {}, now=NOW)[0].jump_to_s == 90


def test_no_jump_point_without_times():
    assert rank({"a": 0.9}, [m("a")], {}, now=NOW)[0].jump_to_s is None


def test_close_match_nobody_mentioned_beats_loose_match_with_one_link():
    # laptop case, "gardening for beginners": a 0.52 garden-design page link ranked above a 0.84 match
    loose = m("loose", author=None, tier=Tier.ARTICLE, site="plantingatlas.com")
    close = m("close", author=None, tier=Tier.SEARCH, site="web search")
    assert ids(rank({"loose": 0.52, "close": 0.84}, [loose, close], {}, now=NOW)) == ["close", "loose"]


def test_recommendations_still_win_between_close_matches():
    fans = [m("liked", author=f"u{i}") for i in range(3)]
    found = m("found", author=None, tier=Tier.SEARCH, site="web search")
    assert ids(rank({"liked": 0.8, "found": 0.86}, [*fans, found], {}, now=NOW)) == ["liked", "found"]


@pytest.mark.parametrize("site, channel, own", [
    ("thesalarynegotiator.com", "The Salary Negotiator", True),
    ("turbotax.intuit.com", "TurboTax", True),
    ("kevinstratvert.com", "Kevin Stratvert", True),
    ("mdecks.com", "mDecks Music", True),
    ("python.org", "Python Simplified", False),  # one shared word isn't ownership
    ("realpython.com", "Corey Schafer", False),
    ("news.ycombinator.com", "Fireship", False),
    ("gmu.edu", None, False),
    ("howcast.com", "HowcastSportsFitness", True),  # one brand, several channels
    ("www.howcast.com", "Howcast", True),
    ("wikihow.com", "wikiHow Tech", True),
    ("guitar.com", "Guitar Lessons 365", False),  # an English word, not a brand
    ("music.com", "Music Theory Guy", False),
    ("howcast.com", "Expert Village", False),
    ("nerdwallet.com", "Nerd Snipe", False),  # the channel doesn't start with the whole brand
])
def test_is_own_site(site, channel, own):
    assert is_own_site(site, channel) is own


def test_own_site_promotes_but_does_not_recommend():
    videos = {"ad": VideoIn("ad", title="File your taxes", channel="TurboTax"),
              "irs": VideoIn("irs", title="Filing taxes the first time", channel="IRSvideos")}
    mentions = [m("ad", site="turbotax.intuit.com", author=None), m("irs", site="nerdwallet.com", author=None)]
    out = {r.video_id: r for r in rank({"ad": 0.8, "irs": 0.8}, mentions, videos, now=NOW)}
    assert out["ad"].recommenders == 0 and out["ad"].trust == 0
    assert out["ad"].why == "Matches your search. Nobody has recommended it yet"
    assert out["irs"].recommenders == 1 and out["irs"].why == "Recommended on 1 web page (nerdwallet.com)"
    assert out["irs"].score > out["ad"].score


def test_why_counts_people_and_web_pages_separately():
    mentions = [m("a", author="a"), m("a", author=None, site="realpython.com")]
    assert rank({"a": 0.9}, mentions, {}, now=NOW)[0].why == "Recommended by 1 person and 1 web page on 2 sites"


def test_same_title_and_channel_is_one_card_even_with_another_length():
    videos = {"a": VideoIn("a", title="How To Make Bread At Home", duration_s=300, channel="Jamie Oliver"),
              "b": VideoIn("b", title="How to make bread at home", duration_s=420, channel="Jamie Oliver"),
              "c": VideoIn("c", title="How To Make Bread At Home", duration_s=600, channel="Someone Else")}
    out = rank({"a": 0.9, "b": 0.9, "c": 0.9}, [m("a", author="x"), m("a", author="y"), m("b"), m("c")], videos, now=NOW)
    assert ids(out) == ["a", "c"] and out[0].merged_ids == ["b"]


def test_one_channel_or_site_gets_two_places_before_the_rest():
    videos = {v: VideoIn(v, title=f"Pivot tables {v}", channel="Big Channel") for v in "abc"}
    videos |= {v: VideoIn(v, title=f"Excel {v}", channel=f"Channel {v}") for v in "def"}
    relevance = {"a": 0.95, "b": 0.94, "c": 0.93, "d": 0.9, "e": 0.89, "f": 0.88}
    mentions = [m(v, author=None, site="gmu.edu") for v in "abc"] + [m("d", site="one.com", author=None),
                                                                       m("e", site="gmu.edu", author=None),
                                                                       m("f", site="two.com", author=None)]
    # a and b fill both the channel's and gmu.edu's two places, so c (same channel) and e (gmu.edu) wait
    assert ids(rank(relevance, mentions, videos, now=NOW)) == ["a", "b", "d", "f", "c", "e"]


def test_saved_web_pages_use_the_site_as_author_and_still_count_as_pages():
    mentions = [m("a", author="realpython.com", site="realpython.com", source="websearch")]
    assert rank({"a": 0.9}, mentions, {}, now=NOW)[0].why == "Recommended on 1 web page (realpython.com)"


def test_more_viewed_video_wins_between_equal_matches_nobody_recommended():
    search = Tier.SEARCH
    mentions = [m("popular", author=None, tier=search, site="youtube search"),
                m("unknown", author=None, tier=search, site="youtube search")]
    videos = {"popular": VideoIn("popular", view_count=1_900_000), "unknown": VideoIn("unknown", view_count=300)}
    out = rank({"popular": 0.8, "unknown": 0.8}, mentions, videos, now=NOW)
    assert ids(out) == ["popular", "unknown"]
    assert out[0].why == "Matches your search and is popular on YouTube. Nobody has recommended it yet"
    assert out[1].why == "Matches your search. Nobody has recommended it yet"


def test_one_recommendation_beats_views_alone():
    mentions = [m("watched", author=None, tier=Tier.SEARCH, site="youtube search"), m("recommended", author="bob")]
    videos = {"watched": VideoIn("watched", view_count=5_000_000), "recommended": VideoIn("recommended", view_count=2_000)}
    out = rank({"watched": 0.8, "recommended": 0.8}, mentions, videos, now=NOW)
    assert ids(out) == ["recommended", "watched"]


def test_a_few_hundred_views_cannot_beat_millions_on_a_slightly_closer_title():
    search = Tier.SEARCH
    mentions = [m("tiny", author=None, tier=search, site="youtube search"),
                m("famous", author=None, tier=search, site="youtube search")]
    videos = {"tiny": VideoIn("tiny", view_count=235), "famous": VideoIn("famous", view_count=4_200_000)}
    out = rank({"tiny": 0.9, "famous": 0.8}, mentions, videos, now=NOW)
    assert ids(out) == ["famous", "tiny"]


def test_old_popular_recipe_beats_a_new_unwatched_one_but_old_code_videos_still_fade():
    search = Tier.SEARCH
    mentions = [m("new", author=None, tier=search, site="youtube search"),
                m("old", author=None, tier=search, site="youtube search")]
    videos = {"new": VideoIn("new", view_count=235, published_at=datetime(2026, 6, 1, tzinfo=UTC)),
              "old": VideoIn("old", view_count=4_200_000, published_at=datetime(2020, 6, 1, tzinfo=UTC))}
    relevance = {"new": 0.75, "old": 0.75}
    assert ids(rank(relevance, mentions, videos, now=NOW, changes_fast=False)) == ["old", "new"]
    assert ids(rank(relevance, mentions, videos, now=NOW, changes_fast=True)) == ["new", "old"]


def test_a_page_owned_by_the_channel_is_not_a_recommendation():
    videos = {"own": VideoIn("own", title="Knife skills", channel="Jane Cooks", channel_id="UC" + "j" * 22),
              "rec": VideoIn("rec", title="Knife skills basics", channel="Chef Tom")}
    mentions = [m("own", site="janesblog.net", author=None, owners=["UC" + "j" * 22]),
                m("own", site="reddit.com", author="janecooks"),
                m("rec", site="seriouseats.com", author=None, owners=["Serious Eats"])]
    out = {r.video_id: r for r in rank({"own": 0.8, "rec": 0.8}, mentions, videos, now=NOW)}
    assert out["own"].recommenders == 0 and out["own"].trust == 0
    assert out["rec"].recommenders == 1


def test_viewer_counts_say_how_many_comments_were_read_and_list_every_complaint():
    happy = [m("v", author=f"fan{i}", tier=Tier.VIEWER, site="YouTube comments", source="youtube_comments",
               text=f"made these, came out perfect {i}") for i in range(8)]
    sad = m("v", author="sad", vote="against", tier=Tier.VIEWER, site="YouTube comments", source="youtube_comments",
            text="didn't work for me, too runny")
    (r,) = rank({"v": 0.8}, [*happy, sad], {"v": VideoIn("v", title="Cookies")}, now=NOW, comments_read={"v": 100})
    assert r.why == "8 of the top 100 comments say it worked or helped, 1 had problems"
    assert r.warnings == []  # one complaint isn't a warning...
    assert r.details["viewers"] == {"for": 8, "against": 1, "read": 100, "likes": 0}
    more = r.details["more_quotes"]
    assert more[0]["tone"] == "against" and "didn't work" in more[0]["text"]  # ...but it isn't hidden either
    assert len(more) == 7  # 8 fans minus the 2 shown as quotes, plus the complaint, capped at MORE_QUOTES
    assert [p["text"] for p in r.details["problems"]] == ["didn't work for me, too runny"]  # shown beside the praise


def test_one_line_on_a_huge_list_counts_less_than_on_a_short_one():
    big = [m(f"b{i}", author=None, site="github.com/big/list", tier=Tier.CURATED) for i in range(30)]
    small = m("s", author=None, site="github.com/small/list", tier=Tier.CURATED)
    out = {r.video_id: r for r in rank({**{f"b{i}": 0.8 for i in range(30)}, "s": 0.8}, [*big, small], {}, now=NOW)}
    assert out["b0"].trust == pytest.approx(out["s"].trust * 0.4)


def test_one_bare_list_line_does_not_beat_a_video_viewers_say_helped():
    # "Learn Python" repeats the search words, so it matches a bit better than the full course...
    # a list line is "for" because it's listed (votes.classify_vote), but says nothing about why
    list_line = m("course:learnpython.org/", author=None, site="github.com/EbookFoundation/free-programming-books",
                  tier=Tier.CURATED, vote="for", source="awesome_lists", text="Learn Python")
    viewers = [m("mosh", author=f"fan{i}", tier=Tier.VIEWER, site="YouTube comments", source="youtube_comments",
                 text="finally understood python, thank you so much", upvotes=200) for i in range(5)]
    articles = [m("mosh", author=None, site=site, tier=Tier.ARTICLE, vote="none")  # 2 pages, as in the laptop check
                for site in ("realpython.com", "learnwithpath.com")]
    videos = {"mosh": VideoIn("mosh", title="Python Full Course for Beginners", view_count=40_000_000),
              "course:learnpython.org/": VideoIn("course:learnpython.org/", title="Learn Python")}
    out = rank({"course:learnpython.org/": 0.95, "mosh": 0.6}, [list_line, *articles, *viewers], videos, now=NOW,
               comments_read={"mosh": 100})
    assert ids(out) == ["mosh", "course:learnpython.org/"]  # ...but one bare line is thin evidence
def test_likes_on_it_worked_comments_count_and_are_shown():
    def fans(video_id, likes):
        return [m(video_id, author=f"{video_id}{i}", tier=Tier.VIEWER, site="YouTube comments",
                  source="youtube_comments", text="made these, came out perfect", upvotes=likes) for i in range(3)]
    out = {r.video_id: r for r in rank({"liked": 0.8, "quiet": 0.8}, fans("liked", 4000) + fans("quiet", 0),
                                       {"liked": VideoIn("liked", title="Cookies"), "quiet": VideoIn("quiet", title="Cookies")},
                                       now=NOW, comments_read={"liked": 100, "quiet": 100})}
    assert out["liked"].trust > out["quiet"].trust
    assert out["liked"].why == "3 of the top 100 comments say it worked or helped. 12.0k people liked those comments"
    assert out["quiet"].why == "3 of the top 100 comments say it worked or helped"
    assert out["liked"].details["viewers"]["likes"] == 12000


def test_asked_level_reorders_and_a_guess_is_marked_as_one():
    videos = {"easy": VideoIn("easy", title="Python for beginners"), "hard": VideoIn("hard", title="Python decorators"),
              "plain": VideoIn("plain", title="Python lists")}
    mentions = [m(v, author=f"u{v}") for v in videos]
    relevance = {"easy": 0.82, "hard": 0.8, "plain": 0.8}
    assert ids(rank(relevance, mentions, videos, now=NOW))[0] == "easy"
    out = rank(relevance, mentions, videos, now=NOW, asked="advanced", guessed_levels={"hard": "advanced"})
    assert ids(out)[0] == "hard"
    by_id = {r.video_id: r for r in out}
    assert by_id["hard"].level == "advanced" and by_id["hard"].details["level_basis"] == "guessed"
    assert by_id["easy"].details["level_basis"] == "stated" and by_id["plain"].details["level_basis"] is None


def test_confusing_is_a_problem_but_not_a_red_warning_while_didnt_work_is():
    def viewer(i, text):
        return m("v", author=f"p{i}", vote="against", tier=Tier.VIEWER, site="YouTube comments",
                 source="youtube_comments", text=text)
    mild = [viewer(1, "everything is true but also very confusing"), viewer(2, "a bit too fast and hard to follow")]
    (r,) = rank({"v": 0.8}, mild, {"v": VideoIn("v", title="Lore")}, now=NOW, comments_read={"v": 100})
    assert r.warnings == [] and len(r.details["problems"]) == 2  # shown calmly, not hidden
    bad = [viewer(1, "this didn't work at all"), viewer(2, "outdated, the menu is gone now")]
    (r,) = rank({"v": 0.8}, bad, {"v": VideoIn("v", title="Setup")}, now=NOW, comments_read={"v": 100})
    assert len(r.warnings) == 2


def test_outdated_said_of_something_else_is_not_a_warning():
    from app.ranker import is_serious
    assert not is_serious("Animation, modelling, etc will become like any other outdated skill")
    assert is_serious("this is outdated, the menu moved")


def test_one_course_under_two_addresses_is_one_card():
    from app.ranker import find_reuploads
    title = "Learn 3D Animation - The Ultimate Blender A-Z Guide"
    videos = {i: VideoIn(i, title=title) for i in ("course:udemy.com/course/blendercourse",
                                                    "course:udemy.com/course/ultimateblendercourse",
                                                    "course:skillshare.com/en/classes/x")}
    alias = find_reuploads(videos, {})
    assert list(alias) == ["course:udemy.com/course/ultimateblendercourse"]
