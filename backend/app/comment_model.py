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

Only "for" is used. MiniLM measures what a sentence is about, not whether it is
happy or unhappy, so on real comments the "against" group almost never won and
was wrong when it did; complaints stay with the word rules. The "against"
examples are kept because they pull complaint-like comments away from "for".
Questions and requests ("does this work on Windows?", "please make one on X")
are chat, whatever the model says.

Only comments the word rules left undecided go through the model, so the
rules' clear calls (and their tests) stay as they are.
"""

import logging
import re
import time


log = logging.getLogger(__name__)

MODEL_VERSION = "minilm-for-2"  # change when the examples or thresholds change: cached votes are redone
MIN_SIMILARITY = 0.40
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
        "does this still work in the new version?",
        "how do I fix this error I get at step 3",
        "I wish you had explained the last part",
        "thank you for uploading",
    ],
}
GROUPS = tuple(EXAMPLES)


# Questions and requests are chat even when they mention "worked" or "understand".
ASKING = re.compile(r"\?|^(?:how|why|what|can|could|does|do|is|will|would|should|where|which)\b|"
                    r"\b(?:please|pls|plz) (?:make|do|show|explain|help)|\bcan you\b|\bcould you\b", re.I)
WINDOW = 512  # comments sorted by length together (in ranking order, window by window)
CHUNK = 64  # comments per model call: small, so the time budget is checked often and really holds


class _Examples:
    matrix = None  # numpy array of example vectors
    groups: list[int] = []
    model: object | None = None


def _example_matrix(embedder):
    import numpy as np  # comes with sentence-transformers (requirements-ml.txt)

    if _Examples.matrix is None or _Examples.model is not embedder:
        flat = [(g, sentence) for g, group in enumerate(GROUPS) for sentence in EXAMPLES[group]]
        _Examples.matrix = np.asarray(embedder.encode([s for _, s in flat]), dtype=np.float32)
        _Examples.groups = [g for g, _ in flat]
        _Examples.model = embedder
    return _Examples.matrix, np.asarray(_Examples.groups)


def classify(texts: list[str], embedder) -> list[str]:
    """'for' / 'none' per text."""
    return [v or "none" for v in classify_until(texts, embedder, None)[0]]


def classify_until(texts: list[str], embedder, deadline: float | None) -> tuple[list[str | None], bool]:
    """(votes, finished). Vectors are normalised, so one matrix product gives every cosine.

    deadline (a time.monotonic() value) is checked between chunks; texts not reached get None
    and finished is False, so the caller can keep what was judged and carry on later.
    """
    if not texts or embedder is None:
        return ["none"] * len(texts), True
    import numpy as np

    examples, groups = _example_matrix(embedder)
    # Best matches first (the caller's order), but inside each WINDOW the short comments go first: a
    # chunk of similar lengths needs no padding, so more comments get judged in the same time.
    order = [i for w in range(0, len(texts), WINDOW)
             for i in sorted(range(w, min(w + WINDOW, len(texts))), key=lambda i: len(texts[i]))]
    texts_in_order = [texts[i] for i in order]
    found: dict[int, str] = {}
    finished = True
    for start in range(0, len(texts_in_order), CHUNK):
        if deadline is not None and time.monotonic() > deadline:
            finished = False
            break
        chunk = texts_in_order[start:start + CHUNK]
        sims = np.asarray(embedder.encode(chunk), dtype=np.float32) @ examples.T
        best = np.stack([sims[:, groups == g].max(axis=1) for g in range(len(GROUPS))], axis=1)
        ranks = np.argsort(-best, axis=1)
        for position, text, row, ranked in zip(order[start:start + CHUNK], chunk, best, ranks):
            top, second = ranked[0], ranked[1]
            clear = row[top] >= MIN_SIMILARITY and row[top] - row[second] >= MARGIN
            found[position] = "for" if clear and GROUPS[top] == "for" and not ASKING.search(text) else "none"
    return [found.get(i) for i in range(len(texts))], finished
