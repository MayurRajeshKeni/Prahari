"""
Asynchronous Python Load & Concurrency Benchmark for Project Prahari.

Runs three real workload scenarios against FastAPI + live Redis (in-process ASGI
or a live running server URL via --url) without requiring external binaries:
  1. Distributed benign traffic across rotating IPs (throughput + p50/p95/p99 latency)
  2. Single-IP concurrency burst verifying atomic Lua ZSET quota enforcement (0 leakage)
  3. Automated Tier 1 bot probe flood verifying instant HTTP 403 blocklisting

Usage:
  python scripts/benchmark_gateway.py
  python scripts/benchmark_gateway.py --url http://127.0.0.1:8000 --requests 2000 --concurrency 80
"""

import argparse
import asyncio
import logging
import math
import statistics
import time
import uuid
from typing import Dict, List

import httpx

from backend.config import settings
from backend.main import app, lifespan
from backend.middleware.rate_limiter import clear_local_block_cache
from backend.redis_client.client import get_redis


def _percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, math.ceil(pct * len(sorted_vals)) - 1))
    return sorted_vals[idx]


async def run_benchmark(base_url: str | None, total_benign: int, concurrency: int) -> Dict[str, object]:
    clear_local_block_cache()
    run_tag = uuid.uuid4().hex[:6]
    sem = asyncio.Semaphore(concurrency)

    if base_url:
        client_cm = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=10.0)
        lifespan_cm = None
    else:
        lifespan_cm = lifespan(app)
        client_cm = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://prahari-bench.local",
            timeout=10.0,
        )

    if lifespan_cm is not None:
        await lifespan_cm.__aenter__()

    try:
        async with client_cm as client:
            latencies_ms: List[float] = []
            benign_statuses: Dict[int, int] = {}

            async def _benign_call(idx: int) -> None:
                async with sem:
                    ip = f"10.77.{(idx // 250) % 200}.{idx % 250 + 1}"
                    t0 = time.perf_counter()
                    resp = await client.get(
                        "/api/v1/ping",
                        headers={
                            "X-Forwarded-For": ip,
                            "User-Agent": "Mozilla/5.0",
                        },
                    )
                    latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                    benign_statuses[resp.status_code] = benign_statuses.get(resp.status_code, 0) + 1

            t_start = time.perf_counter()
            await asyncio.gather(*(_benign_call(i) for i in range(total_benign)))
            elapsed = time.perf_counter() - t_start

            # Scenario 2: Single-IP Atomic Concurrency Burst
            max_quota = int((getattr(app.state, "gateway_config", None) or {}).get("rate_limit_max_requests", settings.RATE_LIMIT_MAX_REQUESTS))
            burst_total = max_quota + 50
            burst_key = f"bench-burst-{run_tag}"
            burst_statuses: Dict[int, int] = {}

            async def _burst_call() -> None:
                resp = await client.get("/api/v1/data", headers={"X-API-Key": burst_key})
                burst_statuses[resp.status_code] = burst_statuses.get(resp.status_code, 0) + 1

            await asyncio.gather(*(_burst_call() for _ in range(burst_total)))
            burst_allowed = burst_statuses.get(200, 0)
            burst_limited = burst_statuses.get(429, 0)
            quota_leakage = max(0, burst_allowed - max_quota)

            # Scenario 3: Tier 1 Probe Guard
            bot_key = f"bench-bot-{run_tag}"
            bot_statuses: List[int] = []
            for _ in range(5):
                r = await client.get(
                    "/.env",
                    headers={"X-API-Key": bot_key, "User-Agent": "curl/8.4.0"},
                )
                bot_statuses.append(r.status_code)

            # Cleanup synthetic benchmark Redis blocklist/quota keys
            try:
                redis_conn = get_redis()
                await redis_conn.delete(f"blocklist:key:{bot_key}", f"rate_limit:key:{burst_key}")
            except Exception:
                pass

            sorted_lats = sorted(latencies_ms)
            throughput = total_benign / max(0.001, elapsed)
            return {
                "benign_requests": total_benign,
                "concurrency": concurrency,
                "elapsed_sec": round(elapsed, 3),
                "throughput_rps": round(throughput, 1),
                "p50_ms": round(statistics.median(sorted_lats), 2),
                "p95_ms": round(_percentile(sorted_lats, 0.95), 2),
                "p99_ms": round(_percentile(sorted_lats, 0.99), 2),
                "benign_statuses": benign_statuses,
                "burst_quota_limit": max_quota,
                "burst_sent": burst_total,
                "burst_200": burst_allowed,
                "burst_429": burst_limited,
                "quota_leakage": quota_leakage,
                "bot_probe_statuses": bot_statuses,
            }
    finally:
        if lifespan_cm is not None:
            await lifespan_cm.__aexit__(None, None, None)


def main() -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(description="Benchmark Project Prahari Gateway")
    parser.add_argument("--url", default=None, help="Live gateway URL (default: in-process ASGI app)")
    parser.add_argument("--requests", type=int, default=1500, help="Distributed benign requests")
    parser.add_argument("--concurrency", type=int, default=60, help="Max concurrent requests")
    args = parser.parse_args()

    res = asyncio.run(run_benchmark(args.url, args.requests, args.concurrency))
    print("\n=== Project Prahari Async Benchmark Results ===")
    for k, v in res.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
