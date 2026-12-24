from app.summary import summarize

CHAPTERS = """Healthy oatmeal cookies in 10 minutes!
Get the recipe: https://example.com/cookies
0:00 Intro
0:25 Mixing the oats and banana
2:10 Adding chocolate chips
4:05 Baking and cooling
6:30 Outro
Follow me on Instagram @cookies"""

LIST = """Ingredients:
- 2 ripe bananas
- 1 cup rolled oats
- 1/4 cup chocolate chips
SUBSCRIBE for more! https://youtube.com/c/me"""

PROSE = """In this video I show you how to make soft healthy cookies with no sugar. They take ten minutes and use three ingredients. Hi!
Business inquiries: me@example.com"""


def test_chapters_become_bullets_with_times_without_intro_and_outro():
    assert summarize(CHAPTERS) == [
        {"text": "Mixing the oats and banana", "at": 25},
        {"text": "Adding chocolate chips", "at": 130},
        {"text": "Baking and cooling", "at": 245},
    ]


def test_hour_long_chapters():
    text = "0:00 Setup\n12:30 Variables\n1:02:15 Classes"
    assert [c["at"] for c in summarize(text)] == [0, 750, 3735]


def test_a_list_in_the_description_becomes_bullets_without_promotion():
    assert [b["text"] for b in summarize(LIST)] == ["2 ripe bananas", "1 cup rolled oats", "1/4 cup chocolate chips"]


def test_otherwise_the_first_sentences_without_links_or_contact_lines():
    assert [b["text"] for b in summarize(PROSE)] == [
        "I show you how to make soft healthy cookies with no sugar.",
        "They take ten minutes and use three ingredients.",
    ]


def test_empty_or_promotion_only_descriptions_give_nothing():
    assert summarize(None) == [] and summarize("") == []
    assert summarize("Subscribe! https://x.com\nInstagram: @me") == []


def test_long_bullets_are_cut_at_a_word():
    out = summarize("0:00 a\n1:00 " + "word " * 40 + "\n2:00 b")
    assert len(out[1]["text"]) <= 90 and out[1]["text"].endswith("…")


def test_disclaimers_keyword_lists_and_title_repeats_are_skipped():
    title = "How to make healthy cookies | No Sugar cookies | healthy cookies for kids"
    description = """Healthy Oats Chocolate Cookies No Sugar | No Oil | Gluten-Free | Eggless
How to make healthy cookies for kids
Disclaimer: This video does not provide professional medical advice, diagnosis or treatment.
These soft cookies use oats, banana and cocoa. They bake in twelve minutes."""
    assert [b["text"] for b in summarize(description, title)] == [
        "These soft cookies use oats, banana and cocoa.", "They bake in twelve minutes."]


def test_sales_talk_is_not_a_summary():
    description = """These soft and chewy red velvet cookies have a luscious cream cheese frosting inside and out. I love the play of flavors and the cookies themselves are just plain delicious.
Get the recipe: https://example.com"""
    assert summarize(description) == []


def test_greetings_and_lead_ins_are_dropped():
    out = summarize("Hey guys! In this video, I will show you how to draw a horse step by step. "
                    "We start with simple shapes and then add the muscles. Enjoy the amazing result!")
    assert [b["text"] for b in out] == ["I will show you how to draw a horse step by step.",
                                        "We start with simple shapes and then add the muscles."]


def test_a_pasted_transcript_gives_no_bullets():
    assert summarize(" ".join(["so today we are going to talk about how to draw a horse and um"] * 40)) == []


def test_promotion_is_dropped_per_sentence_and_the_rest_kept():
    assert [b["text"] for b in summarize("MY UDEMY COURSES ARE 87.5% OFF TIL December 19th ($9.99). "
                                         "In this video I cover lists and loops.")] == ["I cover lists and loops."]
    assert summarize("Shop the gear in this video below! We bake a loaf with a 12 hour cold proof.")[0]["text"] == \
        "We bake a loaf with a 12 hour cold proof."
    assert summarize("Circle Line Art School Hi, my name is Tom McPherson and I founded the school. "
                     "In this lesson you will learn to draw a horse.")[0]["text"] == "You will learn to draw a horse."


def test_bulleted_chapters_lose_their_bullet_and_generic_ones_are_skipped():
    out = summarize("► 1:01 Intro\n► 3:10 Overview\n► 5:50 Japanese Writing Systems\n► 9:30 Hiragana basics")
    assert out == [{"text": "Japanese Writing Systems", "at": 350}, {"text": "Hiragana basics", "at": 570}]


def test_one_word_lists_are_not_a_summary():
    assert summarize("Materials:\n- Pencil\n- Eraser\n- Paper") == []


def test_chapters_written_on_one_line_are_still_chapters():
    out = summarize("Timestamps: 00:26 - Intro 01:15 - Sourdough Starter 04:15 - Mixing Dough 06:26 - Shaping Dough")
    assert out == [{"text": "Sourdough Starter", "at": 75}, {"text": "Mixing Dough", "at": 255},
                   {"text": "Shaping Dough", "at": 386}]


def test_chapters_with_the_name_before_the_time_keep_their_own_times():
    expected = [{"text": "Sourdough Starter", "at": 75}, {"text": "Mixing Dough", "at": 255},
                {"text": "Shaping Dough", "at": 386}]
    assert summarize("Intro 00:26 Sourdough Starter 01:15 Mixing Dough 04:15 Shaping Dough 06:26") == expected
    assert summarize("Intro - 00:26\nSourdough Starter - 01:15\nMixing Dough - 04:15\nShaping Dough - 06:26") == expected
    assert summarize("Chapters: Intro (00:26), Sourdough Starter (01:15), Mixing Dough (04:15), Shaping Dough (06:26)") == expected


def test_socials_and_channel_blurbs_are_not_what_a_video_teaches():
    description = ("JAZZA'S OFFICIAL SOCIALS!\nFollow/Sub ↴\n"
                   "Here you can watch videos about friendship bracelets, whitening your teeth with salt\n"
                   "Watch this golden sand art come to life on a diamond stencil.\n"
                   "See how layering vibrant colors creates a clean geometric design.")
    texts = [b["text"] for b in summarize(description, "Diamond stencil")]
    assert not any(w in " ".join(texts).lower() for w in ("socials", "follow", "friendship", "teeth"))
    assert "See how layering vibrant colors creates a clean geometric design." in texts


def test_channel_blurbs_are_not_what_the_video_teaches():
    out = summarize("On this channel I post new baking videos every week. I'm a self-taught baker from Ohio. "
                    "We mix, fold and shape a sourdough loaf. Don't forget to like and share the video!")
    assert out == [{"text": "We mix, fold and shape a sourdough loaf.", "at": None}]


def test_sentences_that_say_what_it_teaches_come_first():
    out = summarize("This recipe has been in my family for years. "
                    "You will learn how to laminate dough and shape croissants.")
    assert out[0]["text"] == "You will learn how to laminate dough and shape croissants."
    assert len(out) == 2  # the other sentence still fills the second bullet
