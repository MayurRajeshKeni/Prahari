import hmac
import json
import logging
import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from backend.config import BASE_DIR, settings
from backend.middleware.rate_limiter import clear_local_block_cache, remove_local_block_entry
from backend.ml_integration import (
    block_identifier,
    flush_blocklist,
    get_security_metrics,
    unblock_identifier,
)
from backend.ml_integration.redis_telemetry import (
    EVENTS_KEY,
    ML_LATENCIES_KEY,
    TS_PREFIX,
)
from backend.redis_client.client import get_redis
from backend.redis_client.control_plane import (
    apply_gateway_config,
    delete_persisted_config,
    get_recommended_settings,
    publish_control_event,
    save_persisted_config,
)

logger = logging.getLogger("prahari.dashboard_api")


async def require_admin_auth(request: Request) -> None:
    """Enforce X-Admin-Key or Bearer token auth when ADMIN_API_KEY is configured."""
    expected = settings.ADMIN_API_KEY.strip()
    if not expected:
        return

    provided = request.headers.get("X-Admin-Key", "").strip()
    if not provided:
        auth_header = request.headers.get("Authorization", "").strip()
        if auth_header.lower().startswith("bearer "):
            provided = auth_header[7:].strip()

    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: valid X-Admin-Key header required.",
        )


router = APIRouter(
    prefix="/api",
    tags=["Dashboard"],
    dependencies=[Depends(require_admin_auth)],
)

RANGE_SECONDS = {"5m": 300, "15m": 900, "1h": 3600}
EVAL_METRICS_PATH = BASE_DIR / "models" / "evaluation_metrics.json"


class BlocklistAddRequest(BaseModel):
    ip: str = Field(..., min_length=1, max_length=128)
    ttl_seconds: int = Field(default=300, ge=1, le=86400 * 7)
    reason: str = Field(default="manual_admin_block", min_length=1, max_length=128)


class GatewaySettingsUpdate(BaseModel):
    rate_limit_max_requests: Optional[int] = Field(default=None, ge=1, le=100000)
    rate_limit_window_seconds: Optional[int] = Field(default=None, ge=1, le=86400)
    ml_enabled: Optional[bool] = None
    ml_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    ml_block_ttl_seconds: Optional[int] = Field(default=None, ge=1, le=86400 * 7)
    ml_min_requests_for_block: Optional[int] = Field(default=None, ge=1, le=1000)
    upstream_base_url: Optional[str] = Field(default=None, max_length=512)


