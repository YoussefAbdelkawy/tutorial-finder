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
        # Seen live: a hairdressing career intro and a basic haircut tutorial were both called advanced.
        ("Hairdresser Master Class | Episode 1", "unclear"),
        ("Photography Masterclass for beginners", "beginner"),
        ("How to advance your career as a barber", "unclear"),
        ("Git in depth for beginners", "beginner"),
        ("Advanced in-depth guide to Rust lifetimes", "advanced"),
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


from app.levels import asked_level, guess_levels, level_boost  # noqa: E402


@pytest.mark.parametrize(("query", "level"), [
    ("guitar for beginners", "beginner"),
    ("advanced python decorators", "advanced"),
    ("intermediate chess openings", "intermediate"),
    ("python deep dive", "advanced"),
    ("learn python in 1 hour", None),  # a speed, not a level
    ("beginner to advanced python", None),  # two levels ask for none
    ("how to make sourdough bread", None),
])
def test_level_a_search_asks_for(query, level):
    assert asked_level(query) == level


def test_asked_level_moves_matching_results_up_and_the_opposite_down():
    assert level_boost("advanced", "advanced") > level_boost("advanced", "unclear") == 1.0
    assert level_boost("advanced", "beginner") < level_boost("advanced", "intermediate") < 1.0
    assert level_boost(None, "beginner") == 1.0


def test_viewers_saying_their_own_level_count():
    comments = ["As a complete beginner this was perfect", "I'm a beginner and finally got it"]
    assert detect_level("SQL joins", comments) == "beginner"
    assert detect_level("Jazz voicings", ["way over my head", "too advanced for me but great"]) == "advanced"


def test_description_summary_counts_once():
    assert detect_level("Knife skills", [], ["The basics every home cook needs", "For absolute beginners"]) == "unclear"
    assert detect_level("Knife skills", ["great for beginners"], ["For absolute beginners"]) == "beginner"


class WordModel:
    """'easy'/'first' -> beginner, 'tips' -> intermediate, 'expert'/'internals' -> advanced."""

    def encode(self, texts):
        keys = {"beginner": ("beginner", "easy", "first", "basics", "never", "zero", "started"),
                "intermediate": ("tips", "improve", "next", "mistakes", "level", "project"),
                "advanced": ("advanced", "expert", "internals", "deep", "master", "difficult")}
        out = []
        for t in texts:
            v = [sum(k in t.lower() for k in keys[lv]) for lv in ("beginner", "intermediate", "advanced")]
            n = sum(x * x for x in v) ** 0.5 or 1
            out.append([x / n for x in v])
        return out


def test_model_guesses_only_when_one_level_is_clearly_closer():
    import pytest
    pytest.importorskip("numpy")  # installed with the model (requirements-ml.txt)
    guesses = guess_levels({"a": "Your first easy sketch", "b": "Expert internals of the GIL", "c": "Cat video",
                            "d": "Easy tips from an expert"}, WordModel())
    assert guesses == {"a": "beginner", "b": "advanced"}  # "c" says nothing, "d" is torn
    assert guess_levels({"a": "x"}, None) == {}


def test_a_title_naming_two_levels_gets_no_guess():
    from app.levels import mixed_title
    assert mixed_title("SQL Advanced Topics For Beginners")
    assert not mixed_title("Python for Beginners - Full Course")
    assert not mixed_title(None)


def test_advance_without_the_d_still_says_advanced():
    from app.levels import detect_level
    assert detect_level("Advance Python-Decorators Indepth Implementation") == "advanced"


def test_improve_words_mean_intermediate_only_when_no_level_is_stated():
    from app.levels import detect_level
    assert detect_level("5 Common Mistakes When Playing Barre Chords") == "intermediate"
    assert detect_level("Python Design Patterns in Practice") == "intermediate"
    assert detect_level("Advanced Shading Techniques") == "advanced"
    assert detect_level("10 Beginner Mistakes in Python") == "beginner"
    assert detect_level("How to fix a merge conflict") == "unclear"


def test_in_depth_and_masterclass_in_the_description_are_not_advanced():
    summary = ["Here is a MasterClass series on a career in Cosmetology.", "We go in depth on a classic cut."]
    assert detect_level("Hairdresser Master Class | Episode 1", summary=summary) == "unclear"
