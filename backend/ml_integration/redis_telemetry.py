import asyncio
import json
import logging
import time
from typing import Any, Dict, List, Optional

from backend.config import settings
from backend.ml_integration.detector import (
    AbuseDetector,
    RequestTelemetry,
    is_tier1_bot_probe,
    shannon_entropy,
)
from backend.redis_client.client import get_redis

logger = logging.getLogger("prahari.ml.mitigation")

BLOCKLIST_PREFIX = "blocklist:"
STATS_PREFIX = "ml_stats:"
URLS_PREFIX = "ml_urls:"
METRIC_ALLOWED_KEY = "metrics:gateway:allowed"
METRIC_RATE_LIMITED_KEY = "metrics:gateway:rate_limited"
METRIC_ML_BLOCKED_KEY = "metrics:gateway:ml_blocked"
EVENTS_KEY = "metrics:gateway:events"
TS_PREFIX = "metrics:ts:"
ML_LATENCIES_KEY = "metrics:ml:latencies"
URL_WINDOW_SIZE = 64


async def is_identifier_blocked(redis_conn: Any, identifier: str) -> Optional[int]:
    """
    Check Redis dynamic blocklist for an identifier.
    Returns remaining TTL seconds if blocked, else None.
    """
    key = f"{BLOCKLIST_PREFIX}{identifier}"
    pipe = redis_conn.pipeline()
    pipe.exists(key)
    pipe.ttl(key)
    exists, ttl = await pipe.execute()
    if exists:
        return max(1, int(ttl)) if ttl and ttl > 0 else settings.ML_BLOCK_TTL_SECONDS
    return None


async def block_identifier(
    redis_conn: Any,
    identifier: str,
    score: float,
    ttl_seconds: int,
    reason: str = "ml_abuse_detected",
) -> None:
    """Dynamically blacklist an abusive identifier in Redis with automatic TTL expiration."""
    key = f"{BLOCKLIST_PREFIX}{identifier}"
    payload = json.dumps(
        {
            "reason": reason,
            "score": round(score, 6),
            "blocked_at": int(time.time()),
            "ttl_seconds": ttl_seconds,
        }
    )
    pipe = redis_conn.pipeline()
    pipe.set(key, payload, ex=ttl_seconds)
    pipe.incr(METRIC_ML_BLOCKED_KEY)
    await pipe.execute()


async def record_gateway_metric(redis_conn: Any, key: str) -> None:
    """Increment a lightweight gateway counter in Redis without throwing on errors."""
    try:
        await redis_conn.incr(key)
    except Exception:
        pass


def _resolve_top_signal(static: Dict[str, float], behavioral: Dict[str, float]) -> str:
    """Identify the strongest behavioral or static indicator driving the classification."""
    if behavioral.get("ip_404_ratio", 0.0) >= 0.25:
        return "ip_404_ratio"
    if behavioral.get("ip_4xx_ratio", 0.0) >= 0.25:
        return "ip_4xx_ratio"
    if static.get("is_bot_ua", 0.0) >= 1.0:
        return "is_bot_ua"
    if behavioral.get("url_path_entropy", 0.0) >= 2.0:
        return "url_path_entropy"
    if 0.0 < behavioral.get("request_velocity", 0.0) <= 0.5:
        return "request_velocity"
    if static.get("is_static", 0.0) >= 1.0:
        return "is_static"
    return "requests_per_ip"


