"""Guess whether a video is for beginners, intermediate or advanced learners.

    detect_level("Python for Absolute Beginners") -> "beginner"
    detect_level("How to fix a merge conflict")   -> "unclear"

Rules on the title (counted twice, since the creator chose it) and on what people
said about the video (counted once each). The level with the most points wins,
if it has at least 2 and no other level ties it. Otherwise "unclear": most
how-to videos (fix this error, do this one thing) don't have a level, and the
filter in the app only appears for topics where levels make sense.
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
        r"\badvanced\b", r"\bdeep[- ]dive\b", r"\binternals\b", r"\bunder the hood\b", r"\bexpert\b",
        r"\bmasterclass\b", r"\bin[- ]depth\b", r"\bperformance tuning\b", r"\boptimi[sz]ation\b",
        r"\bfor experienced\b", r"\bsenior\b", r"\bassumes? (?:you know|familiarity)\b", r"\bgraduate\b",
    ],
}
MIN_POINTS = 2


def detect_level(title: str | None, mentions: Iterable[str] = ()) -> str:
    points = dict.fromkeys(LEVELS, 0)
    texts = [(title or "", 2)] + [(m or "", 1) for m in mentions]
    for text, weight in texts:
        lower = text.lower()
        for level, patterns in _CUES.items():
            if any(re.search(p, lower) for p in patterns):
                points[level] += weight
    best = max(LEVELS, key=points.get)
    top = points[best]
    if top < MIN_POINTS or sum(1 for p in points.values() if p == top) > 1:
        return "unclear"
    return best
