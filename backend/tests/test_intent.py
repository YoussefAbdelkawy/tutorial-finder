import pytest

from app.intent import BUILD_MISMATCH, apply_build_intent, looks_like_coding, wants_to_build


@pytest.mark.parametrize("query, expected", [
    ("how to make chess app", True),
    ("build a discord bot", True),
    ("how to make a full stack site", True),
    ("create a 2d game in godot", True),
    ("how to make sourdough bread", False),
    ("how to raise chess elo", False),
    ("best chess apps", False),  # no build verb
    ("build a workout program", False),  # a fitness plan, not software
])
def test_wants_to_build(query, expected):
    assert wants_to_build(query) is expected


@pytest.mark.parametrize("title, channel, expected", [
    ("Creating a Chess App with React Native", None, True),
    ("Coding a chess engine", None, True),
    ("I Made a Chess Game", None, True),  # build verb + thing
    ("Chess in Python - Part 1", None, True),  # a language from tech_words.txt
    ("Making chess from scratch", "Coding with Lewis", True),  # the channel gives it away
    ("How to Play Chess: The Ultimate Beginner Guide", "Chess.com", False),
    ("How to win every chess game", None, False),  # "game" alone isn't enough
    (None, None, False),
])
def test_looks_like_coding(title, channel, expected):
    assert looks_like_coding(title, channel) is expected


def test_only_build_queries_lower_non_coding_videos():
    relevance = {"play": 0.9, "code": 0.8}
    titles = {"play": ("How to play chess", "Chess.com"), "code": ("Build a chess app in Flutter", None)}
    lowered = apply_build_intent("how to make chess app", relevance, titles)
    assert lowered == {"play": pytest.approx(0.9 * BUILD_MISMATCH), "code": 0.8}
    assert lowered["code"] > lowered["play"]
    assert apply_build_intent("how to raise chess elo", relevance, titles) == relevance
