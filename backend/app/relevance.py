"""How well a video matches what the user asked, from 0 (unrelated) to 1.

Relevance comes first in ranking: a popular video about the wrong thing must
never beat a less popular video about the right thing.

Main method (free, local): the sentence-transformers model all-MiniLM-L6-v2
turns the query and each video's text (title, channel, what people said about
it) into vectors, and relevance is their cosine similarity. The model is about
90 MB, downloads once, runs on the CPU, and is loaded only once per process.

Fallback (no install needed): the share of the query's subject words that
appear in the video's text. Used when sentence-transformers isn't installed,
the model can't be downloaded, or RELEVANCE_MODEL is empty.
"""

import logging
import math
from collections.abc import Sequence
from functools import lru_cache
from typing import Protocol

from app.config import get_settings
from app.sources.text import has_word, query_words

log = logging.getLogger(__name__)


KEYWORD_WEIGHT = 0.25  # share of the score from exact word matches when the model is on
# Share of a video's score that comes from its own title. The rest comes from the title plus
# what people said. Without it, a page about sourdough that also links a video-editor ad
# makes the ad look like a sourdough video.
TITLE_WEIGHT = 0.5


class Embedder(Protocol):
    def encode(self, texts: list[str]) -> Sequence[Sequence[float]]: ...


@lru_cache
def get_embedder() -> Embedder | None:
    """Load the model once. None means: use keyword matching instead."""
    name = get_settings().relevance_model
    if not name:
        return None
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError:
        log.warning("relevance: sentence-transformers not installed, using keyword matching")
        return None
    try:
        model = SentenceTransformer(name, device="cpu")
    except Exception as error:  # noqa: BLE001 - offline, bad name, no disk...
        log.warning("relevance: couldn't load %s (%r), using keyword matching", name, error)
        return None
    log.info("relevance: loaded %s", name)
    return _SentenceTransformerEmbedder(model)


class _SentenceTransformerEmbedder:
    def __init__(self, model):
        self.model = model

    def encode(self, texts: list[str]) -> Sequence[Sequence[float]]:
        return self.model.encode(texts, normalize_embeddings=True, batch_size=64, show_progress_bar=False).tolist()


def video_text(title: str | None, channel: str | None = None, snippets: Sequence[str] = ()) -> str:
    """The text that describes a video: its title first, then up to 3 things people said about it."""
    parts = [title or "", f"by {channel}" if channel else ""] + [s[:300] for s in list(snippets)[:3]]
    return ". ".join(p for p in parts if p)


def score_relevance(query: str, texts: list[str], embedder: Embedder | None | bool = True) -> list[float]:
    """One score from 0 to 1 per text. embedder=True loads the default model; None forces keyword matching."""
    if not texts:
        return []
    if embedder is True:
        embedder = get_embedder()
    if embedder is None:
        return [keyword_relevance(query, t) for t in texts]
    vectors = embedder.encode([query, *texts])
    q = vectors[0]
    # The model knows meaning ("undo" ~ "revert") but can blur two senses of one word
    # ("blender donut" vs a donut recipe). Mixing in a bit of exact word matching
    # breaks those ties in favour of the text that has all the query's words.
    return [
        max(0.0, min(1.0, (1 - KEYWORD_WEIGHT) * _cosine(q, v) + KEYWORD_WEIGHT * keyword_relevance(query, t)))
        for v, t in zip(vectors[1:], texts)
    ]


def score_videos(
    query: str, titles: Sequence[str | None], texts: list[str], embedder: Embedder | None | bool = True
) -> list[float]:
    """Relevance per video: half its title, half its title plus what people said.

    A video without a known title (no YouTube key) is scored on its text alone.
    """
    if embedder is True:
        embedder = get_embedder()
    with_title = [i for i, t in enumerate(titles) if t]
    text_scores = score_relevance(query, texts, embedder)
    title_scores = dict(zip(with_title, score_relevance(query, [titles[i] for i in with_title], embedder)))
    return [
        TITLE_WEIGHT * title_scores[i] + (1 - TITLE_WEIGHT) * score if i in title_scores else score
        for i, score in enumerate(text_scores)
    ]


def keyword_relevance(query: str, text: str) -> float:
    """Share of the query's subject words found in the text, e.g. 2 of 3 -> 0.67."""
    words = query_words(query)
    if not words:
        return 0.0
    return sum(1 for w in words if has_word(text, {w})) / len(words)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def _main(query: str, titles: list[str]) -> None:
    """Live check: python -m app.relevance "blender donut" "Blender donut tutorial" "Cooking donuts at home" """
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    embedder = get_embedder()
    print(f"method: {'model' if embedder else 'keyword matching'}")
    for title, score in sorted(zip(titles, score_relevance(query, titles, embedder)), key=lambda p: -p[1]):
        print(f"{score:.2f}  {title}")


if __name__ == "__main__":
    import sys

    args = sys.argv[1:] or ["blender donut", "Blender Beginner Donut Tutorial Part 1",
                            "Easy homemade donuts recipe", "Learn Python in 1 hour", "Blender modeling basics"]
    _main(args[0], args[1:])
