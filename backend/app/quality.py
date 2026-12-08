"""Trust signals that don't come from recommendations: who made the video, and how it's sold.

Health, money and safety searches ("how to lower blood pressure", "file taxes",
"first aid for burns") are where a wrong video can hurt someone. For those, a
video from a known authority (Mayo Clinic, NHS, Red Cross, IRS...) gets its
relevance raised by AUTHORITY_BOOST, and clickbait promises ("instantly",
"miracle", "supplements doctors won't tell you") are lowered by HYPE_PENALTY.

A search for an overview ("machine learning explained", "ai for beginners",
"what is an index fund") lowers university lectures and advanced videos by
LEVEL_PENALTY: curated lists are full of semester-long courses, which are
great, but not what someone asking for an explainer wants first.

A money search that doesn't mention a business ("how to file taxes for the
first time") lowers business videos ("file taxes for your LLC") by
AUDIENCE_PENALTY: the advice is different and can be wrong for a person.

A video about a video game ("Gta 6 - How to meditate") is lowered by
GAME_PENALTY when the search isn't about games.

A "how to" search lowers product listings by NO_TEACHING_PENALTY: titles with
no sign of teaching (no how, tutorial, guide, tips, step...) that name a
product ("Kester 44 Flux-Cored Solder Wire"). Recipe and plain titles like
"Softest Homemade White Bread" are left alone.

A title naming an old version of something another result names a newer
version of ("Minecraft 1.12" next to "Minecraft 1.21", "Blender 2.79" next to
"Blender 4.2") is lowered by OLD_VERSION_PENALTY, unless the search names a
version. Old means a lower major version, MINOR_GAP or more minor versions
behind (Python 3.8 next to 3.12 is still fine), or a year YEAR_GAP or more back.

A title its creator marked as outdated ("Blender Donut Tutorial (Old)",
"deprecated", "no longer works") is lowered by OUTDATED_PENALTY, unless the
search asks for old versions.

On every search, a title that sells something (review, unboxing, discount
code, "% off") is lowered by PROMO_PENALTY, unless the search asked for it
("best camera review").
"""

import re
from collections.abc import Mapping

from app.levels import detect_level

AUTHORITY_BOOST = 1.25
HYPE_PENALTY = 0.7
PROMO_PENALTY = 0.75
GAME_PENALTY = 0.5
OUTDATED_PENALTY = 0.5
OUTDATED_TITLE = re.compile(r"(\(old\)|\[old\]|\b(outdated|deprecated|obsolete|no longer works|old version|legacy version)\b)")
AUDIENCE_PENALTY = 0.6
OLD_VERSION_PENALTY = 0.6
MINOR_GAP = 5
YEAR_GAP = 3
VERSION = re.compile(r"\b([a-z][a-z+#]{2,})\s+v?(\d+(?:\.\d+)+|20\d\d)\b")
NO_TEACHING_PENALTY = 0.8
PRODUCT_TITLE = re.compile(
    r"\b(wire|kit|kits|set|pack|bundle|refill|station|machine|gadget|accessor(y|ies)|charger|cable|case|"
    r"model|edition|unboxing|\d+ ?(mm|cm|g|kg|oz|lb|w|ml|l|pcs|pc|inch|in))\b"
)
HOW_TO_QUERY = re.compile(r"\b(how (to|do i|do you|can i)|ways to|steps to)\b")
TEACHING_TITLE = re.compile(
    r"\b(how|tutorials?|guide|learn(ing)?|lessons?|tips|tricks|basics|beginners?|steps?|ways?|easy|explained|"
    r"introduction|intro|course|technique|drills?|diy|made simple|masterclass|class|workshop|for dummies|"
    r"walkthrough|demo|fix|fixing|make|making|build|building)\b"
)
BUSINESS_TITLE = re.compile(r"\b(business(es)?|llc|s[ -]?corp|c[ -]?corp|corporation|self[- ]employed|freelancers?|startup)\b")
LEVEL_PENALTY = 0.55  # curated lists trust these courses a lot, so a light touch wasn't enough

