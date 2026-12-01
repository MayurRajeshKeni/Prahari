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
from backend.ml_integration import AbuseDetector, RequestTelemetry, inspect_and_mitigate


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


class InMemoryAsyncRedisMock:
    """Minimal async Redis mock supporting pipeline ops used by ml_integration."""

    def __init__(self):
        self.kv = {}
        self.ttls = {}
        self.hashes = {}
        self.lists = {}

    def pipeline(self):
        return _MockPipeline(self)

    async def incr(self, key: str):
        self.kv[key] = str(int(self.kv.get(key, 0)) + 1)
        return int(self.kv[key])

    async def scan(self, cursor=0, match="*", count=100):
        prefix = match.rstrip("*")
        keys = [k for k in self.kv if k.startswith(prefix)]
        return 0, keys


class _MockPipeline:
    def __init__(self, store: InMemoryAsyncRedisMock):
        self.store = store
        self.ops = []

    def exists(self, key):
        self.ops.append(("exists", key))
        return self

    def ttl(self, key):
        self.ops.append(("ttl", key))
        return self

    def get(self, key):
        self.ops.append(("get", key))
        return self

    def set(self, key, val, ex=None):
        self.ops.append(("setex", key, ex or 0, val))
        return self

    def setex(self, key, ttl, val):
        self.ops.append(("setex", key, ttl, val))
        return self

    def incr(self, key):
        self.ops.append(("incr", key))
        return self

    def hgetall(self, key):
        self.ops.append(("hgetall", key))
        return self

    def lrange(self, key, start, end):
        self.ops.append(("lrange", key, start, end))
        return self

    def hset(self, key, mapping):
        self.ops.append(("hset", key, mapping))
        return self

    def expire(self, key, ttl):
        self.ops.append(("expire", key, ttl))
        return self

    def lpush(self, key, val):
        self.ops.append(("lpush", key, val))
        return self

    def ltrim(self, key, start, end):
        self.ops.append(("ltrim", key, start, end))
        return self

    async def execute(self):
        results = []
        for op in self.ops:
            cmd = op[0]
            if cmd == "exists":
                results.append(1 if op[1] in self.store.kv else 0)
            elif cmd == "ttl":
                results.append(self.store.ttls.get(op[1], -2))
            elif cmd == "get":
                results.append(self.store.kv.get(op[1]))
            elif cmd == "setex":
                self.store.kv[op[1]] = op[3]
                self.store.ttls[op[1]] = op[2]
                results.append(True)
            elif cmd == "incr":
                val = int(self.store.kv.get(op[1], 0)) + 1
                self.store.kv[op[1]] = str(val)
                results.append(val)
            elif cmd == "hgetall":
                results.append(dict(self.store.hashes.get(op[1], {})))
            elif cmd == "lrange":
                lst = self.store.lists.get(op[1], [])
                results.append(lst[op[2] : op[3] + 1])
            elif cmd == "hset":
                h = self.store.hashes.setdefault(op[1], {})
                h.update(op[2])
                results.append(len(op[2]))
            elif cmd == "expire":
                results.append(True)
            elif cmd == "lpush":
                lst = self.store.lists.setdefault(op[1], [])
                lst.insert(0, op[2])
                results.append(len(lst))
            elif cmd == "ltrim":
                lst = self.store.lists.get(op[1], [])
                self.store.lists[op[1]] = lst[op[2] : op[3] + 1]
                results.append(True)
        return results


def test_abuse_detector_loads_and_distinguishes_traffic():
    detector = AbuseDetector.load(settings.MODEL_PATH, settings.FEATURE_METADATA_PATH)
    assert detector.get_status()["loaded"] is True
    assert detector.get_status()["num_features"] == 14

    benign_tel = RequestTelemetry.from_http(
        identifier="ip:192.168.1.10",
        method="GET",
        url_path="/index.html",
        query="",
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0",
        status_code=200,
        response_size=4500,
    )
    benign_vec = detector.build_feature_vector(
        detector.extract_static_features(benign_tel),
        {
            "request_velocity": 5.0,
            "requests_per_ip": 3.0,
            "ip_4xx_ratio": 0.0,
            "ip_404_ratio": 0.0,
            "url_path_entropy": 1.0,
        },
    )
    assert detector.predict_bot_probability(benign_vec) < 0.1

    bot_tel = RequestTelemetry.from_http(
        identifier="ip:203.0.113.99",
        method="GET",
        url_path="/wp-login.php",
        query="id=42",
        user_agent="curl/8.4.0",
        status_code=404,
        response_size=250,
    )
    bot_vec = detector.build_feature_vector(
        detector.extract_static_features(bot_tel),
        {
            "request_velocity": 0.08,
            "requests_per_ip": 15.0,
            "ip_4xx_ratio": 0.8,
            "ip_404_ratio": 0.6,
            "url_path_entropy": 3.2,
        },
    )
    assert detector.predict_bot_probability(bot_vec) > 0.9


