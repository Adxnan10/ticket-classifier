"""Database queries for tickets (keeps SQLAlchemy logic out of routes and worker)."""

from __future__ import annotations

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas import (
    Category,
    ClassificationResult,
    Priority,
    Status,
    Ticket,
    TicketCreate,
)
from app.utils.datetime import utc_now


class DuplicateTicketError(Exception):
    pass


async def create_ticket(session: AsyncSession, payload: TicketCreate) -> Ticket:
    ticket = Ticket(
        id=payload.id,
        subject=payload.subject,
        body=payload.body,
        status="pending",
    )
    session.add(ticket)
    try:
        await session.commit()
        await session.refresh(ticket)
    except IntegrityError as exc:
        await session.rollback()
        raise DuplicateTicketError(payload.id) from exc
    return ticket


async def get_ticket(session: AsyncSession, ticket_id: str) -> Ticket | None:
    return await session.get(Ticket, ticket_id)


async def list_tickets(
    session: AsyncSession,
    *,
    category: Category | None = None,
    priority: Priority | None = None,
    status: Status | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Ticket], int]:
    filters = []
    if category is not None:
        filters.append(Ticket.category == category)
    if priority is not None:
        filters.append(Ticket.priority == priority)
    if status is not None:
        filters.append(Ticket.status == status)

    count_query = select(func.count()).select_from(Ticket).where(*filters)
    total = (await session.execute(count_query)).scalar_one()

    items_query = (
        select(Ticket)
        .where(*filters)
        .order_by(Ticket.created_at.desc(), Ticket.id.asc())
        .limit(limit)
        .offset(offset)
    )
    tickets = list((await session.scalars(items_query)).all())
    return tickets, total


async def reset_processing_tickets(session: AsyncSession) -> int:
    result = await session.execute(
        update(Ticket)
        .where(Ticket.status == "processing")
        .values(status="pending", updated_at=utc_now())
    )
    await session.commit()
    return result.rowcount or 0


async def claim_pending_tickets(session: AsyncSession, limit: int) -> list[Ticket]:
    stmt = (
        select(Ticket)
        .where(Ticket.status == "pending")
        .order_by(Ticket.created_at.asc(), Ticket.id.asc())
        .limit(limit)
    )
    tickets = list((await session.scalars(stmt)).all())
    if not tickets:
        return []

    now = utc_now()
    for ticket in tickets:
        ticket.status = "processing"
        ticket.updated_at = now
    await session.commit()
    return tickets


async def mark_ticket_classified(
    session: AsyncSession,
    ticket_id: str,
    result: ClassificationResult,
    *,
    attempts: int,
    prompt_version: str,
) -> None:
    now = utc_now()
    await session.execute(
        update(Ticket)
        .where(Ticket.id == ticket_id)
        .values(
            status="classified",
            category=result.category,
            priority=result.priority,
            summary=result.summary,
            prompt_version=prompt_version,
            attempts=attempts,
            last_error=None,
            classified_at=now,
            updated_at=now,
        )
    )
    await session.commit()


async def mark_ticket_failed(
    session: AsyncSession,
    ticket_id: str,
    error: str,
    *,
    attempts: int,
) -> None:
    await session.execute(
        update(Ticket)
        .where(Ticket.id == ticket_id)
        .values(
            status="failed",
            category=None,
            priority=None,
            summary=None,
            classified_at=None,
            attempts=attempts,
            last_error=error,
            updated_at=utc_now(),
        )
    )
    await session.commit()
