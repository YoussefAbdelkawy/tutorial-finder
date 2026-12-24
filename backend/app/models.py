"""Database tables. See the database section of the build plan for what each one is for."""
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

# JSONB on Postgres. Plain JSON elsewhere, so unit tests can use an in-memory SQLite database.
JSONType = JSON().with_variant(JSONB(), "postgresql")


class Search(Base):
    """One row per search a user runs."""

    __tablename__ = "searches"

    id: Mapped[int] = mapped_column(primary_key=True)
    query_text: Mapped[str] = mapped_column(Text)
    query_fixed: Mapped[str] = mapped_column(Text, index=True)  # spelling corrected, lowercase
    topic: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending / done / failed
    sources_used: Mapped[list] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Mention(Base):
    """One place on the web where someone linked a YouTube video."""

    __tablename__ = "mentions"
    __table_args__ = (UniqueConstraint("video_id", "source", "author", "url", name="uq_mention"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[str] = mapped_column(String(255), index=True)  # video (11 chars), playlist or resource ID
    source: Mapped[str] = mapped_column(String(32))  # hackernews, stackexchange, web, ...
    site: Mapped[str] = mapped_column(String(128))  # r/blender, superuser.com, blog.example.com
    tier: Mapped[int] = mapped_column(SmallInteger)  # 1 curated, 2 voted, 3 article
    author: Mapped[str] = mapped_column(String(128))  # a web page counts as its own author
    author_reputation: Mapped[int | None] = mapped_column(Integer)
    url: Mapped[str] = mapped_column(Text)
    text_snippet: Mapped[str] = mapped_column(Text)
    upvotes: Mapped[int | None] = mapped_column(Integer)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    start_s: Mapped[int | None] = mapped_column(Integer)  # the link pointed at this second (&t=90s)
    owners: Mapped[list | None] = mapped_column(JSONType)  # who the page belongs to (app/ownership.py)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SearchMention(Base):
    """Which mentions each search found."""

    __tablename__ = "search_mentions"

    search_id: Mapped[int] = mapped_column(ForeignKey("searches.id", ondelete="CASCADE"), primary_key=True)
    mention_id: Mapped[int] = mapped_column(ForeignKey("mentions.id", ondelete="CASCADE"), primary_key=True)


class MentionScore(Base):
    """How relevant a mention is to a search, whether it is for or against the video, and its level."""

    __tablename__ = "mention_scores"

    search_id: Mapped[int] = mapped_column(ForeignKey("searches.id", ondelete="CASCADE"), primary_key=True)
    mention_id: Mapped[int] = mapped_column(ForeignKey("mentions.id", ondelete="CASCADE"), primary_key=True)
    relevance: Mapped[float] = mapped_column(Float)  # 0 to 1
    vote: Mapped[str] = mapped_column(String(8))  # for / against / none
    level: Mapped[str] = mapped_column(String(16), default="unclear")
    reason: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str] = mapped_column(String(64))  # which model or rule produced it
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Video(Base):
    """YouTube metadata, re-checked so renames and removals show up."""

    __tablename__ = "videos"

    video_id: Mapped[str] = mapped_column(String(255), primary_key=True)  # video, playlist, or "book:..." etc.
    status: Mapped[str] = mapped_column(String(16), default="ok")  # ok / removed / private
    title: Mapped[str | None] = mapped_column(Text)
    channel_id: Mapped[str | None] = mapped_column(String(32))
    channel: Mapped[str | None] = mapped_column(Text)
    duration_s: Mapped[int | None] = mapped_column(Integer)
    item_count: Mapped[int | None] = mapped_column(Integer)  # playlists only: how many videos
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    view_count: Mapped[int | None] = mapped_column(BigInteger)
    like_count: Mapped[int | None] = mapped_column(BigInteger)
    comment_count: Mapped[int | None] = mapped_column(BigInteger)
    has_captions: Mapped[bool | None] = mapped_column(Boolean)
    region_restriction: Mapped[dict | None] = mapped_column(JSONType)
    level: Mapped[str | None] = mapped_column(String(16))
    thumbnail_url: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[list | None] = mapped_column(JSONType)  # bullets from the description (app/summary.py)
    info: Mapped[dict | None] = mapped_column(JSONType)  # books: authors, year, pages, rating (app/book_info.py)
    meta_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SearchResult(Base):
    """The final ranked list shown for a search."""

    __tablename__ = "search_results"

    search_id: Mapped[int] = mapped_column(ForeignKey("searches.id", ondelete="CASCADE"), primary_key=True)
    video_id: Mapped[str] = mapped_column(ForeignKey("videos.video_id"), primary_key=True)
    rank: Mapped[int] = mapped_column(Integer)
    score: Mapped[float] = mapped_column(Float)
    relevance: Mapped[float] = mapped_column(Float)
    trust: Mapped[float] = mapped_column(Float)
    recommenders: Mapped[int] = mapped_column(Integer)
    sites: Mapped[list] = mapped_column(JSONType, default=list)
    why: Mapped[str] = mapped_column(Text)
    quotes: Mapped[list] = mapped_column(JSONType, default=list)
    warnings: Mapped[list] = mapped_column(JSONType, default=list)
    jump_to_s: Mapped[int | None] = mapped_column(Integer)
    # what viewers said: {"for": 8, "against": 2, "read": 100} and every quote past the first few
    details: Mapped[dict | None] = mapped_column(JSONType)


class ApiCache(Base):
    """Raw API responses, kept for a while so repeat searches cost no quota."""

    __tablename__ = "api_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256 of source + request
    source: Mapped[str] = mapped_column(String(32))
    response: Mapped[dict] = mapped_column(JSONType)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