SENSITIVE_WORDS = frozenset(
    "health medical medicine doctor symptom symptoms pain ache injury blood pressure heart stroke diabetes cholesterol "
    "cancer anxiety depression mental therapy sleep insomnia diet fasting weight vaccine vaccines cpr aid burn burns "
    "wound choking pregnancy baby infant fever allergy asthma migraine headache medication dose "
    "tax taxes irs invest investing investment stock stocks index fund funds etf budget budgeting debt loan loans "
    "mortgage credit retirement pension 401k ira insurance savings bank crypto bitcoin money salary "
    "legal law lawyer contract visa immigration".split()
)
# Channel names (lowercase, matched as whole words) of public health bodies, hospitals,
# governments and long-standing educators.
AUTHORITY_CHANNELS = (
    "mayo clinic", "cleveland clinic", "nhs", "cdc", "world health organization", "american heart association",
    "red cross", "st john ambulance", "johns hopkins", "harvard", "stanford medicine", "osmosis", "nucleus medical media",
    "khan academy", "crash course", "crashcourse", "ted-ed", "resuscitation council", "british heart foundation",
    "irsvideos", "irs", "hmrc", "investopedia", "consumer financial protection bureau", "federal reserve",
    "the plain bagel", "ben felix", "two cents", "nerdwallet", "the money guy show",
)
HYPE_PATTERN = re.compile(
    r"\b(instant(ly)?|miracle|cure[sd]?|secret|tricks?|hacks?|doctors? (don'?t|won'?t|hate)|supplements?|"
    r"in (1|one|24) (day|hour|night)s?|overnight|they don'?t want you)\b"
)
PROMO_PATTERN = re.compile(
    r"\b(review|reviews|unboxing|sponsored|discount|coupon|promo|giveaway|buy now|on sale|deal|deals|"
    r"best courses|course review|\d+% off)\b"
)
OVERVIEW_QUERY = re.compile(
    r"\b(explained|explain|for (absolute |complete )?beginners?|beginners?|what is|what are|how does|how do .{1,20} work|"
    r"intro|introduction|basics|simply|eli5|like i'?m 5|101|for dummies|overview)\b"
)
UNIVERSITIES = r"(stanford|mit|cmu|carnegie mellon|harvard|berkeley|caltech|oxford|cambridge|princeton|yale|nyu|uoft|ucla|eth|epfl)"
LECTURE_TITLE = re.compile(
    r"\b(lecture|lec ?\d+|cs ?\d{3}[a-z]?|\d+\.\d{3,}|semester|graduate|phd|seminar|guest lecture|"
    r"(fall|spring|winter|summer|autumn) \d{4}|" + UNIVERSITIES + r")\b"
)
# Curated lists made only of university courses: a video found there is a lecture, whatever its title says.
LECTURE_LISTS = ("cs-video-courses", "university-courses", "ocw.mit.edu")
LECTURE_CHANNEL = re.compile(r"\b(" + UNIVERSITIES + r"|opencourseware|university|college)\b")
GAME_TITLE = re.compile(
    r"\b(gta( ?\d| v| online)?|grand theft auto|minecraft|fortnite|roblox|valorant|elden ring|skyrim|zelda|pokemon|"
    r"the sims|call of duty|league of legends|genshin|gameplay|walkthrough|let'?s play|speedrun|playthrough|"
    r"ps[45]|xbox|nintendo|\w*battlegrounds|tsbg|jujutsu shenanigans|blox fruits?|pubg|apex legends|overwatch|"
    r"counter.?strike|cs ?go|dota|clash of clans|brawl stars|among us|terraria|stardew|tekken|street fighter|"
    r"mortal kombat|smash bros|super smash)\b"
)
GAME_QUERY_WORDS = frozenset(
    "game games gaming gamer gameplay video gta minecraft fortnite roblox valorant elden skyrim zelda pokemon sims "
    "playstation ps4 ps5 xbox nintendo switch steam speedrun battlegrounds tsbg pubg overwatch dota tekken".split()
)
_AUTHORITY_PATTERN = re.compile(r"\b(" + "|".join(re.escape(name) for name in AUTHORITY_CHANNELS) + r")\b")


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


MONEY_WORDS = frozenset(
    "tax taxes irs invest investing investment stock stocks index fund funds etf budget budgeting debt loan loans "
    "mortgage credit retirement pension 401k ira insurance savings bank crypto bitcoin money salary".split()
)
HEALTH_HINT = "Mayo Clinic OR NHS OR Cleveland Clinic OR Red Cross"
MONEY_HINT = "IRS OR Investopedia OR Khan Academy"


