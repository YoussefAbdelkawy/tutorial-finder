import sys
import types

import pytest

import app.relevance as relevance
from app.config import Settings
from app.relevance import get_embedder, keyword_relevance, score_relevance, video_text

DONUT = "Blender Beginner Donut Tutorial Part 1"
UNRELATED = "Learn Python in 1 hour"
COOKING = "Easy homemade donuts recipe"


class BagOfWords:
    """A tiny stand-in for the real model: one dimension per known word."""

    VOCAB = ["blender", "donut", "donuts", "tutorial", "python", "recipe", "modeling", "beginner"]

    def __init__(self):
        self.calls = 0

    def encode(self, texts):
        self.calls += 1
        return [[float(w in t.lower().split()) for w in self.VOCAB] for t in texts]


def test_relevant_video_scores_higher_with_a_model():
    scores = score_relevance("blender donut", [DONUT, UNRELATED, COOKING], BagOfWords())
    assert scores[0] > max(scores[1:])
    assert all(0.0 <= s <= 1.0 for s in scores)


def test_relevant_video_scores_higher_with_keyword_matching():
    scores = score_relevance("blender donut", [DONUT, UNRELATED, COOKING], embedder=None)
    assert scores == [1.0, 0.0, 0.0]  # "donuts" isn't the whole word "donut"


def test_keyword_matching_ignores_filler_words():
    assert keyword_relevance("learn python for beginners", UNRELATED) == 1.0
    assert keyword_relevance("how to", "anything") == 0.0


def test_one_encode_call_for_all_videos():
    model = BagOfWords()
    score_relevance("blender donut", [DONUT, UNRELATED, COOKING], model)
    assert model.calls == 1


def test_empty_list():
    assert score_relevance("x", [], BagOfWords()) == []


def test_video_text_uses_title_channel_and_three_snippets():
    text = video_text("Git in 1 hour", "Mosh", ["great intro", "clear", "best one", "fourth"])
    assert text == "Git in 1 hour. by Mosh. great intro. clear. best one"


@pytest.fixture
def fake_sentence_transformers(monkeypatch):
    loads = []

    class FakeModel:
        def __init__(self, name, device, local_files_only=False):
            loads.append(name)

    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=FakeModel))
    monkeypatch.setattr(relevance, "get_settings", lambda: Settings(_env_file=None))
    get_embedder.cache_clear()
    yield loads
    get_embedder.cache_clear()


def test_model_loads_once(fake_sentence_transformers):
    first, second = get_embedder(), get_embedder()
    assert first is second
    assert fake_sentence_transformers == ["sentence-transformers/all-MiniLM-L6-v2"]


@pytest.fixture
def model_on_disk(monkeypatch):
    """A fake model that is either already downloaded or not; records how each load asked for it."""
    asked = []
    state = {"downloaded": True}

    class FakeModel:
        def __init__(self, name, device, local_files_only=False):
            asked.append("disk only" if local_files_only else "may download")
            if local_files_only and not state["downloaded"]:
                raise OSError("not in the local cache")

    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=FakeModel))
    monkeypatch.setattr(relevance, "get_settings", lambda: Settings(_env_file=None))
    get_embedder.cache_clear()
    yield asked, state
    get_embedder.cache_clear()


def test_downloaded_model_loads_from_disk_without_asking_the_web(model_on_disk):
    asked, _ = model_on_disk
    assert get_embedder() is not None
    assert asked == ["disk only"]


def test_model_not_downloaded_yet_is_downloaded(model_on_disk):
    asked, state = model_on_disk
    state["downloaded"] = False
    assert get_embedder() is not None
    assert asked == ["disk only", "may download"]


def test_falls_back_when_model_cant_load(monkeypatch):
    def broken(name, device, local_files_only=False):
        raise OSError("offline")

    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=broken))
    monkeypatch.setattr(relevance, "get_settings", lambda: Settings(_env_file=None))
    get_embedder.cache_clear()
    try:
        assert get_embedder() is None
        assert score_relevance("blender donut", [DONUT, UNRELATED]) == [1.0, 0.0]
    finally:
        get_embedder.cache_clear()


def test_empty_setting_means_keyword_matching(monkeypatch):
    monkeypatch.setattr(relevance, "get_settings", lambda: Settings(_env_file=None, relevance_model=""))
    get_embedder.cache_clear()
    try:
        assert get_embedder() is None
    finally:
        get_embedder.cache_clear()


class SameVector:
    """A model that thinks every text means the same thing, like the real one did for 'donut'."""

    def encode(self, texts):
        return [[1.0, 0.0] for _ in texts]


def test_keyword_match_breaks_model_ties():
    blender, recipe = score_relevance(
        "blender donut", ["Blender Beginner Donut Tutorial Part 1", "Easy homemade donuts recipe"], SameVector()
    )
    assert blender > recipe
    assert blender == 1.0  # all words match and the model agrees


def test_off_topic_title_loses_even_when_the_linking_page_is_on_topic():
    from app.relevance import score_videos

    q = "how to make sourdough bread"
    page = "Our favourite sourdough bread videos for beginners"
    titles = ["The Best Sourdough Bread Recipe", "Take Your Video Editing to the Next Level with Filmora 16"]
    texts = [video_text(t, None, [page]) for t in titles]
    scores = score_videos(q, titles, texts, None)
    assert scores[0] == 1.0 and scores[1] == 0.5  # was 1.0 for both before titles counted


def test_video_without_a_title_is_scored_on_its_text():
    from app.relevance import score_videos

    text = video_text(None, None, ["great sourdough bread video"])
    assert score_videos("sourdough bread", [None], [text], None) == score_relevance("sourdough bread", [text], None)


def test_score_videos_matches_scoring_titles_and_texts_separately_in_one_model_call():
    from app.relevance import TITLE_WEIGHT, score_videos

    model = BagOfWords()
    titles = ["Blender donut tutorial", None]
    texts = [video_text(titles[0], None, ["a python recipe"]), "blender modeling for beginner"]
    scores = score_videos("blender donut", titles, texts, model)
    assert model.calls == 1
    title_score = score_relevance("blender donut", [titles[0]], BagOfWords())[0]
    text_scores = score_relevance("blender donut", texts, BagOfWords())
    assert scores[0] == pytest.approx(TITLE_WEIGHT * title_score + (1 - TITLE_WEIGHT) * text_scores[0])
    assert scores[1] == pytest.approx(text_scores[1])


def test_only_the_best_keyword_matches_go_through_the_model(monkeypatch):
    from app import relevance

    monkeypatch.setattr(relevance, "MAX_SCORED", 2)
    seen = []

    class Recorder(BagOfWords):
        def encode(self, texts):
            seen.extend(texts)
            return super().encode(texts)

    texts = ["blender donut tutorial", "blender modeling", "cooking show", "python recipe"]
    scores = relevance.score_videos("blender donut", [None] * 4, texts, Recorder())
    assert set(seen) == {"blender donut", "blender donut tutorial", "blender modeling"}
    assert scores[2] == scores[3] == 0.0 and scores[0] > scores[1]


def test_model_loads_once_when_several_threads_ask_at_the_same_time(monkeypatch):
    import threading
    import time

    from app import relevance

    loads = []

    def slow_load():
        loads.append(1)
        time.sleep(0.05)
        return "model"

    monkeypatch.setattr(relevance, "_load", slow_load)
    relevance.get_embedder.cache_clear()
    got = []
    threads = [threading.Thread(target=lambda: got.append(relevance.get_embedder())) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    relevance.get_embedder.cache_clear()
    assert got == ["model"] * 4 and len(loads) == 1