def test_async_inspect_and_mitigate_blocks_after_min_requests():
    detector = AbuseDetector.load(settings.MODEL_PATH, settings.FEATURE_METADATA_PATH)
    mock_redis = InMemoryAsyncRedisMock()

    async def run_sequence():
        base_ts = time.time()
        results = []
        for i in range(4):
            tel = RequestTelemetry.from_http(
                identifier="ip:198.51.100.77",
                method="GET",
                url_path=f"/probe/{i}",
                query="",
                user_agent="python-requests/2.31.0",
                status_code=404,
                response_size=200,
                timestamp_sec=base_ts + i * 0.1,
            )
            res = await inspect_and_mitigate(
                detector,
                tel,
                redis_conn=mock_redis,
                block_ttl_seconds=120,
                min_requests_for_block=3,
            )
            results.append(res)
        return results

    results = asyncio.run(run_sequence())
    # First 2 requests should not trigger block because min_requests_for_block=3
    assert results[0]["blocked"] is False
    assert results[1]["blocked"] is False
    # 3rd request crosses min_requests_for_block and triggers Redis blocklist
    assert results[2]["blocked"] is True
    assert "blocklist:ip:198.51.100.77" in mock_redis.kv


@requires_live_redis
def test_live_gateway_ml_dynamic_blocking_end_to_end():
    clear_local_block_cache()
    bot_ip = f"203.0.113.{uuid.uuid4().hex[:8]}"
    benign_ip = f"192.168.50.{uuid.uuid4().hex[:8]}"

    with TestClient(live_app) as client:
        health = client.get("/health").json()
        assert health["ml_model"]["loaded"] is True
        assert health["ml_model"]["num_features"] == 14
        assert "inline_threshold" not in health["ml_model"]

        # Benign traffic stays allowed
        for _ in range(3):
            r = client.get(
                "/api/v1/ping",
                headers={
                    "X-Forwarded-For": benign_ip,
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                },
            )
            assert r.status_code == 200

        # Stealthy scraper (spoofed UA) sending 404 probes passes Tier 1 for requests #1..#3,
        # gets scored once post-response by Tier 2, and is blacklisted into Redis on request #3
        for idx in range(settings.ML_MIN_REQUESTS_FOR_BLOCK):
            r = client.get(
                f"/nonexistent-probe-{uuid.uuid4().hex[:6]}-{idx}",
                headers={
                    "X-Forwarded-For": bot_ip,
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                },
            )
            assert r.status_code == 404

        # Request #4+ from flagged IP is stopped immediately by Tier 1 early gate (HTTP 403)
        blocked_resp = client.get(
            "/api/v1/data",
            headers={
                "X-Forwarded-For": bot_ip,
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            },
        )
        assert blocked_resp.status_code == 403
        assert "forbidden" in blocked_resp.json()["error"].lower()
        assert int(blocked_resp.headers["Retry-After"]) >= 1

        sec_status = client.get("/api/v1/security/status").json()
        assert sec_status["active_blocklist_count"] >= 1
        assert any(
            entry["identifier"] == f"ip:{bot_ip}" for entry in sec_status["active_blocklist"]
        )


@requires_live_redis
def test_tier1_inline_gate_blocks_bot_probe_on_first_request_before_upstream():
    clear_local_block_cache()
    upstream_hits = 0

    probe_app = FastAPI(lifespan=lifespan)
    probe_app.add_middleware(RateLimitMiddleware, max_requests=50, window_seconds=60)

    @probe_app.get("/{full_path:path}")
    async def catch_all(full_path: str):
        nonlocal upstream_hits
        upstream_hits += 1
        return {"ok": True, "path": full_path}

    attacker_ip = f"198.51.100.{uuid.uuid4().hex[:8]}"
    human_ip = f"192.168.77.{uuid.uuid4().hex[:8]}"

    with TestClient(probe_app) as client:
        # 1. Blatant bot probe (/.env with curl UA) must be severed inline on Request #1
        resp = client.get(
            "/.env",
            headers={
                "X-Forwarded-For": attacker_ip,
                "User-Agent": "curl/8.4.0",
            },
        )
        assert resp.status_code == 403
        assert upstream_hits == 0

        # 2. Normal human browser passes through to upstream
        human_resp = client.get(
            "/api/v1/ping",
            headers={
                "X-Forwarded-For": human_ip,
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0",
            },
        )
        assert human_resp.status_code == 200
        assert upstream_hits == 1
