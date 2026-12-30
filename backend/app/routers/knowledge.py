from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, UploadFile
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.database import SessionLocal
from app.dependencies import AppSettings, CurrentUser, DbSession
from app.schemas import DeleteResult, ErrorResponse
from app.schemas.knowledge import (
    DocumentDetail, DocumentList, DocumentRead, SearchHit, SearchRequest, SearchResponse,
)
from app.services import knowledge_service, retrieval
from app.services.embeddings import get_embedder
from app.services.knowledge_extract import ALLOWED_TYPES, clean_filename, file_type_from_name

router = APIRouter(
    prefix="/api/knowledge",
    tags=["knowledge"],
    responses={401: {"model": ErrorResponse}},
)

PREVIEW_CHARS = 20_000
EXCERPT_CHARS = 500


def get_session_factory() -> Callable[[], Session]:
    """Background jobs open their own DB session. Tests override this."""
    return SessionLocal


def get_embedder_dep(settings: AppSettings) -> Any:
    return get_embedder(settings)


SessionFactory = Annotated[Callable[[], Session], Depends(get_session_factory)]
Embedder = Annotated[Any, Depends(get_embedder_dep)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


def _read_upload(file: UploadFile, settings: Settings) -> bytes:
    limit = settings.knowledge_max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise AppError(413, "file_too_large", f"File is too large. The limit is {settings.knowledge_max_upload_mb} MB.")
    if not data:
        raise AppError(422, "empty_file", "The file is empty.")
    return data


def _check_signature(file_type: str, data: bytes) -> None:
    """Cheap check that the content matches the extension (so a renamed .exe is rejected up front)."""
    ok = {
        "pdf": data.lstrip()[:4] == b"%PDF",
        "docx": data[:2] == b"PK",
        "txt": b"\x00" not in data[:4096] or data[:2] in (b"\xff\xfe", b"\xfe\xff"),
    }[file_type]
    if not ok:
        raise AppError(422, "invalid_file", f"This file is not a valid {file_type.upper()} document.")


@router.post("/documents", response_model=DocumentRead, status_code=201,
             responses={413: {"model": ErrorResponse}, 415: {"model": ErrorResponse}, 422: {"model": ErrorResponse}})
def upload_document(
    background: BackgroundTasks,
    db: DbSession,
    user: CurrentUser,
    settings: AppSettings,
    session_factory: SessionFactory,
    embedder: Embedder,
    file: Annotated[UploadFile, File(description="A PDF, TXT or DOCX file")],
) -> DocumentRead:
    filename = clean_filename(file.filename)
    if not filename:
        raise AppError(422, "invalid_filename", "The file needs a name.")
    file_type = file_type_from_name(filename)
    if file_type is None:
        raise AppError(415, "unsupported_file_type",
                       f"Unsupported file type. Upload one of: {', '.join(sorted(t.upper() for t in ALLOWED_TYPES))}.")
    data = _read_upload(file, settings)
    _check_signature(file_type, data)

    doc = knowledge_service.create_document(db, user.id, filename, file_type, len(data), settings)
    background.add_task(knowledge_service.process_upload, session_factory, doc.id, data, settings, embedder)
    return DocumentRead.model_validate(doc)


@router.get("/documents", response_model=DocumentList)
def list_documents(db: DbSession, user: CurrentUser, limit: Limit = 50, offset: Offset = 0) -> DocumentList:
    items, total = knowledge_service.list_documents(db, user.id, limit, offset)
    return DocumentList(items=[DocumentRead.model_validate(d) for d in items], total=total, limit=limit, offset=offset)


@router.get("/documents/{document_id}", response_model=DocumentDetail, responses={404: {"model": ErrorResponse}})
def get_document(document_id: int, db: DbSession, user: CurrentUser) -> DocumentDetail:
    doc = knowledge_service.get_document(db, user.id, document_id)
    base = DocumentRead.model_validate(doc)
    return DocumentDetail(
        **base.model_dump(),
        text_preview=doc.text_content[:PREVIEW_CHARS],
        preview_truncated=len(doc.text_content) > PREVIEW_CHARS,
    )


@router.delete("/documents/{document_id}", response_model=DeleteResult, responses={404: {"model": ErrorResponse}})
def delete_document(document_id: int, db: DbSession, user: CurrentUser) -> DeleteResult:
    knowledge_service.delete_document(db, user.id, document_id)
    return DeleteResult(id=document_id)


@router.post("/documents/{document_id}/reindex", response_model=DocumentRead,
             responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}})
def reindex_document(
    document_id: int, background: BackgroundTasks, db: DbSession, user: CurrentUser,
    settings: AppSettings, session_factory: SessionFactory, embedder: Embedder,
) -> DocumentRead:
    """Re-create the chunks and embeddings from the stored text (use after changing the embedding provider)."""
    doc = knowledge_service.get_document(db, user.id, document_id)
    if doc.status == "processing":
        raise AppError(409, "already_processing", "This document is still being processed.")
    if not doc.text_content:
        raise AppError(409, "no_text", "This document has no extracted text. Delete it and upload it again.")
    doc.status = "processing"
    doc.error_message = None
    db.commit()
    db.refresh(doc)
    background.add_task(knowledge_service.reindex_document, session_factory, doc.id, settings, embedder)
    return DocumentRead.model_validate(doc)


@router.post("/search", response_model=SearchResponse, responses={502: {"model": ErrorResponse}})
def search_documents(payload: SearchRequest, db: DbSession, user: CurrentUser, settings: AppSettings,
                     embedder: Embedder) -> SearchResponse:
    if payload.mode == "hybrid":
        hits = retrieval.retrieve(db, user.id, payload.query, settings, embedder,
                                  top_k=payload.top_k, document_ids=payload.document_ids)
    else:
        hits = knowledge_service.semantic_search(
            db, user.id, payload.query, settings, embedder, payload.top_k, payload.document_ids
        )
    return SearchResponse(
        query=payload.query,
        results=[
            SearchHit(
                document_id=h.document_id, filename=h.filename, chunk_index=h.chunk_index, score=h.score,
                excerpt=h.text if len(h.text) <= EXCERPT_CHARS else h.text[:EXCERPT_CHARS].rstrip() + "...",
            )
            for h in hits
        ],
        embedding_model=embedder.info.signature,
        is_semantic=embedder.info.is_semantic,
        stale_documents=knowledge_service.count_stale_documents(db, user.id, embedder.info.signature),
    )
