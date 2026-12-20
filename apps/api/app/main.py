"""FastAPI application factory.

Exposes health, workflow validation/execution and queued runs with SSE. The
worker executes runs; the API never runs a workflow in the request path.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    api_keys,
    documents,
    evaluations,
    health,
    public,
    runs,
    sessions,
    templates,
    tools,
    workflow_versions,
    workflows,
)
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.redis import close_redis
from app.db.session import engine

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await close_redis()
    await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="AgentForge API - workflows, queued runs, SSE streaming and health checks.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router)
    app.include_router(workflows.router)
    app.include_router(runs.router)
    app.include_router(tools.router)
    app.include_router(sessions.router)
    app.include_router(documents.router)
    app.include_router(workflow_versions.router)
    app.include_router(api_keys.router)
    app.include_router(public.router)
    app.include_router(evaluations.router)
    app.include_router(templates.router)
    logger.info("api ready in %s mode", settings.app_env)
    return app


app = create_app()
