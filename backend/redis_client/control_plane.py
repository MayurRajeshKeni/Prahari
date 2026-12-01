import asyncio
import json
import logging
from typing import Any, Dict, Optional

from backend.config import settings
from backend.middleware.rate_limiter import clear_local_block_cache, remove_local_block_entry

logger = logging.getLogger("prahari.control_plane")

GATEWAY_CONFIG_KEY = "gateway:config"
CONTROL_CHANNEL = "prahari:control_channel"


def get_recommended_settings() -> Dict[str, Any]:
    """Return recommended gateway defaults anchored on settings and calibrated feature_metadata.json."""
    calibrated_threshold = 0.7558
    calibrated_min_reqs = settings.ML_MIN_REQUESTS_FOR_BLOCK
    if settings.FEATURE_METADATA_PATH.exists():
        try:
            with open(settings.FEATURE_METADATA_PATH, "r", encoding="utf-8") as f:
                meta = json.load(f)
            calibrated_threshold = float(meta.get("threshold", calibrated_threshold))
            calibrated_min_reqs = int(meta.get("min_requests_for_block", calibrated_min_reqs))
        except Exception:
            pass
    if settings.ML_BLOCK_THRESHOLD:
        calibrated_threshold = float(settings.ML_BLOCK_THRESHOLD)

    return {
        "rate_limit_max_requests": settings.RATE_LIMIT_MAX_REQUESTS,
        "rate_limit_window_seconds": settings.RATE_LIMIT_WINDOW_SECONDS,
        "ml_enabled": settings.ML_ENABLED,
        "ml_threshold": calibrated_threshold,
        "ml_block_ttl_seconds": settings.ML_BLOCK_TTL_SECONDS,
        "ml_min_requests_for_block": calibrated_min_reqs,
        "upstream_base_url": settings.UPSTREAM_BASE_URL,
    }


def apply_gateway_config(app: Any, config: Dict[str, Any]) -> Dict[str, Any]:
    """Apply gateway_config dict onto app.state and live ML detector."""
    merged = {**get_recommended_settings(), **(config or {})}
    app.state.gateway_config = merged

    ml_detector = getattr(app.state, "ml_detector", None)
    if ml_detector is not None:
        ml_detector.threshold = float(merged["ml_threshold"])
        ml_detector.min_requests_for_block = int(merged["ml_min_requests_for_block"])

    return merged


async def load_persisted_config(
    redis_conn: Optional[Any], defaults: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Load persisted gateway settings from Redis, falling back to recommended defaults."""
    base = dict(defaults or get_recommended_settings())
    if redis_conn is None:
        return base
    try:
        raw = await redis_conn.get(GATEWAY_CONFIG_KEY)
        if raw:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                for key in base:
                    if key in parsed and parsed[key] is not None:
                        base[key] = parsed[key]
    except Exception as exc:
        logger.debug(f"Could not load persisted gateway config from Redis: {exc}")
    return base


async def save_persisted_config(redis_conn: Optional[Any], config: Dict[str, Any]) -> bool:
    """Persist runtime gateway configuration to Redis so settings survive restarts."""
    if redis_conn is None:
        return False
    try:
        await redis_conn.set(GATEWAY_CONFIG_KEY, json.dumps(config))
        return True
    except Exception as exc:
        logger.warning(f"Failed to persist gateway config to Redis: {exc}")
        return False


async def delete_persisted_config(redis_conn: Optional[Any]) -> bool:
    """Delete persisted gateway config overrides from Redis."""
    if redis_conn is None:
        return False
    try:
        await redis_conn.delete(GATEWAY_CONFIG_KEY)
        return True
    except Exception as exc:
        logger.warning(f"Failed to delete persisted gateway config from Redis: {exc}")
        return False


async def publish_control_event(redis_conn: Optional[Any], payload: Dict[str, Any]) -> None:
    """Broadcast cache-invalidation / config-reload events to all gateway worker processes."""
    if redis_conn is None:
        return
    try:
        await redis_conn.publish(CONTROL_CHANNEL, json.dumps(payload))
    except Exception as exc:
        logger.debug(f"Failed to publish control-plane event: {exc}")


async def control_plane_listener(app: Any) -> None:
    """
    Subscribe to Redis Pub/Sub control channel so multi-worker deployments immediately
    sync local 429 block cache evictions and live config updates across all workers.
    """
    from backend.redis_client.client import get_redis

    pubsub = None
    try:
        redis_conn = get_redis()
        pubsub = redis_conn.pubsub()
        await pubsub.subscribe(CONTROL_CHANNEL)

        async for message in pubsub.listen():
            if message is None or message.get("type") != "message":
                continue
            raw_data = message.get("data")
            try:
                event = json.loads(raw_data)
            except Exception:
                continue

            action = event.get("action")
            if action == "remove_block":
                identifier = event.get("identifier")
                if identifier:
                    remove_local_block_entry(identifier)
            elif action == "clear_block_cache":
                clear_local_block_cache()
            elif action == "reload_config":
                persisted = await load_persisted_config(redis_conn, get_recommended_settings())
                apply_gateway_config(app, persisted)
                clear_local_block_cache()
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.debug(f"Control-plane Pub/Sub listener stopped: {exc}")
    finally:
        if pubsub is not None:
            try:
                await pubsub.unsubscribe(CONTROL_CHANNEL)
                await pubsub.aclose()
            except Exception:
                pass

