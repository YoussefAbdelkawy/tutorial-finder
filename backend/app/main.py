"""FastAPI entry point. Run with: uvicorn app.main:app --reload (from backend/)."""
import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.limits import check_lookup, check_new_search, client_ip
from app.pipeline.results import find_videos, is_saved
from app.security import SecurityHeaders, safe_client, security_headers
from app.why import ID, MAX_IDS, lookup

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
FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
app.add_middleware(SecurityHeaders, headers=security_headers(FRONTEND / "index.html"))


def get_db() -> Iterator[Session]:
    from app.db import SessionLocal  # imported here so tests can run without Postgres

    with SessionLocal() as session:
        yield session


async def get_http() -> AsyncIterator[httpx.AsyncClient]:
    async with safe_client(follow_redirects=True) as client:
        yield client


def get_session_maker() -> Callable[[], Session]:
    """Makes a database session. The streaming search opens its own, because FastAPI closes
    get_db()'s session as soon as the endpoint returns, before the stream is sent."""
    from app.db import SessionLocal

    return SessionLocal


def get_http_maker() -> Callable[[], httpx.AsyncClient]:
    """Makes the web client, for the same reason as get_session_maker."""
    return lambda: safe_client(follow_redirects=True)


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


EXTENSION_ORIGIN = "https://www.youtube.com"


@app.get("/api/why")
def why(
    request: Request,
    ids: str = Query(..., description=f"Up to {MAX_IDS} YouTube video ids, comma separated"),
    s: Settings = Depends(get_settings),
    session: Session = Depends(get_db),
) -> JSONResponse:
    """What earlier searches saved about these videos. Never searches, never calls another service."""
    wanted = list(dict.fromkeys(i.strip() for i in ids.split(",") if i.strip()))
    if not wanted or len(wanted) > MAX_IDS:
        raise HTTPException(422, f"Give 1 to {MAX_IDS} video ids.")
    if not all(ID.match(i) for i in wanted):
        raise HTTPException(422, "Video ids are 11 letters, digits, - or _.")
    check_lookup(client_ip(request), s)
    headers = {"Cache-Control": "public, max-age=300", "Vary": "Origin"}
    if request.headers.get("origin") == EXTENSION_ORIGIN:  # the extension runs on YouTube pages
        headers["Access-Control-Allow-Origin"] = EXTENSION_ORIGIN
    return JSONResponse({"results": lookup(session, wanted)}, headers=headers)


def limit_new_search(request: Request, session: Session, q: str, fresh: bool, s: Settings) -> None:
    """A saved search is free; a new one (or fresh=true) counts against the limits in app/limits.py."""
    if fresh or not is_saved(session, q, s):
        check_new_search(session, client_ip(request), s)


@app.get("/api/search")
async def search(
    request: Request,
    q: str = Query(..., min_length=2, max_length=200, description="What you want to learn"),
    country: str | None = Query(None, pattern="^[A-Za-z]{2}$", description="Hide videos blocked here, e.g. EG"),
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
    limit_new_search(request, session, q, fresh, s)
    page = await find_videos(session, q.strip(), client=client, settings=s, sources=sources, embedder=embedder,
                             country=country, use_cache=not fresh, claude_client=claude_client)
    return page.to_dict()


@app.get("/api/search/stream")
async def search_stream(
    request: Request,
    q: str = Query(..., min_length=2, max_length=200, description="What you want to learn"),
    country: str | None = Query(None, pattern="^[A-Za-z]{2}$", description="Hide videos blocked here, e.g. EG"),
    fresh: bool = Query(False, description="Ignore saved results and search again"),
    s: Settings = Depends(get_settings),
    make_session=Depends(get_session_maker),
    make_http=Depends(get_http_maker),
    sources=Depends(get_sources),
    embedder=Depends(get_relevance_embedder),
    claude_client=Depends(get_claude_client),
) -> StreamingResponse:
    """The same search as /api/search, sent as one JSON page per line (NDJSON) as it gets better.

    A new search first sends what the quick sources found ("final": false), usually within
    about 3 s, then the full ranked list ("final": true). A saved search sends only the full list.
    If the search fails, the last line is {"error": "..."}.
    """
    if len(q.strip()) < 2:
        raise HTTPException(status_code=422, detail="Type at least 2 characters.")
    try:  # refused here, before the stream starts, so the page gets a clear 429
        with make_session() as session:
            limit_new_search(request, session, q, fresh, s)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - database down: the search below reports it on its last line
        log.exception("limit check for %r failed", q)

    async def lines() -> AsyncIterator[str]:
        queue: asyncio.Queue = asyncio.Queue()

        async def run() -> None:
            try:
                async with make_http() as client:
                    with make_session() as session:
                        page = await find_videos(
                            session, q.strip(), client=client, settings=s, sources=sources, embedder=embedder,
                            country=country, use_cache=not fresh, claude_client=claude_client,
                            on_preview=lambda preview: queue.put(preview.to_dict()))
                await queue.put(page.to_dict())
            except Exception as error:  # noqa: BLE001 - tell the page instead of cutting the stream
                log.exception("stream search %r failed", q)
                await queue.put({"error": type(error).__name__})
            await queue.put(None)

        # If the browser leaves early the search still finishes and is saved, so asking again is instant.
        task = asyncio.create_task(run())
        while (item := await queue.get()) is not None:
            yield json.dumps(item, default=str) + "\n"
        await task

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# The search page (plain HTML, CSS and JS). Mounted last so /api/... routes win.
if FRONTEND.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
