import secrets

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from backend.core.config import get_cors_origins
from backend.core.cookies import ACCESS_COOKIE, CSRF_COOKIE, REFRESH_COOKIE
from backend.core.security import decode_access_token

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}
_EXEMPT_PATHS = {"/api/v1/auth/login", "/api/v1/auth/register"}
_CSRF_HEADER = "X-CSRF-Token"


class CSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path.rstrip("/") or "/"

        if (
            request.method in _SAFE_METHODS
            or path in _EXEMPT_PATHS
        ):
            return await call_next(request)

        has_auth_cookie = ACCESS_COOKIE in request.cookies or REFRESH_COOKIE in request.cookies
        if not has_auth_cookie:
            scheme, _, token = request.headers.get("authorization", "").partition(" ")
            if scheme.lower() == "bearer" and token and decode_access_token(token) is not None:
                return await call_next(request)

        origin = request.headers.get("origin")
        same_origin = f"{request.url.scheme}://{request.url.netloc}"
        if has_auth_cookie and origin is not None and origin != same_origin and origin not in get_cors_origins():
            return JSONResponse({"detail": "Request origin is not allowed."}, status_code=403)

        cookie_token = request.cookies.get(CSRF_COOKIE)
        header_token = request.headers.get(_CSRF_HEADER)

        if (
            not cookie_token
            or not header_token
            or not secrets.compare_digest(cookie_token.encode(), header_token.encode())
        ):
            return JSONResponse(
                {"detail": "CSRF token missing or invalid."},
                status_code=403,
            )

        return await call_next(request)
