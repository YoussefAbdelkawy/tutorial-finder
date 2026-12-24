"""A few bullets on what's in a video, from its YouTube description (free, no AI).

So people can decide before they click:
  1. Chapters, when the creator listed them ("0:00 Intro", "2:15 Mixing the dough"):
     each becomes a bullet with its start time, so the card can link to it.
  2. Otherwise a list the creator wrote (ingredients, steps, "- topic" lines).
  3. Otherwise the first sentences of the description that say what's in it.
     Sales talk ("a luscious cream cheese frosting", "just plain delicious")
     is skipped unless the sentence also says what the video teaches, and a
     description that is a pasted transcript gives no bullets at all: none is
     better than one that tells you nothing.
Links, hashtags, self-promotion ("subscribe", "follow me", "affiliate",
"sponsored", social handles), lines about the channel or its creator rather than
the video ("new videos every week", "I'm a self-taught artist"), disclaimers, keyword lists ("No Sugar | No Oil |
Gluten-Free") and lines that just repeat the title are left out. A description with nothing useful
gives no bullets, and the card shows none.
"""

import re

MAX_BULLETS = 6
MIN_CHAPTERS = 3  # YouTube itself needs 3 timestamps before it shows chapters
BULLET_CHARS = 90
SENTENCES = 2

TIMESTAMP = re.compile(r"^[^\w\[(]*[\[(]?((?:\d{1,2}:)?\d{1,2}:\d{2})[\])]?\s*[-–—:|.)]*\s*(.+?)\s*$")
TRAILING_TIME = re.compile(r"^\W*([^\d\s].*?)\s*[-–—:|]?\s*[\[(]?((?:\d{1,2}:)?\d{1,2}:\d{2})[\])]?\s*$")
INLINE_CHAPTER = re.compile(
    r"(?<![\d:])((?:\d{1,2}:)?\d{1,2}:\d{2})(?![\d:])\s*[-–—:|.)]*\s*([^\d\s][^\n]*?)\s*(?=[-–—|•]?\s*(?:\d{1,2}:)?\d{1,2}:\d{2}(?![\d:])|$)"
)
INLINE_NAME_FIRST = re.compile(
    r"([^\d\s][^\n]*?)\s*[-–—:|(\[]*\s*((?:\d{1,2}:)?\d{1,2}:\d{2})(?![\d:])[\])]?[\s,;|•-]*"
)
LIST_ITEM = re.compile(r"^\s*(?:[-•*▪►✔✅]|\d{1,2}[.)])\s+(.+?)\s*$")
PROMO = re.compile(
    r"(https?://|www\.|@\w|#\w|subscrib|follow (me|us)|instagram|tiktok|facebook|twitter|patreon|discord|"
    r"affiliate|sponsor|discount|promo code|coupon|merch|business inquir|email me|contact|links? below|"
    r"check out my|join (my|this) channel|newsletter|support the channel|music by|camera|gear i use|"
    r"\d+(?:\.\d+)?% off|\bshop\b|udemy courses?|my courses?|welcome to|my name is|i founded|"
    r"\b(?:free )?download|\bpdf\b|enroll|sign up|limited time|on sale|watch (?:next|more|my)|playlist|"
    r"\bsocials?\b|official (?:store|site|website|page|links?)|follow\s*/|\bsub\b|[↴⬇👇]|"
    r"here you (?:can|will) (?:watch|find)|on (?:this|my|our) channel|new videos? every|"
    r"thanks? (?:you )?for watching|like and|hit the (?:like|bell))",
    re.IGNORECASE,
)
NOT_CONTENT = re.compile(
    r"(disclaimer|not (intended as |provide |a substitute for )?(professional|medical|financial|legal) advice|"
    r"copyright|all rights reserved|fair use|for (informational|educational) purposes)",
    re.IGNORECASE,
)
# A sentence that says what the video teaches or covers.
CONTENT_CUES = re.compile(
    r"\b(in this (?:video|tutorial|lesson|class|course|episode|guide)|"
    r"(?:you|we)(?:'ll| will| are going to|'re going to) (?:learn|see|make|cover|go over|look at|build|draw|discover|walk)|"
    r"(?:i|we)(?:'ll| will|'m going to| am going to) (?:show|teach|walk|explain|cover|go over|demonstrate|break down)|"
    r"(?:i|we) (?:show|teach|explain|cover|demonstrate|walk you|break down)|"
    r"learn (?:how|to|the|about)|how to|step[- ]by[- ]step|covers?|covering|including|techniques?|tips? (?:for|on)|"
    r"basics of|fundamentals|explained|walkthrough|tutorial|lesson)\b",
    re.IGNORECASE,
)
SALES_TALK = re.compile(
    r"\b(i love|you(?:'ll| will) love|my (?:favou?rite|go-to)|luscious|delicious|yummy|irresistible|amazing|"
    r"incredible|perfect|heavenly|mouth-?watering|decadent|to die for|so good|the best|ever|awesome|"
    r"beautiful|gorgeous|stunning|insanely|ultimate|must[- ]try|game[- ]changer|won'?t believe|"
    r"so (?:happy|excited)|hundreds of requests|by far the|fastest way)\b",
    re.IGNORECASE,
)
# About the channel or its creator, not about this video: "On this channel I post new recipes every week",
# "Don't forget to like and share", "I'm a self-taught artist from Ohio".
CHANNEL_BLURB = re.compile(
    r"\b(this channel|my channel|our channel|new videos?|every (?:week|monday|tuesday|wednesday|thursday|friday|"
    r"saturday|sunday)|upload(?:s|ed)? (?:every|weekly|daily)|(?:hit|ring|turn on) the (?:bell|notification)|"
    r"like,? (?:and |& )?(?:share|comment)|don'?t forget to|leave a comment|let me know in the comments|"
    r"thanks? (?:you )?(?:so much )?for watching|see you (?:next|in the next)|"
    r"i'?m an? (?:[\w-]+ ){0,3}(?:artist|developer|engineer|chef|teacher|designer|youtuber|creator|baker|student)|"
    r"about me|we are an? (?:[\w-]+ ){0,3}(?:team|company|studio|agency))\b",
    re.IGNORECASE,
)
MAX_SENTENCE_WORDS = 45  # longer "sentences" are a pasted transcript with no punctuation
TRANSCRIPT_WORDS = 250  # prose this long with no line breaks is a transcript, not a description
LEAD_IN = re.compile(
    r"^(?:hi|hey|hello)[^.!?]{0,40}[.!?,]\s*|^(?:so,?\s+)?(?:in (?:this|today's) (?:video|tutorial|lesson|class|episode),?\s+)",
    re.IGNORECASE,
)
SKIP_CHAPTERS = re.compile(
    r"^(intro(duction)?|outro|end( screen)?|ending|thanks for watching|overview|summary|recap|conclusion|"
    r"final thoughts|q ?& ?a|how it works|today'?s topic|welcome)\b",
    re.IGNORECASE,
)
MIN_ITEM_WORDS = 2  # "Pencil" or "Overview" alone says nothing about what's in the video


