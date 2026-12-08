import pytest

from app.quality import AUTHORITY_BOOST, HYPE_PENALTY, PROMO_PENALTY, apply_quality, is_authority, is_sensitive


@pytest.mark.parametrize("query, sensitive", [
    ("how to lower blood pressure naturally", True),
    ("how to file taxes for the first time", True),
    ("first aid for burns", True),
    ("what is an index fund", True),
    ("how to make sourdough bread", False),
    ("learn rust ownership", False),
])
def test_is_sensitive(query, sensitive):
    assert is_sensitive(query) is sensitive


@pytest.mark.parametrize("channel, authority", [
    ("Mayo Clinic", True), ("NHS", True), ("IRSvideos", True), ("American Red Cross", True),
    ("Doctor Mike", False), ("Dr. Eric Berg DC", False), ("Doctor Who", False), ("Thirsty Tutorials", False), (None, False),
])
def test_is_authority(channel, authority):
    assert is_authority(channel) is authority


def test_health_search_prefers_authorities_and_lowers_hype():
    relevance = {"mayo": 0.7, "hype": 0.8, "plain": 0.75}
    meta = {"mayo": ("High blood pressure: what you can do", "Mayo Clinic"),
            "hype": ("3 Tricks to INSTANTLY Lower Blood Pressure", "Dr. Somebody"),
            "plain": ("Lowering blood pressure with diet", "Dr. Somebody")}
    out = apply_quality("how to lower blood pressure naturally", relevance, meta)
    assert out == {"mayo": pytest.approx(0.7 * AUTHORITY_BOOST), "hype": pytest.approx(0.8 * HYPE_PENALTY),
                   "plain": 0.75}


def test_hype_words_only_matter_for_health_and_money():
    meta = {"a": ("10 Python tricks", "Tech With Tim")}
    assert apply_quality("python tips", {"a": 0.8}, meta) == {"a": 0.8}


def test_promo_titles_are_lowered_unless_asked_for():
    meta = {"a": ("Coursera Review & Best Courses", "Someone"), "b": ("Unity tutorial for beginners", "Brackeys")}
    out = apply_quality("unity game development", {"a": 0.8, "b": 0.8}, meta)
    assert out == {"a": pytest.approx(0.8 * PROMO_PENALTY), "b": 0.8}
    assert apply_quality("sony a7 review", {"a": 0.8}, {"a": ("Sony A7 IV Review", "X")}) == {"a": 0.8}


def test_boost_never_goes_above_one():
    assert apply_quality("cpr steps", {"a": 0.95}, {"a": ("How to do CPR", "British Red Cross")}) == {"a": 1.0}


def test_authority_hint_matches_the_kind_of_search():
    from app.quality import HEALTH_HINT, MONEY_HINT, authority_hint

    assert authority_hint("first aid for burns") == HEALTH_HINT
    assert authority_hint("how to file taxes") == MONEY_HINT
    assert authority_hint("knife skills basics") is None


@pytest.mark.parametrize("title, lowered", [
    ("Stanford CS229: Machine Learning Full Course taught by Andrew Ng | Autumn 2018", True),
    ("Lecture 1: Introduction to Machine Learning", True),
    ("MIT 6.034 Artificial Intelligence, Fall 2010", True),
    ("Advanced Machine Learning: a deep dive into transformers", True),
    ("UofT Intro to Machine Learning, Winter 2026", True),
    ("Stanford CS329Z Engineering AI Agents", True),
    ("Machine Learning Explained in 100 Seconds", False),
    ("What is Machine Learning?", False),
])
def test_overview_searches_lower_lectures_and_advanced_videos(title, lowered):
    from app.quality import LEVEL_PENALTY

    out = apply_quality("machine learning explained", {"a": 0.8}, {"a": (title, "StatQuest")})["a"]
    assert out == pytest.approx(0.8 * LEVEL_PENALTY if lowered else 0.8)


def test_lectures_are_untouched_when_the_search_is_not_an_overview():
    meta = {"a": ("Stanford CS229: Machine Learning Lecture 1", "Stanford Online")}
    assert apply_quality("stanford machine learning course", {"a": 0.8}, meta) == {"a": 0.8}


def test_university_channels_count_as_lectures_for_overview_searches():
    from app.quality import LEVEL_PENALTY

    meta = {"a": ("Machine Learning Systems", "CS Learn at CMU"), "b": ("Machine Learning", "StatQuest with Josh Starmer")}
    out = apply_quality("ai for beginners", {"a": 0.8, "b": 0.8}, meta)
    assert out == {"a": pytest.approx(0.8 * LEVEL_PENALTY), "b": 0.8}


def test_trusted_health_channels_are_not_treated_as_lectures():
    meta = {"a": ("Diabetes explained", "Harvard Health Publishing")}
    assert apply_quality("diabetes explained", {"a": 0.7}, meta) == {"a": pytest.approx(0.7 * AUTHORITY_BOOST)}


def test_game_videos_only_rank_for_game_searches():
    from app.quality import GAME_PENALTY

    meta = {"gta": ("Gta 6 - How to meditate", "GuidingLight"), "monk": ("How to Meditate: A Monk's Guide", "Nick")}
    out = apply_quality("how to meditate", {"gta": 0.9, "monk": 0.8}, meta)
    assert out == {"gta": pytest.approx(0.9 * GAME_PENALTY), "monk": 0.8}
    assert apply_quality("minecraft redstone basics", {"a": 0.8}, {"a": ("Minecraft redstone guide", "X")}) == {"a": 0.8}


