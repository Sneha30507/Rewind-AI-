"""FastAPI application entry point.

Run from the backend/ folder:   uvicorn app.main:app --reload --port 8000
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import models  # noqa: F401  (registers the tables on Base.metadata)
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.database import Base, SessionLocal, engine
from app.services.agent_executor import recover_interrupted_tasks
from app.routers import agent, assistant, auth, conversations, health, insights, knowledge, memories, projects, engineering
from app.services.knowledge_service import recover_interrupted_documents


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Create any missing tables on startup (existing tables and data are left
    # untouched, so the Phase 2 'projects' table is simply added to an existing DB). See README for why Alembic is not used yet.
    Base.metadata.create_all(bind=engine)
    # A task left 'running' by a previous process cannot still be running: mark it failed (retryable).
    recover_interrupted_tasks(SessionLocal)
    # Same idea for documents that were still being processed when the server stopped.
    recover_interrupted_documents(SessionLocal)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Backend for the Rewind AI dashboard (auth, memories, projects, engineering, agent, knowledge vault + RAG assistant).",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,  # we use Bearer tokens, not cookies
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(application)
    application.include_router(health.router)
    application.include_router(auth.router)
    application.include_router(memories.router)
    application.include_router(projects.router)
    application.include_router(engineering.router)
    application.include_router(agent.router)
    application.include_router(knowledge.router)
    application.include_router(assistant.router)
    application.include_router(conversations.router)
    application.include_router(insights.router)
    return application


app = create_app()
