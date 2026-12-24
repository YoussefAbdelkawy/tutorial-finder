"""Small text helpers shared by sources."""

import html
import re


def strip_scripts(markup: str) -> str:
    """Remove <script>, <style>, <noscript> and <template> blocks.

    They aren't text people wrote: page data like {"@context": ...} showed up as
    quotes, and video links inside page data were counted as recommendations.
    """
    return re.sub(r"<(script|style|noscript|template)\b[^>]*>.*?</\1\s*>", " ", markup, flags=re.S | re.I)


def trim_partial_tags(chunk: str) -> str:
    """Cut a half tag off both ends of a slice of HTML.

    A slice taken around a link can start inside a tag ('svg" data-src="...">'),
    which showed up in quotes as attribute soup.
    """
    first_close, first_open = chunk.find(">"), chunk.find("<")
    if first_close != -1 and (first_open == -1 or first_close < first_open):
        chunk = chunk[first_close + 1:]
    last_open, last_close = chunk.rfind("<"), chunk.rfind(">")
    if last_open > last_close:
        chunk = chunk[:last_open]
    return chunk


def html_to_text(markup: str | None) -> str:
    """Strip HTML tags, decode entities like &amp; and collapse whitespace."""
    if not markup:
        return ""
    text = re.sub(r"<[^>]+>", " ", strip_scripts(markup))
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


# Words that say nothing about the subject, so they don't make a line match.
STOPWORDS = {
    "a", "an", "and", "the", "for", "of", "to", "in", "on", "with", "how", "what", "why", "is", "are", "do",
    "i", "my", "me", "you", "your", "it", "from", "best", "good", "learn", "learning", "tutorial", "tutorials",
    "course", "courses", "video", "videos", "guide", "beginner", "beginners", "intro", "introduction", "basics",
    "basic", "advanced", "intermediate", "full", "complete", "free", "easy", "start", "started", "getting",
    "make", "making", "explained", "explain", "understand", "use", "using", "write", "writing", "can", "way",
    "be", "become", "becoming",
}


def query_words(query: str) -> set[str]:
    """The words in a query that name its subject, e.g. "learn Python for beginners" -> {"python"}."""
    return {w for w in re.findall(r"[a-z0-9+#.]+", query.lower()) if len(w) > 1 and w not in STOPWORDS}


# "how to build a rag app" is about RAG: building and apps are what every programming search says.
BUILD_WORDS = frozenset("build building built create creating develop developing app apps application applications "
                        "project projects own first simple scratch".split())


def core_words(query: str) -> set[str]:
    """The query's subject without the words of building something: "how to build a rag app" -> {"rag"}.

    Matching lines of a resource list on "build" or "app" brings every "Build a Flashlight App" on the list.
    When nothing else is left ("build an app"), the words stay.
    """
    words = query_words(query)
    return (words - BUILD_WORDS) or words


def has_word(text: str, words: set[str]) -> bool:
    """True if any of the words appears in text as a whole word ("rus" does not match "Rust")."""
    lower = text.lower()
    return any(re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", lower) for w in words)
