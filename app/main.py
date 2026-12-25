"""Application factory: middleware, error envelope, health checks, routes.

Phase 3: lifespan validates object-storage (R2/S3) connectivity at startup —
fail fast in production, warn-and-continue in development/test so local runs
without credentials still boot.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.metrics import setup_metrics, update_pool_metrics
from app.core.middleware import RequestContextMiddleware
from app.core.ratelimit import limiter
from app.modules.platform_.health.router import router as health_router

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    # A3: object-storage connectivity check at startup.
    try:
        from app.modules.documents.storage import check_connectivity

        await __import__("asyncio").to_thread(check_connectivity)
        logger.info("storage_connectivity_ok", endpoint=settings.s3_endpoint)
    except Exception as exc:
        if settings.environment == "production":
            logger.error("storage_connectivity_failed", error=str(exc))
            raise RuntimeError(f"Object storage unreachable at startup: {exc}") from exc
        logger.warning("storage_connectivity_failed_dev", error=str(exc))
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings)

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        docs_url="/docs" if settings.environment != "production" else None,
        openapi_url="/openapi.json" if settings.environment != "production" else None,
        lifespan=lifespan,
    )

    # --- slowapi rate-limit state & exception handler ---
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-School-ID", "X-Request-ID"],
    )

    register_exception_handlers(app)

    # --- Prometheus metrics (exposes /metrics) ---
    setup_metrics(app)

    # Seed static pool-size gauge once at startup; checkedout is updated per /metrics scrape.
    from app.db.session import engine as _engine  # local import avoids circular at module level
    update_pool_metrics(_engine)

    # --- Health endpoints at root level (no /api/v1 prefix) ---
    app.include_router(health_router)

    # --- API routes ---
    app.include_router(api_router, prefix=settings.api_v1_prefix)

    return app


app = create_app()
