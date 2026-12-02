import ipaddress
import time
import uuid
import math
import logging
from typing import Callable, Optional, Set, Dict
from fastapi import Request, Response, HTTPException, status
from fastapi.responses import JSONResponse
from starlette.background import BackgroundTasks
from starlette.middleware.base import BaseHTTPMiddleware

from backend.config import settings
from backend.ml_integration import (
    RequestTelemetry,
    check_tier1_probe_guard,
    inspect_and_mitigate,
    is_identifier_blocked,
    record_gateway_event,
)
from backend.ml_integration.redis_telemetry import (
    METRIC_ALLOWED_KEY,
    METRIC_RATE_LIMITED_KEY,
    record_gateway_metric,
)
from backend.redis_client.client import check_rate_limit, get_redis

logger = logging.getLogger("prahari.ratelimit")

# In-memory short-circuit cache to protect Redis from thundering herds & connection stampedes
# Maps client identifier -> unblock epoch timestamp in seconds
_local_block_cache: Dict[str, float] = {}
_MAX_LOCAL_BLOCK_ENTRIES = 10_000


def _get_short_circuit_retry(identifier: str, current_time: float) -> Optional[int]:
    """Check if identifier is locally blacklisted in memory, saving a Redis round trip."""
    unblock_time = _local_block_cache.get(identifier)
    if unblock_time is None:
        return None
    if current_time < unblock_time:
        return max(1, math.ceil(unblock_time - current_time))
    # Window passed; remove from short-circuit cache
    _local_block_cache.pop(identifier, None)
    return None


def _record_short_circuit(identifier: str, retry_after: int, current_time: float) -> None:
    """Record blocked client in local cache for retry_after seconds."""
    if retry_after <= 0:
        return
    # Guard against unbounded memory growth under spoofed IP floods
    if len(_local_block_cache) >= _MAX_LOCAL_BLOCK_ENTRIES:
        expired_keys = [k for k, v in _local_block_cache.items() if v <= current_time]
        for k in expired_keys:
            _local_block_cache.pop(k, None)
        if len(_local_block_cache) >= _MAX_LOCAL_BLOCK_ENTRIES:
            _local_block_cache.clear()
    _local_block_cache[identifier] = current_time + retry_after


def clear_local_block_cache() -> None:
    """Clear all local short-circuit entries (primarily for testing and blocklist flushes)."""
    _local_block_cache.clear()


def remove_local_block_entry(identifier: str) -> None:
    """Remove a single identifier from the local short-circuit cache."""
    _local_block_cache.pop(identifier, None)


# Paths that bypass rate limiting (health checks, schema, docs, admin dashboard telemetry)
EXEMPT_PATHS: Set[str] = {
    "/health",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/favicon.ico",
    "/api/v1/security/status",
    "/api/stats",
    "/api/blocklist",
    "/api/ml/telemetry",
    "/api/logs/recent",
    "/api/settings",
    "/api/settings/reset",
}

EXEMPT_PREFIXES = ("/api/blocklist/", "/api/settings/")


def _is_trusted_proxy(peer_host: str) -> bool:
    """Return True if direct TCP peer is an allowed reverse-proxy hop."""
    trusted = settings.trusted_proxy_set
    if "*" in trusted or peer_host in trusted:
        return True
    try:
        peer_ip = ipaddress.ip_address(peer_host)
    except ValueError:
        return False
    for candidate in trusted:
        if "/" in candidate:
            try:
                if peer_ip in ipaddress.ip_network(candidate, strict=False):
                    return True
            except ValueError:
                continue
    return False


