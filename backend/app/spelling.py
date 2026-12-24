"""Fix typos in search queries with symspellpy (free, runs locally, no API).

    fix_query("pyhton decoratrs") -> "python decorators"

Rules, so we don't "fix" what isn't broken:
  - Each word is checked on its own. A word that is in the English dictionary,
    in tech_words.txt, or a topic keyword is kept as typed.
  - Words with digits or symbols (python3, c++, node.js) are kept.
  - A query with non-English letters (é, ñ, Arabic, Chinese...) is returned
    unchanged: the dictionary is English only, and guessing would make it worse.
  - Words of 3 letters or fewer are kept: they are mostly names and
    abbreviations ("elo", "mcs", "ui") and a 1-letter change is a different word.
    The exception is two swapped letters that make one of the most common
    short words ("hwo" -> "how", "teh" -> "the"), and only when the typed
    word isn't a word itself.
  - A fix keeps the first letter: people rarely mistype it, and changing it
    turned real words into other words ("bouldering" into "mouldering").
    The exceptions are a first letter left out ("emale" -> "female") or an
    extra letter typed before it ("rhealthy" -> "healthy"), which is only
    tried when nothing else fits, so "emale" is "female", not "male".
  - Adding or removing a final "s" is never a fix: "donut" and "voicings" were
    right, the dictionary just only knew the other form.
  - A word may change by 1 letter (a swap like "pyhton" counts as 1). Words of
    LONG_WORD letters or more may change by 2, but only in the way typos
    happen: letters left out ("vollybal" -> "volleyball") or the same letters
    doubled or moved ("begginer" -> "beginner"). That keeps real words the
    dictionary doesn't know ("beatbox", "duolingo", "mangaka") as typed.
    If no close word passes, the word is kept.
  - A search made mostly of unknown words (3 or more), some with no close English word,
    is likely another language and is left as typed.
  - A real word one letter away from a keyword of the search's topic becomes
    that keyword ("bake bred" -> "bake bread": "bred" is a word, but the
    search is about cooking and "bread" is a cooking word).
  - Two words typed without a space are split when one of them is a very
    common short word ("witha" -> "with a", "inthe" -> "in the").
  - Of two fixes that are equally close, the one that only adds a left-out
    letter wins ("movment" -> "movement", not "moment").
  - A 2-letter word with no vowel after "a", "an" or "the" gets the vowel it
    lost when one word is clearly the most common fit ("a gn" -> "a gun").
The dictionary loads once, the first time it's needed (about 2 seconds).
"""

import importlib.resources
import re
from functools import lru_cache
from pathlib import Path

from symspellpy import SymSpell, Verbosity

from app.topics import load_topics

TECH_WORDS_FILE = Path(__file__).with_name("tech_words.txt")
MAX_EDIT = 1
LONG_WORD = 6  # words this long may also get a 2-letter fix
MAX_KEPT_LENGTH = 3  # shorter words are never changed, except swapped common words
COMMON_SHORT = 150  # how many of the most frequent 2-3 letter words a swap may produce


@lru_cache
def _speller() -> tuple[SymSpell, frozenset[str]]:
    speller = SymSpell(max_dictionary_edit_distance=2)
    speller.load_dictionary(str(importlib.resources.files("symspellpy") / "frequency_dictionary_en_82_765.txt"), 0, 1)
    protected = set()
    for line in TECH_WORDS_FILE.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            protected.add(line.strip().lower())
    for topic in load_topics().topics.values():
        for keyword in topic.keywords:
            protected.update(keyword.split())
    for word in protected:  # known to the speller, so neighbours can be corrected towards them
        speller.create_dictionary_entry(word, 10_000_000)
    return speller, frozenset(protected)


@lru_cache
def english_words() -> frozenset[str]:
    """Every word in the English frequency dictionary (lowercase)."""
    path = importlib.resources.files("symspellpy") / "frequency_dictionary_en_82_765.txt"
    return frozenset(line.split(" ", 1)[0] for line in path.read_text(encoding="utf-8").splitlines() if line)


@lru_cache
def _common_short() -> frozenset[str]:
    path = importlib.resources.files("symspellpy") / "frequency_dictionary_en_82_765.txt"
    words = []
    for line in path.read_text(encoding="utf-8").splitlines():
        word = line.split(" ", 1)[0]
        if 2 <= len(word) <= MAX_KEPT_LENGTH:
            words.append(word)
            if len(words) == COMMON_SHORT:
                break
    return frozenset(words)


def _fix_short(token: str, words, protected) -> str:
    """A 2-3 letter non-word whose swapped letters make exactly one very common word."""
    if len(token) < 2 or not token.isalpha() or token in words or token in protected:
        return token
    common = _common_short()
    swaps = {token[:i] + token[i + 1] + token[i] + token[i + 2:] for i in range(len(token) - 1)}
    hits = swaps & common
    return hits.pop() if len(hits) == 1 else token


