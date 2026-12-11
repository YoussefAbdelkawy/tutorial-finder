"""From a typed query to ranked, saved results: the whole search in one call.

    page = await find_videos(session, "pyhton decorators", client=client, settings=settings)

Steps:
  1. Fix typos. If the same query was ranked recently, return those saved results
     (no API calls, well under a second).
  2. Otherwise collect mentions from every source (app/pipeline/search.py).
     Mentions can be of videos, playlists, books, courses, articles or repos
     (app/resources.py); they're all ranked together on one list.
  3. Fetch titles, lengths and dates from YouTube (skipped without a key or
     when the quota runs out; the results still come back, just plainer).
  4. Decide each mention's vote, score each video's relevance to the query,
     and rank (app/ranker.py).
  5. Save the scores and results, so the next identical search is instant.
"""

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import claude_mode
from app.config import Settings
from app.intent import apply_build_intent
from app.repo_language import wrong_language_repos
from app.levels import asked_level, guess_levels, mixed_title
from app.models import Mention, MentionScore, Search, SearchMention, SearchResult, Video
from app.pipeline.search import normalise, run_search
from app.book_info import add_book_info, apply_info as apply_book_info, verdict
from app.channel_about import channel_about
from app.comments import viewer_mentions
from app.quality import apply_quality, from_lecture_list
from app.ranker import MIN_RELEVANCE, MentionIn, VideoIn, rank
from app.relevance import Embedder, get_embedder, keyword_relevance, score_videos, sense_scores, video_text
from app.sources.base import RawMention, Source
from app.sources.resourcesearch import subject_of
from app.sources.text import core_words, query_words
from app.transcripts import find_moments
from app.votes import classify_vote
from app.resources import is_resource_id, kind_of, resource_url
from app.youtube_links import is_playlist, watch_url
from app.topics import load_topics
from app.youtube_meta import decode_text, fetch_metadata, is_watchable

log = logging.getLogger(__name__)

MAX_RESULTS = 40
MIN_PER_KIND = 3  # each of books, courses, articles and repos keeps this many places, when found
PER_KIND = {"book": 6, "course": 8, "article": 5}  # books and courses are what people miss most: a few more places


def top_with_every_kind(ranked: list, limit: int = MAX_RESULTS, per_kind: int = MIN_PER_KIND) -> list:
    """The best `limit` results, but a type that was found never disappears behind the cap.

    Videos are the most plentiful, so 30 places could all go to videos and articles and the
    Courses tab would say 0 though courses were found. Each other type keeps its best
    `per_kind` (or fewer, if fewer were found); the lowest-ranked videos make room. Order is kept.
    """
    if len(ranked) <= limit:
        return list(ranked)
    kind = lambda r: kind_of(r.video_id)  # noqa: E731
    reserved = []
    for k in ("book", "course", "article", "repo"):
        reserved += [r for r in ranked if kind(r) == k][:max(per_kind, PER_KIND.get(k, 0))]
    keep = {id(r) for r in reserved}
    for r in ranked:  # then the rest, best first, until the list is full
        if len(keep) >= limit:
            break
        keep.add(id(r))
    return [r for r in ranked if id(r) in keep]

SENSE_VIDEOS = 8  # the best videos whose titles show which sense of the query is meant
SENSE_MIN = 0.35  # a book or course less like those videos than this is about another sense of the word
SENSE_ONE_WORD = 0.5  # a one-word subject ("claude") names many things: its books and courses must be clearly on topic


CORE_WEIGHT = 0.9  # a resource on the subject itself ("RAG Techniques" for "how to build a rag app") counts nearly as much
CORE_KINDS = frozenset({"book", "course", "repo", "article"})


def add_core_relevance(query: str, relevance: dict[str, float], titles: dict[str, str | None], texts: dict[str, str],
                       embedder) -> dict[str, float]:
    """Score books, courses, repos and articles on the bare subject too, and keep the higher score.

    "Knowledge Graphs for RAG" or a Coursera RAG course score low against "how to build a rag app"
    because they don't say "build" or "app", yet they are exactly what someone building one reads.
    Videos keep their full-query score: they are many, and the build words pick the right ones.
    """
    core = core_words(query)
    if core == query_words(query):
        return relevance
    ids = [i for i in relevance if kind_of(i) in CORE_KINDS and i in texts]
    if not ids:
        return relevance
    subject = " ".join(w for w in re.findall(r"[a-z0-9+#.]+", query.lower()) if w in core)
    scores = score_videos(subject, [titles.get(i) for i in ids], [texts[i] for i in ids], embedder)
    out = dict(relevance)
    for i, s in zip(ids, scores):
        out[i] = max(out[i], CORE_WEIGHT * s)
    return out


