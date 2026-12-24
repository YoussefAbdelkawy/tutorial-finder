"""App settings, read from environment variables or the .env file."""
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# .env sits in the repository root, one level above backend/
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    database_url: str = "postgresql+psycopg://finder:finder@localhost:5432/finder"

    @field_validator("database_url")
    @classmethod
    def _use_psycopg(cls, url: str) -> str:
        """Hosted databases (Neon, Vercel) hand out postgres://... or postgresql://... URLs;
        SQLAlchemy needs the driver named, and the installed one is psycopg (version 3)."""
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix):]
        return url

    youtube_api_key: str = ""
    google_books_key: str = ""  # a key for the Books API alone; without it the YouTube key is tried
    tavily_api_key: str = ""
    serper_api_key: str = ""
    stackexchange_key: str = ""
    github_token: str = ""
    reddit_client_id: str = ""
    reddit_client_secret: str = ""
    reddit_user_agent: str = "tutorial-finder/0.1 (student hackathon project)"

    ai_mode: str = "local"
    relevance_model: str = "sentence-transformers/all-MiniLM-L6-v2"  # "" = keyword matching only
    # "auto": sentence-transformers if installed, else onnxruntime (requirements-onnx.txt). Or "onnx".
    relevance_engine: str = "auto"
    model_cache_dir: str = ""  # where the ONNX model files go; "" = backend/.models
    anthropic_api_key: str = ""

    cache_ttl_seconds: int = 86400
    # New (not saved) searches cost web-search and YouTube credits; saved ones are free and unlimited.
    new_searches_per_visitor: int = 8  # per visitor in each window below
    new_searches_window_s: int = 600
    new_searches_per_hour: int = 40  # for the whole site
    new_searches_per_day: int = 150
    lookups_per_minute: int = 60  # per visitor, for /api/why (saved results only, no API credits)
    transcript_jumps: bool = True  # open top results at the moment the captions match the query


@lru_cache
def get_settings() -> Settings:
    return Settings()