def get_client_identifier(request: Request) -> str:
    """
    Extract a unique client identifier from the request.
    Prioritizes API Key header, then X-Forwarded-For ONLY from trusted proxy hops,
    falling back to direct socket peer IP to prevent X-Forwarded-For spoofing.
    """
    api_key = request.headers.get("X-API-Key")
    if api_key:
        return f"key:{api_key.strip()}"

    peer_host = request.client.host if (request.client and request.client.host) else "127.0.0.1"
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for and _is_trusted_proxy(peer_host):
        # Take the leftmost client IP only when forwarded by a trusted proxy hop
        client_ip = forwarded_for.split(",")[0].strip()
        if client_ip:
            return f"ip:{client_ip}"

    return f"ip:{peer_host}"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    FastAPI Middleware to enforce atomic distributed rate limiting on incoming traffic.
    Uses sliding window algorithm via Redis Lua script.
    """

    def __init__(
        self,
        app,
        max_requests: Optional[int] = None,
        window_seconds: Optional[int] = None,
        exempt_paths: Optional[Set[str]] = None,
    ):
        super().__init__(app)
        self._has_explicit_override = max_requests is not None or window_seconds is not None
        self.max_requests = max_requests or settings.RATE_LIMIT_MAX_REQUESTS
        self.window_seconds = window_seconds or settings.RATE_LIMIT_WINDOW_SECONDS
        self.window_ms = self.window_seconds * 1000
        self.exempt_paths = exempt_paths if exempt_paths is not None else EXEMPT_PATHS

    def _is_exempt(self, path: str) -> bool:
        if path in self.exempt_paths:
            return True
        if self.exempt_paths is EXEMPT_PATHS and path.startswith(EXEMPT_PREFIXES):
            return True
        return False

    def _effective_limits(self, request: Request) -> tuple[int, int]:
        if self._has_explicit_override:
            return self.max_requests, self.window_ms
        cfg = getattr(request.app.state, "gateway_config", None)
        if cfg:
            max_req = int(cfg.get("rate_limit_max_requests", self.max_requests))
            win_sec = int(cfg.get("rate_limit_window_seconds", self.window_seconds))
            return max_req, win_sec * 1000
        return self.max_requests, self.window_ms

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # Skip rate limiting for exempt system/dashboard endpoints
        if self._is_exempt(request.url.path):
            return await call_next(request)

        max_requests, window_ms = self._effective_limits(request)
        gw_cfg = getattr(request.app.state, "gateway_config", {}) or {}
        ml_enabled = bool(gw_cfg.get("ml_enabled", settings.ML_ENABLED))
        ml_block_ttl = int(gw_cfg.get("ml_block_ttl_seconds", settings.ML_BLOCK_TTL_SECONDS))
        ml_min_reqs = int(gw_cfg.get("ml_min_requests_for_block", settings.ML_MIN_REQUESTS_FOR_BLOCK))

        identifier = get_client_identifier(request)
        now_sec = time.time()
        req_start = time.perf_counter()

        # Phase 3 Early Gate: Check Redis dynamic ML blocklist
        try:
            redis_conn = get_redis()
            block_ttl = await is_identifier_blocked(redis_conn, identifier)
        except Exception:
            redis_conn = None
            block_ttl = None

        if block_ttl is not None:
            logger.warning(f"Blocked abusive client {identifier} (HTTP 403, ttl={block_ttl}s)")
            if redis_conn is not None:
                await record_gateway_event(
                    redis_conn,
                    {
                        "timestamp": now_sec,
                        "identifier": identifier,
                        "method": request.method,
                        "path": request.url.path,
                        "status": 403,
                        "latency_ms": round((time.perf_counter() - req_start) * 1000, 3),
                        "ml_score": 1.0,
                        "top_signal": "redis_blocklist",
                        "verdict": "blocked",
                    },
                )
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={
                    "error": "Access forbidden: automated abuse detected",
                    "retry_after": block_ttl,
                },
                headers={"Retry-After": str(block_ttl)},
            )

        # In-memory short-circuit: immediately drop requests from rate-limited clients without Redis load
        cached_retry = _get_short_circuit_retry(identifier, now_sec)
        if cached_retry is not None:
            if redis_conn is not None:
                await record_gateway_metric(redis_conn, METRIC_RATE_LIMITED_KEY)
                await record_gateway_event(
                    redis_conn,
                    {
                        "timestamp": now_sec,
                        "identifier": identifier,
                        "method": request.method,
                        "path": request.url.path,
                        "status": 429,
                        "latency_ms": round((time.perf_counter() - req_start) * 1000, 3),
                        "ml_score": None,
                        "top_signal": "short_circuit_429",
                        "verdict": "rate_limited",
                    },
                )
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "error": "Rate limit exceeded",
                    "retry_after": cached_retry,
                },
                headers={
                    "Retry-After": str(cached_retry),
                    "X-RateLimit-Limit": str(max_requests),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(cached_retry),
                },
            )

        now_ms = int(now_sec * 1000)
        member_id = f"{now_ms}:{uuid.uuid4().hex[:8]}"

        try:
            allowed, remaining, retry_after = await check_rate_limit(
                identifier=identifier,
                now_ms=now_ms,
                window_ms=window_ms,
                limit=max_requests,
                member_id=member_id,
            )
        except Exception as exc:
            logger.error(f"Rate limiting evaluation failed: {exc}", exc_info=True)
            # Fail-open with warning if Redis is temporarily unreachable
            response = await call_next(request)
            response.headers["X-RateLimit-Error"] = "Service Degraded"
            return response

        if not allowed:
            _record_short_circuit(identifier, retry_after, now_sec)
            if redis_conn is not None:
                await record_gateway_metric(redis_conn, METRIC_RATE_LIMITED_KEY)
                await record_gateway_event(
                    redis_conn,
                    {
                        "timestamp": now_sec,
                        "identifier": identifier,
                        "method": request.method,
                        "path": request.url.path,
                        "status": 429,
                        "latency_ms": round((time.perf_counter() - req_start) * 1000, 3),
                        "ml_score": None,
                        "top_signal": "sliding_window_quota",
                        "verdict": "rate_limited",
                    },
                )
            logger.warning(
                f"Rate limit exceeded for {identifier} on {request.method} {request.url.path}. "
                f"Retry after: {retry_after}s"
            )
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "error": "Rate limit exceeded",
                    "retry_after": retry_after,
                },
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(max_requests),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(retry_after),
                },
            )

        # Tier 1 Probe Guard (stateless signature check): block automated bot exploit probes
        # on Request #1 before upstream call_next (zero ML inference, zero telemetry read)
        try:
            probe_ttl = await check_tier1_probe_guard(
                identifier=identifier,
                url_path=request.url.path,
                user_agent=request.headers.get("user-agent", ""),
                redis_conn=redis_conn,
                block_ttl_seconds=ml_block_ttl,
            )
        except Exception as exc:
            logger.debug(f"Tier 1 probe guard skipped: {exc}")
            probe_ttl = None

        if probe_ttl is not None:
            if redis_conn is not None:
                await record_gateway_event(
                    redis_conn,
                    {
                        "timestamp": now_sec,
                        "identifier": identifier,
                        "method": request.method,
                        "path": request.url.path,
                        "status": 403,
                        "latency_ms": round((time.perf_counter() - req_start) * 1000, 3),
                        "ml_score": 1.0,
                        "top_signal": "tier1_bot_probe_signature",
                        "verdict": "blocked",
                    },
                )
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={
                    "error": "Access forbidden: automated abuse detected",
                    "retry_after": probe_ttl,
                },
                headers={"Retry-After": str(probe_ttl)},
            )

        # Quota available: continue pipeline
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(max_requests)
        response.headers["X-RateLimit-Remaining"] = str(remaining)

        # Tier 2 Post-Response Async ML Engine: runs once per request with full 14 features
        ml_detector = getattr(request.app.state, "ml_detector", None) if ml_enabled else None
        bg = BackgroundTasks()
        if response.background is not None:
            bg.tasks.append(response.background)
        if redis_conn is not None:
            bg.add_task(record_gateway_metric, redis_conn, METRIC_ALLOWED_KEY)
        if ml_detector is not None:
            content_len = response.headers.get("content-length")
            resp_size = int(content_len) if content_len and content_len.isdigit() else 0
            telemetry = RequestTelemetry.from_http(
                identifier=identifier,
                method=request.method,
                url_path=request.url.path,
                query=request.url.query,
                user_agent=request.headers.get("user-agent", ""),
                status_code=response.status_code,
                response_size=resp_size,
                timestamp_sec=now_sec,
            )
            bg.add_task(
                inspect_and_mitigate,
                ml_detector,
                telemetry,
                block_ttl_seconds=ml_block_ttl,
                min_requests_for_block=ml_min_reqs,
            )
        elif redis_conn is not None:
            bg.add_task(
                record_gateway_event,
                redis_conn,
                {
                    "timestamp": now_sec,
                    "identifier": identifier,
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "latency_ms": round((time.perf_counter() - req_start) * 1000, 3),
                    "ml_score": None,
                    "top_signal": "ml_disabled",
                    "verdict": "allowed",
                },
            )
        if bg.tasks:
            response.background = bg

        return response


async def rate_limit_dependency(
    request: Request,
    max_requests: Optional[int] = None,
    window_seconds: Optional[int] = None,
) -> dict:
    """
    FastAPI dependency version for granular per-route rate limiting.
    """
    limit = max_requests or settings.RATE_LIMIT_MAX_REQUESTS
    window_sec = window_seconds or settings.RATE_LIMIT_WINDOW_SECONDS
    window_ms = window_sec * 1000

    identifier = get_client_identifier(request)
    now_sec = time.time()

    # In-memory short-circuit check
    cached_retry = _get_short_circuit_retry(identifier, now_sec)
    if cached_retry is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error": "Rate limit exceeded",
                "retry_after": cached_retry,
            },
            headers={
                "Retry-After": str(cached_retry),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )

    now_ms = int(now_sec * 1000)
    member_id = f"{now_ms}:{uuid.uuid4().hex[:8]}"

    allowed, remaining, retry_after = await check_rate_limit(
        identifier=identifier,
        now_ms=now_ms,
        window_ms=window_ms,
        limit=limit,
        member_id=member_id,
    )

    if not allowed:
        _record_short_circuit(identifier, retry_after, now_sec)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error": "Rate limit exceeded",
                "retry_after": retry_after,
            },
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )

    return {
        "identifier": identifier,
        "limit": limit,
        "remaining": remaining,
    }