def drop_other_senses(relevance: dict[str, float], videos: dict[str, Video], texts: dict[str, str],
                      embedder: Embedder | None | bool, query: str = "") -> dict[str, float]:
    """Books and courses about another sense of the query's words get relevance 0.

    "how to use claude": the videos are about Claude the AI, a library search also finds "Who was Claude
    Monet?". The book names the word, so it scored as relevant; next to the videos' titles it is not.
    Seen live, against Claude AI videos: Monet books 0.31 to 0.41, Claude books 0.41 to 0.60, Claude
    courses 0.66 to 0.76; against watercolor videos, watercolor books 0.44 to 0.79. Scores alone overlap,
    so when the subject is one word, which is where a library search finds other senses, the bar is higher.
    """
    good = [i for i in relevance if kind_of(i) == "video" and videos.get(i) is not None and videos[i].title
            and relevance[i] >= MIN_RELEVANCE]
    top = sorted(good, key=lambda i: -relevance[i])[:SENSE_VIDEOS]
    checked = [i for i in relevance if kind_of(i) in ("book", "course") and relevance[i] > 0 and i in texts]
    try:
        scores = sense_scores([videos[i].title for i in top], [texts[i] for i in checked], embedder)
    except Exception as error:  # noqa: BLE001 - without the check the list is the same as before
        log.warning("sense check skipped: %r", error)
        return relevance
    if scores is None:
        return relevance
    one_word = len(subject_of(query).split()) == 1 or len(core_words(query)) == 1  # "build a rag app" is about "rag"
    bar = SENSE_ONE_WORD if one_word else SENSE_MIN
    out = dict(relevance)
    for i, score in zip(checked, scores):
        title = videos[i].title if videos.get(i) is not None else None
        keep = score >= bar
        log.info("sense %.2f %s %s", score, "keep" if keep else "drop", (title or i)[:80])
        if not keep:
            out[i] = 0.0
    return out


COMMENT_CANDIDATES = 20  # read the comments of this many best matches (1 YouTube quota unit each)
TRANSCRIPT_CANDIDATES = 5  # look inside the captions of this many best matches (fetched in parallel)


@dataclass
class ResultsPage:
    search_id: int
    query: str
    query_fixed: str
    topic: str | None
    cached: bool
    results: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)  # which sources ran or were skipped, and why
    timings: dict[str, float] = field(default_factory=dict)  # seconds per step, to see what's slow
    final: bool = True  # False: first results from the quick sources; the full list follows
    asked_level: str | None = None  # the level the search asked for ("advanced python"), ranked first

    def to_dict(self) -> dict:
        return asdict(self)


def _aware(when: datetime | None) -> datetime | None:
    if when is not None and when.tzinfo is None:  # SQLite drops the timezone
        return when.replace(tzinfo=UTC)
    return when


def is_saved(session: Session, query: str, settings: Settings) -> bool:
    """True if this query was searched recently, so asking again costs nothing."""
    return _recent_search(session, normalise(query.strip()), timedelta(seconds=settings.cache_ttl_seconds)) is not None


def _recent_search(session: Session, query_fixed: str, max_age: timedelta) -> Search | None:
    """The newest finished search for this query that has saved results and isn't too old."""
    newest = session.scalars(
        select(Search)
        .where(Search.query_fixed == query_fixed, Search.status == "done")
        .order_by(Search.created_at.desc(), Search.id.desc())
        .limit(5)
    )
    cutoff = datetime.now(UTC) - max_age
    for search in newest:
        created = _aware(search.created_at)
        if created is not None and created < cutoff:
            return None
        if _had_failures(search):
            continue  # a source was down that time: search again so it gets another chance
        if session.scalar(select(SearchResult.rank).where(SearchResult.search_id == search.id).limit(1)) is not None:
            return search
    return None


