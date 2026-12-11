"""FastAPI entrypoint."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import app.models  # register metadata for create_all
from app import __version__

# Importing the package registers the built-in adapters as a side effect.
from app.adapters import load_adapter_plugins
from app.api.v1.router import api_router
from app.core.http_metrics import RedMetricsMiddleware
from app.core.logging import get_logger, setup_logging
from app.core.telemetry import instrument_fastapi, setup_telemetry, shutdown_telemetry
from app.db.base import Base
from app.db.session import engine
from app.db.vector import ensure_pgvector
from app.events import get_event_bus
from app.runtime.webhooks import get_webhook_dispatcher

setup_logging()
logger = get_logger("app")

@asynccontextmanager
async def lifespan(app: FastAPI):
    load_adapter_plugins()
    setup_telemetry()
    # Ensure tables exist for SQLite dev mode. In production with Postgres,
    # `alembic upgrade head` is the source of truth.
    async with engine.begin() as conn:
        await ensure_pgvector(conn)
        await conn.run_sync(Base.metadata.create_all)

    bus = get_event_bus()
    get_webhook_dispatcher()  # validates AGENTFLOW_WEBHOOK_URLS at boot
    logger.info("agentflow.startup", version=__version__)
    try:
        yield
    finally:
        # Inline mode finalises runs in this process, so flush webhook
        # deliveries here too (bounded, see SHUTDOWN_GRACE_SECONDS).
        await get_webhook_dispatcher().aclose()
        await bus.aclose()
        await engine.dispose()
        shutdown_telemetry()


app = FastAPI(
    title="Hivemind",
    version=__version__,
    description="Open-source multi-agent runtime.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(RedMetricsMiddleware)

app.include_router(api_router)
instrument_fastapi(app)


@app.get("/", include_in_schema=False)
async def root() -> dict[str, str]:
    return {"name": "agentflow", "version": __version__, "docs": "/docs"}
