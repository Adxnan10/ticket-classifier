"""Shared test fixtures: isolated temp SQLite DB and programmable offline LLM stub."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from asgi_lifespan import LifespanManager

from app.config import Settings
from app.llm import LLMClassifier
from app.main import create_app


class ProgrammableLLMClient:
    """Offline LLMClient stub that records prompts and returns scripted responses."""

    def __init__(
        self,
        handler: Callable[[str, str, int], Any] | None = None,
        *,
        gate: asyncio.Event | None = None,
        started: asyncio.Event | None = None,
    ) -> None:
        self._handler = handler
        self.gate = gate
        self.started = started
        self.calls: list[tuple[str, str]] = []

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        call_index = len(self.calls)
        self.calls.append((system_prompt, user_prompt))

        if self.started is not None:
            self.started.set()
        if self.gate is not None:
            await self.gate.wait()

        if self._handler is not None:
            result = self._handler(system_prompt, user_prompt, call_index)
            if isinstance(result, Exception):
                raise result
            return result

        return (
            '{"category": "billing", "priority": "medium", '
            '"summary": "Customer asked a billing question."}'
        )


async def wait_for_status(
    client: httpx.AsyncClient,
    ticket_id: str,
    target_statuses: set[str] = {"classified", "failed"},
    *,
    timeout: float = 3.0,
) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + timeout
    last_body: dict[str, Any] = {}
    while asyncio.get_running_loop().time() < deadline:
        resp = await client.get(f"/tickets/{ticket_id}")
        last_body = resp.json()
        if last_body.get("status") in target_statuses:
            return last_body
        await asyncio.sleep(0.02)
    raise AssertionError(
        f"Ticket {ticket_id} did not reach {target_statuses}; last={last_body}"
    )


@pytest.fixture
def make_test_app(tmp_path: Path):
    """Factory that spins up the FastAPI app + worker against an isolated SQLite DB."""

    @asynccontextmanager
    async def _factory(
        llm_client: ProgrammableLLMClient | None = None,
        *,
        db_name: str = "test.db",
        use_live_llm: bool = False,
        retry_base_delay: float = 0.01,
        poll_interval: float = 0.05,
        shutdown_timeout: float = 2.0,
    ) -> AsyncGenerator[tuple[httpx.AsyncClient, str], None]:
        db_url = f"sqlite+aiosqlite:///{tmp_path / db_name}"
        classifier = LLMClassifier(llm_client) if llm_client is not None else None
        app = create_app(
            settings=Settings(database_url=db_url, use_live_llm=use_live_llm),
            classifier=classifier,
            retry_base_delay=retry_base_delay,
            poll_interval=poll_interval,
            shutdown_timeout=shutdown_timeout,
        )
        async with LifespanManager(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                yield client, db_url

    return _factory
