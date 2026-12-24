"""Build step on Vercel (see pyproject.toml): run once per deploy, before the site goes live.

1. Download the relevance model into backend/.models, so it ships with the site instead of
   downloading on every cold start.
2. Create or update the database tables (alembic upgrade head) when DATABASE_URL is set.
"""
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND))


def main() -> None:
    from app.config import get_settings
    from app.onnx_embedder import download, model_dir

    settings = get_settings()
    if settings.relevance_model:
        folder = model_dir(settings.relevance_model, settings.model_cache_dir)
        download(settings.relevance_model, folder)
        print(f"model ready in {folder}")
    if os.environ.get("DATABASE_URL"):
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True)
        print("database tables up to date")
    else:
        print("DATABASE_URL not set: skipped the database step")


if __name__ == "__main__":
    main()
