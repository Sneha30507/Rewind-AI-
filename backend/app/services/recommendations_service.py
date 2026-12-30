"""Smart recommendations: related documents (by content similarity), plus memories and projects that match."""

import logging
from collections import defaultdict

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk, KnowledgeDocument
from app.services import knowledge_service, retrieval
from app.services.rag_service import find_personal
from app.services.recommend_utils import centroid, rank_related
from app.services.text_terms import term_counts

logger = logging.getLogger(__name__)


def _document_centroids(db: Session, owner_id: int, signature: str, dim: int | None = None) -> dict[int, np.ndarray]:
    rows = db.execute(
        select(KnowledgeChunk.document_id, KnowledgeChunk.embedding, KnowledgeChunk.dim)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(KnowledgeChunk.owner_id == owner_id, KnowledgeDocument.owner_id == owner_id,
               KnowledgeDocument.status == "ready", KnowledgeChunk.embedding_model == signature)
    ).all()
    grouped: dict[int, list[np.ndarray]] = defaultdict(list)
    for document_id, blob, d in rows:
        if dim is None or d == dim:
            grouped[document_id].append(np.frombuffer(blob, dtype=np.float32))
    out = {}
    for document_id, vectors in grouped.items():
        c = centroid(vectors)
        if c is not None:
            out[document_id] = c
    return out


def _shared_terms(a_text: str, b_text: str, limit: int = 4) -> list[str]:
    a, b = term_counts(a_text), term_counts(b_text)
    common = [w for w in a if w in b]
    common.sort(key=lambda w: min(a[w], b[w]), reverse=True)
    return common[:limit]


def related_documents(db: Session, owner_id: int, document_id: int, settings, embedder, top_n: int = 5) -> list[dict]:
    """Other documents of the same user whose content is closest to this one."""
    doc = knowledge_service.get_document(db, owner_id, document_id)  # 404 for other users' documents
    centroids = _document_centroids(db, owner_id, embedder.info.signature)
    target = centroids.pop(document_id, None)
    if target is None or not centroids:
        return []
    min_score = max(0.05, (settings.knowledge_min_score if settings.knowledge_min_score is not None
                           else embedder.info.default_min_score) * 0.8)
    ranked = rank_related(target, centroids, top_n, min_score)
    if not ranked:
        return []
    docs = {d.id: d for d in db.scalars(select(KnowledgeDocument).where(
        KnowledgeDocument.owner_id == owner_id, KnowledgeDocument.id.in_([r[0] for r in ranked]))).all()}
    items = []
    for other_id, score in ranked:
        other = docs.get(other_id)
        if other is None:
            continue
        shared = _shared_terms(doc.text_content, other.text_content)
        reason = f"Shares topics: {', '.join(shared)}" if shared else "Similar content"
        items.append({"kind": "document", "id": other.id, "title": other.filename, "reason": reason, "score": score})
    return items


def personal_items(db: Session, owner_id: int, message: str, limit: int = 3) -> list[dict]:
    memories, projects = find_personal(db, owner_id, message, limit)
    items = [{"kind": "memory", "id": m.id, "title": m.title, "reason": f"Saved memory ({m.category})", "score": None}
             for m in memories]
    items += [{"kind": "project", "id": p.id, "title": p.title, "reason": f"Project ({p.status})", "score": None}
              for p in projects]
    return items


def recommend(db: Session, owner_id: int, settings, embedder, *, query: str | None = None,
              document_id: int | None = None, top_n: int = 6) -> list[dict]:
    """Recommendations for a question and/or around one document. Documents first, then memories and projects."""
    items: list[dict] = []
    seen: set[int] = set()
    if document_id is not None:
        for item in related_documents(db, owner_id, document_id, settings, embedder, top_n):
            items.append(item)
            seen.add(item["id"])
    if query:
        hits = retrieval.retrieve(db, owner_id, query, settings, embedder, top_k=top_n)
        best: dict[int, tuple[str, float]] = {}
        for h in hits:
            if h.document_id not in best:
                best[h.document_id] = (h.filename, h.score)
        for doc_id, (filename, score) in best.items():
            if doc_id not in seen and doc_id != document_id:
                items.append({"kind": "document", "id": doc_id, "title": filename,
                              "reason": "Matches your question", "score": score})
                seen.add(doc_id)
        # documents related to the best match
        if best:
            top_doc = max(best, key=lambda d: best[d][1])
            for item in related_documents(db, owner_id, top_doc, settings, embedder, 3):
                if item["id"] not in seen and item["id"] != document_id:
                    item["reason"] = f"Related to {best[top_doc][0]}"
                    items.append(item)
                    seen.add(item["id"])
        items += personal_items(db, owner_id, query)
    docs = [i for i in items if i["kind"] == "document"][:top_n]
    return docs + [i for i in items if i["kind"] != "document"]