def test_personal_money_searches_lower_business_videos():
    from app.quality import AUDIENCE_PENALTY

    meta = {"llc": ("How to file taxes for your LLC", "QuickBooks"),
            "me": ("Filing Taxes For the First Time", "Practical Personal Finance")}
    out = apply_quality("how to file taxes for the first time", {"llc": 0.9, "me": 0.8}, meta)
    assert out == {"llc": pytest.approx(0.9 * AUDIENCE_PENALTY), "me": 0.8}
    assert apply_quality("small business taxes", {"llc": 0.9}, meta) == {"llc": 0.9}  # asked for it


def test_how_to_searches_lower_titles_that_teach_nothing():
    from app.quality import NO_TEACHING_PENALTY

    meta = {"ad": ("Kester 44 Flux-Cored Solder Wire", "BT Shop"), "howto": ("SparkFun How to Solder", "SparkFun")}
    out = apply_quality("how to solder electronics", {"ad": 0.9, "howto": 0.8}, meta)
    assert out == {"ad": pytest.approx(0.9 * NO_TEACHING_PENALTY), "howto": 0.8}
    assert apply_quality("solder wire", {"ad": 0.9}, meta) == {"ad": 0.9}  # not a how-to search


def test_plain_recipe_titles_are_not_product_listings():
    meta = {"a": ("Softest Homemade White Bread", "The Daily Bake"), "b": ("100% Atta Bread", "Bake With Shivesh")}
    assert apply_quality("how to bake bread at home", {"a": 0.8, "b": 0.8}, meta) == {"a": 0.8, "b": 0.8}


def test_videos_only_on_course_lists_count_as_lectures_for_overview_searches():
    from app.quality import LEVEL_PENALTY, from_lecture_list

    course_list = "https://github.com/Developer-Y/cs-video-courses/blob/HEAD/README.md#L120"
    assert from_lecture_list([course_list])
    assert not from_lecture_list([course_list, "https://www.reddit.com/r/learnmachinelearning/x"])  # people too
    assert not from_lecture_list([])
    meta = {"a": ("Machine Learning and Physics", "UniHeidelberg"), "b": ("Machine Learning", "StatQuest")}
    out = apply_quality("machine learning explained", {"a": 0.8, "b": 0.8}, meta, lecture_ids={"a"})
    assert out == {"a": pytest.approx(0.8 * LEVEL_PENALTY), "b": 0.8}


def test_videos_marked_outdated_are_lowered():
    from app.quality import OUTDATED_PENALTY

    meta = {"old": ("Blender 4.0 Beginner Donut Tutorial (Old)", "Blender Guru"),
            "new": ("Beginner Blender Tutorial 2026", "Blender Guru")}
    out = apply_quality("blender donut tutorial", {"old": 0.9, "new": 0.8}, meta)
    assert out == {"old": pytest.approx(0.9 * OUTDATED_PENALTY), "new": 0.8}
    assert apply_quality("old blender donut tutorial", {"old": 0.9}, meta) == {"old": 0.9}


def test_old_versions_are_lowered_when_a_newer_one_is_in_the_results():
    from app.quality import OLD_VERSION_PENALTY

    meta = {
        "mc112": ("How to build a redstone door in Minecraft 1.12", None),
        "mc121": ("Redstone door tutorial Minecraft 1.21", None),
        "b279": ("Blender 2.79 beginner tutorial", None),
        "b42": ("Blender 4.2 beginner tutorial", None),
        "py38": ("Python 3.8 basics", None),
        "py312": ("Python 3.12 basics", None),
        "y2019": ("Excel 2019 pivot tables", None),
        "y2024": ("Excel 2024 pivot tables", None),
    }
    from app.quality import old_versions

    assert old_versions({v: t.lower() for v, (t, _) in meta.items()}) == {"mc112", "b279", "y2019"}
    out = apply_quality("blender tutorial", {"b279": 0.8, "b42": 0.8}, meta)
    assert out == {"b279": pytest.approx(0.8 * OLD_VERSION_PENALTY), "b42": 0.8}


def test_a_search_naming_a_version_keeps_old_versions():
    meta = {"a": ("Minecraft 1.12 redstone", None), "b": ("Minecraft 1.21 redstone", None)}
    assert apply_quality("minecraft 1.12 redstone", {"a": 0.8, "b": 0.8}, meta) == {"a": 0.8, "b": 0.8}


@pytest.mark.parametrize("title", [
    "How to do a Uppercut in The Strongest Battlegrounds?",
    "how to do a uppercut in tsbg mobile",
    "CUSTOM M1'S + UPPERCUT Tutorial | Jujutsu Shenanigans",
    "Tekken 8 uppercut guide",
])
def test_fight_game_videos_are_lowered_for_a_real_world_skill(title):
    from app.quality import GAME_PENALTY

    out = apply_quality("how to do an uppercut", {"g": 0.8, "box": 0.8},
                        {"g": (title, "Gamer"), "box": ("The Correct Way to Throw an Uppercut", "Tony Jeffries")})
    assert out == {"g": pytest.approx(0.8 * GAME_PENALTY), "box": 0.8}


def test_asking_about_the_game_keeps_its_videos():
    out = apply_quality("strongest battlegrounds uppercut", {"g": 0.8},
                        {"g": ("How to do a Uppercut in The Strongest Battlegrounds?", "Gamer")})
    assert out == {"g": 0.8}
