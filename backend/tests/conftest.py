"""Shared test setup."""
import pytest
from fastapi.testclient import TestClient

from app import limits
from app.config import Settings, get_settings
from app.main import app


@pytest.fixture
def settings():
    """Known settings for tests, ignoring your real .env file."""
    return Settings(_env_file=None, youtube_api_key="test-youtube-key")


@pytest.fixture
def client(settings):
    """A test client whose endpoints see the test settings instead of .env."""
    app.dependency_overrides[get_settings] = lambda: settings
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def fresh_limits():
    """Each test starts with no new searches counted against the visitor limit."""
    limits.reset()
    yield
    limits.reset()
