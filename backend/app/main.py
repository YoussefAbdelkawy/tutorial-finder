"""FastAPI entry point. Run with: uvicorn app.main:app --reload (from backend/)."""
from fastapi import Depends, FastAPI

from app.config import Settings, get_settings

app = FastAPI(title="Tutorial Finder", version="0.1.0")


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
