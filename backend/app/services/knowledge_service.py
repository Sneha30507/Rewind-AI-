"""Document upload, processing (extract -> chunk -> embed -> store), listing, deletion and search.
Every function that touches documents is scoped to one owner."""

import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.core.utils import utc_now
from app.models import KnowledgeDocument
from app.services import vector_store
from app.services.embeddings import EmbeddingError
from app.services.knowledge_chunker import chunk_text
from app.services.knowledge_extract import ExtractionError, extract_text

logger = logging.getLogger(__name__)

MAX_TEXT_CHARS = 2_000_000


def create_document(
    db: Session, owner_id: int, filename: str, file_type: str, size_bytes: int, settings: Settings
) -> KnowledgeDocument:
    count = db.scalar(
        select(func.count()).select_from(KnowledgeDocument).where(KnowledgeDocument.owner_id == owner_id)
    )
    if (count or 0) >= settings.knowledge_max_documents_per_user:
        raise AppError(
            409, "document_limit_reached",
            f"You can store up to {settings.knowledge_max_documents_per_user} documents. Delete one first.",
        )
    doc = KnowledgeDocument(
        owner_id=owner_id, filename=filename, file_type=file_type, size_bytes=size_bytes, status="processing"
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def get_document(db: Session, owner_id: int, document_id: int) -> KnowledgeDocument:
    doc = db.scalar(
        select(KnowledgeDocument).where(KnowledgeDocument.id == document_id, KnowledgeDocument.owner_id == owner_id)
    )
    if doc is None:
        # Same 404 whether it doesn't exist or belongs to someone else.
        raise AppError(404, "not_found", "Document not found")
    return doc


def list_documents(db: Session, owner_id: int, limit: int, offset: int) -> tuple[list[KnowledgeDocument], int]:
    base = select(KnowledgeDocument).where(KnowledgeDocument.owner_id == owner_id)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    items = db.scalars(
        base.order_by(KnowledgeDocument.created_at.desc(), KnowledgeDocument.id.desc()).limit(limit).offset(offset)
    ).all()
    return list(items), total


def delete_document(db: Session, owner_id: int, document_id: int) -> None:
    doc = get_document(db, owner_id, document_id)
    vector_store.delete_document_chunks(db, doc.id)  # explicit, in addition to the DB cascade
    db.delete(doc)
    db.commit()


def _fail(db: Session, doc: KnowledgeDocument, message: str) -> None:
    db.rollback()
    vector_store.delete_document_chunks(db, doc.id)
    doc.status = "failed"
    doc.error_message = message
    doc.chunk_count = 0
    doc.processed_at = utc_now()
    db.commit()


def _index(db: Session, doc: KnowledgeDocument, settings: Settings, embedder: Any) -> None:
    """Chunk the stored text, embed it and store the vectors. Marks the document ready or failed."""
    try:
        chunks = chunk_text(doc.text_content, settings.knowledge_chunk_chars, settings.knowledge_chunk_overlap)
        if not chunks:
            raise ExtractionError("No readable text was found in this file.")
        if len(chunks) > settings.knowledge_max_chunks_per_document:
            raise ExtractionError(
                f"This document is too large ({len(chunks)} chunks; the limit is "
                f"{settings.knowledge_max_chunks_per_document}). Split it into smaller files."
            )
        vectors = embedder.embed(chunks)
        vector_store.delete_document_chunks(db, doc.id)
        vector_store.add_chunks(db, doc, chunks, vectors, embedder.info.signature)
        doc.chunk_count = len(chunks)
        doc.embedding_model = embedder.info.signature
        doc.status = "ready"
        doc.error_message = None
        doc.processed_at = utc_now()
        db.commit()
    except (ExtractionError, EmbeddingError) as exc:
        _fail(db, doc, str(exc))
    except Exception:  # noqa: BLE001 - never leave a document stuck in "processing"
        logger.exception("Unexpected error while indexing document %s", doc.id)
        _fail(db, doc, "An unexpected error occurred while processing this document.")


def process_upload(
    session_factory: Callable[[], Session], document_id: int, data: bytes, settings: Settings, embedder: Any
) -> None:
    """Background job: extract text from the uploaded bytes, then chunk + embed + store."""
    db = session_factory()
    try:
        doc = db.get(KnowledgeDocument, document_id)
        if doc is None:  # deleted while queued
            return
        try:
            text = extract_text(doc.file_type, data)
            if len(text) > MAX_TEXT_CHARS:
                raise ExtractionError("This document contains too much text. Split it into smaller files.")
        except ExtractionError as exc:
            _fail(db, doc, str(exc))
            return
        doc.text_content = text
        doc.char_count = len(text)
        db.commit()
        _index(db, doc, settings, embedder)
    finally:
        db.close()


def reindex_document(
    session_factory: Callable[[], Session], document_id: int, settings: Settings, embedder: Any
) -> None:
    """Background job: re-chunk and re-embed from the stored text (e.g. after changing embedding provider)."""
    db = session_factory()
    try:
        doc = db.get(KnowledgeDocument, document_id)
        if doc is not None:
            _index(db, doc, settings, embedder)
    finally:
        db.close()


def recover_interrupted_documents(session_factory: Callable[[], Session]) -> int:
    """A document left 'processing' by a previous server process can never finish: mark it failed."""
    db = session_factory()
    try:
        stuck = db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.status == "processing")).all()
        for doc in stuck:
            doc.status = "failed"
            doc.error_message = "Processing was interrupted by a server restart. Upload the file again."
            doc.processed_at = utc_now()
        db.commit()
        return len(stuck)
    finally:
        db.close()


def count_stale_documents(db: Session, owner_id: int, signature: str) -> int:
    """Ready documents embedded with a different model than the current one (they need re-indexing)."""
    return db.scalar(
        select(func.count()).select_from(KnowledgeDocument).where(
            KnowledgeDocument.owner_id == owner_id,
            KnowledgeDocument.status == "ready",
            KnowledgeDocument.embedding_model != signature,
        )
    ) or 0


def count_ready_documents(db: Session, owner_id: int) -> int:
    return db.scalar(
        select(func.count()).select_from(KnowledgeDocument).where(
            KnowledgeDocument.owner_id == owner_id, KnowledgeDocument.status == "ready"
        )
    ) or 0


def semantic_search(
    db: Session, owner_id: int, query: str, settings: Settings, embedder: Any,
    top_k: int | None = None, document_ids: list[int] | None = None,
) -> list[vector_store.Hit]:
    min_score = settings.knowledge_min_score
    if min_score is None:
        min_score = embedder.info.default_min_score
    try:
        query_vector = embedder.embed([query])[0]
    except EmbeddingError as exc:
        raise AppError(502, "embedding_error", str(exc)) from exc
    return vector_store.search(
        db, owner_id, query_vector, embedder.info.signature, top_k or settings.knowledge_top_k, min_score, document_ids
    )
