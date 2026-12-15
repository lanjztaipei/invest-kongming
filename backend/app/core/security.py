"""Pure ASGI middleware for HTTP security headers and global API rate limiting."""

from __future__ import annotations

from typing import Final

from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import EnvName
from app.core.rate_limit import SlidingWindowRateLimiter

_DOCS_PATHS: Final[frozenset[str]] = frozenset({"/docs", "/redoc", "/docs/oauth2-redirect"})

DEFAULT_CSP_POLICY: Final[str] = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)

DOCS_CSP_POLICY: Final[str] = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "font-src 'self' data: https://cdn.jsdelivr.net; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)

HSTS_HEADER_VALUE: Final[str] = "max-age=31536000; includeSubDomains"


class SecurityHeadersMiddleware:
    """Attach baseline HTTP security headers (and HSTS in prod) to every HTTP response."""

    def __init__(self, app: ASGIApp, *, env: EnvName) -> None:
        self._app = app
        self._env = env

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        csp_policy = DOCS_CSP_POLICY if path in _DOCS_PATHS else DEFAULT_CSP_POLICY

        async def send_with_security_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
                headers.setdefault("Content-Security-Policy", csp_policy)
                if self._env == "prod":
                    headers.setdefault("Strict-Transport-Security", HSTS_HEADER_VALUE)
            await send(message)

        await self._app(scope, receive, send_with_security_headers)


class ApiRateLimitMiddleware:
    """Enforce a per-IP sliding-window rate limit across /api/* endpoints."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        limiter: SlidingWindowRateLimiter,
        limit: int,
    ) -> None:
        self._app = app
        self._limiter = limiter
        self._limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", ""))
        if method == "OPTIONS" or not (path == "/api" or path.startswith("/api/")):
            await self._app(scope, receive, send)
            return

        client = scope.get("client")
        client_ip = str(client[0]) if client and client[0] else "unknown"
        decision = self._limiter.check("api", client_ip, limit=self._limit)
        if not decision.allowed:
            response = JSONResponse(
                status_code=429,
                content={
                    "code": "RATE_LIMITED",
                    "message": "API 請求過於頻繁，請稍後再試",
                },
                headers={
                    "Retry-After": str(decision.retry_after_seconds),
                    "X-RateLimit-Limit": str(decision.limit),
                    "X-RateLimit-Remaining": "0",
                },
            )
            await response(scope, receive, send)
            return

        async def send_with_rate_limit_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-RateLimit-Limit", str(decision.limit))
                headers.setdefault("X-RateLimit-Remaining", str(decision.remaining))
            await send(message)

        await self._app(scope, receive, send_with_rate_limit_headers)
