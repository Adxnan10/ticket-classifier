from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import register_error_handlers, router
from app.config import Settings, get_settings
from app.db import create_engine_and_sessionmaker, init_db
from app.llm import FakeLLMClient, LiteLLMClient, LLMClassifier, PROMPT_VERSION
from app.worker import Classifier, TicketWorker


def create_app(
    settings: Settings | None = None,
    classifier: Classifier | None = None,
    *,
    retry_base_delay: float = 1.0,
    poll_interval: float = 1.0,
    shutdown_timeout: float = 10.0,
) -> FastAPI:
    resolved_settings = settings or get_settings()
    if classifier is not None:
        resolved_classifier = classifier
    elif resolved_settings.use_live_llm:
        resolved_classifier = LLMClassifier(LiteLLMClient(model=resolved_settings.llm_model))
    else:
        resolved_classifier = LLMClassifier(FakeLLMClient())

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
            retry_base_delay=retry_base_delay,
            poll_interval=poll_interval,
            shutdown_timeout=shutdown_timeout,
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
