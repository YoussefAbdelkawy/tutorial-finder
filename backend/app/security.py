"""Browser security headers, and a guard that keeps the server's own web requests off private addresses."""
import base64
import hashlib
import ipaddress
import re
from pathlib import Path

import httpx
from starlette.types import ASGIApp, Message, Receive, Scope, Send


def inline_script_hashes(index_html: Path) -> list[str]:
    """CSP hashes of the page's small inline scripts (the dark-mode one), so they run and nothing injected does."""
    if not index_html.is_file():
        return []
    scripts = re.findall(r"<script>(.*?)</script>", index_html.read_text(encoding="utf-8"), re.S)
    return [f"'sha256-{base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()}'" for s in scripts]


def security_headers(index_html: Path) -> dict[str, str]:
    scripts = " ".join(["'self'", *inline_script_hashes(index_html)])
    policy = "; ".join([
        "default-src 'self'",
        f"script-src {scripts}",
        "style-src 'self' https://fonts.googleapis.com",
        "font-src https://fonts.gstatic.com",
        "img-src 'self' data: https:",  # thumbnails and covers come from many sites, always over https
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ])
    return {
        "Content-Security-Policy": policy,
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
        "Cross-Origin-Opener-Policy": "same-origin",
    }


class SecurityHeaders:
    """Adds the headers above to every answer (pure ASGI, so the streaming search still streams)."""

    def __init__(self, app: ASGIApp, headers: dict[str, str]):
        self.app = app
        self.headers = [(k.lower().encode(), v.encode()) for k, v in headers.items()]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                have = {name.lower() for name, _ in message.get("headers", [])}
                message["headers"] = [*message.get("headers", []), *(h for h in self.headers if h[0] not in have)]
            await send(message)

        await self.app(scope, receive, send_with_headers)


class PrivateAddressError(httpx.RequestError):
    pass


BLOCKED_NAMES = ("localhost", ".localhost", ".local", ".internal", ".localdomain")


def is_private_host(host: str) -> bool:
    """True for addresses inside the server's own network (the cloud's metadata service, localhost, LAN)."""
    host = host.strip("[]").lower().rstrip(".")
    if host == "localhost" or host.endswith(BLOCKED_NAMES):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        try:  # 2130706433 or 0x7f000001 are 127.0.0.1 too
            ip = ipaddress.ip_address(int(host, 0))
        except ValueError:
            return False
    return not ip.is_global


async def refuse_private(request: httpx.Request) -> None:
    """Links found in comments and pages are fetched by the server; never let one point it inward.
    Runs on every redirect too, so a public link can't bounce the server to a private address."""
    if request.url.scheme not in ("http", "https") or is_private_host(request.url.host):
        raise PrivateAddressError(f"refused to fetch a private address: {request.url.host}", request=request)


def safe_client(**kwargs) -> httpx.AsyncClient:
    hooks = kwargs.pop("event_hooks", {})
    hooks = {**hooks, "request": [refuse_private, *hooks.get("request", [])]}
    return httpx.AsyncClient(event_hooks=hooks, **kwargs)
