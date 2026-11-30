"""HTTP route handlers for health and ticket operations."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import repository
from app.db.schemas import (
    Category,
    ErrorResponse,
    Priority,
    Status,
    TicketCreate,
    TicketListResponse,
    TicketResponse,
)
from app.db.session import get_session
from app.worker import TicketWorker

router = APIRouter(
    responses={422: {"model": ErrorResponse, "description": "Validation error"}},
)


def get_worker(request: Request) -> TicketWorker:
    return request.app.state.worker


SessionDep = Annotated[AsyncSession, Depends(get_session)]
WorkerDep = Annotated[TicketWorker, Depends(get_worker)]


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post(
    "/tickets",
    response_model=TicketResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={409: {"model": ErrorResponse, "description": "Ticket id already exists"}},
)
async def create_ticket(
    payload: TicketCreate,
    session: SessionDep,
    worker: WorkerDep,
) -> TicketResponse:
    try:
        ticket = await repository.create_ticket(session, payload)
    except repository.DuplicateTicketError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ticket '{payload.id}' already exists.",
        )

    print(f"[ticket:{ticket.id}] ingested -> pending")
    worker.notify()
    return TicketResponse.model_validate(ticket)


@router.get(
    "/tickets/{ticket_id}",
    response_model=TicketResponse,
    responses={404: {"model": ErrorResponse, "description": "Ticket not found"}},
)
async def get_ticket(ticket_id: str, session: SessionDep) -> TicketResponse:
    ticket = await repository.get_ticket(session, ticket_id)
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ticket '{ticket_id}' not found.",
        )
    return TicketResponse.model_validate(ticket)


@router.get("/tickets", response_model=TicketListResponse)
async def list_tickets(
    session: SessionDep,
    category: Category | None = None,
    priority: Priority | None = None,
    ticket_status: Status | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> TicketListResponse:
    tickets, total = await repository.list_tickets(
        session,
        category=category,
        priority=priority,
        status=ticket_status,
        limit=limit,
        offset=offset,
    )
    return TicketListResponse(
        items=[TicketResponse.model_validate(t) for t in tickets],
        total=total,
        limit=limit,
        offset=offset,
    )
