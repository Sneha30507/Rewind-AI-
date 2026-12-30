from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_serializer

from app.core.utils import as_aware
from app.schemas.phase6 import RelatedItem

Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    file_type: str
    size_bytes: int
    status: str
    error_message: str | None
    char_count: int
    chunk_count: int
    embedding_model: str | None
    created_at: datetime
    processed_at: datetime | None

    @field_serializer("created_at", "processed_at")
    def _dt(self, value: datetime | None) -> str | None:
        return as_aware(value).isoformat() if value is not None else None


class DocumentDetail(DocumentRead):
    text_preview: str
    preview_truncated: bool


class DocumentList(BaseModel):
    items: list[DocumentRead]
    total: int
    limit: int
    offset: int


class SearchRequest(BaseModel):
    query: Query
    top_k: int | None = Field(default=None, ge=1, le=20)
    document_ids: list[int] | None = Field(default=None, max_length=100)
    # Phase 6: "hybrid" = vector + keyword ranking, weak results removed, results spread across documents.
    mode: Literal["semantic", "hybrid"] = "semantic"


class SearchHit(BaseModel):
    document_id: int
    filename: str
    chunk_index: int
    excerpt: str
    score: float


class SearchResponse(BaseModel):
    query: str
    results: list[SearchHit]
    embedding_model: str
    is_semantic: bool
    stale_documents: int


class HistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatRequest(BaseModel):
    message: Query
    history: list[HistoryItem] = Field(default_factory=list, max_length=40)
    use_documents: bool = True
    document_ids: list[int] | None = Field(default=None, max_length=100)
    # Phase 6: continue a saved conversation. When set, the saved messages are the history (``history`` is ignored).
    # When omitted, a new conversation is created and its id is returned.
    conversation_id: int | None = Field(default=None, ge=1)


class ChatSource(BaseModel):
    document_id: int
    filename: str
    chunk_index: int
    excerpt: str
    score: float


class ChatResponse(BaseModel):
    answer: str
    mode: Literal["llm_rag", "llm", "extractive", "not_configured", "no_documents", "no_context", "not_in_documents"]
    sources: list[ChatSource]
    # Phase 6
    conversation_id: int | None = None
    message_id: int | None = None          # id of the saved assistant message
    search_query: str | None = None        # what was actually searched (differs from the question for follow-ups)
    related: list[RelatedItem] = Field(default_factory=list)


class AiStatus(BaseModel):
    llm_provider: str
    llm_model: str
    llm_configured: bool
    embedding_provider: str
    embedding_model: str
    embedding_is_semantic: bool
    max_upload_mb: int
    ready_documents: int
    stale_documents: int
