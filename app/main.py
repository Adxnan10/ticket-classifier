from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import router
from app.config import Settings, get_settings
from app.db import create_engine_and_sessionmaker, init_db
from app.errors import register_error_handlers
from app.llm import LiteLLMClient, LLMClassifier, PROMPT_VERSION
from app.worker import Classifier, TicketWorker


def create_app(
    settings: Settings | None = None,
    classifier: Classifier | None = None,
) -> FastAPI:
    resolved_settings = settings or get_settings()
    resolved_classifier = classifier or LLMClassifier(
        LiteLLMClient(
            model=resolved_settings.llm_model,
            api_key=resolved_settings.openrouter_api_key,
        )
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        engine, session_factory = create_engine_and_sessionmaker(
            resolved_settings.database_url
        )
        await init_db(engine)

        worker = TicketWorker(
            session_factory=session_factory,
            classifier=resolved_classifier,
            prompt_version=PROMPT_VERSION,
        )
        app.state.session_factory = session_factory
        app.state.worker = worker

        await worker.start()
        try:
            yield
        finally:
            await worker.stop()
            await engine.dispose()

    app = FastAPI(title="Ticket Classifier", lifespan=lifespan)
    register_error_handlers(app)
    app.include_router(router)
    return app


app = create_app()
