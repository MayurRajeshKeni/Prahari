import dataclasses
import json
import logging
import math
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import xgboost as xgb

logger = logging.getLogger("prahari.ml")

STATIC_EXT_PATTERN = re.compile(r"\.(?:css|js|png|jpg|jpeg|gif|ico|woff|svg)$", re.IGNORECASE)
BOT_UA_PATTERN = re.compile(r"bot|crawler|spider|scraper|python|curl|wget|go-http", re.IGNORECASE)
MOBILE_UA_PATTERN = re.compile(r"mobile|android|iphone", re.IGNORECASE)
SENSITIVE_PROBE_PATTERN = re.compile(
    r"(?:^|/)(?:\.env|\.git|wp-login\.php|wp-admin|phpmyadmin|admin/login\.php)(?:/|$|\?)",
    re.IGNORECASE,
)


def is_sensitive_probe_path(url_path: str) -> bool:
    """Return True if url_path targets a high-signal exploit/CMS probe endpoint."""
    return bool(SENSITIVE_PROBE_PATTERN.search(url_path or ""))


def is_tier1_bot_probe(url_path: str, user_agent: str) -> bool:
    """Tier 1 stateless signature guard: matches automated UA hitting sensitive probe paths."""
    return bool(BOT_UA_PATTERN.search(user_agent or "") and is_sensitive_probe_path(url_path))


def shannon_entropy(items: List[str]) -> float:
    """Compute Shannon entropy (in bits) over a window of URL strings."""
    n = len(items)
    if n <= 1:
        return 0.0
    counts = Counter(items)
    entropy = 0.0
    for count in counts.values():
        p = count / n
        entropy -= p * math.log2(p)
    return round(entropy, 6)


@dataclasses.dataclass(frozen=True)
class RequestTelemetry:
    """Lightweight immutable snapshot of request/response metadata for async ML scoring."""

    identifier: str
    method: str
    url: str
    url_path: str
    has_query: int
    user_agent: str
    status_code: int
    response_size: int
    timestamp_sec: float
    hour_utc: int

    @classmethod
    def from_http(
        cls,
        identifier: str,
        method: str,
        url_path: str,
        query: str,
        user_agent: str,
        status_code: int,
        response_size: int,
        timestamp_sec: Optional[float] = None,
    ) -> "RequestTelemetry":
        ts = timestamp_sec if timestamp_sec is not None else datetime.now(timezone.utc).timestamp()
        hour_utc = datetime.fromtimestamp(ts, tz=timezone.utc).hour
        full_url = f"{url_path}?{query}" if query else url_path
        return cls(
            identifier=identifier,
            method=method,
            url=full_url[:128],
            url_path=url_path,
            has_query=1 if query else 0,
            user_agent=user_agent,
            status_code=status_code,
            response_size=max(0, int(response_size)),
            timestamp_sec=ts,
            hour_utc=hour_utc,
        )


class AbuseDetector:
    """
    Loads the trained XGBoost model and feature metadata into memory once on startup
    and scores live HTTP traffic vectors without disk I/O or Pandas overhead.
    """

    def __init__(
        self,
        model: xgb.XGBClassifier,
        feature_columns: List[str],
        threshold: float = 0.5,
        min_requests_for_block: int = 3,
        model_type: str = "XGBClassifier",
    ):
        self.model = model
        self.feature_columns = feature_columns
        self.threshold = threshold
        self.min_requests_for_block = min_requests_for_block
        self.model_type = model_type

    @classmethod
    def load(
        cls,
        model_path: Path,
        metadata_path: Path,
        threshold_override: Optional[float] = None,
    ) -> "AbuseDetector":
        if not model_path.exists():
            raise FileNotFoundError(f"XGBoost model artifact not found at {model_path}")
        if not metadata_path.exists():
            raise FileNotFoundError(f"Feature metadata not found at {metadata_path}")

        with open(metadata_path, "r", encoding="utf-8") as f:
            metadata = json.load(f)

        feature_columns = metadata["feature_columns"]
        threshold = (
            float(threshold_override)
            if threshold_override is not None
            else float(metadata.get("threshold", 0.5))
        )
        min_requests = int(metadata.get("min_requests_for_block", 3))
        model_type = metadata.get("model_type", "XGBClassifier")

        model = xgb.XGBClassifier()
        model.load_model(str(model_path))
        logger.info(
            f"Loaded {model_type} from {model_path} ({len(feature_columns)} features, threshold={threshold})"
        )
        return cls(
            model=model,
            feature_columns=feature_columns,
            threshold=threshold,
            min_requests_for_block=min_requests,
            model_type=model_type,
        )

    @staticmethod
    def extract_static_features(telemetry: RequestTelemetry) -> Dict[str, float]:
        ua = telemetry.user_agent or ""
        return {
            "status": float(telemetry.status_code),
            "size": float(telemetry.response_size),
            "hour": float(telemetry.hour_utc),
            "url_depth": float(telemetry.url_path.count("/")),
            "has_query": float(telemetry.has_query),
            "is_static": 1.0 if STATIC_EXT_PATTERN.search(telemetry.url_path) else 0.0,
            "ua_length": float(len(ua)),
            "is_bot_ua": 1.0 if BOT_UA_PATTERN.search(ua) else 0.0,
            "is_mobile_ua": 1.0 if MOBILE_UA_PATTERN.search(ua) else 0.0,
        }

    def build_feature_vector(
        self,
        static_features: Dict[str, float],
        behavioral_features: Dict[str, float],
    ) -> np.ndarray:
        combined = {**static_features, **behavioral_features}
        ordered = [float(combined.get(col, 0.0)) for col in self.feature_columns]
        return np.array([ordered], dtype=np.float32)

    def predict_bot_probability(self, feature_vector: np.ndarray) -> float:
        probs = self.model.predict_proba(feature_vector)
        return float(probs[0][1])

    def get_status(self) -> Dict[str, Any]:
        return {
            "loaded": True,
            "model_type": self.model_type,
            "num_features": len(self.feature_columns),
            "feature_columns": self.feature_columns,
            "threshold": self.threshold,
            "min_requests_for_block": self.min_requests_for_block,
        }

