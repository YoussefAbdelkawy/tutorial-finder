import asyncio

import httpx
import pytest

from app.main import FRONTEND
from app.security import PrivateAddressError, inline_script_hashes, is_private_host, safe_client


def test_every_answer_carries_the_security_headers(client):
    for path in ("/", "/api/health"):
        headers = client.get(path).headers
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"
        assert "frame-ancestors 'none'" in headers["content-security-policy"]


def test_the_dark_mode_script_is_allowed_by_its_hash(client):
    policy = client.get("/").headers["content-security-policy"]
    hashes = inline_script_hashes(FRONTEND / "index.html")
    assert hashes and all(h in policy for h in hashes)
    assert "'unsafe-inline'" not in policy


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "169.254.169.254", "10.0.0.5", "192.168.1.1",
                                  "[::1]", "2130706433", "0x7f000001", "db.internal", "printer.local", "0.0.0.0"])
def test_private_addresses_are_spotted(host):
    assert is_private_host(host)


@pytest.mark.parametrize("host", ["www.youtube.com", "8.8.8.8", "news.ycombinator.com", "bit.ly"])
def test_public_addresses_pass(host):
    assert not is_private_host(host)


def test_a_public_link_cannot_redirect_the_server_inward():
    def handler(request):
        if request.url.host == "short.example":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})
        return httpx.Response(200, text="secret")

    async def go():
        async with safe_client(follow_redirects=True, transport=httpx.MockTransport(handler)) as c:
            with pytest.raises(PrivateAddressError):
                await c.get("https://short.example/x")
            with pytest.raises(PrivateAddressError):
                await c.get("http://localhost:8000/")
            assert (await c.get("https://www.example.com/")).text == "secret"

    asyncio.run(go())
