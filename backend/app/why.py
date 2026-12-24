"""What we already know about some videos, for the browser extension. Reads saved results only.

No search, no YouTube or web calls, no writes: for each video id it picks the best-scoring row
saved in any earlier search and returns the short version a page can show next to the video.
"""
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Search, SearchResult, Video

ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
MAX_IDS = 30


def _person(quote: dict | None) -> dict | None:
    if not quote:
        return None
    return {"text": quote.get("text"), "author": quote.get("author"), "site": quote.get("site"),
            "url": quote.get("url")}


def lookup(session: Session, ids: list[str]) -> list[dict]:
    """One entry per id we have a saved result for, in the order asked; unknown ids are left out."""
    rows = session.execute(
        select(SearchResult, Search.query_text, Video.level)
        .join(Search, Search.id == SearchResult.search_id)
        .outerjoin(Video, Video.video_id == SearchResult.video_id)
        .where(SearchResult.video_id.in_(ids))
        .order_by(SearchResult.score.desc(), SearchResult.rank, SearchResult.search_id)
    ).all()
    best: dict[str, tuple] = {}
    for row, query, level in rows:
        best.setdefault(row.video_id, (row, query, level))  # first = highest score
    out = []
    for video_id in ids:
        if video_id not in best:
            continue
        row, query, video_level = best[video_id]
        stated = (row.details or {}).get("level")
        out.append({
            "id": video_id,
            "why": row.why,
            "recommenders": row.recommenders,
            "sites": len(row.sites or []),
            "best_quote": _person((row.quotes or [None])[0]),
            "warning": _person((row.warnings or [None])[0]),
            "level": stated if stated and stated != "unclear" else (video_level or "unclear"),
            "search_query": query,
        })
    return out
