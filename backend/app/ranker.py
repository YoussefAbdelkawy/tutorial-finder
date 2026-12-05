"""Turn scored mentions into a ranked list of videos.

    score = relevance² x trust boost x age factor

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
- age factor: halves every 3 years, but never below 0.5, so classics stay in.

Removed or private videos are dropped. Re-uploads (same title and about the
same length) are merged into one card so their recommendations add up.
"""

import math
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.levels import detect_level
from app.sources.base import Tier

HALF_LIFE_YEARS = 3.0
VIDEO_AGE_FLOOR = 0.5  # an old video keeps at least half its score
MENTION_AGE_FLOOR = 0.3  # an old recommendation still counts a little
PLAIN_LINK_WEIGHT = 0.3  # a link with no opinion either way
RELEVANCE_POWER = 2  # relevance matters more than one more recommendation
MIN_RELEVANCE = 0.35  # below this the video is about something else
RELATIVE_RELEVANCE = 0.5  # and below this share of the best match, it's a weak match next to real ones
MAX_QUOTES = 2
MAX_WARNINGS = 2
QUOTE_CHARS = 220
REUPLOAD_SECONDS = 5  # durations this close count as the same video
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


@dataclass
class VideoIn:
    video_id: str
    title: str | None = None
    duration_s: int | None = None
    published_at: datetime | None = None
    status: str = "ok"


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


def age_factor(when: datetime | None, now: datetime, floor: float) -> float:
    """1.0 for something new, halving every HALF_LIFE_YEARS, never below floor. Unknown date: 1.0."""
    if when is None:
        return 1.0
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    years = max((now - when).days, 0) / 365.25
    return max(0.5 ** (years / HALF_LIFE_YEARS), floor)


def trust_boost(trust: float) -> float:
    if trust >= 0:
        return 1 + math.log1p(trust)
    return 1 / (1 + math.log1p(-trust))


def person_key(m: MentionIn) -> tuple[str, str]:
    """Who said it. A web page has no author, so the page's site counts as one person."""
    return (m.source, (m.author or m.site).lower())


def _title_key(title: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def find_reuploads(videos: dict[str, VideoIn], mention_count: dict[str, int]) -> dict[str, str]:
    """Map each re-upload's ID to the copy we keep (the one with the most mentions)."""
    groups: dict[str, list[VideoIn]] = defaultdict(list)
    for v in videos.values():
        if _title_key(v.title) and v.duration_s:
            groups[_title_key(v.title)].append(v)
    alias: dict[str, str] = {}
    for copies in groups.values():
        copies.sort(key=lambda v: (-mention_count.get(v.video_id, 0), v.video_id))
        for keep_i, keep in enumerate(copies):
            if keep.video_id in alias:
                continue
            for other in copies[keep_i + 1:]:
                if other.video_id not in alias and abs(other.duration_s - keep.duration_s) <= REUPLOAD_SECONDS:
                    alias[other.video_id] = keep.video_id
    return alias


def _clip(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= QUOTE_CHARS:
        return text
    return text[:QUOTE_CHARS].rsplit(" ", 1)[0] + "..."


def _quote(m: MentionIn) -> dict:
    return {"text": _clip(m.text), "url": m.url, "site": m.site}


def _why(recommenders: int, sites: list[str], curated: bool, warnings: int) -> str:
    if recommenders == 0 and not warnings:
        why = "Matches your search. Nobody has recommended it yet"
    elif recommenders == 0:
        why = "No recommendations, only warnings"
    else:
        people = "person" if recommenders == 1 else "people"
        where = sites[0] if len(sites) == 1 else f"{len(sites)} sites"
        why = f"Recommended by {recommenders} {people} on {where}"
    if curated:
        why += ", including a curated list"
    if warnings:
        why += f". {warnings} warning{'s' if warnings > 1 else ''}"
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
) -> list[Ranked]:
    now = now or datetime.now(UTC)
    mentions = list(mentions)
    counts: dict[str, int] = defaultdict(int)
    for m in mentions:
        counts[m.video_id] += 1
    alias = find_reuploads(videos, counts)
    best_relevance = max((relevance.get(m.video_id, 0.0) for m in mentions), default=0.0)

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
            trust += {"for": weight, "against": -weight}.get(m.vote, weight * PLAIN_LINK_WEIGHT)

        fans = [m for m in people.values() if m.vote != "against" and Tier(m.tier).recommends]
        critics = [m for m in people.values() if m.vote == "against" and Tier(m.tier).recommends]
        site_counts: dict[str, int] = defaultdict(int)
        for m in fans:
            site_counts[m.site] += 1
        sites = sorted(site_counts, key=lambda s: (-site_counts[s], s))
        best_first = sorted(fans, key=lambda m: (m.vote != "for", m.tier, -(m.upvotes or 0)))
        quotes = [_quote(m) for m in best_first if m.text.strip()][:MAX_QUOTES]
        warnings = [_quote(m) for m in critics if m.text.strip()][:MAX_WARNINGS]
        recommenders = len(fans)  # sharing a link without comment still counts
        curated = any(m.tier == Tier.CURATED for m in fans)

        published = video.published_at if video else None
        score = rel ** RELEVANCE_POWER * trust_boost(trust) * age_factor(published, now, VIDEO_AGE_FLOOR)
        results.append(
            Ranked(
                video_id=vid,
                score=round(score, 4),
                relevance=round(rel, 4),
                trust=round(trust, 3),
                recommenders=recommenders,
                sites=sites,
                why=_why(recommenders, sites, curated, len(critics)),
                level=(levels or {}).get(vid) or detect_level(video.title if video else None, [m.text for m in ms]),
                quotes=quotes,
                warnings=warnings,
                merged_ids=group[1:],
                jump_to_s=jump_point(m for m in ms if m.vote != "against" and m.video_id == vid),
            )
        )
    results.sort(key=lambda r: (-r.score, -r.recommenders, r.video_id))
    return results
