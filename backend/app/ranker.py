"""Turn scored mentions into a ranked list of videos.

    score = relevance² x trust boost x popularity x age factor

- relevance (0 to 1): how well the video matches the query (app/relevance.py).
  It multiplies everything, so a famous video about the wrong thing stays low.
  It is squared so one recommendation can't lift a loose match (0.52) over a
  close one nobody mentioned yet (0.84): 0.52² x 1.7 = 0.46 < 0.84² = 0.71.
- trust: what people said about it. Each person counts once (their strongest
  vote), weighted by the kind of source (curated 3, voted 1.5, article 1) and by
  how recent their post is. "for" adds, "against" subtracts, a plain link with
  no opinion adds a little (they still chose to share it).
  boost = 1 + ln(1 + trust) when trust is positive, 1 / (1 + ln(1 + |trust|))
  when people warn against it, so criticism pulls a video down.
- popularity: 1 + POPULARITY_WEIGHT x share², where share is the log of the
  video's views over the log of the most-viewed result's views. Squared so a
  235-view upload (x1.1) stays well below a 4M-view one (x1.8). Views say people
  watched it, not that it's good, so even the top is below one recommendation
  (x1.9). Videos without a view count get no boost.
- age factor: for topics that change fast (software, games, money) it halves
  every 3 years, never below 0.5. For the rest (cooking, guitar, math...) a
  good old video is still good, so it only fades slowly (SLOW_HALF_LIFE_YEARS,
  never below SLOW_AGE_FLOOR); otherwise it cancelled out popularity, since
  views pile up over the years.

A mention from the video's own maker is promoting, not recommending, so it
keeps the video as a candidate but adds no trust: a site with the channel's
name (howcast.com for HowcastSportsFitness), a page whose author, site name or
own social links are the channel, or a user posting under the channel's name
(app/ownership.py).

Removed or private videos are dropped. Re-uploads (same title and about the
same length, or same title and channel) are merged into one card so their
recommendations add up. So that one channel or one web page can't fill the
page, a channel or a recommending site gets at most MAX_PER_SOURCE places
before every other video has had its turn.
"""

import math
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from app.levels import GUESS_REASON, explain_level, level_boost
from app.ownership import is_own_site, is_self_promotion  # noqa: F401 - is_own_site re-exported for tests
from app.sources.base import Tier

HALF_LIFE_YEARS = 3.0
VIDEO_AGE_FLOOR = 0.5  # an old video keeps at least half its score
SLOW_HALF_LIFE_YEARS = 12.0  # topics where old videos stay good
SLOW_AGE_FLOOR = 0.8
MENTION_AGE_FLOOR = 0.3  # an old recommendation still counts a little
PLAIN_LINK_WEIGHT = 0.3  # a link with no opinion either way
RELEVANCE_POWER = 2  # relevance matters more than one more recommendation
POPULARITY_WEIGHT = 0.8  # the most-viewed result gets x1.8
POPULAR_VIEWS = 100_000  # "popular on YouTube" in the card's reason line
MIN_RELEVANCE = 0.35  # below this the video is about something else
RELATIVE_RELEVANCE = 0.5  # and below this share of the best match, it's a weak match next to real ones
MAX_QUOTES = 2
MAX_WARNINGS = 2
MAX_PROBLEMS = 3  # complaints listed on a card under "Had problems"
MORE_QUOTES = 8
BIG_PAGE = 20  # a page or list that links more items than this in one search...
BIG_PAGE_WEIGHT = 0.4  # ...vouches for each one less: one line among hundreds isn't a strong pick  # quotes past the first few, behind "more of what people said" on the card
QUOTE_CHARS = 600  # whole comments: the page cuts them to two lines and opens them on a tap
REUPLOAD_SECONDS = 5  # durations this close count as the same video
THIN_EVIDENCE = 0.6  # backed only by one bare link (a list line, no words of its own): counts for less
LIST_SOURCES = ("awesome_lists", "github_lists")  # their lines are "for" by being listed, not by saying why
MIN_AGREE = 10  # likes on the "it worked" comments worth mentioning on the card
AGREE_BOOST = 4  # a viewer's weight grows by log10(likes + 1) / AGREE_BOOST, so 10k likes count twice
MIN_VIEWER_WARNINGS = 2  # one unhappy commenter isn't a warning; two or more are shown
# A viewer comment becomes a red warning only when it says the video is wrong or doesn't work. "A bit
# confusing", "too fast" or a joke about the plot still count as problems (and show as the main complaint),
# but they are opinions, not a reason to warn people off the video.
SERIOUS_COMPLAINT = re.compile(
    r"\b(didn'?t work|did not work|doesn'?t work|not working|(?:it|this|mine|recipe|bread|dough|loaf|method) failed|"
    r"failed for me|came out (?:bad|terrible|dry|burnt|flat|wrong)|turned out (?:bad|terrible|dry|burnt|flat)|"
    r"(?:missing|skipped) (?:a )?steps?|clickbait|waste of time|wrong|incorrect|misleading|"
    # outdated said of the video, not of a career ("animation will become an outdated skill")
    r"(?:is|it'?s|now|already|bit|quite|very|so|pretty|totally|completely|kinda|super) outdated|"
    r"(?<![\w ])outdated|outdated (?:now|info|information|version|tutorial|video|method|interface|ui)\b|"
    r"(?:is|are) (?:a )?scam|don'?t (?:buy|follow|watch))", re.IGNORECASE)