def _had_failures(search: Search) -> bool:
    """True if a mention source errored or timed out (not just switched off for lack of a key).

    YouTube details failing doesn't count: searching again finds the same mentions,
    and a broken or rate-limited key would otherwise stop every search from being
    reused. Run the warm-up with --fresh once YouTube works to fill in the titles.
    """
    for entry in search.sources_used or []:
        if not isinstance(entry, dict) or entry.get("name") == "youtube":
            continue
        reason = entry.get("skipped")
        if reason and not reason.startswith(("not configured", "no YouTube key")):
            return True
    return False


def _changes_fast(topic_name: str | None) -> bool:
    topics = load_topics()
    return (topics.topics.get(topic_name or "") or topics.default).changes_fast


def _card(row: SearchResult, video: Video | None) -> dict:
    """One result as the frontend needs it."""
    published = _aware(video.published_at) if video else None
    start = f"?t={row.jump_to_s}" if row.jump_to_s and kind_of(row.video_id) == "video" else ""  # youtu.be/ID?t=90
    url = resource_url(row.video_id) if is_resource_id(row.video_id) else watch_url(row.video_id) + start
    details = row.details or {}
    # This search's level (guesses live only here), else one an earlier search found stated (saved below).
    found = details.get("level") if details.get("level") != "unclear" else None
    level = found or (video.level if video else None) or "unclear"
    level_basis = details.get("level_basis") if found else ("stated" if level != "unclear" else None)
    return {
        "rank": row.rank,
        "video_id": row.video_id,
        "kind": kind_of(row.video_id),  # video / playlist / book / course / article / repo
        "url": url,
        "is_playlist": is_playlist(row.video_id),
        "title": decode_text(video.title) if video else None,  # rows saved before titles were decoded
        "channel": decode_text(video.channel) if video else None,
        "thumbnail_url": video.thumbnail_url if video else None,
        "duration_s": video.duration_s if video else None,
        "view_count": video.view_count if video else None,
        "like_count": video.like_count if video else None,
        "comment_count": video.comment_count if video else None,
        "item_count": video.item_count if video else None,
        "published_at": published.isoformat() if published else None,
        "has_captions": video.has_captions if video else None,
        "summary": (video.summary or []) if video else [],
        "level": level,
        "score": row.score,
        "relevance": row.relevance,
        "trust": row.trust,
        "recommenders": row.recommenders,
        "sites": row.sites,
        "why": row.why,
        "quotes": row.quotes,
        "warnings": row.warnings,
        "jump_to_s": row.jump_to_s,
        "level_reason": details.get("level_reason") if found else None,  # 'The title says "for beginners"': why it has this level
        "level_basis": level_basis,  # "stated" (title, description, people) or "guessed"
        "viewers": (row.details or {}).get("viewers"),  # {"for", "against", "read"}: the comment sample behind "why"
        "problems": details.get("problems", []),  # what the people who had problems said, both sides shown
        "more_quotes": (row.details or {}).get("more_quotes", []),  # each with "tone": for / against
        "info": video.info if video else None,  # books: authors, year, pages, rating, ratings, verdict
    }


def load_results(session: Session, search: Search, country: str | None = None) -> list[dict]:
    rows = list(session.scalars(
        select(SearchResult).where(SearchResult.search_id == search.id).order_by(SearchResult.rank)
    ))
    videos = {v.video_id: v for v in session.scalars(select(Video).where(Video.video_id.in_([r.video_id for r in rows])))}
    cards = []
    for row in rows:
        video = videos.get(row.video_id)
        if video is not None and video.title and not is_watchable(video, country):
            continue  # blocked in the viewer's country
        cards.append(_card(row, video))
    return cards


