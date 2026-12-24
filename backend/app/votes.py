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

Optional second look (app/sentiment_model.py, only when its files are downloaded):
a "for" from praise words that also has a sarcasm cue ("oh sure", "great, another", "thanks for
nothing") becomes "none", or "against" when the model also reads the sentence as strongly negative.
Tone alone never changes a vote: on real praise ("life saver, I was stuck for hours") the model
reads the trouble, not the praise. Nothing here turns an "against" into a "for".
"""

import re
from dataclasses import dataclass
from functools import cache

RULES_VERSION = "rules-v2"  # bumped with every change to rules or thresholds: saved votes carry it
SENTIMENT_VERSION = "rules-v2+sst2-v1"
NEGATIVE_AT = 0.9  # P(negative) from the sentiment model at or above this counts as "strongly negative"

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
    r"\b(?:not|never|hardly|far from) (?:exactly |quite |really |a |an |the |that |very |so |most |more )*(?:great|good|best|helpful|useful|clear|well explained)\b",
    r"\b(?:wouldn't|would not) call (?:this|it|that) (?:clear|helpful|useful|great|good)\b",
]
_SARCASM = [
    r"\boh,? sure\b", r"\byeah,? (?:right|sure)\b", r"\bthanks for nothing\b", r"\bjust what i needed\b",
    r"\b(?:great|awesome|wow|brilliant|perfect|nice)[,.!]? (?:another|just|job (?:skipping|missing|leaving))\b",
    r"\bgreat job (?:skipping|missing|leaving)\b", r"\bif you (?:enjoy|like|love) (?:being|wasting|watching)\b",
    r"\bonly had to google\b", r"\bit crashed\b.{0,40}\b(?:great|awesome|brilliant)\b",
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


@cache
def default_scorer():
    """The downloaded sentiment model, or None (checked once; never downloads)."""
    from app.config import get_settings
    from app.sentiment_model import load_scorer
    return load_scorer(get_settings().model_cache_dir)


def classify_vote(text: str | None, source: str | None = None, scorer=None) -> Vote:
    """Rules first; then, for a praise-only "for", the sentiment scorer (if any) can soften it."""
    vote = _rules(text, source)
    if vote.vote != "for" or not vote.reason.startswith("praise:"):
        return vote
    cue = _first(_SARCASM, (text or "").lower().replace("’", "'"))
    if not cue:  # tone alone is not enough: on real praise ("life saver, I was stuck for hours") the model reads the trouble
        return vote
    scorer = scorer or default_scorer()
    if scorer is not None and scorer([text])[0] >= NEGATIVE_AT:
        return Vote("against", f"sounds sarcastic: {cue}", model=SENTIMENT_VERSION)
    return Vote("none", f"sounds sarcastic: {cue}", model=SENTIMENT_VERSION if scorer else RULES_VERSION)


def _rules(text: str | None, source: str | None) -> Vote:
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
