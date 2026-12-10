"""Decide whether a result is for beginners, intermediate or advanced learners.

    detect_level("Python for Absolute Beginners") -> "beginner"
    detect_level("How to fix a merge conflict")   -> "unclear"

How a level is decided, strongest evidence first:

1. Stated: what the creator and the people who used it say.
   - the title (2 points: the creator chose it),
   - the description's summary lines (1 point),
   - each page or comment that mentions it (1 point), including viewers who
     say their own level ("as a complete beginner this was perfect",
     "too basic if you already play", "way over my head").
   The level with the most points wins if it has at least 2 and no other
   level ties it.
2. Guessed: when nothing states a level, the local model compares the title
   and summary with short descriptions of each level (guess_levels). It only
   answers when one level is clearly closer than the others, and the card
   says the level is a guess (level_basis "guessed").
   Few titles say "intermediate". Words that usually mean "you know the
   basics, now get better" (common mistakes, tips, techniques, exercises,
   patterns, "improve your ...") count as intermediate, but only in the
   title and only when no level is stated: "advanced techniques" stays
   advanced, "10 beginner mistakes" stays beginner.
3. Otherwise "unclear": a one-off how-to ("fix this error") has no level.

A search can ask for a level ("advanced python decorators", "guitar for
beginners"): asked_level() reads it, and the ranker moves results of that
level up and the opposite level down (level_boost).
"""

import re
from collections.abc import Iterable

LEVELS = ("beginner", "intermediate", "advanced")

_CUES = {
    "beginner": [
        r"\bfor (?:absolute |complete |total )?beginners?\b", r"\bbeginners?'?s?\b", r"\bnewbies?\b", r"\bnoobs?\b",
        r"\bintro(?:duction)?\b", r"\bgetting started\b", r"\bget started\b", r"\bbasics?\b", r"\b101\b",
        r"\bfrom scratch\b", r"\bzero to\b", r"\bfirst steps?\b", r"\bfundamentals\b", r"\bcrash course\b",
        r"\bno experience\b", r"\bnever (?:coded|programmed|played)\b", r"\bfor dummies\b", r"\beasy\b",
        r"\blearn .{1,30} in (?:\d+|one|an?) (?:minutes?|hours?|days?)\b", r"\bexplained simply\b", r"\beli5\b",
    ],
    "intermediate": [
        r"\bintermediate\b", r"\bbeyond the basics\b", r"\bnext level\b", r"\blevel up\b", r"\btips and tricks\b",
        r"\bbest practices\b", r"\breal[- ]world\b", r"\bbuild (?:a|an|your own) .{1,30} project\b",
        r"\bafter (?:the|learning the) basics\b", r"\bpart 2\b",
    ],
    "advanced": [
        # "Advance Python" yes, "advance your career" no. Not "masterclass" (a brand and a sales word: MasterClass
        # courses start from zero) or "in depth" (thorough, not hard: "we go in depth on a classic cut").
        r"\badvanced\b", r"\badvance\b(?!\s+(?:your|my|his|her|their|our|the|in|to|a|an)\b)", r"\bdeep[- ]dive\b",
        r"\binternals\b", r"\bunder the hood\b", r"\bexpert\b", r"\bperformance tuning\b", r"\boptimi[sz]ation\b",
        r"\bfor experienced\b", r"\bsenior\b", r"\bassumes? (?:you know|familiarity)\b", r"\bgraduate\b",
    ],
}
MIN_POINTS = 2

# Weaker intermediate words, used only when the title states no level (rule 1 in the module notes).
_IMPROVE_CUES = [
    r"\bcommon mistakes\b", r"\bmistakes (?:to avoid|everyone makes|you'?re making)\b", r"\b(?:\d+ )?(?:pro )?tips\b",
    r"\btechniques?\b", r"\bexercises?\b", r"\bdrills?\b", r"\bpractice routine\b", r"\bdesign patterns?\b",
    r"\bpatterns\b", r"\bimprove your\b", r"\bget better at\b", r"\btake your .{1,20} to the next\b",
    r"\bproject[- ]based\b", r"\bclean code\b", r"\brefactor(?:ing)?\b", r"\bpart [2-9]\b",
]

# Viewers saying their own level in a comment: "as a complete beginner", "too basic for me".
_VIEWER_CUES = {
    "beginner": [r"\bas an? (?:complete |total |absolute |)beginner\b", r"\bi'?m (?:a |an )?(?:complete |total |)beginner\b",
                 r"\bnever (?:\w+ )?(?:before|in my life)\b", r"\bmy (?:very )?first (?:time|attempt|try)\b"],
    "intermediate": [r"\btoo basic\b", r"\balready know the basics\b", r"\bas an intermediate\b",
                     r"\bnext step after\b"],
    "advanced": [r"\bover my head\b", r"\btoo advanced\b", r"\bnot for beginners\b", r"\bas a (?:professional|pro|senior)\b"],
}
# What a search asks for: "guitar for beginners", "advanced python". Narrower than the title cues:
# "learn python in 1 hour" or "easy pancakes" don't ask for a level.
_ASKED = {
    "beginner": [r"\bfor (?:absolute |complete |total )?beginners?\b", r"\bbeginners?\b", r"\bbasics\b",
                 r"\b101\b", r"\bgetting started\b", r"\bfrom scratch\b", r"\bfor dummies\b", r"\bnewbies?\b"],
    "intermediate": [r"\bintermediate\b", r"\bbeyond the basics\b", r"\bnext level\b"],
    "advanced": [r"\badvanced\b", r"\bdeep[- ]dive\b", r"\bexpert\b", r"\bin[- ]depth\b", r"\binternals\b",
                 r"\bmasterclass\b"],
}
ASKED_BOOST = 1.2  # a result at the level the search asked for
OPPOSITE_PENALTY = 0.7  # beginner when advanced was asked, or the other way round
NEXT_DOOR_PENALTY = 0.9  # intermediate when beginner or advanced was asked, and the other way round


