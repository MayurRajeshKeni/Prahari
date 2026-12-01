import asyncio
import time
import uuid

import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.config import settings
from backend.main import app as live_app, lifespan
from backend.middleware.rate_limiter import RateLimitMiddleware, clear_local_block_cache
from backend.redis_client.client import check_rate_limit, close_redis, init_redis
from backend.routes.api import router as api_router


def _is_redis_available() -> bool:
    try:
        client = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5)
        return client.ping() is True
    except Exception:
        return False


requires_live_redis = pytest.mark.skipif(
    not _is_redis_available(),
    reason=f"Live Redis not reachable at {settings.REDIS_URL}",
)


@requires_live_redis
def test_live_gateway_health_and_quota_tracking():
    clear_local_block_cache()
    test_ip = f"10.250.{int(time.time()) % 250}.1"
    headers = {"X-Forwarded-For": test_ip}

    with TestClient(live_app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        health_body = health.json()
        assert health_body["status"] == "healthy"
        assert health_body["redis"]["connected"] is True

        ping = client.get("/api/v1/ping", headers=headers)
        assert ping.status_code == 200
        assert ping.json() == {"message": "pong"}
        assert int(ping.headers["X-RateLimit-Limit"]) == settings.RATE_LIMIT_MAX_REQUESTS

        quota = client.get("/api/v1/quota", headers=headers)
        assert quota.status_code == 200
        quota_body = quota.json()
        assert quota_body["current_requests"] >= 2
        assert quota_body["remaining_quota"] == settings.RATE_LIMIT_MAX_REQUESTS - quota_body["current_requests"]


@requires_live_redis
def test_live_redis_lua_enforces_429_and_recovers():
    clear_local_block_cache()
    test_ip = f"10.251.{uuid.uuid4().hex[:4]}"
    headers = {"X-Forwarded-For": test_ip}

    tight_app = FastAPI(lifespan=lifespan)
    tight_app.add_middleware(RateLimitMiddleware, max_requests=3, window_seconds=2)
    tight_app.include_router(api_router)

    try:
        with TestClient(tight_app) as client:
            # Isolate Phase 2 rate-limit test from Phase 3 ML dynamic blocking
            tight_app.state.ml_detector = None
            for expected_rem in (2, 1, 0):
                resp = client.get("/api/v1/data", headers=headers)
                assert resp.status_code == 200
                assert resp.headers["X-RateLimit-Remaining"] == str(expected_rem)

            blocked = client.get("/api/v1/data", headers=headers)
            assert blocked.status_code == 429
            assert blocked.json()["error"] == "Rate limit exceeded"
            assert int(blocked.headers["Retry-After"]) >= 1

            # Wait for 2s sliding window + short-circuit cache to expire and verify recovery
            time.sleep(2.2)
            recovered = client.get("/api/v1/data", headers=headers)
            assert recovered.status_code == 200
            assert recovered.headers["X-RateLimit-Remaining"] == "2"
    finally:
        clear_local_block_cache()


@requires_live_redis
def test_live_redis_lua_zero_concurrency_leakage():
    clear_local_block_cache()
    identifier = f"ip:conc-{uuid.uuid4().hex[:8]}"
    limit = 10
    total_concurrent = 40

    async def burst():
        await init_redis()
        try:
            now_ms = int(time.time() * 1000)
            results = await asyncio.gather(
                *[
                    check_rate_limit(
                        identifier=identifier,
                        now_ms=now_ms,
                        window_ms=10_000,
                        limit=limit,
                        member_id=f"{now_ms}-{i}-{uuid.uuid4().hex[:6]}",
                    )
                    for i in range(total_concurrent)
                ]
            )
            allowed_count = sum(1 for allowed, _, _ in results if allowed)
            rejected_count = sum(1 for allowed, _, _ in results if not allowed)
            assert allowed_count == limit
            assert rejected_count == total_concurrent - limit
        finally:
            await close_redis()

    asyncio.run(burst())