async def find_videos(
    session: Session,
    query: str,
    *,
    client: httpx.AsyncClient,
    settings: Settings,
    sources: list[Source] | None = None,
    embedder: Embedder | None | bool = True,
    country: str | None = None,
    use_cache: bool = True,
    claude_client=None,
    transcript_fetcher=None,
    on_preview: Callable[[ResultsPage], Awaitable[None]] | None = None,
) -> ResultsPage:
    """on_preview, if given, gets a first ranking of what the quick sources found while
    web and video search are still running (not saved, no comments or captions)."""
    query_fixed = normalise(query)
    if use_cache:
        cached = _recent_search(session, query_fixed, timedelta(seconds=settings.cache_ttl_seconds))
        if cached is not None:
            return ResultsPage(cached.id, query, query_fixed, cached.topic, True,
                               load_results(session, cached, country), cached.sources_used or [],
                               asked_level=asked_level(query_fixed))

    timings: dict[str, float] = {}
    clock = time.perf_counter()

    def lap(step: str) -> None:
        nonlocal clock
        now = time.perf_counter()
        timings[step] = round(now - clock, 2)
        clock = now

    async def timed(step: str, work: Awaitable):
        """Run one of the parallel parts, noting how long it took (shown in the search's timings log)."""
        started = time.perf_counter()
        try:
            return await work
        finally:
            timings[step] = round(time.perf_counter() - started, 2)

    preview: asyncio.Future | None = None

    def early(raw: list[RawMention]) -> None:
        nonlocal preview
        preview = asyncio.ensure_future(_send_preview(
            on_preview, session, client, settings, query, query_fixed, raw, embedder, country))

    outcome = await run_search(session, query, client=client, settings=settings, sources=sources,
                               on_early=early if on_preview is not None else None)
    lap("sources")
    early_comments = None
    if preview is not None:
        # Usually long done; its YouTube details are now saved, so the next step reuses them.
        early_comments = await preview
    search = session.get(Search, outcome.search_id)
    mentions = list(session.scalars(
        select(Mention).join(SearchMention, SearchMention.mention_id == Mention.id)
        .where(SearchMention.search_id == search.id)
    ))
    ids = list(dict.fromkeys(m.video_id for m in mentions))

    videos = await _video_rows(session, client, settings, ids, search)
    lap("youtube_details")

    # Optional Claude mode (AI_MODE=claude): None whenever it's off or fails, so the rules run.
    ai = await claude_mode.label(
        query_fixed, [m.text_snippet or "" for m in mentions], {i: videos[i].title for i in ids},
        settings=settings, client=claude_client,
    )

    # votes, saved per mention so the reasons can be checked later
    votes = {}
    for position, m in enumerate(mentions):
        vote = classify_vote(m.text_snippet, m.source)
        verdict, reason, model = vote.vote, vote.reason, vote.model
        if ai is not None and position in ai.votes:
            verdict, reason, model = ai.votes[position], "claude", ai.model
        votes[m.id] = verdict
        session.merge(MentionScore(
            search_id=search.id, mention_id=m.id, relevance=keyword_relevance(query_fixed, m.text_snippet or ""),
            vote=verdict, reason=reason, model=model,
        ))

    lap("votes")
    snippets: dict[str, list[str]] = {}
    for m in mentions:
        snippets.setdefault(m.video_id, []).append(m.text_snippet or "")
    texts = [video_text(videos[i].title, videos[i].channel, snippets[i]) for i in ids]
    relevance = dict(zip(ids, score_videos(query_fixed, [videos[i].title for i in ids], texts, embedder)))
    relevance = add_core_relevance(query_fixed, relevance, {i: videos[i].title for i in ids}, dict(zip(ids, texts)),
                                   embedder)
    meta = {i: (videos[i].title, videos[i].channel) for i in ids}
    urls: dict[str, list[str]] = {}
    for m in mentions:
        urls.setdefault(m.video_id, []).append(m.url or "")
    lecture_ids = {i for i in ids if from_lecture_list(urls.get(i, []))}
    relevance = apply_quality(query_fixed, apply_build_intent(query_fixed, relevance, meta), meta, lecture_ids)
    relevance = drop_other_senses(relevance, videos, dict(zip(ids, texts)), embedder, query_fixed)

    lap("relevance")

    # What viewers say in the comments of the best matches (the only signal most everyday topics have),
    # and, at the same time, the moment in the captions of the best matches nobody linked a time for.
    # Both wait on YouTube, so running them together costs the slower one instead of the sum.
    # Videos below the relevance cut are dropped by the ranking anyway: reading their comments is wasted time.
    best = sorted((i for i in ids if kind_of(i) == "video" and videos[i].status == "ok"
                   and relevance.get(i, 0) >= MIN_RELEVANCE), key=lambda i: -relevance.get(i, 0))
    if early_comments is not None:
        await early_comments  # comments the preview started reading: now saved, so the call below reuses them
    comments_read: dict[str, int] = {}
    comments_task = viewer_mentions(session, client, settings.youtube_api_key, best[:COMMENT_CANDIDATES],
                                    {i: videos[i].channel_id for i in best[:COMMENT_CANDIDATES]}, comments_read,
                                    embedder=get_embedder() if embedder is True else embedder)
    linked = {m.video_id for m in mentions if m.start_s}
    need = [i for i in best if i not in linked][:TRANSCRIPT_CANDIDATES] if settings.transcript_jumps else []
    captions_task = find_moments(session, query_fixed, need, transcript_fetcher) if need else _no_moments()
    # What each channel says about itself, so a page on its own site or company isn't counted as a fan.
    about_task = channel_about(session, client, settings.youtube_api_key,
                               [v.channel_id for i, v in videos.items() if v.channel_id and i in relevance])
    # Repos in another programming language than the search names ("python" search, JavaScript repo).
    language_task = wrong_language_repos(session, client, settings.github_token, query_fixed,
                                         [i for i in ids if kind_of(i) == "repo" and relevance.get(i, 0) > 0])
    # Book details wait on Google Books / Open Library, so they run alongside the comments too.
    books_task = _book_details(session, client, settings, videos, relevance, search, snippets)
    viewers, moments, about, wrong_language, _ = await asyncio.gather(
        timed("·comments", comments_task), timed("·captions", captions_task), timed("·channels", about_task),
        timed("·repo_languages", language_task), timed("·books", books_task))
    for item_id in wrong_language:
        relevance[item_id] = 0.0
    lap("comments_and_captions")

    guessed = await _guess_levels(videos, ids, relevance, embedder)

    ranked = rank(
        relevance,
        [MentionIn(video_id=m.video_id, source=m.source, site=m.site, tier=m.tier, url=m.url,
                   text=m.text_snippet or "", vote=votes[m.id], author=m.author, upvotes=m.upvotes,
                   posted_at=_aware(m.posted_at), start_s=m.start_s, owners=m.owners or []) for m in mentions] + viewers,
        {i: VideoIn(i, title=v.title, duration_s=v.duration_s, published_at=_aware(v.published_at), status=v.status,
                    channel=v.channel, view_count=v.view_count, channel_id=v.channel_id,
                    about=about.get(v.channel_id or ""), summary=[b.get("text", "") for b in (v.summary or [])])
         for i, v in videos.items()},
        levels=ai.levels if ai is not None else None,
        changes_fast=_changes_fast(search.topic),
        comments_read=comments_read,
        asked=asked_level(query_fixed),
        guessed_levels=guessed,
    )
    shown = {r.video_id for r in ranked}
    for i, rel in relevance.items():  # why a book, course or repo that was found isn't on the list
        if kind_of(i) in ("book", "course", "repo") and i not in shown and rel > 0:
            log.info("not ranked %.2f %s %s", rel, i, (videos[i].title or "")[:60] if i in videos else "")
    ranked = top_with_every_kind(ranked)
    for r in ranked:
        if not r.jump_to_s and r.video_id in moments:
            r.jump_to_s = moments[r.video_id]  # nobody linked a time: the moment found in the captions
    lap("scoring")

    # The same book from two shops is one card: if only the copy that was merged away got its details
    # (author, rating, blurb), the card shows them anyway.
    for r in ranked:
        kept = videos.get(r.video_id)
        if kept is not None and not kept.info and kind_of(r.video_id) == "book":
            donor = next((videos[i] for i in r.merged_ids if i in videos and videos[i].info), None)
            if donor is not None:
                apply_book_info(kept, donor.info)

    session.execute(delete(SearchResult).where(SearchResult.search_id == search.id))
    for position, r in enumerate(ranked, start=1):
        if (r.details or {}).get("level_basis") == "stated":  # a model guess isn't saved as the video's level
            videos[r.video_id].level = r.level
        session.add(SearchResult(
            search_id=search.id, video_id=r.video_id, rank=position, score=r.score, relevance=r.relevance,
            trust=r.trust, recommenders=r.recommenders, sites=r.sites, why=r.why, quotes=r.quotes,
            warnings=r.warnings, jump_to_s=r.jump_to_s if kind_of(r.video_id) == "video" else None,
            details=r.details,
        ))
    session.commit()
    page = ResultsPage(search.id, query, query_fixed, search.topic, False, load_results(session, search, country),
                       search.sources_used or [], asked_level=asked_level(query_fixed))
    lap("save")
    page.timings = timings
    log.info("search %s %r: %d mentions, %d videos, %d ranked, seconds %s",
             search.id, query, len(mentions), len(ids), len(ranked), timings)
    return page


