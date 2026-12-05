import pytest

from app.levels import detect_level


@pytest.mark.parametrize(
    ("title", "level"),
    [
        ("Python for Absolute Beginners", "beginner"),
        ("Git Tutorial for Beginners: Learn Git in 1 Hour", "beginner"),
        ("Docker Crash Course", "beginner"),
        ("Linear Algebra 101", "beginner"),
        ("Intermediate Python: decorators and generators", "intermediate"),
        ("React Best Practices", "intermediate"),
        ("Advanced TypeScript patterns", "advanced"),
        ("Git internals: how objects are stored", "advanced"),
        ("A deep dive into the Python GIL", "advanced"),
        ("How to fix a merge conflict", "unclear"),
        ("Rick Astley - Never Gonna Give You Up", "unclear"),
        ("", "unclear"),
    ],
)
def test_level_from_title(title, level):
    assert detect_level(title) == level


def test_mentions_can_decide_when_the_title_says_nothing():
    mentions = ["Great intro if you've never coded before", "perfect for beginners"]
    assert detect_level("SQL joins", mentions) == "beginner"


def test_one_mention_alone_is_not_enough():
    assert detect_level("SQL joins", ["a nice intro"]) == "unclear"


def test_tie_is_unclear():
    assert detect_level("Beginner to advanced Python") == "unclear"


def test_title_outweighs_a_single_mention():
    assert detect_level("Advanced Rust lifetimes", ["good intro"]) == "advanced"


def test_none_title():
    assert detect_level(None) == "unclear"
