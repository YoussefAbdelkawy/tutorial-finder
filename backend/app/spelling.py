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
  - A word may change by 1 letter at most (a swap like "pyhton" counts as 1).
    Allowing 2 turned real words the dictionary doesn't know into other words
    ("isekai" became "sakai"). If no close word exists, the word is kept.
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
MAX_KEPT_LENGTH = 3  # shorter words are never changed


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


def fix_query(query: str) -> str:
    """Return the query with obvious typos fixed, lowercase, single-spaced."""
    query = re.sub(r"\s+", " ", query).strip().lower()
    if not query or any(ord(ch) > 127 and ch.isalpha() for ch in query):
        return query
    speller, protected = _speller()
    words = speller.words
    out = []
    for token in query.split(" "):
        # Keep short words and words with digits or symbols (python3, c++, node.js, stand-up).
        if len(token) <= MAX_KEPT_LENGTH or not token.isalpha() or token in protected or token in words:
            out.append(token)
            continue
        suggestions = speller.lookup(token, Verbosity.TOP, max_edit_distance=MAX_EDIT)
        out.append(suggestions[0].term if suggestions else token)
    return " ".join(out)
