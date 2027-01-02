"""FastAPI application entrypoint for NexusOps AI."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.approvals_router import router as approvals_router
from api.auth_router import router as auth_router
from api.chat_router import router as chat_router
from api.documents_router import router as documents_router
from api.leaves_router import router as leaves_router
from api.notifications_router import router as notifications_router
from api.ops_router import router as ops_router
from api.tickets_router import router as tickets_router
from api.webhooks import router as webhooks_router
from src.batch.batch_assigner import start_background_batch_scheduler
from src.config.config import settings
from src.database.db import init_db
from src.database.telemetry import init_telemetry_table
from src.graph import build_assistant_graph, create_sqlite_checkpointer
from src.knowledge.kb_ingestion import ingest_knowledge_base
from src.logging.logger import get_logger

logger = get_logger("it_ops.api", settings.log_dir, settings.log_level)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initializes SQLite, ChromaDB KB vectors, and compiled LangGraph once on API startup."""
    settings.configure_langsmith()
    init_db()
    init_telemetry_table(settings.db_path)
    ingest_knowledge_base(force_rebuild=False)
    if settings.enable_embedded_batch_worker:
        start_background_batch_scheduler(interval_seconds=settings.batch_interval_seconds)
    checkpointer = create_sqlite_checkpointer(settings.checkpoint_db_path)
    app.state.graph = build_assistant_graph(checkpointer=checkpointer)
    logger.info("FastAPI IT & HR Operations backend initialized", extra={"node": "api_startup"})
    yield


app = FastAPI(
    title="AI IT & HR Operations Assistant API",
    version="2.3.0",
    description="Decoupled REST API for LangGraph agent execution, ticket/employee management, KB docs, HITL document polishing, and batch dispatch.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in (
    webhooks_router,
    auth_router,
    chat_router,
    tickets_router,
    approvals_router,
    leaves_router,
    notifications_router,
    documents_router,
    ops_router,
):
    app.include_router(router)