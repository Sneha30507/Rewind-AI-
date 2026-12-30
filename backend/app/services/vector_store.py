"""Vector storage + similarity search.

Vectors live in the SQLite table `knowledge_chunks` (float32 bytes). A search loads ONLY the calling
user's vectors for the current embedding model, scores them with one numpy matrix product (cosine
similarity, since vectors are unit length) and returns the best ones.

This is exact (brute-force) search. It is fast for personal-scale libraries (tens of thousands of
chunks). If you outgrow it, swap this class for Chroma / pgvector / Qdrant: nothing else depends on it.
"""

from dataclasses import dataclass

import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk, KnowledgeDocument


@dataclass
class Hit:
    chunk_id: int
    document_id: int
    filename: str
    chunk_index: int
    text: str
    score: float


def add_chunks(
    db: Session, document: KnowledgeDocument, texts: list[str], vectors: np.ndarray, signature: str
) -> None:
    vectors = np.ascontiguousarray(vectors, dtype=np.float32)
    for index, (text, vector) in enumerate(zip(texts, vectors)):
        db.add(
            KnowledgeChunk(
                document_id=document.id,
                owner_id=document.owner_id,
                chunk_index=index,
                text=text,
                embedding=vector.tobytes(),
                dim=int(vector.shape[0]),
                embedding_model=signature,
            )
        )


def delete_document_chunks(db: Session, document_id: int) -> None:
    db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document_id))


def search(
    db: Session,
    owner_id: int,
    query_vector: np.ndarray,
    signature: str,
    top_k: int,
    min_score: float,
    document_ids: list[int] | None = None,
) -> list[Hit]:
    stmt = (
        select(KnowledgeChunk.id, KnowledgeChunk.embedding, KnowledgeChunk.dim)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(
            KnowledgeChunk.owner_id == owner_id,  # per-user isolation
            KnowledgeDocument.owner_id == owner_id,
            KnowledgeDocument.status == "ready",
            KnowledgeChunk.embedding_model == signature,
            KnowledgeChunk.dim == int(query_vector.shape[0]),
        )
    )
    if document_ids:
        stmt = stmt.where(KnowledgeChunk.document_id.in_(document_ids))
    rows = db.execute(stmt).all()
    if not rows:
        return []

    ids = [r[0] for r in rows]
    matrix = np.vstack([np.frombuffer(r[1], dtype=np.float32) for r in rows])
    scores = matrix @ query_vector.astype(np.float32)
    order = np.argsort(-scores)[:top_k]
    picked = [(ids[i], float(scores[i])) for i in order if scores[i] >= min_score]
    if not picked:
        return []

    details = {
        c.id: (c, fname)
        for c, fname in db.execute(
            select(KnowledgeChunk, KnowledgeDocument.filename)
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(KnowledgeChunk.id.in_([p[0] for p in picked]), KnowledgeChunk.owner_id == owner_id)
        ).all()
    }
    hits: list[Hit] = []
    for chunk_id, score in picked:
        chunk, filename = details[chunk_id]
        hits.append(Hit(chunk.id, chunk.document_id, filename, chunk.chunk_index, chunk.text, round(score, 4)))
    return hits
