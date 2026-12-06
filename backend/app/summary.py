"""A few bullets on what's in a video, from its YouTube description (free, no AI).

So people can decide before they click:
  1. Chapters, when the creator listed them ("0:00 Intro", "2:15 Mixing the dough"):
     each becomes a bullet with its start time, so the card can link to it.
  2. Otherwise a list the creator wrote (ingredients, steps, "- topic" lines).
  3. Otherwise the first sentences of the description.
Links, hashtags, self-promotion ("subscribe", "follow me", "affiliate",
"sponsored", social handles), disclaimers, keyword lists ("No Sugar | No Oil |
Gluten-Free") and lines that just repeat the title are left out. A description with nothing useful
gives no bullets, and the card shows none.
"""

import re

MAX_BULLETS = 6
MIN_CHAPTERS = 3  # YouTube itself needs 3 timestamps before it shows chapters
BULLET_CHARS = 90
SENTENCES = 2

TIMESTAMP = re.compile(r"^\s*[\[(]?((?:\d{1,2}:)?\d{1,2}:\d{2})[\])]?\s*[-–—:|.)]*\s*(.+?)\s*$")
LIST_ITEM = re.compile(r"^\s*(?:[-•*▪►✔✅]|\d{1,2}[.)])\s+(.+?)\s*$")
PROMO = re.compile(
    r"(https?://|www\.|@\w|#\w|subscrib|follow (me|us)|instagram|tiktok|facebook|twitter|patreon|discord|"
    r"affiliate|sponsor|discount|promo code|coupon|merch|business inquir|email me|contact|links? below|"
    r"check out my|join (my|this) channel|newsletter|support the channel|music by|camera|gear i use)",
    re.IGNORECASE,
)
NOT_CONTENT = re.compile(
    r"(disclaimer|not (intended as |provide |a substitute for )?(professional|medical|financial|legal) advice|"
    r"copyright|all rights reserved|fair use|for (informational|educational) purposes)",
    re.IGNORECASE,
)
SKIP_CHAPTERS = re.compile(r"^(intro(duction)?|outro|end( screen)?|ending|thanks for watching)\b", re.IGNORECASE)


def _seconds(stamp: str) -> int:
    total = 0
    for part in stamp.split(":"):
        total = total * 60 + int(part)
    return total


def _short(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip(" -–—:|")
    return text if len(text) <= BULLET_CHARS else text[: BULLET_CHARS - 1].rsplit(" ", 1)[0] + "…"


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _is_noise(line: str, title_words: set[str]) -> bool:
    if PROMO.search(line) or NOT_CONTENT.search(line) or line.count("|") >= 2:
        return True
    words = _words(line)
    return bool(title_words) and len(words) >= 3 and len(words & title_words) >= 0.7 * len(words)  # the title again


def summarize(description: str | None, title: str | None = None) -> list[dict]:
    """[{"text": ..., "at": seconds or None}, ...], at most MAX_BULLETS."""
    if not description:
        return []
    title_words = _words(title or "")
    lines = [line for line in description.splitlines() if line.strip() and not _is_noise(line, title_words)]

    chapters = []
    for line in lines:
        match = TIMESTAMP.match(line)
        if match and not PROMO.search(match.group(2)):
            chapters.append({"text": _short(match.group(2)), "at": _seconds(match.group(1))})
    if len(chapters) >= MIN_CHAPTERS:
        useful = [c for c in chapters if not SKIP_CHAPTERS.match(c["text"])]
        return useful[:MAX_BULLETS]

    items = [m.group(1) for line in lines if (m := LIST_ITEM.match(line)) and not PROMO.search(line)]
    if len(items) >= 3:
        return [{"text": _short(item), "at": None} for item in items[:MAX_BULLETS]]

    prose = " ".join(line.strip() for line in lines if not PROMO.search(line))
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", prose) if len(s.split()) >= 4]
    return [{"text": _short(s), "at": None} for s in sentences[:SENTENCES]]
