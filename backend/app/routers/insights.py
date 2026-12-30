"""Phase 6: document summaries and smart recommendations."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from app.dependencies import AppSettings, CurrentUser, DbSession
from app.routers.assistant import get_llm_dep
from app.routers.knowledge import Embedder
from app.schemas import ErrorResponse
from app.schemas.phase6 import RecommendationResponse, RelatedItem, SummaryRead, SummaryRequest
from app.services import recommendations_service, summarization_service

router = APIRouter(tags=["insights"], responses={401: {"model": ErrorResponse}})

Llm = Annotated[Any, Depends(get_llm_dep)]


@router.post("/api/knowledge/documents/{document_id}/summary", response_model=SummaryRead,
             responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}, 502: {"model": ErrorResponse}})
def create_summary(document_id: int, db: DbSession, user: CurrentUser, llm: Llm,
                   payload: SummaryRequest | None = None) -> SummaryRead:
    """Generate (or return the cached) summary. Uses the AI model when configured, otherwise an extractive summary."""
    summary = summarization_service.summarize(db, user.id, document_id, llm,
                                              regenerate=bool(payload and payload.regenerate))
    return SummaryRead.model_validate(summary)


@router.get("/api/knowledge/documents/{document_id}/summary", response_model=SummaryRead,
            responses={404: {"model": ErrorResponse}})
def read_summary(document_id: int, db: DbSession, user: CurrentUser) -> SummaryRead:
    return SummaryRead.model_validate(summarization_service.get_summary(db, user.id, document_id))


@router.get("/api/knowledge/documents/{document_id}/related", response_model=RecommendationResponse,
            responses={404: {"model": ErrorResponse}})
def related_documents(document_id: int, db: DbSession, user: CurrentUser, settings: AppSettings,
                      embedder: Embedder) -> RecommendationResponse:
    items = recommendations_service.related_documents(db, user.id, document_id, settings, embedder, 5)
    return RecommendationResponse(query=None, document_id=document_id, items=[RelatedItem(**i) for i in items])


@router.get("/api/recommendations", response_model=RecommendationResponse)
def recommendations(db: DbSession, user: CurrentUser, settings: AppSettings, embedder: Embedder,
                    q: Annotated[str | None, Query(min_length=1, max_length=500)] = None,
                    document_id: Annotated[int | None, Query(ge=1)] = None) -> RecommendationResponse:
    """Knowledge related to a question and/or a document: documents, memories and projects."""
    items = recommendations_service.recommend(db, user.id, settings, embedder, query=q, document_id=document_id)
    return RecommendationResponse(query=q, document_id=document_id, items=[RelatedItem(**i) for i in items])
