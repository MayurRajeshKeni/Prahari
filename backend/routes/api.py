import time
from typing import Dict, Any
from urllib.parse import urlparse
import httpx
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from backend.config import settings
from backend.ml_integration import get_security_metrics
from backend.redis_client.client import get_redis_status, get_redis
from backend.middleware.rate_limiter import get_client_identifier

router = APIRouter()

_HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}


def _active_gateway_config(request: Request) -> Dict[str, Any]:
    return getattr(request.app.state, "gateway_config", None) or {}


@router.get("/health", tags=["Monitoring"])
async def health_check(request: Request) -> Dict[str, Any]:
    """Gateway health check, datastore status, ML detector readiness, and proxy/auth status."""
    redis_info = await get_redis_status()
    is_healthy = redis_info.get("connected", False)
    ml_detector = getattr(request.app.state, "ml_detector", None)
    ml_info = ml_detector.get_status() if ml_detector is not None else {"loaded": False}
    gw_cfg = _active_gateway_config(request)
    upstream = str(gw_cfg.get("upstream_base_url", settings.UPSTREAM_BASE_URL) or "").strip()

    return {
        "status": "healthy" if is_healthy else "degraded",
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "timestamp": int(time.time()),
        "redis": redis_info,
        "ml_model": ml_info,
        "admin_auth_required": bool(settings.ADMIN_API_KEY.strip()),
        "upstream_configured": bool(upstream),
        "upstream_base_url": upstream,
    }


@router.get("/api/v1/security/status", tags=["Monitoring"])
async def security_status(request: Request) -> Dict[str, Any]:
    """Inspect active dynamic ML blocklist entries and traffic mitigation counters."""
    ml_detector = getattr(request.app.state, "ml_detector", None)
    ml_info = ml_detector.get_status() if ml_detector is not None else {"loaded": False}

    try:
        redis_conn = get_redis()
        metrics = await get_security_metrics(redis_conn)
    except Exception:
        metrics = {
            "counters": {"allowed": 0, "rate_limited": 0, "ml_blocked": 0},
            "active_blocklist_count": 0,
            "active_blocklist": [],
        }

    return {
        "timestamp": int(time.time()),
        "ml_model": ml_info,
        **metrics,
    }


@router.get("/api/v1/ping", tags=["Gateway"])
async def ping() -> Dict[str, str]:
    """Lightweight test endpoint."""
    return {"message": "pong"}


@router.get("/api/v1/data", tags=["Gateway"])
async def get_mock_data(request: Request) -> Dict[str, Any]:
    """
    Simulated protected API endpoint serving mock business payload.
    Rate limited by the gateway middleware.
    """
    client_id = get_client_identifier(request)
    return {
        "message": "Access granted to protected upstream payload.",
        "client": client_id,
        "timestamp": time.time(),
        "items": [
            {"id": 1, "name": "Secure Resource Alpha", "status": "active"},
            {"id": 2, "name": "Secure Resource Beta", "status": "active"},
        ],
    }


@router.get("/api/v1/quota", tags=["Gateway"])
async def get_quota_status(request: Request) -> Dict[str, Any]:
    """
    Inspect the calling client's current rate limit usage without consuming quota.
    """
    client_id = get_client_identifier(request)
    gw_cfg = _active_gateway_config(request)
    limit = int(gw_cfg.get("rate_limit_max_requests", settings.RATE_LIMIT_MAX_REQUESTS))
    window_sec = int(gw_cfg.get("rate_limit_window_seconds", settings.RATE_LIMIT_WINDOW_SECONDS))
    now_ms = int(time.time() * 1000)
    window_ms = window_sec * 1000
    clear_before = now_ms - window_ms
    key = f"rate_limit:{client_id}"

    try:
        redis_conn = get_redis()
        # Count items with score between clear_before and inf
        active_count = await redis_conn.zcount(key, clear_before, "+inf")
        remaining = max(0, limit - active_count)
        ttl = await redis_conn.ttl(key)
    except Exception:
        active_count = 0
        remaining = limit
        ttl = -1

    return {
        "client": client_id,
        "limit": limit,
        "window_seconds": window_sec,
        "current_requests": active_count,
        "remaining_quota": remaining,
        "ttl_seconds": max(0, ttl),
    }


@router.api_route("/api/v1/echo/{path:path}", methods=["GET", "POST", "PUT", "DELETE"], tags=["Gateway"])
async def echo_proxy(request: Request, path: str) -> Dict[str, Any]:
    """
    Generic echo endpoint simulating upstream microservice proxying.
    """
    client_id = get_client_identifier(request)
    return {
        "proxy_path": path,
        "method": request.method,
        "client": client_id,
        "headers": {k: v for k, v in request.headers.items() if not k.lower().startswith("sec-")},
        "query_params": dict(request.query_params),
    }


async def _forward_to_upstream(request: Request, path: str = "") -> Response:
    """Forward protected gateway traffic to the configured UPSTREAM_BASE_URL."""
    gw_cfg = _active_gateway_config(request)
    upstream = str(gw_cfg.get("upstream_base_url", settings.UPSTREAM_BASE_URL) or "").strip().rstrip("/")
    if not upstream:
        return JSONResponse(
            status_code=503,
            content={
                "error": "No upstream_base_url configured",
                "hint": "Set UPSTREAM_BASE_URL in .env or Gateway Settings to enable reverse proxying.",
            },
        )

    parsed = urlparse(upstream)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return JSONResponse(status_code=502, content={"error": "Invalid upstream_base_url"})

    clean_path = path.lstrip("/")
    target_url = f"{upstream}/{clean_path}" if clean_path else upstream
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"

    forward_headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower() not in _HOP_BY_HOP_HEADERS
    }
    client_host = request.client.host if request.client else "127.0.0.1"
    prior_xff = request.headers.get("x-forwarded-for")
    forward_headers["X-Forwarded-For"] = f"{prior_xff}, {client_host}" if prior_xff else client_host
    forward_headers["X-Forwarded-Proto"] = request.url.scheme

    body = await request.body()
    client: httpx.AsyncClient | None = getattr(request.app.state, "proxy_client", None)
    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(timeout=settings.PROXY_TIMEOUT_SECONDS, follow_redirects=False)

    try:
        upstream_resp = await client.request(
            method=request.method,
            url=target_url,
            headers=forward_headers,
            content=body if body else None,
        )
    except httpx.RequestError as exc:
        return JSONResponse(
            status_code=502,
            content={"error": f"Upstream unreachable: {exc}", "upstream": upstream},
        )
    finally:
        if owns_client:
            await client.aclose()

    resp_headers = {
        k: v
        for k, v in upstream_resp.headers.items()
        if k.lower() not in _HOP_BY_HOP_HEADERS
    }
    return Response(
        content=upstream_resp.content,
        status_code=upstream_resp.status_code,
        headers=resp_headers,
    )


@router.api_route(
    "/proxy",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    tags=["Proxy"],
)
@router.api_route(
    "/proxy/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    tags=["Proxy"],
)
async def reverse_proxy(request: Request, path: str = "") -> Response:
    """Rate-limited and ML-protected reverse proxy forwarding to UPSTREAM_BASE_URL."""
    return await _forward_to_upstream(request, path)
