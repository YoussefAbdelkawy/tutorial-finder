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
        ("how to imporve my vollybal serve", "how to improve my volleyball serve"),  # 2 letters left out
        ("begginer piano", "beginner piano"),  # same letters, one doubled in the wrong place
        ("photoshp tutoriel", "photoshop tutorial"),
        ("best action video game emale mc", "best action video game female mc"),  # first letter left out
        ("blender donut tutoral", "blender donut tutorial"),  # donut stays singular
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
        "beatbox for beginners",  # not "gearbox": a 2-letter fix must only add or reorder letters
        "duolingo tips",  # not "domingo"
        "mangaka drawing",  # not "manga": letters are never dropped
        "bouldering technique",  # not "mouldering": the first letter is kept
        "git rebase vs merge",  # not "rebate": listed in tech_words.txt
        "jazz piano voicings",  # not "voicing": a final s is never a typo
        "how to make a todo app in react",  # not "too": listed in tech_words.txt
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


def test_real_word_near_a_topic_word_becomes_that_word():
    assert fix_query("how to bake bred at home") == "how to bake bread at home"


@pytest.mark.parametrize("query", ["aprender ingles rapido", "stand-up comedy jokes"])
def test_other_languages_and_hyphenated_words_are_left_alone(query):
    assert fix_query(query) == query


@pytest.mark.parametrize(
    ("typed", "fixed"),
    [("waht is teh best way", "what is the best way"), ("ui design adn ux", "ui design and ux")],
)
def test_swapped_letters_in_common_short_words_are_fixed(typed, fixed):
    assert fix_query(typed) == fixed


def test_short_word_with_two_possible_swaps_is_kept():
    assert fix_query("hwo to tie a tie") == "hwo to tie a tie"  # "how" or "who"


def test_an_extra_letter_before_a_word_is_removed():
    assert fix_query("how to make rhealthy cookies") == "how to make healthy cookies"


@pytest.mark.parametrize(
    ("typed", "fixed"),
    [
        ("how to draw  an anime chracater in movment witha gn", "how to draw an anime character in movement with a gun"),
        ("learn pyhton inthe browser", "learn python in the browser"),  # two words typed without a space
        ("dance movment basics", "dance movement basics"),  # a left-out letter beats a dropped one ("moment")
    ],
)
def test_fixes_joined_words_left_out_letters_and_lost_vowels(typed, fixed):
    assert fix_query(typed) == fixed


@pytest.mark.parametrize("query", ["how to become a dj", "build a db in python", "learn cs basics", "fix a tv remote"])
def test_short_abbreviations_keep_their_letters(query):
    assert fix_query(query) == query


def test_a_joining_word_typed_onto_a_less_common_word_is_split():
    assert fix_query("how toanimate in blender") == "how to animate in blender"