async def _guess_levels(videos: dict[str, Video], ids: list[str], relevance: dict[str, float],
                        embedder: Embedder | None | bool) -> dict[str, str]:
    """Where nothing states a level, the model's guess from the title and summary (levels.py rule 2)."""
    model = await asyncio.to_thread(get_embedder) if embedder is True else embedder
    if model is None:
        return {}
    texts = {i: ". ".join([videos[i].title or ""] + [b.get("text", "") for b in (videos[i].summary or [])])
             for i in ids if videos[i].title and relevance.get(i, 0) > 0 and not mixed_title(videos[i].title)}
    return await asyncio.to_thread(guess_levels, texts, model)


async def _send_preview(
    on_preview: Callable[[ResultsPage], Awaitable[None]],
    session: Session,
    client: httpx.AsyncClient,
    settings: Settings,
    query: str,
    query_fixed: str,
    raw: list[RawMention],
    embedder: Embedder | None | bool,
    country: str | None,
) -> asyncio.Future | None:
    """Rank the mentions found so far and hand them to on_preview. Never breaks the real search.

    Returns the reading of the best matches' comments, started here so it runs while web search is
    still going; the full search waits for it and then finds those pages and votes already saved.
    """
    start = time.perf_counter()
    try:
        topic = load_topics().detect(query_fixed)
        ids = list(dict.fromkeys(m.video_id for m in raw))
        videos: dict[str, Video] = {}
        youtube_ids = [i for i in ids if not is_resource_id(i)]
        if settings.youtube_api_key and youtube_ids:
            try:
                videos = await fetch_metadata(session, client, settings.youtube_api_key, youtube_ids)
            except httpx.HTTPError:
                videos = {}
        titles = {m.video_id: m.title for m in raw if is_resource_id(m.video_id) and m.title}
        for i in ids:  # not saved: the full search saves these rows
            videos.setdefault(i, Video(video_id=i, status="ok", title=titles.get(i)))

        snippets: dict[str, list[str]] = {}
        urls: dict[str, list[str]] = {}
        for m in raw:
            snippets.setdefault(m.video_id, []).append(m.text_snippet or "")
            urls.setdefault(m.video_id, []).append(m.url or "")
        texts = [video_text(videos[i].title, videos[i].channel, snippets[i]) for i in ids]
        # In a thread: the model works while web search keeps downloading pages.
        scores = await asyncio.to_thread(score_videos, query_fixed, [videos[i].title for i in ids], texts, embedder)
        scores = await asyncio.to_thread(add_core_relevance, query_fixed, dict(zip(ids, scores)),
                                         {i: videos[i].title for i in ids}, dict(zip(ids, texts)), embedder)
        meta = {i: (videos[i].title, videos[i].channel) for i in ids}
        lecture_ids = {i for i in ids if from_lecture_list(urls.get(i, []))}
        relevance = apply_quality(query_fixed, apply_build_intent(query_fixed, scores, meta), meta,
                                  lecture_ids)
        relevance = await asyncio.to_thread(drop_other_senses, relevance, videos, dict(zip(ids, texts)), embedder,
                                              query_fixed)
        # The same level guesses as the full list, so the levels don't jump from 0 to their counts later.
        guessed = await _guess_levels(videos, ids, relevance, embedder)
        ranked = rank(
            relevance,
            [MentionIn(video_id=m.video_id, source=m.source, site=m.site, tier=m.tier, url=m.url,
                       text=m.text_snippet or "", vote=classify_vote(m.text_snippet, m.source).vote,
                       author=(m.author or m.site)[:128], upvotes=m.upvotes, posted_at=_aware(m.posted_at),
                       start_s=m.start_s, owners=m.owners or []) for m in raw],
            {i: VideoIn(i, title=v.title, duration_s=v.duration_s, published_at=_aware(v.published_at),
                        status=v.status, channel=v.channel, view_count=v.view_count, channel_id=v.channel_id)
             for i, v in videos.items()},
            changes_fast=_changes_fast(topic.name),
            asked=asked_level(query_fixed),
            guessed_levels=guessed,
        )
        ranked = top_with_every_kind(ranked)
        cards = []
        for position, r in enumerate(ranked, start=1):
            video = videos[r.video_id]
            if video.title and not is_watchable(video, country):
                continue
            row = SearchResult(video_id=r.video_id, rank=position, score=r.score, relevance=r.relevance,
                               trust=r.trust, recommenders=r.recommenders, sites=r.sites, why=r.why, quotes=r.quotes,
                               warnings=r.warnings, jump_to_s=r.jump_to_s if kind_of(r.video_id) == "video" else None,
                               details=r.details)
            card = _card(row, video)
            if r.level != "unclear" or video.level is None:
                card["level"] = r.level  # stated or guessed, as the full list decides it
            cards.append(card)
        page = ResultsPage(0, query, query_fixed, topic.name, False, cards, [], final=False,
                           asked_level=asked_level(query_fixed),
                           timings={"preview": round(time.perf_counter() - start, 2)})
        await on_preview(page)
        best = sorted((i for i in ids if kind_of(i) == "video" and videos[i].status == "ok" and videos[i].title),
                      key=lambda i: -relevance.get(i, 0))[:COMMENT_CANDIDATES]
        if settings.youtube_api_key and best:
            model = await asyncio.to_thread(get_embedder) if embedder is True else embedder
            return asyncio.ensure_future(viewer_mentions(
                session, client, settings.youtube_api_key, best, {i: videos[i].channel_id for i in best},
                embedder=model))
    except Exception as error:  # noqa: BLE001 - the full results still come
        log.warning("preview skipped: %r", error)
    return None