def fix_query(query: str) -> str:
    """Return the query with obvious typos fixed, lowercase, single-spaced."""
    query = re.sub(r"\s+", " ", query).strip().lower()
    if not query or any(ord(ch) > 127 and ch.isalpha() for ch in query):
        return query
    speller, protected = _speller()
    words = speller.words
    tokens = query.split(" ")
    # Keep short words and words with digits or symbols (python3, c++, node.js, stand-up).
    unknown = {
        t for t in tokens if len(t) > MAX_KEPT_LENGTH and t.isalpha() and t not in protected and t not in words
    }
    fixes = {t: _split_joined(t, words) or _best_fix(speller, t) for t in unknown}
    # Mostly unknown words, some with no close English word: likely another
    # language ("aprender ingles rapido"), so leave it as typed.
    if len(unknown) >= 3 and len(unknown) * 2 > len(tokens) and any(fixes[t] == t for t in unknown):
        return query
    fixed = [fixes.get(t) or (_fix_short(t, words, protected) if len(t) <= MAX_KEPT_LENGTH else t) for t in tokens]
    fixed = " ".join(fixed).split(" ")  # a split word is two words from here on
    fixed = [
        _add_vowel(t, words) if i and fixed[i - 1] in ARTICLES and t not in protected else t
        for i, t in enumerate(fixed)
    ]
    return " ".join(_fit_topic(fixed))


ARTICLES = {"a", "an", "the"}
VOWELS = "aeiou"
SPLIT_MIN_COUNT = 200_000  # "toanimate" -> "to animate" (animate: 956k); the longer half of a split must be at least this common
VOWEL_LEAD = 2  # the vowel fix must be this many times more common than the next one


JOINERS = {"a", "an", "the", "in", "on", "of", "to", "and", "for", "with", "at", "by", "from", "how", "my"}


def _split_joined(token: str, words) -> str | None:
    """'witha' -> 'with a': a small joining word typed onto a common word."""
    for cut in range(1, len(token)):
        left, right = token[:cut], token[cut:]
        if (left in JOINERS or right in JOINERS) and all(
            part in JOINERS or (len(part) > 2 and words.get(part, 0) >= SPLIT_MIN_COUNT) for part in (left, right)
        ):
            return f"{left} {right}"
    return None


def _add_vowel(token: str, words) -> str:
    """'gn' -> 'gun' after an article, when one vowel makes a clearly more common word than any other."""
    if len(token) != 2 or not token.isalpha() or token in words or any(ch in VOWELS + "y" for ch in token):
        return token
    counts = sorted(((words.get(token[0] + v + token[1], 0), token[0] + v + token[1]) for v in VOWELS), reverse=True)
    (best, word), (second, _) = counts[0], counts[1]
    return word if best and best >= VOWEL_LEAD * second else token


def _one_edit(a: str, b: str) -> bool:
    """True when a and b differ by one added, removed or changed letter."""
    if abs(len(a) - len(b)) > 1 or a == b:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    short, long = sorted((a, b), key=len)
    return any(long[:i] + long[i + 1:] == short for i in range(len(long)))


def _fit_topic(words: list[str]) -> list[str]:
    topics = load_topics()
    topic = topics.detect(" ".join(words))
    if topic is topics.default:
        return words
    keywords = {k for k in topic.keywords if " " not in k and k.isalpha()}
    out = []
    for word in words:
        fits = word.isalpha() and len(word) > MAX_KEPT_LENGTH
        near = [k for k in keywords if k[0] == word[0] and _one_edit(word, k)] if fits else []
        out.append(near[0] if word not in keywords and len(near) == 1 else word)
    return out


def _is_subsequence(short: str, long: str) -> bool:
    letters = iter(long)
    return all(ch in letters for ch in short)


def _plural_pair(a: str, b: str) -> bool:
    return a in (b + "s", b + "es") or b in (a + "s", a + "es")


def _looks_like_typo(typed: str, fix: str, distance: int) -> bool:
    if fix[0] != typed[0]:
        return fix[1:] == typed  # only the first letter was left out
    if distance <= MAX_EDIT:
        return True
    return len(typed) >= LONG_WORD and (_is_subsequence(typed, fix) or set(typed) == set(fix))


def _best_fix(speller: SymSpell, token: str) -> str:
    """The most common dictionary word that passes the typo rules, else the word as typed."""
    max_edit = 2 if len(token) >= LONG_WORD else MAX_EDIT
    suggestions = speller.lookup(token, Verbosity.ALL, max_edit_distance=max_edit)
    # Equally close: a fix that only adds a left-out letter beats one that drops a typed letter.
    suggestions.sort(key=lambda s: (s.distance, not _is_subsequence(token, s.term)))
    for suggestion in suggestions:
        if _looks_like_typo(token, suggestion.term, suggestion.distance):
            # the best match is the same word's singular or plural: it was already right
            return token if _plural_pair(token, suggestion.term) else suggestion.term
    # Last resort: one extra key hit before the word ("rhealthy" -> "healthy").
    if len(token) > LONG_WORD and token[1:] in speller.words:
        return token[1:]
    return token
