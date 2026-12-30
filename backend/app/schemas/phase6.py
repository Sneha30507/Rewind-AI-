"""Schemas for Phase 6: conversations, summaries and recommendations."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_serializer

from app.core.utils import as_aware

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


def _iso(value: datetime | None) -> str | None:
    return as_aware(value).isoformat() if value is not None else None


class _Timestamped(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ConversationCreate(BaseModel):
    title: Title | None = None


class ConversationRename(BaseModel):
    title: Title


class ConversationRead(_Timestamped):
    id: int
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0

    @field_serializer("created_at", "updated_at")
    def _dt(self, value: datetime) -> str | None:
        return _iso(value)


class ConversationList(BaseModel):
    items: list[ConversationRead]
    total: int
    limit: int
    offset: int


class MessageSource(BaseModel):
    document_id: int
    filename: str
    chunk_index: int
    excerpt: str
    score: float


class MessageRead(_Timestamped):
    id: int
    role: Literal["user", "assistant"]
    content: str
    mode: str | None = None
    sources: list[MessageSource] = Field(default_factory=list)
    created_at: datetime

    @field_serializer("created_at")
    def _dt(self, value: datetime) -> str | None:
        return _iso(value)


class ConversationDetail(ConversationRead):
    messages: list[MessageRead]


class SummaryRequest(BaseModel):
    regenerate: bool = False


class SummaryRead(_Timestamped):
    document_id: int
    short_summary: str
    detailed_summary: str
    key_points: list[str]
    insights: list[str]
    method: Literal["llm", "extractive"]
    model: str
    created_at: datetime

    @field_serializer("created_at")
    def _dt(self, value: datetime) -> str | None:
        return _iso(value)


class RelatedItem(BaseModel):
    kind: Literal["document", "memory", "project"]
    id: int
    title: str
    reason: str
    score: float | None = None


class RecommendationResponse(BaseModel):
    query: str | None
    document_id: int | None
    items: list[RelatedItem]