def authority_hint(query: str) -> str | None:
    """Words to add to a second video search so trusted channels are among the candidates."""
    words = _words(query)
    if not words & SENSITIVE_WORDS:
        return None
    return MONEY_HINT if words & MONEY_WORDS else HEALTH_HINT


def is_sensitive(query: str) -> bool:
    return bool(_words(query) & SENSITIVE_WORDS)


def is_authority(channel: str | None) -> bool:
    return bool(channel) and bool(_AUTHORITY_PATTERN.search(channel.lower()))


def from_lecture_list(urls: list[str]) -> bool:
    """True when every page that mentions the video is a university course list."""
    return bool(urls) and all(any(name in url.lower() for name in LECTURE_LISTS) for url in urls)


def _version(text: str) -> dict[str, tuple[int, ...]]:
    return {name: tuple(int(n) for n in number.split(".")) for name, number in VERSION.findall(text)}


def _is_old(version: tuple[int, ...], newest: tuple[int, ...]) -> bool:
    if len(version) == 1 or len(newest) == 1:  # years
        return len(version) == len(newest) == 1 and newest[0] - version[0] >= YEAR_GAP
    if version[0] != newest[0]:
        return version[0] < newest[0]
    return newest[1] - version[1] >= MINOR_GAP


def old_versions(titles: Mapping[str, str]) -> set[str]:
    """Ids whose title names an old version of a thing another title names a newer version of."""
    versions = {vid: _version(title) for vid, title in titles.items()}
    newest: dict[str, tuple[int, ...]] = {}
    for found in versions.values():
        for name, version in found.items():
            if name not in newest or (len(version) == len(newest[name]) and version > newest[name]):
                newest[name] = version
    return {vid for vid, found in versions.items() if any(_is_old(v, newest[name]) for name, v in found.items())}


def apply_quality(
    query: str,
    relevance: Mapping[str, float],
    meta: Mapping[str, tuple[str | None, str | None]],
    lecture_ids: set[str] = frozenset(),  # videos only course lists mention (see from_lecture_list)
) -> dict[str, float]:
    """relevance adjusted for who made each video and whether its title sells something."""
    sensitive = is_sensitive(query)
    query_lower = query.lower()
    overview = bool(OVERVIEW_QUERY.search(query_lower))
    about_games = bool(_words(query) & GAME_QUERY_WORDS)
    how_to = bool(HOW_TO_QUERY.search(query_lower))
    personal_money = bool(_words(query) & MONEY_WORDS) and not BUSINESS_TITLE.search(query_lower)
    asked_version = bool(re.search(r"\d", query_lower))
    old = set() if asked_version else old_versions({v: (meta.get(v, (None, None))[0] or "").lower() for v in relevance})
    out = {}
    for vid, score in relevance.items():
        if vid in old:
            score *= OLD_VERSION_PENALTY
        title, channel = meta.get(vid, (None, None))
        title = (title or "").lower()
        if sensitive and is_authority(channel):
            score = min(1.0, score * AUTHORITY_BOOST)
        elif sensitive and HYPE_PATTERN.search(title):
            score *= HYPE_PENALTY
        lecture = (vid in lecture_ids or LECTURE_TITLE.search(title)
                   or LECTURE_CHANNEL.search((channel or "").lower()))
        if overview and not is_authority(channel) and (lecture or detect_level(title) == "advanced"):
            score *= LEVEL_PENALTY
        if how_to and PRODUCT_TITLE.search(title) and not TEACHING_TITLE.search(title):
            score *= NO_TEACHING_PENALTY
        if personal_money and BUSINESS_TITLE.search(title):
            score *= AUDIENCE_PENALTY
        if not about_games and GAME_TITLE.search(title):
            score *= GAME_PENALTY
        if OUTDATED_TITLE.search(title) and not re.search(r"\b(old|older|legacy|classic)\b", query_lower):
            score *= OUTDATED_PENALTY
        promo = PROMO_PATTERN.search(title)
        if promo and promo.group(0) not in query_lower:
            score *= PROMO_PENALTY
        out[vid] = score
    return out
