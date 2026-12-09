"""Sort YouTube comments with the free local model: it worked, it didn't, or just chat.

The word rules in app/comments.py are precise but narrow: "you explain it so well,
I can finally do this" or "my starter is bubbling like crazy after day 5, thank you"
say the video worked without any of their phrases. The relevance model that is
already loaded (all-MiniLM-L6-v2, free, on the CPU) turns each comment into a
vector; a comment is close to one of three groups of example sentences:

  for      - it worked, it helped, I understood, it came out right
  against  - it didn't work, it failed for me, too fast, outdated, wrong
  chat     - greetings, requests, questions, plans ("I'll try this tomorrow")

A comment gets the group it is closest to, but only when it is close enough
(MIN_SIMILARITY) and clearly closer than to the other groups (MARGIN).
Otherwise it counts as chat. Chat never counts either way.

Only comments the word rules left undecided go through the model, so the
rules' clear calls (and their tests) stay as they are.
"""

import logging
from collections.abc import Sequence

log = logging.getLogger(__name__)

MODEL_VERSION = "minilm-proto-1"  # change when the examples or thresholds change: cached votes are redone
MIN_SIMILARITY = 0.45
MARGIN = 0.06

EXAMPLES = {
    "for": [
        "this worked for me, thank you",
        "this helped me so much",
        "I finally understand it now thanks to this video",
        "I followed your steps and it came out great",
        "best explanation I have found anywhere",
        "I made this today and it turned out perfect",
        "you explain it so clearly, now I can do it",
        "this video taught me more than my class did",
        "thanks to this I passed my exam",
        "my family loved it, the recipe was a success",
        "after watching this I was finally able to do it",
        "I learned so much from this tutorial",
    ],
    "against": [
        "this did not work for me",
        "I followed every step and it failed",
        "this is confusing and hard to follow",
        "way too fast, you skipped important steps",
        "this is outdated and no longer works",
        "mine came out bad following this",
        "this tutorial is wrong and misleading",
        "I got an error doing exactly what you did",
    ],
    "chat": [
        "first comment",
        "who is watching this in 2026",
        "love your channel",
        "can you make a video about something else",
        "what brand is your shirt",
        "lol this is so funny",
        "I am going to try this tomorrow",
        "please make more videos like this",
        "what camera do you use",
        "this looks delicious, can't wait to try it",
        "where can I buy that",
        "hello from Brazil",
    ],
}
GROUPS = tuple(EXAMPLES)


class _Examples:
    vectors: dict[str, list[Sequence[float]]] | None = None
    model: object | None = None


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def classify(texts: list[str], embedder) -> list[str]:
    """'for' / 'against' / 'none' per text. Vectors are normalised, so a dot product is the cosine."""
    if not texts or embedder is None:
        return ["none"] * len(texts)
    if _Examples.vectors is None or _Examples.model is not embedder:
        flat = [(group, sentence) for group in GROUPS for sentence in EXAMPLES[group]]
        vectors = embedder.encode([s for _, s in flat])
        grouped: dict[str, list[Sequence[float]]] = {g: [] for g in GROUPS}
        for (group, _), vector in zip(flat, vectors):
            grouped[group].append(vector)
        _Examples.vectors, _Examples.model = grouped, embedder
    examples = _Examples.vectors
    votes = []
    for vector in embedder.encode(texts):
        best = {g: max(_dot(vector, e) for e in examples[g]) for g in GROUPS}
        ranked = sorted(GROUPS, key=lambda g: -best[g])
        top, second = ranked[0], ranked[1]
        clear = best[top] >= MIN_SIMILARITY and best[top] - best[second] >= MARGIN
        votes.append(top if clear and top != "chat" else "none")
    return votes