async def _no_moments() -> dict[str, int]:
    return {}


async def _video_rows(
    session: Session, client: httpx.AsyncClient, settings: Settings, ids: list[str], search: Search
) -> dict[str, Video]:
    """A `videos` row for every ID (results point at it). Filled from YouTube when we can."""
    rows: dict[str, Video] = {}
    youtube_ids = [i for i in ids if not is_resource_id(i)]  # books, courses... have no YouTube details
    if settings.youtube_api_key and youtube_ids:
        try:
            rows = await fetch_metadata(session, client, settings.youtube_api_key, youtube_ids)
        except httpx.HTTPError as error:  # quota used up, network down...
            log.warning("search %s: YouTube details skipped: %r", search.id, error)
            search.sources_used = [*(search.sources_used or []), {"name": "youtube", "skipped": "details unavailable"}]
    elif youtube_ids:
        search.sources_used = [*(search.sources_used or []), {"name": "youtube", "skipped": "no YouTube key in .env"}]
    missing = [i for i in ids if i not in rows]
    if missing:
        existing = {v.video_id: v for v in session.scalars(select(Video).where(Video.video_id.in_(missing)))}
        for i in missing:
            rows[i] = existing.get(i) or Video(video_id=i, status="ok")
            session.add(rows[i])
        session.flush()
    return rows


