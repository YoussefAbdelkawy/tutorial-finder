"""Keep "build an app" searches on building, not on the app's subject.

"how to make chess app" is about programming, but the relevance model mostly
hears "chess", so "How to play chess" videos scored close to coding ones.
When a query asks to build software (a verb like make/build/code plus a thing
like app/game/website/bot), a video whose title and channel show no sign of
programming keeps only BUILD_MISMATCH of its relevance. It stays in the list
when nothing better exists; it just stops outranking real build tutorials.
"""

import re
from collections.abc import Mapping
from functools import cache

from app.topics import TECH_WORDS_FILE

BUILD_MISMATCH = 0.6
BUILD_VERBS = frozenset(
    "make making build building create creating code coding develop developing program programming write "
    "writing clone cloning design designing".split()
)
BUILD_THINGS = frozenset(
    "app apps application website site webapp bot chatbot engine api extension plugin addon "
    "software backend frontend dashboard game games clone saas server cli".split()
)
# A title or channel name with one of these words is about writing software.
CODING_SIGNS = frozenset(
    "code coding coder coders programming programmer developer developers dev devs ai algorithm fullstack "
    "framework sdk ide script app apps application website webapp bot chatbot api extension plugin software "
    "backend frontend saas cli".split()
)
# "game", "engine" or "site" alone isn't enough ("How to win every chess game"), but with a build
# verb it is ("I made a chess game").
BUILT = BUILD_VERBS | frozenset("made built created coded wrote developed programmed".split())


@cache
def _tech_words() -> frozenset[str]:
    lines = TECH_WORDS_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(w.strip().lower() for w in lines if w.strip() and not w.startswith("#"))


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9+#]+", text.lower()))


def wants_to_build(query: str) -> bool:
    words = _words(query)
    return bool(words & BUILD_VERBS) and bool(words & BUILD_THINGS)


def looks_like_coding(title: str | None, channel: str | None = None) -> bool:
    words = _words(f"{title or ''} {channel or ''}")
    return bool(words & (CODING_SIGNS | _tech_words())) or bool(words & BUILT and words & BUILD_THINGS)


def apply_build_intent(
    query: str, relevance: Mapping[str, float], titles: Mapping[str, tuple[str | None, str | None]]
) -> dict[str, float]:
    """relevance with non-coding videos lowered when the query asks to build software."""
    if not wants_to_build(query):
        return dict(relevance)
    return {
        vid: score if looks_like_coding(*titles.get(vid, (None, None))) else score * BUILD_MISMATCH
        for vid, score in relevance.items()
    }
