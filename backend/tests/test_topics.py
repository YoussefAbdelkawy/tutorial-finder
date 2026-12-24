import pytest



@pytest.mark.parametrize(
    ("query", "topic"),
    [
        ("how to make chess app", "programming"),  # a tie goes to programming, listed first
        ("how to raise chess elo", "chess"),
        ("top ten isekai anime with female mc's", "anime"),
        ("golf swing basics for beginners", "golf"),
        ("best fantasy books of all time", "books"),
        ("learn japanese for beginners", "languages"),
        ("proper squat form", "fitness"),
        ("learn python for beginners", "python"),
    ],
)
def test_real_map_detects_new_topics(query, topic):
    from app.topics import load_topics

    assert load_topics().detect(query).name == topic


@pytest.mark.parametrize(
    ("query", "topic"),
    [("learn guitar", "music"), ("how to bake sourdough", "cooking"), ("couch to 5k", "fitness"),
     ("learn Spanish", "languages"), ("learn to knit", "crafts"), ("how to mix vocals", "music"),
     ("photography composition tips", "crafts"), ("how to cook steak perfectly", "cooking")],
)
def test_everyday_learning_queries_reach_their_topic(query, topic):
    from app.topics import load_topics

    found = load_topics().detect(query)
    assert found.name == topic and not found.tech  # no Hacker News or dev.to for these


def test_every_listed_source_is_written_the_way_its_connector_reads_it():
    import re

    from app.sources.discourse import MAX_FORUMS
    from app.topics import load_topics

    for topic in [*load_topics().topics.values(), load_topics().default]:
        assert len(topic.discourse_forums) <= MAX_FORUMS, topic.name  # the connector reads only the first few
        assert all(re.fullmatch(r"https://[\w.-]+", f) for f in topic.discourse_forums), topic.name
        assert all(re.fullmatch(r"[\w.-]+/[\w.-]+(/[\w./-]+)?", a) for a in topic.awesome_lists), topic.name
        assert all(re.fullmatch(r"[a-z]+", site) for site in topic.stackexchange_sites), topic.name


@pytest.mark.parametrize(
    ("query", "topic", "tech"),
    [
        ("how to make ramen from scratch", "cooking", False),  # was getting "build an LLM from scratch"
        ("how to learn a language fast", "languages", False),  # was getting large language models
        ("regex for email validation", "programming", True),  # no topic keyword, but a tech word
        ("gardening for beginners", "default", False),
    ],
)
def test_coding_communities_only_for_tech_queries(query, topic, tech):
    from app.topics import load_topics

    found = load_topics().detect(query)
    assert (found.name, found.tech) == (topic, tech)


def test_hacker_news_and_devto_skip_non_tech_topics():
    import asyncio

    import httpx

    from app.sources.devto import DevToSource
    from app.sources.hackernews import HackerNewsSource
    from app.topics import Topic

    def handler(request):
        raise AssertionError("no request for a non-tech topic")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            golf = Topic("golf")
            return await HackerNewsSource(client).search("putting tips", golf) + await DevToSource(client).search(
                "putting tips", golf)

    assert asyncio.run(go()) == []


@pytest.mark.parametrize(
    ("query", "topic"),
    [("salary negotiation tips", "careers"), ("how to write a resume", "careers"),
     ("how to file taxes for the first time", "money"), ("what is an index fund", "money")],
)
def test_career_and_money_searches_have_their_own_topics(query, topic):
    from app.topics import load_topics

    assert load_topics().detect(query).name == topic


def test_software_and_money_change_fast_cooking_does_not():
    from app.topics import load_topics

    topics = load_topics().topics
    assert topics["programming"].changes_fast and topics["money"].changes_fast and topics["gaming"].changes_fast
    assert not topics["cooking"].changes_fast and not topics["music"].changes_fast
    assert not load_topics().default.changes_fast