def _seconds(stamp: str) -> int:
    total = 0
    for part in stamp.split(":"):
        total = total * 60 + int(part)
    return total


def _short(text: str) -> str:
    text = re.sub(r"^\W*(?:\d{1,2}:)?\d{1,2}:\d{2}\W*", "", text)  # a time is shown as the bullet's link, not its text
    text = re.sub(r"\s+", " ", text).strip(" -–—:|")
    return text if len(text) <= BULLET_CHARS else text[: BULLET_CHARS - 1].rsplit(" ", 1)[0] + "…"


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


LINKY = re.compile(r"https?://|www\.|@\w|#\w")


def _is_noise(line: str, title_words: set[str]) -> bool:
    """A whole line to drop. Other promotion is dropped per sentence, so "Shop my gear! We bake a loaf..."
    keeps its second sentence."""
    if LINKY.search(line) or NOT_CONTENT.search(line) or line.count("|") >= 2:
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
    if len(chapters) < MIN_CHAPTERS:  # the name first: "Intro - 00:26", "Mixing Dough (04:15)"
        chapters = [{"text": _short(m.group(1)), "at": _seconds(m.group(2))}
                    for line in lines if (m := TRAILING_TIME.match(line)) and not PROMO.search(m.group(1))]
    if len(chapters) < MIN_CHAPTERS:  # chapters on one line, or after a label: "Timestamps: 0:26 - Intro 1:15 - ..."
        chapters = []
        for line in lines:
            line = re.sub(r"^\W*(?:time ?stamps?|chapters?|contents?|in this video)\s*:\s*", "", line, flags=re.IGNORECASE)
            if re.match(r"^\W*(?:\d{1,2}:)?\d{1,2}:\d{2}", line):  # time first: "0:26 - Intro 1:15 - Starter"
                pairs = [(m.group(1), m.group(2)) for m in INLINE_CHAPTER.finditer(line)]
            else:  # name first: "Intro 0:26 Starter 1:15", so each time belongs to the words before it
                pairs = [(m.group(2), m.group(1)) for m in INLINE_NAME_FIRST.finditer(line)]
            chapters += [{"text": _short(name), "at": _seconds(time)} for time, name in pairs if not PROMO.search(name)]
    if len(chapters) >= MIN_CHAPTERS:
        useful = [c for c in chapters if not SKIP_CHAPTERS.match(c["text"])]
        return useful[:MAX_BULLETS]

    items = [m.group(1) for line in lines if (m := LIST_ITEM.match(line)) and not PROMO.search(line)
             and len(m.group(1).split()) >= MIN_ITEM_WORDS and not m.group(1).rstrip().endswith(":")
             and not TIMESTAMP.match(m.group(1))]
    if len(items) >= 3:
        return [{"text": _short(item), "at": None} for item in items[:MAX_BULLETS]]

    # list lines, headings ("Materials:") and timestamps are not prose
    prose_lines = [line.strip() for line in lines
                   if not LIST_ITEM.match(line) and not TIMESTAMP.match(line) and not line.rstrip().endswith(":")]
    prose = " ".join(prose_lines)
    if len(prose_lines) <= 2 and len(prose.split()) > TRANSCRIPT_WORDS:
        return []  # one huge paragraph: a transcript pasted in, not a summary
    split = [s for s in re.split(r"(?<=[.!?])\s+", prose)
             if 4 <= len(s.split()) <= MAX_SENTENCE_WORDS and not PROMO.search(s) and not CHANNEL_BLURB.search(s)]
    # what it covers stays; sales talk ("luscious", "just plain delicious", "you'll love") goes,
    # unless the same sentence also says what it teaches
    sentences = [s for s in split if CONTENT_CUES.search(s) or not SALES_TALK.search(s)]
    # The bullets are "what you'll learn": when some sentences say what it teaches, those come first.
    teaches = [s for s in sentences if CONTENT_CUES.search(s)]
    sentences = teaches + [s for s in sentences if s not in teaches]
    return [{"text": _short(_tidy(s)), "at": None} for s in sentences[:SENTENCES]]


def _tidy(sentence: str) -> str:
    """'In this video, I show you how to...' -> 'I show you how to...'."""
    out = LEAD_IN.sub("", sentence.strip())
    return out[:1].upper() + out[1:] if out else sentence
