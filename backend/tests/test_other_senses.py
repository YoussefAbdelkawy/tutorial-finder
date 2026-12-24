import re
from types import SimpleNamespace

from app.pipeline.results import add_shop_rating, drop_other_senses
from app.resources import classify
from app.sources.resourcesearch import is_a_story, is_not_a_guide, rating_note


class Words:
    """A fake model: one dimension per word, so texts that share words point the same way."""
    VOCAB = ["ai", "tutorial", "prompt", "code", "monet", "painter", "impressionist"]

    def encode(self, texts):
        return [[1.0 if w in re.findall(r"\w+", t.lower()) else 0.0 for w in self.VOCAB] + [0.01] for t in texts]


def video(title):
    return SimpleNamespace(title=title)


def test_a_book_about_another_claude_is_dropped():
    videos = {f"vid0000000{i}": video(t) for i, t in enumerate(
        ["Claude AI tutorial", "Claude code tutorial", "Prompt Claude AI", "Claude AI for beginners"])}
    videos["book:openlibrary.org/works/OL1W"] = video("Who was Claude Monet?")
    videos["book:goodreads.com/book/show/1"] = video("Mastering Claude AI")
    relevance = {i: 0.6 for i in videos}
    texts = {"book:openlibrary.org/works/OL1W": "Who was Claude Monet? About: Painters, Impressionist",
             "book:goodreads.com/book/show/1": "Mastering Claude AI: prompt and code"}
    out = drop_other_senses(relevance, videos, texts, Words())
    assert out["book:openlibrary.org/works/OL1W"] == 0.0
    assert out["book:goodreads.com/book/show/1"] == 0.6
    assert out["vid00000000"] == 0.6  # videos are never touched


def test_a_one_word_subject_needs_a_clear_match():
    videos = {f"vid0000000{i}": video(t) for i, t in enumerate(
        ["Claude AI tutorial", "Claude code tutorial", "Prompt Claude AI", "Claude AI for beginners"])}
    videos["book:openlibrary.org/works/OL2W"] = video("Claude Monet")
    relevance = {i: 0.6 for i in videos}
    texts = {"book:openlibrary.org/works/OL2W": "Claude Monet"}
    half = Half()
    assert drop_other_senses(relevance, videos, texts, half, "how to use claude")["book:openlibrary.org/works/OL2W"] == 0.0
    # the same middling score is enough when the subject is two words, which rarely mean two things
    assert drop_other_senses(relevance, videos, texts, half, "learn claude painting")["book:openlibrary.org/works/OL2W"] == 0.6


class Half:
    """Each book scores 0.45 against the videos: between SENSE_MIN and SENSE_ONE_WORD."""

    def encode(self, texts):
        return [[0.45, (1 - 0.45 ** 2) ** 0.5] if "Monet" in t else [1.0, 0.0] for t in texts]


def test_too_few_videos_to_tell_changes_nothing():
    videos = {"vid00000000": video("Claude AI tutorial"), "book:openlibrary.org/works/OL1W": video("Claude Monet")}
    relevance = {i: 0.6 for i in videos}
    assert drop_other_senses(relevance, videos, {"book:openlibrary.org/works/OL1W": "Claude Monet"}, Words()) == relevance


def test_no_model_changes_nothing():
    relevance = {"book:openlibrary.org/works/OL1W": 0.6}
    assert drop_other_senses(relevance, {}, {}, None) == relevance


def test_goodreads_book_pages_besides_show_are_books():
    found = classify("https://www.goodreads.com/book/252295954-mastering-claude-ai/get_a_copy")
    assert found.id == "book:goodreads.com/book/show/252295954"
    assert classify("https://www.goodreads.com/shelf/show/clau") is None
    assert classify("https://uk.bookshop.org/p/books/molten-cake-cookbook-mhdi-ali/a98e1f").kind == "book"
    assert classify("https://www.amazon.co.uk/gp/offer-listing/1444909282").id == "book:amazon.com/dp/1444909282"


def test_novels_and_biographies_are_not_guides_unless_asked():
    assert is_not_a_guide("Who was Claude Monet? Juvenile Nonfiction, Painters", "claude")
    assert is_not_a_guide("Lava Cake and Lies (A Cozy Mystery Book 3)", "molten cake book")
    assert not is_not_a_guide("The Molten Cake Cookbook", "molten cake book")
    assert not is_not_a_guide("Mastering Claude AI: novel ways to work with AI", "claude book")
    assert is_not_a_guide("Claude's Summer: a novel", "claude book")
    assert not is_not_a_guide("Writing Fiction: A Guide", "how to write fiction")
    assert not is_not_a_guide("Mastering Claude AI. Genres: Non-fiction, Nonfiction, Technology", "claude book")


def test_a_shop_menu_of_genres_is_not_the_book_s_genre():
    menu = "Mastering Claude AI. Browse: Art, Biography, Business, Fiction, Mystery, Romance, Thriller"
    assert not is_a_story("Get a copy of Mastering Claude AI", menu, "claude book")
    assert is_a_story("Lava Cake and Lies", "Book 3 of a cozy mystery series set in a bakery", "molten cake book")
    assert is_a_story("Claude's Summer", "A heartwarming novel about two sisters", "claude book")
    assert is_a_story("Who Was Claude Monet? (Biography)", "", "claude book")


def test_goodreads_get_a_copy_title_is_cleaned():
    from app.sources.resourcesearch import shop_title
    assert shop_title("Get a copy of Mastering Claude AI") == "Mastering Claude AI"
    assert shop_title("Molten Cake Cookbook a book by Mhdi Ali") == "Molten Cake Cookbook"


def test_shop_rating_fills_a_book_the_libraries_dont_rate():
    assert rating_note({"rating": 4.4, "ratingCount": 120}) == " [rated 4.4 from 120 ratings]"
    assert rating_note({}) == ""
    row = SimpleNamespace(video_id="book:goodreads.com/book/show/1", info=None)
    add_shop_rating(row, ["[Mastering Claude AI] A guide [rated 4.25 from 31 ratings]"])
    assert row.info["rating"] == 4.2 and row.info["ratings"] == 31 and row.info["rated_on"] == "Goodreads"
    rated = SimpleNamespace(video_id="book:goodreads.com/book/show/2", info={"rating": 3.9, "ratings": 50})
    add_shop_rating(rated, ["[x] [rated 4.9 from 9 ratings]"])
    assert rated.info["rating"] == 3.9