def asked_level(query: str | None) -> str | None:
    """The level a search asks for, or None. Two levels at once ("beginner to advanced") ask for none."""
    lower = (query or "").lower()
    found = [level for level, patterns in _ASKED.items() if any(re.search(p, lower) for p in patterns)]
    return found[0] if len(found) == 1 else None


def level_boost(asked: str | None, level: str) -> float:
    if not asked or level not in LEVELS:
        return 1.0
    if level == asked:
        return ASKED_BOOST
    if {asked, level} == {"beginner", "advanced"}:
        return OPPOSITE_PENALTY
    return NEXT_DOOR_PENALTY


# Short descriptions of each level for the model's guess (guess_levels).
LEVEL_EXAMPLES = {
    "beginner": ["a complete beginner's first lesson, the basics from zero",
                 "easy introduction for people who have never done it before",
                 "getting started step by step, no experience needed"],
    "intermediate": ["tips and techniques to improve once you know the basics",
                     "the next step: common mistakes and how to get better",
                     "practice a real project to level up your skills"],
    "advanced": ["advanced in-depth techniques for experienced people",
                 "an expert deep dive into the details and internals",
                 "master difficult professional-level concepts and optimisation"],
}
GUESS_REASON = "A guess by the local model from the title and description: nothing states a level"
GUESS_MIN_SIMILARITY = 0.33
GUESS_MARGIN = 0.06


def mixed_title(title: str | None) -> bool:
    """A title that names two levels ("SQL Advanced Topics For Beginners") stays unclear: no guess either."""
    lower = (title or "").lower().replace("’", "'")
    return sum(1 for level in LEVELS if any(re.search(p, lower) for p in _CUES[level])) > 1


def guess_levels(texts: dict[str, str], embedder) -> dict[str, str]:
    """id -> level the model is fairly sure of, from each result's title and summary. Unsure ones are left out."""
    if embedder is None or not texts:
        return {}
    import numpy as np  # comes with sentence-transformers (requirements-ml.txt)

    flat = [(level, sentence) for level in LEVELS for sentence in LEVEL_EXAMPLES[level]]
    ids = list(texts)
    vectors = embedder.encode([s for _, s in flat] + [texts[i] for i in ids])
    vectors = np.asarray(vectors, dtype=np.float32)
    sims = vectors[len(flat):] @ vectors[:len(flat)].T  # normalised vectors: dot product = cosine
    groups = np.asarray([LEVELS.index(level) for level, _ in flat])
    out = {}
    for item_id, row in zip(ids, sims):
        best = {level: float(row[groups == n].max()) for n, level in enumerate(LEVELS)}
        ranked = sorted(LEVELS, key=lambda lv: -best[lv])
        if best[ranked[0]] >= GUESS_MIN_SIMILARITY and best[ranked[0]] - best[ranked[1]] >= GUESS_MARGIN:
            out[item_id] = ranked[0]
    return out


def detect_level(title: str | None, mentions: Iterable[str] = (), summary: Iterable[str] = ()) -> str:
    """The stated level (rule 1 in the module notes), else "unclear"."""
    return explain_level(title, mentions, summary)[0]


def _first_cue(text: str, patterns: list[str]) -> str | None:
    for p in patterns:
        if found := re.search(p, text):
            return found.group(0)
    return None


def explain_level(title: str | None, mentions: Iterable[str] = (), summary: Iterable[str] = ()) -> tuple[str, str | None]:
    """(level, why) - why names the words that decided it, e.g. 'The title says "for beginners"'."""
    points = dict.fromkeys(LEVELS, 0)
    said: dict[str, list[tuple[str, str]]] = {lv: [] for lv in LEVELS}  # level -> [(where, words)]
    about = " ".join(s for s in summary if s)
    texts = [(title or "", 2, "title")] + ([(about, 1, "description")] if about else []) + [
        (m or "", 1, "people") for m in mentions]
    for text, weight, where in texts:
        lower = text.lower().replace("’", "'")
        cues = _CUES if weight > 1 else {lv: _CUES[lv] + _VIEWER_CUES[lv] for lv in LEVELS}
        for level, patterns in cues.items():  # each text counts once per level
            if (words := _first_cue(lower, patterns)) is not None:
                points[level] += weight
                said[level].append((where, words))
    best = max(LEVELS, key=points.get)
    top = points[best]
    if top < MIN_POINTS or sum(1 for p in points.values() if p == top) > 1:
        lower = (title or "").lower().replace("’", "'")
        if not any(points.values()) and (words := _first_cue(lower, _IMPROVE_CUES)) is not None:
            return "intermediate", f'The title says "{words}", which is about getting better once you know the basics'
        return "unclear", None
    return best, _why(said[best])


def _why(said: list[tuple[str, str]]) -> str:
    parts = []
    for where, words in said:
        if where == "title":
            parts.append(f'The title says "{words}"')
        elif where == "description":
            parts.append(f'the description says "{words}"')
    people = [words for where, words in said if where == "people"]
    if people:
        parts.append(f'{len(people)} pages or comments say "{people[0]}"' if len(people) > 1
                     else f'one page or comment says "{people[0]}"')
    text = ", and ".join(parts)
    return text[:1].upper() + text[1:]
