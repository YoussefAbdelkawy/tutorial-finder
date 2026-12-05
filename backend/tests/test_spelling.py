import pytest

from app.spelling import fix_query


@pytest.mark.parametrize(
    ("typed", "fixed"),
    [
        ("pyhton decoratrs", "python decorators"),
        ("how to undo a git comit", "how to undo a git commit"),
        ("docker compose tutorail", "docker compose tutorial"),
        ("beginer guitar chords", "beginner guitar chords"),
        ("sourdouhg bread", "sourdough bread"),
        ("learn kubernets", "learn kubernetes"),
        ("pytorch tensers", "pytorch tensors"),
    ],
)
def test_fixes_typos(typed, fixed):
    assert fix_query(typed) == fixed


@pytest.mark.parametrize(
    "query",
    [
        "linear algebra course",
        "figma ui design basics",  # brand and tech words are not "corrected"
        "fastapi depends",
        "kubernetes ingress",
        "reactjs hooks",
        "what's a monad",
        "top ten isekai anime with female mc's",  # was "sakai": 2-letter changes are too far
        "golf swing basics",
        "how to raise chess elo",  # was "leo": short words are names and abbreviations
    ],
)
def test_correct_query_is_unchanged(query):
    assert fix_query(query) == query


@pytest.mark.parametrize("query", ["python3 venv", "c++ pointers", "node.js streams", "stand-up comedy jokes"])
def test_words_with_digits_or_symbols_are_kept(query):
    assert fix_query(query) == query


@pytest.mark.parametrize("query", ["cómo aprender python", "تعلم بايثون", "学习 python"])
def test_other_languages_pass_through(query):
    assert fix_query(query) == query


def test_lowercases_and_collapses_spaces():
    assert fix_query("  How to   UNDO a Git commit ") == "how to undo a git commit"


def test_empty_query():
    assert fix_query("   ") == ""


def test_unknown_word_with_no_close_match_is_kept():
    assert fix_query("zxqwvbn tutorial") == "zxqwvbn tutorial"
