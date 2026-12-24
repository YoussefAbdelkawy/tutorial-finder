"""How well a video matches what the user asked, from 0 (unrelated) to 1.

Relevance comes first in ranking: a popular video about the wrong thing must
never beat a less popular video about the right thing.

Main method (free, local): the sentence-transformers model all-MiniLM-L6-v2
turns the query and each video's text (title, channel, what people said about
it) into vectors, and relevance is their cosine similarity. The model is about
90 MB, downloads once, runs on the CPU, and is loaded only once per process.

Without PyTorch (small hosts like Vercel): the same model through onnxruntime,
see app/onnx_embedder.py.

Fallback (no install needed): the share of the query's subject words that
appear in the video's text. Used when sentence-transformers isn't installed,
the model can't be downloaded, or RELEVANCE_MODEL is empty.
"""

import logging
import threading
import math
from collections.abc import Sequence
from typing import Protocol

from app.config import get_settings
from app.sources.text import has_word, query_words

log = logging.getLogger(__name__)


KEYWORD_WEIGHT = 0.25  # share of the score from exact word matches when the model is on
# Share of a video's score that comes from its own title. The rest comes from the title plus
# what people said. Without it, a page about sourdough that also links a video-editor ad
# makes the ad look like a sourdough video.
TITLE_WEIGHT = 0.5
SENSE_MIN_VIDEOS = 3  # fewer good videos than this: too little to tell which sense the query means
MAX_SCORED = 150  # candidates that go through the model; the rest get a keyword-only score


class Embedder(Protocol):
    def encode(self, texts: list[str]) -> Sequence[Sequence[float]]: ...


_load_lock = threading.Lock()
_NOT_LOADED = object()
_loaded: object = _NOT_LOADED


def get_embedder() -> Embedder | None:
    """Load the model once. None means: use keyword matching instead.

    The server preloads the model in a background thread at startup; a search
    that arrives before that finishes calls this from another thread. Two loads
    at once fail with "Cannot copy out of meta tensor" (lru_cache didn't stop
    that, and then kept the failure until a restart), so the lock makes later
    callers wait for the first load and reuse it.
    """
    global _loaded
    with _load_lock:
        if _loaded is _NOT_LOADED:
            _loaded = _load()
        return _loaded  # type: ignore[return-value]


def _forget_embedder() -> None:
    """Tests only: load again on the next call."""
    global _loaded
    with _load_lock:
        _loaded = _NOT_LOADED


get_embedder.cache_clear = _forget_embedder  # type: ignore[attr-defined] - same call as before for existing callers


def _load() -> Embedder | None:
    settings = get_settings()
    name = settings.relevance_model
    if not name:
        return None
    try:
        if settings.relevance_engine == "onnx":
            raise ImportError("ONNX asked for")
        from sentence_transformers import SentenceTransformer
    except ImportError:
        return _load_onnx(name, settings.model_cache_dir)
    try:
        # Already downloaded? Load it from disk without asking Hugging Face whether it changed:
        # those checks are several web requests on every server start.
        model = SentenceTransformer(name, device="cpu", local_files_only=True)
    except Exception:  # noqa: BLE001 - not downloaded yet: the normal load below fetches it
        try:
            model = SentenceTransformer(name, device="cpu")
        except Exception as error:  # noqa: BLE001 - offline, bad name, no disk...
            log.warning("relevance: couldn't load %s (%r), using keyword matching", name, error)
            return None
    log.info("relevance: loaded %s", name)
    return _SentenceTransformerEmbedder(model)


def _load_onnx(name: str, cache_dir: str) -> Embedder | None:
    """The same model through onnxruntime, for hosts too small for PyTorch (see app/onnx_embedder.py)."""
    try:
        from app.onnx_embedder import OnnxEmbedder

        model = OnnxEmbedder.load(name, cache_dir)
    except ImportError:
        log.warning("relevance: neither sentence-transformers nor onnxruntime installed, using keyword matching")
        return None
    except Exception as error:  # noqa: BLE001 - offline, bad name, no disk...
        log.warning("relevance: couldn't load %s with onnxruntime (%r), using keyword matching", name, error)
        return None
    log.info("relevance: loaded %s with onnxruntime", name)
    return model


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

    A video without a known title (no YouTube key) is scored on its text alone. Curated lists can
    bring hundreds of candidates; only the MAX_SCORED with the most query words go through the
    model (in one call), the rest are scored on keywords alone, which is far below any real match.
    """
    if embedder is True:
        embedder = get_embedder()
    keyword = [keyword_relevance(query, t) for t in texts]
    if embedder is None:
        return [_blend(titles[i] and keyword_relevance(query, titles[i]), keyword[i], titles[i]) for i in range(len(texts))]
    order = sorted(range(len(texts)), key=lambda i: -keyword[i])
    chosen, rest = order[:MAX_SCORED], order[MAX_SCORED:]
    batch = [query] + [texts[i] for i in chosen] + [titles[i] for i in chosen if titles[i]]
    vectors = embedder.encode(batch)
    q, text_vectors, title_vectors = vectors[0], vectors[1:1 + len(chosen)], iter(vectors[1 + len(chosen):])
    scores = [0.0] * len(texts)
    for i, v in zip(chosen, text_vectors):
        text_score = _mix(q, v, keyword[i])
        title_score = _mix(q, next(title_vectors), keyword_relevance(query, titles[i])) if titles[i] else None
        scores[i] = _blend(title_score, text_score, titles[i])
    for i in rest:
        scores[i] = (1 - TITLE_WEIGHT) * KEYWORD_WEIGHT * keyword[i]
    return scores


def sense_scores(video_titles: Sequence[str], texts: Sequence[str], embedder: Embedder | None | bool = True) -> list[float] | None:
    """How close each text is to what the best videos are about, from 0 to 1; None when that can't be told.

    A one-word subject can mean several things: "how to use claude" finds videos about Claude the AI,
    but a library search for "claude" finds books about Claude Monet. The videos YouTube matches show
    which sense the person means, so a book or course is compared with their titles together.
    """
    if embedder is True:
        embedder = get_embedder()
    if embedder is None or len(video_titles) < SENSE_MIN_VIDEOS or not texts:
        return None
    vectors = embedder.encode([*video_titles, *texts])
    dims = len(vectors[0])
    centre = [sum(v[d] for v in vectors[:len(video_titles)]) / len(video_titles) for d in range(dims)]
    return [max(0.0, _cosine(centre, v)) for v in vectors[len(video_titles):]]


def _mix(q: Sequence[float], v: Sequence[float], keyword: float) -> float:
    return max(0.0, min(1.0, (1 - KEYWORD_WEIGHT) * _cosine(q, v) + KEYWORD_WEIGHT * keyword))


def _blend(title_score: float | None, text_score: float, title: str | None) -> float:
    return TITLE_WEIGHT * title_score + (1 - TITLE_WEIGHT) * text_score if title else text_score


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
