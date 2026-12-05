"""Does a mention recommend the video, warn against it, or neither?

    classify_vote("This talk finally made git click for me", source="hackernews")
      -> Vote(vote="for", reason="praise: finally made ... click")

Rules, not a model: they're free, instant, explainable (the reason is shown
to users as a quote), and easy to fix when one is wrong.
  - Listed in a curated list (awesome lists)            -> for (being listed is the recommendation)
  - Self-promotion ("my video", "I made", "my channel") -> none (the author can't vouch for themselves)
  - Warnings ("outdated", "doesn't work in v3", "avoid") -> against (warnings outweigh praise)
  - Praise ("great", "highly recommend", "helped me")   -> for
  - Negated praise ("not great", "wouldn't recommend")  -> against
  - Nothing either way                                  -> none
"""

import re
from dataclasses import dataclass

RULES_VERSION = "rules-v1"

_SELF_PROMO = [
    r"\bmy (?:own )?(?:video|channel|course|tutorial|playlist|series)\b",
    r"\bi (?:made|created|recorded|uploaded|published|put together|just released)\b",
    r"\bsubscribe to (?:me|my)\b",
    r"\bshameless (?:self[- ])?plug\b",
]
_NEGATED_PRAISE = [
    r"\b(?:not|isn't|wasn't|never) (?:that |very |really |so )?(?:great|good|helpful|useful|clear|recommended)\b",
    r"\b(?:wouldn't|would not|don't|do not|can't|cannot|can not) recommend\b",
    r"\bdidn't help\b",
]
_AGAINST = [
    r"\boutdated\b", r"\bout[- ]of[- ]date\b", r"\bdeprecated\b", r"\bobsolete\b",
    r"\b(?:doesn't|does not|don't|no longer|won't) works?\b", r"\bdoesn't work (?:in|on|with) v?\d",
    r"\bbroken\b", r"\bavoid\b", r"\bstay away\b", r"\bskip (?:this|it|that)\b",
    r"\bwaste of (?:time|money)\b", r"\bmisleading\b", r"\bclickbait\b", r"\bterrible\b", r"\bawful\b",
    r"\bbad (?:advice|practice|practices|habits)\b", r"\bfull of (?:errors|mistakes)\b",
    r"\b(?:is|was|are|were) wrong\b", r"\bdon't watch\b", r"\bold version\b",
]
_FOR = [
    r"\bhighly recommend", r"\b(?:i )?recommend(?:ed|s)?\b", r"\bmust[- ]watch\b", r"\bhelped me\b",
    r"\b(?:the )?best (?:video|tutorial|course|explanation|intro|introduction|resource|series|one)\b",
    r"\bgreat\b", r"\bexcellent\b", r"\bamazing\b", r"\bfantastic\b", r"\bawesome\b", r"\bbrilliant\b",
    r"\bsuperb\b", r"\bgold\b", r"\bgem\b", r"\blife ?saver\b", r"\bfinally (?:understood|got it|made .{0,30}click)\b",
    r"\bclicked for me\b", r"\b(?:really )?clear\b", r"\bwell explained\b", r"\bexplains? (?:it )?(?:well|perfectly)\b",
    r"\b(?:start|starting) (?:with|here)\b", r"\bcheck (?:out|this)\b", r"\bwatch this\b", r"\bgo-to\b",
    r"\bhelpful\b", r"\buseful\b", r"\bloved?\b", r"\bfavou?rite\b", r"\bsaved me\b", r"\bgood\b",
]


@dataclass(frozen=True)
class Vote:
    vote: str  # for / against / none
    reason: str  # which rule fired, with the words that triggered it
    self_promo: bool = False
    model: str = RULES_VERSION


def _first(patterns: list[str], text: str) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(0)
    return None


def classify_vote(text: str | None, source: str | None = None) -> Vote:
    if source == "awesome_lists":
        return Vote("for", "listed in a curated list")
    text = (text or "").lower().replace("’", "'")
    if not text.strip():
        return Vote("none", "no text")

    promo = _first(_SELF_PROMO, text)
    if promo:
        return Vote("none", f"self-promotion: {promo}", self_promo=True)

    negated = _first(_NEGATED_PRAISE, text)
    if negated:
        return Vote("against", f"negative: {negated}")
    warning = _first(_AGAINST, text)
    if warning:
        return Vote("against", f"warning: {warning}")
    praise = _first(_FOR, text)
    if praise:
        return Vote("for", f"praise: {praise}")
    return Vote("none", "no opinion found")
