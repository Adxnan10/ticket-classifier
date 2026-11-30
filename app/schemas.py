"""ORM ticket model and Pydantic API/LLM payload definitions (not a DB migration schema)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.utils.datetime import UTCDateTime, utc_now

Category = Literal["billing", "technical", "account", "other"]
Priority = Literal["low", "medium", "high"]
Status = Literal["pending", "processing", "classified", "failed"]


class Base(DeclarativeBase):
    pass


class Ticket(Base):
    __tablename__ = "tickets"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    subject: Mapped[str] = mapped_column(String, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", index=True
    )
    category: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    priority: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utc_now, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utc_now, onupdate=utc_now
    )
    classified_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class ClassificationResult(BaseModel):
    """Strict schema validated at the LLM boundary before any DB write."""

    model_config = ConfigDict(extra="forbid", strict=True)

    category: Category
    priority: Priority
    summary: str

    @field_validator("summary")
    @classmethod
    def validate_summary(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("summary must not be empty")
        return cleaned


class TicketCreate(BaseModel):
    id: str = Field(..., min_length=1)
    subject: str
    body: str

    @field_validator("id")
    @classmethod
    def validate_id_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("id must not be empty or whitespace")
        return value


class TicketResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    subject: str
    body: str
    status: Status
    category: Category | None = None
    priority: Priority | None = None
    summary: str | None = None
    prompt_version: str | None = None
    attempts: int
    last_error: str | None = None
    created_at: datetime
    updated_at: datetime
    classified_at: datetime | None = None


class TicketListResponse(BaseModel):
    items: list[TicketResponse]
    total: int
    limit: int
    offset: int


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Any = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
