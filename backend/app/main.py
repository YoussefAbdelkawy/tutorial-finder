"""FastAPI entry point. Run with: uvicorn app.main:app --reload (from backend/)."""
import asyncio
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.pipeline.results import find_videos

log = logging.getLogger(__name__)


def preload() -> None:
    """Load the typo dictionary and the relevance model, which otherwise slow the first search by seconds."""
    from app.relevance import get_embedder
    from app.spelling import fix_query

    fix_query("warm up")
    get_embedder()
    log.info("preload: typo dictionary and relevance model ready")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    task = asyncio.create_task(asyncio.to_thread(preload))  # in the background: the server starts at once
    yield
    task.cancel()


app = FastAPI(title="Tutorial Finder", version="0.1.0", lifespan=lifespan)


def get_db() -> Iterator[Session]:
    from app.db import SessionLocal  # imported here so tests can run without Postgres

    with SessionLocal() as session:
        yield session


async def get_http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(follow_redirects=True) as client:
        yield client


def get_sources() -> None:
    """None means every real source. Tests swap in fake ones."""
    return None


def get_claude_client() -> None:
    """None means: build one from settings when AI_MODE=claude. Tests swap in a fake."""
    return None


def get_relevance_embedder() -> bool:
    """True loads the local model from RELEVANCE_MODEL. Tests swap in keyword matching."""
    return True


@app.get("/api/health")
def health(s: Settings = Depends(get_settings)) -> dict:
    """Quick check that the server is up and which keys are configured.

    Reports only whether each key is set, never the key itself.
    """
    return {
        "ok": True,
        "ai_mode": s.ai_mode,
        "keys": {
            "youtube": bool(s.youtube_api_key),
            "web_search": bool(s.tavily_api_key or s.serper_api_key),
            "stackexchange": bool(s.stackexchange_key),
            "github": bool(s.github_token),
            "reddit": bool(s.reddit_client_id and s.reddit_client_secret),
        },
    }


@app.get("/api/search")
async def search(
    q: str = Query(..., min_length=2, max_length=200, description="What you want to learn"),
    country: str | None = Query(None, min_length=2, max_length=2, description="Hide videos blocked here, e.g. EG"),
    fresh: bool = Query(False, description="Ignore saved results and search again"),
    s: Settings = Depends(get_settings),
    session: Session = Depends(get_db),
    client: httpx.AsyncClient = Depends(get_http),
    sources=Depends(get_sources),
    embedder=Depends(get_relevance_embedder),
    claude_client=Depends(get_claude_client),
) -> dict:
    """Ranked videos and playlists for a query: most relevant first, then most trusted."""
    if len(q.strip()) < 2:
        raise HTTPException(status_code=422, detail="Type at least 2 characters.")
    page = await find_videos(session, q.strip(), client=client, settings=s, sources=sources, embedder=embedder,
                             country=country, use_cache=not fresh, claude_client=claude_client)
    return page.to_dict()


# The search page (plain HTML, CSS and JS). Mounted last so /api/... routes win.
FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
if FRONTEND.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
