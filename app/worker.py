"""Background worker that claims pending tickets and classifies them asynchronously."""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import repository
from app.db.schemas import ClassificationResult, Ticket

logger = logging.getLogger(__name__)


class Classifier(Protocol):
    async def classify(self, subject: str, body: str) -> ClassificationResult: ...


class TicketWorker:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        classifier: Classifier,
        *,
        max_concurrency: int = 4,
        max_retries: int = 3,
        retry_base_delay: float = 1.0,
        poll_interval: float = 1.0,
        shutdown_timeout: float = 10.0,
        prompt_version: str = "v1",
    ) -> None:
        self.session_factory = session_factory
        self.classifier = classifier
        self.max_concurrency = max_concurrency
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self.poll_interval = poll_interval
        self.shutdown_timeout = shutdown_timeout
        self.prompt_version = prompt_version

        self._wake = asyncio.Event()
        self._stopping = False
        self._tasks: set[asyncio.Task[None]] = set()
        self._loop_task: asyncio.Task[None] | None = None

    def notify(self) -> None:
        self._wake.set()

    async def start(self) -> None:
        async with self.session_factory() as session:
            recovered = await repository.reset_processing_tickets(session)
        if recovered:
            print(f"[worker] recovered {recovered} in-flight ticket(s) -> pending")

        self._stopping = False
        self._wake.set()
        print(f"[worker] started (classifier={self.classifier})")
        self._loop_task = asyncio.create_task(self._loop(), name="ticket-worker")

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()

        if self._loop_task:
            await self._loop_task
            self._loop_task = None

        if self._tasks:
            print(f"[worker] shutting down, draining {len(self._tasks)} in-flight ticket(s)...")
            _, pending = await asyncio.wait(self._tasks, timeout=self.shutdown_timeout)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

        async with self.session_factory() as session:
            reset = await repository.reset_processing_tickets(session)
        if reset:
            print(f"[worker] shutdown reset {reset} unfinished ticket(s) -> pending")

    async def _loop(self) -> None:
        while not self._stopping:
            self._wake.clear()
            free_slots = self.max_concurrency - len(self._tasks)

            if free_slots > 0:
                async with self.session_factory() as session:
                    tickets = await repository.claim_pending_tickets(
                        session, free_slots
                    )
                for ticket in tickets:
                    self._spawn(ticket)

            if self._stopping:
                break

            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self.poll_interval)
            except TimeoutError:
                pass

    def _spawn(self, ticket: Ticket) -> None:
        task = asyncio.create_task(self._handle(ticket), name=f"classify-{ticket.id}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(lambda _: self._wake.set())

    async def _handle(self, ticket: Ticket) -> None:
        print(f"[ticket:{ticket.id}] claimed -> processing")
        try:
            result, attempts = await self._classify_with_retries(ticket)
        except Exception as exc:
            if self._stopping:
                print(f"[ticket:{ticket.id}] interrupted by shutdown -> returning to pending")
                return
            error_msg = f"{type(exc).__name__}: {exc}"
            print(f"[ticket:{ticket.id}] failed after {self.max_retries} attempts: {error_msg}")
            async with self.session_factory() as session:
                await repository.mark_ticket_failed(
                    session,
                    ticket.id,
                    error_msg,
                    attempts=self.max_retries,
                )
            return

        async with self.session_factory() as session:
            await repository.mark_ticket_classified(
                session,
                ticket.id,
                result,
                attempts=attempts,
                prompt_version=self.prompt_version,
            )
        print(
            f"[ticket:{ticket.id}] classified via {self.classifier} -> "
            f"category={result.category}, priority={result.priority} (attempts={attempts})"
        )

    async def _classify_with_retries(
        self, ticket: Ticket
    ) -> tuple[ClassificationResult, int]:
        for attempt in range(1, self.max_retries + 1):
            print(
                f"[ticket:{ticket.id}] classifying via {self.classifier} "
                f"(attempt {attempt}/{self.max_retries})..."
            )
            try:
                result = await self.classifier.classify(ticket.subject, ticket.body)
                return result, attempt
            except Exception as exc:
                logger.warning(
                    "Ticket %s failed (attempt %d/%d): %s",
                    ticket.id,
                    attempt,
                    self.max_retries,
                    exc,
                )
                if attempt == self.max_retries or self._stopping:
                    raise
                delay = self.retry_base_delay * (2 ** (attempt - 1))
                jitter = random.uniform(0, 0.25 * self.retry_base_delay)
                wait = delay + jitter
                print(
                    f"[ticket:{ticket.id}] attempt {attempt}/{self.max_retries} failed "
                    f"({type(exc).__name__}) -> retrying in {wait:.2f}s"
                )
                await asyncio.sleep(wait)

        raise RuntimeError("Unreachable")