async def _book_details(session: Session, client: httpx.AsyncClient, settings: Settings, videos: dict[str, Video],
                        relevance: dict[str, float], search: Search, snippets: dict[str, list[str]] | None = None) -> None:
    """Author, year, blurb and reader rating for the books that match best (the ones that will be shown)."""
    order = sorted((i for i in videos if kind_of(i) == "book" and relevance.get(i, 0) > 0), key=lambda i: -relevance[i])
    try:
        await add_book_info(session, client, videos, settings.google_books_key or settings.youtube_api_key, order)
    except Exception as error:  # noqa: BLE001 - a book card without its details is still a result
        log.warning("search %s: book details skipped: %s", search.id, type(error).__name__)
    for i in order:
        add_shop_rating(videos[i], (snippets or {}).get(i, []))


_SHOP_RATING = re.compile(r"\[rated (\d(?:\.\d+)?) from (\d+) ratings\]")


def add_shop_rating(row: Video, snippets: list[str]) -> None:
    """The reader rating the shop's search result showed (Goodreads, Amazon), for a book the libraries don't rate.

    New books ("Mastering Claude AI") are rarely on Open Library, so without this their card has no numbers.
    """
    info = dict(row.info or {})
    if info.get("rating") is not None and info.get("ratings"):
        return
    for snippet in snippets:
        found = _SHOP_RATING.search(snippet or "")
        if not found:
            continue
        rating, count = round(float(found.group(1)), 1), int(found.group(2))
        shop = ("Goodreads" if "goodreads.com" in row.video_id else "Amazon" if "amazon.com" in row.video_id
                else "Google Books" if "books.google.com" in row.video_id else "the shop")
        info.update(rating=rating, ratings=count, rated_on=shop, verdict=verdict(rating, count))
        row.info = info
        return