def is_serious(text: str) -> bool:
    """Says the video is wrong, outdated or didn't work (not just hard to follow)."""
    return bool(SERIOUS_COMPLAINT.search(text or ""))
MAX_PER_SOURCE = 2  # places per channel and per recommending site, before the rest get a turn
VIEWER_SITE = "YouTube comments"  # app/comments.SITE: every video has its own, so it isn't one source
_VOTE_STRENGTH = {"against": 2, "for": 1, "none": 0}  # a person's strongest vote wins


@dataclass
class MentionIn:
    """One mention of one video, with its vote already decided."""

    video_id: str
    source: str
    site: str
    tier: int
    url: str
    text: str
    vote: str = "none"  # for / against / none
    author: str | None = None
    upvotes: int | None = None
    posted_at: datetime | None = None
    start_s: int | None = None  # the person linked to this second of the video
    owners: list[str] = field(default_factory=list)  # who the page says it belongs to (app/ownership.py)


@dataclass
class VideoIn:
    video_id: str
    title: str | None = None
    duration_s: int | None = None
    published_at: datetime | None = None
    status: str = "ok"
    channel: str | None = None
    view_count: int | None = None
    channel_id: str | None = None
    about: str | None = None  # the channel's handle and description, lowercase (app/channel_about.py)
    summary: list[str] = field(default_factory=list)  # "what's in it" lines from the description


@dataclass
class Ranked:
    video_id: str
    score: float
    relevance: float
    trust: float
    recommenders: int
    sites: list[str]
    why: str
    level: str = "unclear"
    quotes: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    merged_ids: list[str] = field(default_factory=list)
    jump_to_s: int | None = None  # the moment most recommenders linked to, if any
    details: dict = field(default_factory=dict)  # viewer counts and the quotes past the first few


def age_factor(when: datetime | None, now: datetime, floor: float, half_life: float = HALF_LIFE_YEARS) -> float:
    """1.0 for something new, halving every half_life years, never below floor. Unknown date: 1.0."""
    if when is None:
        return 1.0
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    years = max((now - when).days, 0) / 365.25
    return max(0.5 ** (years / half_life), floor)


def trust_boost(trust: float) -> float:
    if trust >= 0:
        return 1 + math.log1p(trust)
    return 1 / (1 + math.log1p(-trust))


def popularity(views: int | None, most_views: int) -> float:
    """1 to 1 + POPULARITY_WEIGHT, on a log scale against the most-viewed result."""
    if not views or most_views <= 1:
        return 1.0
    share = math.log10(1 + views) / math.log10(1 + most_views)
    return 1 + POPULARITY_WEIGHT * share**2


def _is_page(m: MentionIn) -> bool:
    """A web page has no author; when saved, the site's name is stored in its place."""
    return not m.author or m.author.lower() == m.site.lower()


def person_key(m: MentionIn) -> tuple[str, str]:
    """Who said it. A web page has no author, so the page's site counts as one person."""
    return (m.source, (m.author or m.site).lower())


