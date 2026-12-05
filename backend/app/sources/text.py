"""Small text helpers shared by sources."""

import html
import re


def html_to_text(markup: str | None) -> str:
    """Strip HTML tags, decode entities like &amp; and collapse whitespace."""
    if not markup:
        return ""
    text = re.sub(r"<[^>]+>", " ", markup)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()