async def record_gateway_event(redis_conn: Any, event: Dict[str, Any]) -> None:
    """Record a structured gateway event, 10s time-series bucket, and ML latency in Redis."""
    try:
        ts = float(event.get("timestamp") or time.time())
        bucket = int(ts // 10) * 10
        ts_key = f"{TS_PREFIX}{bucket}"
        verdict = event.get("verdict", "allowed")
        field = (
            "rate_limited"
            if verdict == "rate_limited"
            else "ml_blocked"
            if verdict == "blocked"
            else "allowed"
        )

        pipe = redis_conn.pipeline()
        pipe.lpush(EVENTS_KEY, json.dumps(event))
        pipe.ltrim(EVENTS_KEY, 0, 499)
        pipe.expire(EVENTS_KEY, 86400)
        pipe.hincrby(ts_key, field, 1)
        pipe.expire(ts_key, 3600)
        if event.get("inference_ms") is not None:
            pipe.lpush(ML_LATENCIES_KEY, str(event["inference_ms"]))
            pipe.ltrim(ML_LATENCIES_KEY, 0, 199)
            pipe.expire(ML_LATENCIES_KEY, 3600)
        await pipe.execute()
    except Exception:
        pass


async def unblock_identifier(redis_conn: Any, identifier: str) -> bool:
    """Remove an identifier from the Redis dynamic blocklist."""
    key = f"{BLOCKLIST_PREFIX}{identifier}"
    deleted = await redis_conn.delete(key)
    return bool(deleted)


async def flush_blocklist(redis_conn: Any) -> int:
    """Delete all active dynamic blocklist keys from Redis."""
    removed = 0
    cursor = 0
    while True:
        cursor, keys = await redis_conn.scan(cursor=cursor, match=f"{BLOCKLIST_PREFIX}*", count=200)
        if keys:
            removed += int(await redis_conn.delete(*keys))
        if cursor == 0:
            break
    return removed


async def check_tier1_probe_guard(
    identifier: str,
    url_path: str,
    user_agent: str,
    redis_conn: Optional[Any] = None,
    block_ttl_seconds: Optional[int] = None,
) -> Optional[int]:
    """
    Tier 1 Stateless Signature Guard (runs BEFORE upstream call_next):
      Zero ML inference and zero Redis telemetry reads. Only touches Redis to
      persist a blocklist entry if an automated bot UA probes a sensitive path.
    """
    if not is_tier1_bot_probe(url_path, user_agent):
        return None

    ttl = block_ttl_seconds if block_ttl_seconds is not None else settings.ML_BLOCK_TTL_SECONDS
    if redis_conn is not None:
        await block_identifier(
            redis_conn,
            identifier,
            score=1.0,
            ttl_seconds=ttl,
            reason="tier1_bot_probe_signature",
        )
    logger.warning(
        f"Tier 1 Probe Guard: Blocked {identifier} -> {url_path} before upstream (HTTP 403, ttl={ttl}s)"
    )
    return ttl


async def record_and_extract_behavioral_features(
    redis_conn: Any,
    telemetry: RequestTelemetry,
    window_seconds: int,
) -> Dict[str, float]:
    """
    Update distributed per-identifier behavioral state in Redis and compute:
      - request_velocity
      - requests_per_ip
      - ip_4xx_ratio
      - ip_404_ratio
      - url_path_entropy
    """
    stats_key = f"{STATS_PREFIX}{telemetry.identifier}"
    urls_key = f"{URLS_PREFIX}{telemetry.identifier}"

    read_pipe = redis_conn.pipeline()
    read_pipe.hgetall(stats_key)
    read_pipe.lrange(urls_key, 0, URL_WINDOW_SIZE - 2)
    raw_stats, prev_urls = await read_pipe.execute()

    prev_ts_raw = raw_stats.get("last_ts") if raw_stats else None
    prev_total = int(raw_stats.get("total", 0)) if raw_stats else 0
    prev_4xx = int(raw_stats.get("c4xx", 0)) if raw_stats else 0
    prev_404 = int(raw_stats.get("c404", 0)) if raw_stats else 0

    velocity = (
        max(0.0, telemetry.timestamp_sec - float(prev_ts_raw))
        if prev_ts_raw is not None
        else 0.0
    )
    total = prev_total + 1
    is_4xx = 1 if 400 <= telemetry.status_code < 500 else 0
    is_404 = 1 if telemetry.status_code == 404 else 0
    c4xx = prev_4xx + is_4xx
    c404 = prev_404 + is_404

    recent_urls = [telemetry.url] + [str(u) for u in (prev_urls or [])]
    url_entropy = shannon_entropy(recent_urls[:URL_WINDOW_SIZE])

    write_pipe = redis_conn.pipeline()
    write_pipe.hset(
        stats_key,
        mapping={
            "last_ts": str(telemetry.timestamp_sec),
            "total": str(total),
            "c4xx": str(c4xx),
            "c404": str(c404),
        },
    )
    write_pipe.expire(stats_key, window_seconds)
    write_pipe.lpush(urls_key, telemetry.url)
    write_pipe.ltrim(urls_key, 0, URL_WINDOW_SIZE - 1)
    write_pipe.expire(urls_key, window_seconds)
    await write_pipe.execute()

    return {
        "request_velocity": velocity,
        "requests_per_ip": float(total),
        "ip_4xx_ratio": round(c4xx / total, 6),
        "ip_404_ratio": round(c404 / total, 6),
        "url_path_entropy": url_entropy,
    }


async def inspect_and_mitigate(
    detector: AbuseDetector,
    telemetry: RequestTelemetry,
    redis_conn: Optional[Any] = None,
    block_ttl_seconds: Optional[int] = None,
    behavior_window_seconds: Optional[int] = None,
    min_requests_for_block: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """
    Asynchronously extract behavioral features from Redis, score traffic with XGBoost,
    and dynamically blacklist abusive clients in Redis.
    """
    ttl = block_ttl_seconds if block_ttl_seconds is not None else settings.ML_BLOCK_TTL_SECONDS
    window = (
        behavior_window_seconds
        if behavior_window_seconds is not None
        else settings.ML_BEHAVIOR_WINDOW_SECONDS
    )
    min_reqs = (
        min_requests_for_block
        if min_requests_for_block is not None
        else settings.ML_MIN_REQUESTS_FOR_BLOCK
    )

    try:
        conn = redis_conn if redis_conn is not None else get_redis()
    except Exception as exc:
        logger.debug(f"Skipping async ML inspection (Redis unavailable): {exc}")
        return None

    try:
        t0 = time.perf_counter()
        behavioral = await record_and_extract_behavioral_features(conn, telemetry, window)
        static = detector.extract_static_features(telemetry)
        vec = detector.build_feature_vector(static, behavioral)
        prob = await asyncio.to_thread(detector.predict_bot_probability, vec)
        inference_ms = round((time.perf_counter() - t0) * 1000, 3)

        requests_seen = int(behavioral["requests_per_ip"])
        should_block = requests_seen >= min_reqs and prob >= detector.threshold
        top_signal = _resolve_top_signal(static, behavioral)

        if should_block:
            await block_identifier(conn, telemetry.identifier, score=prob, ttl_seconds=ttl)
            logger.warning(
                f"ML Mitigation: Blacklisted {telemetry.identifier} for {ttl}s "
                f"(score={prob:.4f}, requests={requests_seen}, 4xx_ratio={behavioral['ip_4xx_ratio']:.2f}, "
                f"entropy={behavioral['url_path_entropy']:.2f})"
            )

        await record_gateway_event(
            conn,
            {
                "timestamp": telemetry.timestamp_sec,
                "identifier": telemetry.identifier,
                "method": telemetry.method,
                "path": telemetry.url,
                "status": telemetry.status_code,
                "latency_ms": inference_ms,
                "inference_ms": inference_ms,
                "ml_score": round(prob, 4),
                "top_signal": top_signal,
                "4xx_ratio": behavioral["ip_4xx_ratio"],
                "url_entropy": behavioral["url_path_entropy"],
                "verdict": "blocked" if should_block else "allowed",
            },
        )

        return {
            "identifier": telemetry.identifier,
            "score": prob,
            "requests_per_ip": requests_seen,
            "blocked": should_block,
            "inference_ms": inference_ms,
        }
    except Exception as exc:
        logger.error(f"Async ML inspection failed for {telemetry.identifier}: {exc}", exc_info=True)
        return None


async def get_security_metrics(redis_conn: Any) -> Dict[str, Any]:
    """Retrieve active dynamic blocklist entries and traffic counters from Redis."""
    pipe = redis_conn.pipeline()
    pipe.get(METRIC_ALLOWED_KEY)
    pipe.get(METRIC_RATE_LIMITED_KEY)
    pipe.get(METRIC_ML_BLOCKED_KEY)
    allowed_raw, rate_limited_raw, ml_blocked_raw = await pipe.execute()

    active_blocks: List[Dict[str, Any]] = []
    cursor = 0
    while True:
        cursor, keys = await redis_conn.scan(cursor=cursor, match=f"{BLOCKLIST_PREFIX}*", count=100)
        for key in keys:
            val, ttl = await redis_conn.pipeline().get(key).ttl(key).execute()
            entry: Dict[str, Any] = {
                "identifier": str(key).removeprefix(BLOCKLIST_PREFIX),
                "ttl_seconds": max(0, int(ttl)) if ttl else 0,
            }
            if val:
                try:
                    entry.update(json.loads(val))
                except json.JSONDecodeError:
                    pass
            active_blocks.append(entry)
            if len(active_blocks) >= 100:
                break
        if cursor == 0 or len(active_blocks) >= 100:
            break

    return {
        "counters": {
            "allowed": int(allowed_raw or 0),
            "rate_limited": int(rate_limited_raw or 0),
            "ml_blocked": int(ml_blocked_raw or 0),
        },
        "active_blocklist_count": len(active_blocks),
        "active_blocklist": active_blocks,
    }