def _normalize_identifier(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Identifier/IP cannot be empty.")
    if cleaned.startswith("ip:") or cleaned.startswith("key:"):
        return cleaned
    return f"ip:{cleaned}"


def _load_evaluation_metrics() -> Dict[str, Any]:
    if not EVAL_METRICS_PATH.exists():
        return {}
    try:
        with open(EVAL_METRICS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


async def _read_recent_events(redis_conn: Any, limit: int = 200) -> List[Dict[str, Any]]:
    raw_items = await redis_conn.lrange(EVENTS_KEY, 0, max(0, limit - 1))
    events: List[Dict[str, Any]] = []
    for raw in raw_items:
        try:
            events.append(json.loads(raw))
        except Exception:
            continue
    return events


async def _read_redis_memory(redis_conn: Any) -> Dict[str, Any]:
    try:
        info = await redis_conn.info("memory")
        return {
            "used_memory_human": info.get("used_memory_human", "0B"),
            "used_memory_bytes": int(info.get("used_memory", 0)),
        }
    except Exception:
        return {"used_memory_human": "N/A", "used_memory_bytes": 0}


def _read_pipeline_checkpoints() -> List[Dict[str, Any]]:
    data_dir = BASE_DIR / "data"
    if not data_dir.exists():
        return []
    checkpoints: List[Dict[str, Any]] = []
    for ckpt_file in sorted(data_dir.glob("*.ckpt.json")):
        try:
            with open(ckpt_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            wal_exists = Path(str(ckpt_file).replace(".ckpt.json", ".wal.jsonl")).exists()
            checkpoints.append(
                {
                    "file": ckpt_file.name,
                    "input_path": data.get("input_path", ""),
                    "output_path": data.get("output_path", ""),
                    "log_type": data.get("log_type", "apache_access"),
                    "chunk_size": int(data.get("chunk_size", 10000)),
                    "chunks_processed": int(data.get("chunks_processed", 0)),
                    "total_rows": int(data.get("total_rows", 0)),
                    "input_offset": int(data.get("input_offset", 0)),
                    "output_offset": int(data.get("output_offset", 0)),
                    "last_lsn": int(data.get("last_lsn", 0)),
                    "status": data.get("status", "unknown"),
                    "wal_active": wal_exists,
                    "tracked_ips": len((data.get("ip_state") or {}).get("entries", {})),
                }
            )
        except Exception:
            continue
    return checkpoints


@router.get("/stats")
async def get_dashboard_stats(
    request: Request,
    time_range: str = Query(default="15m", alias="range", pattern="^(5m|15m|1h)$"),
) -> Dict[str, Any]:
    window_sec = RANGE_SECONDS[time_range]
    now = int(time.time())
    eval_metrics = _load_evaluation_metrics()
    ml_detector = getattr(request.app.state, "ml_detector", None)
    ml_status = ml_detector.get_status() if ml_detector is not None else {"loaded": False}

    try:
        redis_conn = get_redis()
    except Exception:
        return {
            "range": time_range,
            "redis_connected": False,
            "totals": {"total": 0, "allowed": 0, "rate_limited": 0, "ml_blocked": 0, "req_per_sec": 0.0},
            "series": [],
            "active_blocklist_count": 0,
            "redis_memory": {"used_memory_human": "N/A", "used_memory_bytes": 0},
            "feature_importances": eval_metrics.get("feature_importances", {}),
            "ml_model": ml_status,
        }

    sec_metrics = await get_security_metrics(redis_conn)
    redis_mem = await _read_redis_memory(redis_conn)
    counters = sec_metrics["counters"]

    # Build 10s-bucketed time series across the requested window (18–30 buckets for clean charts)
    step = 10 if window_sec <= 300 else 30 if window_sec <= 900 else 120
    num_buckets = window_sec // step
    end_bucket = (now // step) * step
    start_bucket = end_bucket - (num_buckets - 1) * step

    # Read all 10s raw buckets inside [start_bucket, end_bucket + step)
    raw_start = (start_bucket // 10) * 10
    raw_end = ((end_bucket + step) // 10) * 10
    raw_keys = [f"{TS_PREFIX}{ts}" for ts in range(raw_start, raw_end, 10)]
    pipe = redis_conn.pipeline()
    for k in raw_keys:
        pipe.hgetall(k)
    raw_results = await pipe.execute()

    bucket_map: Dict[int, Dict[str, int]] = {
        start_bucket + i * step: {"allowed": 0, "rate_limited": 0, "ml_blocked": 0}
        for i in range(num_buckets)
    }
    for ts_val, row in zip(range(raw_start, raw_end, 10), raw_results):
        if not row:
            continue
        target_b = ((ts_val - start_bucket) // step) * step + start_bucket
        if target_b in bucket_map:
            bucket_map[target_b]["allowed"] += int(row.get("allowed", 0))
            bucket_map[target_b]["rate_limited"] += int(row.get("rate_limited", 0))
            bucket_map[target_b]["ml_blocked"] += int(row.get("ml_blocked", 0))

    series = []
    window_total = 0
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    for b_ts in sorted(bucket_map.keys()):
        counts = bucket_map[b_ts]
        window_total += counts["allowed"] + counts["rate_limited"] + counts["ml_blocked"]
        label = datetime.fromtimestamp(b_ts, tz=ist_tz).strftime("%H:%M:%S")
        series.append({"ts": b_ts, "label": label, **counts})

    recent_events = await _read_recent_events(redis_conn, limit=30)
    recent_10s = sum(1 for e in recent_events if (now - float(e.get("timestamp", 0))) <= 10)
    req_per_sec = round(recent_10s / 10.0, 2) if recent_10s else round(window_total / max(1, window_sec), 2)

    total_all = counters["allowed"] + counters["rate_limited"] + counters["ml_blocked"]

    return {
        "range": time_range,
        "redis_connected": True,
        "totals": {
            "total": total_all,
            "allowed": counters["allowed"],
            "rate_limited": counters["rate_limited"],
            "ml_blocked": counters["ml_blocked"],
            "req_per_sec": req_per_sec,
        },
        "series": series,
        "active_blocklist_count": sec_metrics["active_blocklist_count"],
        "redis_memory": redis_mem,
        "feature_importances": eval_metrics.get("feature_importances", {}),
        "ml_model": ml_status,
    }


@router.get("/blocklist")
async def list_blocklist() -> Dict[str, Any]:
    try:
        redis_conn = get_redis()
    except Exception:
        return {
            "count": 0,
            "redis_memory": {"used_memory_human": "N/A", "used_memory_bytes": 0},
            "counters": {"allowed": 0, "rate_limited": 0, "ml_blocked": 0},
            "entries": [],
        }

    sec_metrics = await get_security_metrics(redis_conn)
    redis_mem = await _read_redis_memory(redis_conn)
    entries = sec_metrics["active_blocklist"]
    for entry in entries:
        reason = entry.get("reason", "")
        entry["source"] = "manual" if "manual" in reason else "tier1_probe" if "tier1" in reason else "ml_auto"
    entries.sort(key=lambda e: e.get("blocked_at", 0), reverse=True)

    return {
        "count": len(entries),
        "redis_memory": redis_mem,
        "counters": sec_metrics["counters"],
        "entries": entries,
    }


@router.post("/blocklist", status_code=status.HTTP_201_CREATED)
async def add_blocklist_entry(body: BlocklistAddRequest) -> Dict[str, Any]:
    identifier = _normalize_identifier(body.ip)
    try:
        redis_conn = get_redis()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {exc}")

    await block_identifier(
        redis_conn,
        identifier=identifier,
        score=1.0,
        ttl_seconds=body.ttl_seconds,
        reason=body.reason,
    )
    return {
        "blocked": True,
        "identifier": identifier,
        "ttl_seconds": body.ttl_seconds,
        "reason": body.reason,
    }


@router.delete("/blocklist/{ip}")
async def delete_blocklist_entry(ip: str) -> Dict[str, Any]:
    identifier = _normalize_identifier(ip)
    try:
        redis_conn = get_redis()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {exc}")

    removed = await unblock_identifier(redis_conn, identifier)
    remove_local_block_entry(identifier)
    await publish_control_event(redis_conn, {"action": "remove_block", "identifier": identifier})
    if not removed:
        raise HTTPException(status_code=404, detail=f"Identifier {identifier} is not in blocklist.")
    return {"unblocked": True, "identifier": identifier}


@router.delete("/blocklist")
async def flush_all_blocklist() -> Dict[str, Any]:
    try:
        redis_conn = get_redis()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {exc}")

    removed_count = await flush_blocklist(redis_conn)
    clear_local_block_cache()
    await publish_control_event(redis_conn, {"action": "clear_block_cache"})
    return {"flushed": True, "removed_count": removed_count}


@router.get("/ml/telemetry")
async def get_ml_telemetry(request: Request) -> Dict[str, Any]:
    eval_metrics = _load_evaluation_metrics()
    ml_detector = getattr(request.app.state, "ml_detector", None)
    ml_status = ml_detector.get_status() if ml_detector is not None else {"loaded": False}

    cm = eval_metrics.get("confusion_matrix", [[0, 0], [0, 0]])
    tn, fp = cm[0][0], cm[0][1]
    fn, tp = cm[1][0], cm[1][1]
    fpr = round(fp / max(1, fp + tn), 6)
    bot_report = (eval_metrics.get("classification_report") or {}).get("Bot/Abuse", {})

    latencies: List[float] = []
    events: List[Dict[str, Any]] = []
    counters = {"allowed": 0, "rate_limited": 0, "ml_blocked": 0}
    try:
        redis_conn = get_redis()
        raw_lats = await redis_conn.lrange(ML_LATENCIES_KEY, 0, 199)
        latencies = sorted(float(x) for x in raw_lats)
        events = await _read_recent_events(redis_conn, limit=150)
        sec_metrics = await get_security_metrics(redis_conn)
        counters = sec_metrics["counters"]
    except Exception:
        pass

    p99_ms = 0.0
    p50_ms = 0.0
    if latencies:
        p99_idx = min(len(latencies) - 1, max(0, math.ceil(0.99 * len(latencies)) - 1))
        p50_idx = len(latencies) // 2
        p99_ms = round(latencies[p99_idx], 3)
        p50_ms = round(latencies[p50_idx], 3)

    # 5-bucket score distribution from live scored events
    buckets = [
        {"range": "0.0 - 0.2", "count": 0},
        {"range": "0.2 - 0.4", "count": 0},
        {"range": "0.4 - 0.6", "count": 0},
        {"range": "0.6 - 0.8", "count": 0},
        {"range": "0.8 - 1.0", "count": 0},
    ]
    ml_events = [e for e in events if e.get("ml_score") is not None]
    for ev in ml_events:
        score = float(ev["ml_score"])
        idx = min(4, max(0, int(score * 5)))
        buckets[idx]["count"] += 1

    return {
        "ml_model": ml_status,
        "offline_evaluation": {
            "roc_auc": eval_metrics.get("roc_auc", 0.0),
            "precision": bot_report.get("precision", 0.0),
            "recall": bot_report.get("recall", 0.0),
            "f1_score": bot_report.get("f1-score", 0.0),
            "false_positive_rate": fpr,
            "confusion_matrix": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
            "cross_validation": eval_metrics.get("cross_validation", {}),
        },
        "live_metrics": {
            "inference_p50_ms": p50_ms,
            "inference_p99_ms": p99_ms,
            "samples_scored": len(latencies),
            "ml_blocked_total": counters["ml_blocked"],
        },
        "feature_importances": eval_metrics.get("feature_importances", {}),
        "score_distribution": buckets,
        "recent_classifications": ml_events[:50],
    }


@router.get("/logs/recent")
async def get_recent_logs(
    limit: int = Query(default=100, ge=1, le=500),
    status_filter: str = Query(default="all", alias="status", pattern="^(all|200|429|403|404)$"),
) -> Dict[str, Any]:
    events: List[Dict[str, Any]] = []
    redis_connected = False
    try:
        redis_conn = get_redis()
        redis_connected = True
        events = await _read_recent_events(redis_conn, limit=500)
    except Exception:
        pass

    if status_filter != "all":
        target_code = int(status_filter)
        events = [e for e in events if int(e.get("status", 0)) == target_code]

    checkpoints = _read_pipeline_checkpoints()
    return {
        "redis_connected": redis_connected,
        "count": len(events[:limit]),
        "events": events[:limit],
        "batch_pipeline": {
            "parser_module": "data_pipeline/log_parser.py",
            "chunk_size": 10000,
            "ip_state_lru_capacity": 10000,
            "durability": "Immediate-Update WAL (CRC32 + fsync) + Atomic Checkpoints",
            "checkpoints": checkpoints,
        },
    }


def _settings_payload(request: Request, cfg: Dict[str, Any]) -> Dict[str, Any]:
    ml_detector = getattr(request.app.state, "ml_detector", None)
    return {
        **cfg,
        "upstream_base_url": str(cfg.get("upstream_base_url", "") or ""),
        "proxy_route": "/proxy/{path}",
        "admin_auth_required": bool(settings.ADMIN_API_KEY.strip()),
        "model_path": str(settings.MODEL_PATH.name),
        "model_loaded": ml_detector is not None,
        "num_features": len(ml_detector.feature_columns) if ml_detector else 0,
    }


@router.get("/settings")
async def get_gateway_settings(request: Request) -> Dict[str, Any]:
    gw_cfg = getattr(request.app.state, "gateway_config", None) or get_recommended_settings()
    return _settings_payload(request, gw_cfg)


@router.patch("/settings")
async def update_gateway_settings(
    request: Request,
    payload: GatewaySettingsUpdate,
) -> Dict[str, Any]:
    gw_cfg = getattr(request.app.state, "gateway_config", None) or get_recommended_settings()
    updates = payload.model_dump(exclude_none=True)

    if "upstream_base_url" in updates:
        raw_url = updates["upstream_base_url"].strip().rstrip("/")
        if raw_url:
            parsed = urlparse(raw_url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise HTTPException(
                    status_code=400,
                    detail="upstream_base_url must be empty or a valid http(s):// URL.",
                )
        updates["upstream_base_url"] = raw_url

    applied = apply_gateway_config(request.app, {**gw_cfg, **updates})
    clear_local_block_cache()

    persisted = False
    try:
        redis_conn = get_redis()
        persisted = await save_persisted_config(redis_conn, applied)
        await publish_control_event(redis_conn, {"action": "reload_config"})
    except Exception:
        pass

    logger.info(f"Updated live gateway configuration: {updates} (persisted={persisted})")
    return {
        "updated": True,
        "persisted": persisted,
        **_settings_payload(request, applied),
    }


@router.post("/settings/reset")
async def reset_gateway_settings(request: Request) -> Dict[str, Any]:
    """Reset runtime gateway settings back to recommended defaults and calibrated threshold."""
    defaults = get_recommended_settings()
    applied = apply_gateway_config(request.app, defaults)
    clear_local_block_cache()

    try:
        redis_conn = get_redis()
        await delete_persisted_config(redis_conn)
        await publish_control_event(redis_conn, {"action": "reload_config"})
    except Exception:
        pass

    logger.info("Reset gateway configuration to recommended defaults.")
    return {
        "reset": True,
        **_settings_payload(request, applied),
    }
