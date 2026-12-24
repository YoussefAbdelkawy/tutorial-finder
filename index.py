"""Entry point for Vercel, which looks for a FastAPI `app` in index.py at the repository root.

The app itself lives in backend/app (run it locally from backend/ as before).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))

from app.main import app  # noqa: E402,F401 - Vercel serves this
