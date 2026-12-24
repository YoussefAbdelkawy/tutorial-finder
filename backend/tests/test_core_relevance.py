"""Books, courses and repos on the bare subject survive a "how to build a X app" query."""
from app.pipeline import results
from app.pipeline.results import CORE_WEIGHT, add_core_relevance


def test_resources_scored_on_the_subject_too(monkeypatch):
    seen = []

    def fake_score(query, titles, texts, embedder):
        seen.append(query)
        return [0.8 for _ in titles]

    monkeypatch.setattr(results, "score_videos", fake_score)
    relevance = {"course:abc": 0.2, "repo:x/y": 0.5, "dQw4w9WgXcQ": 0.1}
    texts = {i: "t" for i in relevance}
    out = add_core_relevance("how to build a rag app", relevance, {i: "t" for i in relevance}, texts, None)
    assert seen == ["rag"]
    assert out["course:abc"] == CORE_WEIGHT * 0.8
    assert out["repo:x/y"] == CORE_WEIGHT * 0.8
    assert out["dQw4w9WgXcQ"] == 0.1  # videos keep the full-query score


def test_plain_subject_unchanged(monkeypatch):
    monkeypatch.setattr(results, "score_videos", lambda *a: (_ for _ in ()).throw(AssertionError("no call")))
    relevance = {"book:abc": 0.3}
    assert add_core_relevance("learn watercolor painting", relevance, {}, {"book:abc": "t"}, None) == relevance


def test_course_names_the_core_subject():
    from app.sources.resourcesearch import names_subject
    assert names_subject("Retrieval Augmented Generation (RAG) | Coursera", "build rag app")
    assert not names_subject("Build a Flashlight App", "build rag app")
