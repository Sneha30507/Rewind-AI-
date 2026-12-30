"""Better retrieval for the assistant: hybrid ranking, multi-document coverage, follow-up handling.

Phase 5 search is a pure vector search. This module wraps it with three improvements:
  1. Hybrid score: vector similarity plus how many of the question's keywords the passage contains.
  2. Relevance cut + diversity: weak passages are dropped and results are spread across documents
     (best passage of each document first), so one long file cannot crowd out the others.
  3. Follow-up questions ("and what about refunds?") are turned into a standalone search query.
"""

from dataclasses import replace
from typing import Any

from app.services.text_terms import keyword_score, search_terms

VECTOR_WEIGHT = 0.75
KEYWORD_WEIGHT = 0.25
RELATIVE_CUTOFF = 0.5   # drop passages scoring below this fraction of the best one
MAX_POOL = 60

FOLLOW_UP_WORDS = {
    "it", "its", "they", "them", "their", "this", "that", "those", "these", "he", "she", "also", "more", "again",
    "then", "else", "another", "same", "previous", "earlier", "above", "isme", "usme", "iska", "uska", "iske", "uske",
    "yeh", "woh", "aur", "phir",
}

CONDENSE_PROMPT = (
    "Rewrite the user's last message as ONE standalone search query that can be understood without the "
    "conversation. Keep names, numbers and technical terms. Output only the query, no quotes or explanation."
)


def rerank(hits: list, terms: list[str], top_k: int, per_doc_cap: int = 2) -> list:
    """Hybrid score, relative cut-off and per-document diversity. Pure function (easy to test)."""
    if not hits:
        return []
    scored = []
    for h in hits:
        final = h.score if not terms else VECTOR_WEIGHT * h.score + KEYWORD_WEIGHT * keyword_score(terms, h.text)
        scored.append(replace(h, score=round(final, 4)))
    scored.sort(key=lambda h: h.score, reverse=True)
    best = scored[0].score
    scored = [h for h in scored if h.score >= best * RELATIVE_CUTOFF]

    by_doc: dict[int, list] = {}
    for h in scored:
        by_doc.setdefault(h.document_id, []).append(h)
    picked: list = []
    for rank in range(per_doc_cap):  # round 1: best passage of every document, round 2: second best...
        for doc_hits in by_doc.values():
            if rank < len(doc_hits):
                picked.append(doc_hits[rank])
    picked.sort(key=lambda h: h.score, reverse=True)
    return picked[:top_k]


def retrieve(db, owner_id: int, query: str, settings, embedder, *, top_k: int | None = None,
             document_ids: list[int] | None = None, per_doc_cap: int = 2) -> list:
    """Hybrid, multi-document retrieval over the signed-in user's documents only."""
    from app.services import knowledge_service  # local import keeps this module light for unit tests

    wanted = top_k or settings.knowledge_top_k
    pool = min(max(wanted * 4, 20), MAX_POOL)
    hits = knowledge_service.semantic_search(db, owner_id, query, settings, embedder, top_k=pool,
                                             document_ids=document_ids)
    return rerank(hits, search_terms(query, limit=10), wanted, per_doc_cap)


# ------------------------------------------------------------------ follow-up questions
def looks_like_follow_up(message: str, history: list[dict]) -> bool:
    if not history:
        return False
    words = [w.strip("?.!,").lower() for w in message.split()]
    return len(words) <= 8 or any(w in FOLLOW_UP_WORDS for w in words)


def heuristic_standalone(message: str, history: list[dict]) -> str:
    """No model needed: put the previous user question in front of the follow-up."""
    previous = next((h["content"] for h in reversed(history) if h["role"] == "user"), "")
    if not previous or previous.strip() == message.strip():
        return message
    return f"{previous.strip()[:200]} {message}"[:400]


def condense_query(llm: Any, history: list[dict], message: str) -> str:
    """The text to search with. Equal to `message` unless it is a follow-up that depends on earlier turns."""
    if not looks_like_follow_up(message, history):
        return message
    fallback = heuristic_standalone(message, history)
    if llm is None:
        return fallback
    from app.services.llm import ChatMessage, LLMError

    transcript = "\n".join(f"{h['role']}: {h['content'][:400]}" for h in history[-6:])
    prompt = f"Conversation so far:\n{transcript}\n\nLast user message: {message}\n\nStandalone search query:"
    try:
        rewritten = llm.generate(CONDENSE_PROMPT, [ChatMessage("user", prompt)], max_tokens=120).strip().strip('"')
    except LLMError:
        return fallback
    return rewritten if 0 < len(rewritten) <= 300 else fallback
