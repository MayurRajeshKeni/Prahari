import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env file from project root if it exists
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Settings:
    """Gateway configuration settings loaded from environment variables."""

    # Project metadata
    PROJECT_NAME: str = "Project Prahari Gateway"
    VERSION: str = "0.2.0"
    DEBUG: bool = os.getenv("DEBUG", "false").lower() in ("true", "1", "yes")

    # Network
    GATEWAY_HOST: str = os.getenv("GATEWAY_HOST", "0.0.0.0")
    GATEWAY_PORT: int = int(os.getenv("GATEWAY_PORT", "8000"))

    # Redis configuration
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    REDIS_SOCKET_TIMEOUT: float = float(os.getenv("REDIS_SOCKET_TIMEOUT", "2.0"))
    REDIS_CONNECT_TIMEOUT: float = float(os.getenv("REDIS_CONNECT_TIMEOUT", "2.0"))
    REDIS_MAX_CONNECTIONS: int = int(os.getenv("REDIS_MAX_CONNECTIONS", "200"))
    REDIS_POOL_TIMEOUT: float = float(os.getenv("REDIS_POOL_TIMEOUT", "2.0"))

    # Rate limiting defaults
    RATE_LIMIT_MAX_REQUESTS: int = int(os.getenv("RATE_LIMIT_MAX_REQUESTS", "100"))
    RATE_LIMIT_WINDOW_SECONDS: int = int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))

    # Paths
    LUA_SCRIPT_PATH: Path = BASE_DIR / "scripts" / "rate_limit.lua"
    MODEL_PATH: Path = Path(os.getenv("MODEL_PATH", str(BASE_DIR / "models" / "xgboost_abuse_model.json")))
    FEATURE_METADATA_PATH: Path = Path(
        os.getenv("FEATURE_METADATA_PATH", str(BASE_DIR / "models" / "feature_metadata.json"))
    )

    # Phase 3 ML Abuse Detection & Dynamic Mitigation
    ML_ENABLED: bool = os.getenv("ML_ENABLED", "true").lower() in ("true", "1", "yes")
    ML_BLOCK_THRESHOLD: str = os.getenv("ML_BLOCK_THRESHOLD", "")
    ML_BLOCK_TTL_SECONDS: int = int(os.getenv("ML_BLOCK_TTL_SECONDS", "300"))
    ML_BEHAVIOR_WINDOW_SECONDS: int = int(os.getenv("ML_BEHAVIOR_WINDOW_SECONDS", "300"))
    ML_MIN_REQUESTS_FOR_BLOCK: int = int(os.getenv("ML_MIN_REQUESTS_FOR_BLOCK", "3"))

    # Security & Upstream Reverse Proxy (Phase 4/5)
    ADMIN_API_KEY: str = os.getenv("ADMIN_API_KEY", "").strip()
    UPSTREAM_BASE_URL: str = os.getenv("UPSTREAM_BASE_URL", "").strip().rstrip("/")
    PROXY_TIMEOUT_SECONDS: float = float(os.getenv("PROXY_TIMEOUT_SECONDS", "15.0"))
    CORS_ORIGINS: str = os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173",
    )
    TRUSTED_PROXY_IPS: str = os.getenv("TRUSTED_PROXY_IPS", "127.0.0.1,::1,testclient")

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def trusted_proxy_set(self) -> set[str]:
        return {entry.strip() for entry in self.TRUSTED_PROXY_IPS.split(",") if entry.strip()}


settings = Settings()
