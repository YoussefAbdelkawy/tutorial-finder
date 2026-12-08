import asyncio

import pytest

from app.config import Settings
from app.sources.base import RawMention, Source, Tier
from app.topics import load_topics, parse_topics
from app.youtube_links import extract_video_links


class FakeForum(Source):
    """A pretend source that 'finds' posts from a fixed list."""

    name = "fakeforum"
    tier = Tier.VOTED
    required_settings = ("tavily_api_key",)

    POSTS = [
        "Best git intro: https://youtu.be/dQw4w9WgXcQ?t=30",
        "Also https://www.youtube.com/watch?v=kJQP7kiw5Fk",
        "No video in this one",
    ]

    async def search(self, query, topic):
        return [
            RawMention(
                video_id=video_id,
                source=self.name,
                site="forum.example.com",
                tier=self.tier,
                url=f"https://forum.example.com/post/{i}",
                text_snippet=post,
                upvotes=10,
                start_s=start,
            )
            for i, post in enumerate(self.POSTS)
            for video_id, start in extract_video_links(post)
        ]


def test_fake_source_plugs_in_and_returns_mentions():
    topics = load_topics()
    source = FakeForum()
    mentions = asyncio.run(source.search("git merge conflict", topics.detect("git merge conflict")))
    assert [(m.video_id, m.start_s) for m in mentions] == [("dQw4w9WgXcQ", 30), ("kJQP7kiw5Fk", None)]
    assert all(m.source == "fakeforum" and m.tier is Tier.VOTED for m in mentions)


def test_source_without_its_key_is_not_configured():
    assert not FakeForum().is_configured(Settings(_env_file=None))
    assert FakeForum().is_configured(Settings(_env_file=None, tavily_api_key="x"))


def test_source_must_implement_search():
    class Broken(Source):
        name, tier = "broken", Tier.ARTICLE

    with pytest.raises(TypeError):
        Broken()


def test_tier_weights_rank_curated_highest():
    assert Tier.CURATED.weight > Tier.VOTED.weight > Tier.ARTICLE.weight


@pytest.mark.parametrize(
    ("query", "topic"),
    [
        ("how to undo a git commit", "devops"),
        ("Python list comprehension", "python"),
        ("react useEffect explained", "web"),
        ("how to write stand-up jokes", "comedy"),
        ("beginner guitar chords", "music"),
        ("how to build a birdhouse", "default"),  # "ui" inside "build" must not match design
        ("how to draw an anime character in movement with a gun", "art"),  # a drawing lesson, not anime news
        ("how to draw a horse", "art"),
        ("best anime of 2024", "anime"),
        ("state of the art llm", "programming"),  # "art" alone isn't an art keyword
        ("", "default"),
    ],
)
def test_detects_topic_from_query(query, topic):
    assert load_topics().detect(query).name == topic


def test_unknown_topic_falls_back_to_default():
    topics = load_topics()
    assert topics.get("underwater-basket-weaving") is topics.default
    assert topics.get(None) is topics.default
    assert topics.default.stackexchange_sites == () and not topics.default.tech  # any-subject sources only


def test_missing_list_is_taken_from_default_but_empty_list_is_kept():
    topics = parse_topics(
        {
            "default": {"subreddits": ["learnprogramming"], "stackexchange_sites": ["stackoverflow"]},
            "topics": {"chess": {"keywords": ["chess"], "stackexchange_sites": []}},
        }
    )
    chess = topics.get("chess")
    assert chess.subreddits == ("learnprogramming",)  # left out, so default is used
    assert chess.stackexchange_sites == ()  # set to [] on purpose, so it stays empty


def test_real_topic_file_loads_and_every_topic_has_keywords():
    topics = load_topics()
    assert len(topics.topics) >= 8
    assert all(t.keywords for t in topics.topics.values())
