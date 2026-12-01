import asyncio
import logging
from contextlib import asynccontextmanager
import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.config import settings
from backend.ml_integration import AbuseDetector
from backend.redis_client.client import init_redis, close_redis, get_redis
from backend.redis_client.control_plane import (
    apply_gateway_config,
    control_plane_listener,
    get_recommended_settings,
    load_persisted_config,
)
from backend.middleware.rate_limiter import RateLimitMiddleware
from backend.routes.api import router as api_router
from backend.routes.dashboard_api import router as dashboard_router

# Configure logging
logging.basicConfig(
    level=logging.DEBUG if settings.DEBUG else logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("prahari.gateway")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager: sets up and tears down Redis pool, ML detector, Pub/Sub sync, and proxy client."""
    logger.info(f"Starting {settings.PROJECT_NAME} v{settings.VERSION}...")
    app.state.ml_detector = None
    app.state.proxy_client = httpx.AsyncClient(
        timeout=settings.PROXY_TIMEOUT_SECONDS,
        follow_redirects=False,
    )
    redis_conn = None
    control_task = None

    try:
        await init_redis()
        redis_conn = get_redis()
        logger.info("Redis client and rate limiter Lua script successfully initialized.")
    except Exception as exc:
        logger.warning(
            f"Redis initialization encountered an issue: {exc}. "
            "Gateway will run in degraded mode until Redis connection is re-established."
        )

    if settings.ML_ENABLED:
        try:
            threshold_override = (
                float(settings.ML_BLOCK_THRESHOLD) if settings.ML_BLOCK_THRESHOLD else None
            )
            app.state.ml_detector = AbuseDetector.load(
                model_path=settings.MODEL_PATH,
                metadata_path=settings.FEATURE_METADATA_PATH,
                threshold_override=threshold_override,
            )
        except Exception as exc:
            logger.warning(
                f"ML detector initialization skipped: {exc}. Gateway running with rate limiting only."
            )

    defaults = get_recommended_settings()
    persisted = await load_persisted_config(redis_conn, defaults)
    apply_gateway_config(app, persisted)

    if redis_conn is not None:
        control_task = asyncio.create_task(control_plane_listener(app))

    yield

    logger.info("Shutting down gateway...")
    if control_task is not None:
        control_task.cancel()
        try:
            await control_task
        except asyncio.CancelledError:
            pass

    proxy_client = getattr(app.state, "proxy_client", None)
    if proxy_client is not None:
        try:
            await proxy_client.aclose()
        except Exception as exc:
            logger.debug(f"Error closing proxy HTTP client: {exc}")

    app.state.ml_detector = None
    try:
        await close_redis()
    except Exception as exc:
        logger.error(f"Error during Redis shutdown: {exc}")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Distributed API Gateway with Atomic Sliding Window Rate Limiting and ML Traffic Protection.",
    lifespan=lifespan,
)

# Enable CORS for local React dashboard (localhost:5173) and external API clients
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "*",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Attach atomic rate limiting middleware (reads live app.state.gateway_config)
app.add_middleware(RateLimitMiddleware)

# Register routes
app.include_router(api_router)
app.include_router(dashboard_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "backend.main:app",
        host=settings.GATEWAY_HOST,
        port=settings.GATEWAY_PORT,
        reload=settings.DEBUG,
    )