def _title_key(title: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def _is_book(item_id: str) -> bool:
    return item_id.startswith("book:")


def _is_course(video_id: str) -> bool:
    return video_id.startswith("course:")


def _course_site(video_id: str) -> str:
    return video_id.split(":", 1)[1].split("/", 1)[0] if _is_course(video_id) else ""


def find_reuploads(videos: dict[str, VideoIn], mention_count: dict[str, int]) -> dict[str, str]:
    """Map each re-upload's ID to the copy we keep (the one with the most mentions)."""
    groups: dict[str, list[VideoIn]] = defaultdict(list)
    for v in videos.values():
        if _title_key(v.title) and (v.duration_s or v.channel or _is_book(v.video_id) or _is_course(v.video_id)):
            groups[_title_key(v.title)].append(v)
    alias: dict[str, str] = {}
    for copies in groups.values():
        copies.sort(key=lambda v: (-mention_count.get(v.video_id, 0), v.video_id))
        for keep_i, keep in enumerate(copies):
            if keep.video_id in alias:
                continue
            for other in copies[keep_i + 1:]:
                same_length = bool(keep.duration_s and other.duration_s) and abs(other.duration_s - keep.duration_s) <= REUPLOAD_SECONDS
                same_channel = bool(keep.channel) and (other.channel or "").lower() == keep.channel.lower()
                # Two shop pages for one book (paperback and Kindle) are one result.
                same_book = _is_book(keep.video_id) and _is_book(other.video_id)
                # One course under two addresses on the same site (udemy.com/course/blendercourse and /ultimateblendercourse).
                same_course = _is_course(keep.video_id) and _course_site(keep.video_id) == _course_site(other.video_id)
                if other.video_id not in alias and (same_length or same_channel or same_book or same_course):
                    alias[other.video_id] = keep.video_id
    return alias


def _clip(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= QUOTE_CHARS:
        return text
    return text[:QUOTE_CHARS].rsplit(" ", 1)[0] + "..."


def _quote(m: MentionIn) -> dict:
    return {"text": _clip(m.text), "url": m.url, "site": m.site, "author": m.author}


def _short_count(n: int) -> str:
    return f"{n / 1_000_000:.1f}M" if n >= 1_000_000 else f"{n / 1000:.1f}k" if n >= 10_000 else f"{n:,}"


def _why(people: int, pages: int, sites: list[str], curated: bool, warnings: int, popular: bool = False,
         viewers: int = 0, read: int | None = None, problems: int = 0, agree: int = 0) -> str:
    """people: named posters (Reddit, Stack Exchange...); pages: web pages, which have no author;
    viewers: commenters on the video who say it worked or helped, out of the top `read` comments;
    problems: commenters who say it didn't work for them;
    agree: likes on the "it worked" comments, the other viewers who said the same with a click."""
    why = _why_community(people, pages, sites, curated, warnings, popular)
    if not viewers and not (read and problems):
        return why
    if read:  # say how big the sample was: 8 of 100, not "8 viewers" as if that were everyone
        said = f"{viewers} of the top {read} comments say it worked or helped"
        if problems:
            said += f", {problems} had problems"
        if agree >= MIN_AGREE:
            said += f". {_short_count(agree)} people liked those comments"
    else:
        said = f"{viewers} viewer{'s' if viewers > 1 else ''} say{'s' if viewers == 1 else ''} it worked or helped"
    if why.startswith("Matches your search"):
        return said[0].upper() + said[1:]
    if why.startswith("No recommendations"):
        return said[0].upper() + said[1:] + (f". {warnings} {'person warns' if warnings == 1 else 'people warn'} against it"
                                             if warnings else "")
    return f"{why}. {said[0].upper() + said[1:]}"


def _why_community(people: int, pages: int, sites: list[str], curated: bool, warnings: int, popular: bool) -> str:
    where = sites[0] if len(sites) == 1 else f"{len(sites)} sites"
    if people == 0 and pages == 0 and not warnings and popular:
        why = "Matches your search and is popular on YouTube. Nobody has recommended it yet"
    elif people == 0 and pages == 0 and not warnings:
        why = "Matches your search. Nobody has recommended it yet"
    elif people == 0 and pages == 0:
        why = "No recommendations, only warnings"
    elif people == 0:
        why = f"Recommended on {pages} web page{'s' if pages > 1 else ''} ({where})"
    else:
        who = f"{people} {'person' if people == 1 else 'people'}"
        if pages:
            who += f" and {pages} web page{'s' if pages > 1 else ''}"
        why = f"Recommended by {who} on {where}"
    if curated:
        why += ", including a curated list"
    if warnings:
        why += f". {warnings} {'person warns' if warnings == 1 else 'people warn'} against it"
    return why


def jump_point(fans: Iterable[MentionIn]) -> int | None:
    """The start time most recommenders linked to (earliest on a tie). None if nobody linked a time."""
    counts: dict[int, int] = defaultdict(int)
    for m in fans:
        if m.start_s:
            counts[m.start_s] += 1
    if not counts:
        return None
    return min(counts, key=lambda s: (-counts[s], s))


def rank(
    relevance: dict[str, float],
    mentions: Iterable[MentionIn],
    videos: dict[str, VideoIn],
    now: datetime | None = None,
    levels: dict[str, str] | None = None,  # levels decided elsewhere (Claude mode) win over the rules
    changes_fast: bool = True,  # False for topics where old videos stay good (cooking, music...)
    comments_read: dict[str, int] | None = None,  # how many YouTube comments were read per video
    asked: str | None = None,  # the level the search asks for (levels.asked_level), if any
    guessed_levels: dict[str, str] | None = None,  # the model's guess where nothing states a level (levels.guess_levels)
) -> list[Ranked]:
    now = now or datetime.now(UTC)
    # The video's own maker linking it is promotion: a candidate, not a recommendation.
    mentions = [
        replace(m, tier=Tier.SEARCH) if (v := videos.get(m.video_id)) and m.tier != Tier.SEARCH
        and is_self_promotion(m.site, m.author, m.owners, v.channel, v.channel_id, v.about) else m
        for m in mentions
    ]
    counts: dict[str, int] = defaultdict(int)
    for m in mentions:
        counts[m.video_id] += 1
    alias = find_reuploads(videos, counts)
    best_relevance = max((relevance.get(m.video_id, 0.0) for m in mentions), default=0.0)
    most_views = max((v.view_count or 0 for v in videos.values()), default=0)

    per_page: dict[str, int] = defaultdict(int)  # how many items each page or list links in this search
    for m in mentions:
        if _is_page(m):
            per_page[m.site] += 1

    by_video: dict[str, list[MentionIn]] = defaultdict(list)
    for m in mentions:
        by_video[alias.get(m.video_id, m.video_id)].append(m)

    results = []
    for vid, ms in by_video.items():
        video = videos.get(vid)
        if video is not None and video.status != "ok":
            continue
        group = [vid] + [a for a, keep in alias.items() if keep == vid]
        rel = max(relevance.get(g, 0.0) for g in group)
        if rel < max(MIN_RELEVANCE, RELATIVE_RELEVANCE * best_relevance):
            continue

        # one vote per person: keep their strongest, then their best-weighted post
        people: dict[tuple[str, str], MentionIn] = {}
        for m in ms:
            key = person_key(m)
            old = people.get(key)
            if old is None or (_VOTE_STRENGTH[m.vote], Tier(m.tier).weight) > (
                _VOTE_STRENGTH[old.vote], Tier(old.tier).weight
            ):
                people[key] = m

        trust = 0.0
        for m in people.values():
            weight = Tier(m.tier).weight * age_factor(m.posted_at, now, MENTION_AGE_FLOOR)
            if _is_page(m) and per_page[m.site] > BIG_PAGE:
                weight *= BIG_PAGE_WEIGHT
            if m.tier == Tier.VIEWER and m.upvotes:  # others who liked "this worked for me" said it too
                weight *= 1 + min(1.0, math.log10(m.upvotes + 1) / AGREE_BOOST)
            trust += {"for": weight, "against": -weight}.get(m.vote, weight * PLAIN_LINK_WEIGHT)

        fans = [m for m in people.values() if m.vote != "against" and Tier(m.tier).recommends]
        critics = [m for m in people.values() if m.vote == "against" and Tier(m.tier).recommends]
        viewer_critics = [m for m in critics if m.tier == Tier.VIEWER]
        serious = [m for m in viewer_critics if is_serious(m.text)]
        # one unhappy viewer isn't a warning, and neither is "a bit confusing"...
        critics = [m for m in critics if m.tier != Tier.VIEWER] + (serious if len(serious) >= MIN_VIEWER_WARNINGS else [])
        site_counts: dict[str, int] = defaultdict(int)
        for m in fans:
            site_counts[m.site] += 1
        sites = sorted(site_counts, key=lambda s: (-site_counts[s], s))
        best_first = sorted(fans, key=lambda m: (m.vote != "for", m.tier, -(m.upvotes or 0)))
        quotes = [_quote(m) for m in best_first if m.text.strip()][:MAX_QUOTES]
        warnings = [_quote(m) for m in critics if m.text.strip()][:MAX_WARNINGS]
        shown = {q["url"] for q in quotes + warnings}
        # ...but every complaint is still listed with the rest of what people said, so nothing is hidden
        more = [_quote(m) | {"tone": "against" if m.vote == "against" else "for"}
                for m in sorted(critics + viewer_critics, key=lambda m: m.tier) + best_first
                if m.text.strip() and _quote(m)["url"] not in shown]
        more = list({q["url"]: q for q in more}.values())[:MORE_QUOTES]
        # Every complaint, one unhappy viewer included, so a card can show both sides next to each other.
        problems = list({q["url"]: q for q in (_quote(m) for m in sorted(
            critics + viewer_critics, key=lambda m: (m.tier != Tier.VIEWER, -(m.upvotes or 0))) if m.text.strip())
        }.values())[:MAX_PROBLEMS]
        viewers_for = sum(1 for m in fans if m.tier == Tier.VIEWER and m.vote == "for")
        agree = sum(m.upvotes or 0 for m in fans if m.tier == Tier.VIEWER and m.vote == "for")
        read = sum((comments_read or {}).get(g, 0) for g in group) or None
        recommenders = len(fans)  # sharing a link without comment still counts
        curated = any(m.tier == Tier.CURATED for m in fans)

        published = video.published_at if video else None
        views = video.view_count if video else None
        # One bare list line ("Learn Python" on a list of thousands) says less than a video many viewers
        # say helped; without this, a title that repeats the search words beat them on relevance alone.
        thin = len(people) == 1 and all(
            (m.vote == "none" or m.source in LIST_SOURCES) and m.tier != Tier.VIEWER and Tier(m.tier).recommends
            for m in people.values())
        # A search match's text is the creator's own description, not someone who used it: it counts
        # once, as the description, and only when there is no description already.
        said = [m.text for m in ms if Tier(m.tier).recommends]
        about = (video.summary if video and video.summary else
                 [m.text for m in ms if not Tier(m.tier).recommends][:1])
        level, level_reason = explain_level(video.title if video else None, said, about)
        if (levels or {}).get(vid):  # Claude mode's judgement
            level, level_reason = levels[vid], "Judged by Claude from the title and description"
        level_basis = "stated" if level != "unclear" else None
        if level == "unclear" and (guessed_levels or {}).get(vid):
            level, level_basis, level_reason = guessed_levels[vid], "guessed", GUESS_REASON
        score = (rel ** RELEVANCE_POWER * trust_boost(trust) * popularity(views, most_views)
                 * level_boost(asked, level)
                 * (THIN_EVIDENCE if thin else 1.0)
                 * (age_factor(published, now, VIDEO_AGE_FLOOR) if changes_fast
                    else age_factor(published, now, SLOW_AGE_FLOOR, SLOW_HALF_LIFE_YEARS)))
        results.append(
            Ranked(
                video_id=vid,
                score=round(score, 4),
                relevance=round(rel, 4),
                trust=round(trust, 3),
                recommenders=recommenders,
                sites=sites,
                why=_why(sum(1 for m in fans if not _is_page(m) and m.tier != Tier.VIEWER),
                         sum(1 for m in fans if _is_page(m) and m.tier != Tier.VIEWER),
                         [s for s in sites if s != VIEWER_SITE], curated,
                         sum(1 for m in critics if m.tier != Tier.VIEWER),  # viewers' complaints: "had problems"
                         popular=(views or 0) >= POPULAR_VIEWS, viewers=viewers_for, read=read,
                         problems=len(viewer_critics), agree=agree),
                level=level,
                quotes=quotes,
                warnings=warnings,
                merged_ids=group[1:],
                jump_to_s=jump_point(m for m in ms if m.vote != "against" and m.video_id == vid),
                details={"viewers": {"for": viewers_for, "against": len(viewer_critics), "read": read,
                                     "likes": agree},
                         "level_basis": level_basis,
                         "level": level,
                         "level_reason": level_reason,
                         "problems": problems,
                         "more_quotes": more},
            )
        )
    results.sort(key=lambda r: (-r.score, -r.recommenders, r.video_id))
    return spread_out(results, {vid: v.channel for vid, v in videos.items()})


def spread_out(results: list[Ranked], channels: dict[str, str | None]) -> list[Ranked]:
    """Keep the order, but move a channel's or a site's 3rd video (and later ones) after everyone else's."""
    seen: dict[str, int] = defaultdict(int)
    first, later = [], []
    for r in results:
        keys = [f"channel:{channels[r.video_id].lower()}"] if channels.get(r.video_id) else []
        keys += [f"site:{r.sites[0]}"] if len(r.sites) == 1 and r.sites[0] != VIEWER_SITE else []  # one page, not a crowd
        if any(seen[k] >= MAX_PER_SOURCE for k in keys):
            later.append(r)
            continue
        for k in keys:
            seen[k] += 1
        first.append(r)
    return first + later
