"""DayPilot FastAPI application entrypoint."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from time import perf_counter

import httpx
from fastapi import FastAPI, Request
from app.core.auth import JWKSCache
from app.core.timing import Timing, timing
from fastapi.middleware.cors import CORSMiddleware

from app.api import ai, dashboard, health, notifications, profile, reminders, tasks
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers

logger = logging.getLogger("daypilot.api")


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()

    logging.basicConfig(
        level=getattr(logging, cfg.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    # HTTPX's informational request log includes query strings (including task searches).
    logging.getLogger("httpx").setLevel(logging.WARNING)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        for warning in cfg.config_warnings():
            logger.warning("Configuration warning: %s", warning)
        logger.info("DayPilot API started (env=%s, ai_provider=%s)", cfg.app_env, cfg.ai_provider)
        _app.state.jwks = JWKSCache(ttl_seconds=cfg.auth_jwks_cache_seconds)
        async with httpx.AsyncClient(timeout=15.0) as client:
            _app.state.db_client = client
            yield

    application = FastAPI(
        title="DayPilot API",
        version="1.0.0",
        description="Voice-first personal task and reminder assistant API (PRD v1.0).",
        docs_url="/docs" if cfg.app_env != "production" else None,
        redoc_url="/redoc" if cfg.app_env != "production" else None,
        lifespan=lifespan,
    )

    register_exception_handlers(application)

    @application.middleware("http")
    async def measure(request: Request, call_next):
        start = perf_counter()
        metrics = Timing()
        token = timing.set(metrics)
        try:
            response = await call_next(request)
            header = metrics.header(start)
            response.headers["Server-Timing"] = header
            endpoint = request.scope.get("endpoint")
            logger.info("endpoint=%s status=%d %s", getattr(endpoint, "__name__", "unknown"),
                        response.status_code, header)
            return response
        finally:
            timing.reset(token)

    origins = cfg.cors_origins_list
    if origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        )

    prefix = "/api/v1"
    application.include_router(health.router, prefix=prefix)
    application.include_router(profile.router, prefix=prefix)
    application.include_router(ai.router, prefix=prefix)
    application.include_router(tasks.router, prefix=prefix)
    application.include_router(dashboard.router, prefix=prefix)
    application.include_router(reminders.router, prefix=prefix)
    application.include_router(notifications.router, prefix=prefix)

    return application


app = create_app()
