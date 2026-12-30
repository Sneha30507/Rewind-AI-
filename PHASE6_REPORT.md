# Phase 6 report: AI Intelligence & Personal Knowledge Assistant

## Verification status (read this first)
Written in an environment without network access, so FastAPI, SQLAlchemy and pytest could not be installed and
the npm build could not run. What WAS verified here:
- All backend files compile; all new/changed TypeScript files pass `tsc` syntax checking (type checking against React
  needs `node_modules`).
- Pure logic was executed directly: reranking and diversity, follow-up detection and query rewriting, section splitting,
  summary JSON parsing and fallback, extractive summaries, vector centroids/ranking, login limiter, text decoding.

What has NOT been run yet (please run on your machine):
- `cd backend && pytest` (existing tests + `tests/test_phase6.py` + `tests/test_completion.py`)
- `cd rewind-ai-react && npm run build`
- A real end-to-end run with real `LLM_PROVIDER` / API keys and `EMBEDDING_PROVIDER=openai`.

## Delivered
1. Context-aware assistant: documents, memories, projects and earlier turns; sources and related suggestions on every answer.
2. Conversational memory: saved conversations, history, older-turn recall, rename/delete.
3. Retrieval: hybrid ranking, multi-document results, follow-up query rewriting, weak-result filtering (also `mode: "hybrid"` on `/api/knowledge/search`).
4. Summarization: short + detailed summary, key points, insights (LLM or labelled extractive fallback).
5. Recommendations: related documents, and documents/memories/projects for a question.
6. Frontend: Assistant page with conversation list (responsive), sources, related chips, loading/error states; Documents page with a Summary + Related panel. Existing dark/purple theme classes reused.

## Changed existing files (extended, not replaced)
`rag_service.py`, `routers/assistant.py`, `routers/knowledge.py` (search `mode`), `schemas/knowledge.py`, `main.py`, `models/__init__.py`,
`pages/Assistant.tsx` (same features kept, conversation sidebar added), `pages/Documents.tsx` (Summary button), `endpoints.ts`, `types.ts`.

## Not done
OCR, original-file storage, token streaming, Activity/Settings backend, token revocation, email verification, Alembic, semantic (embedding) recall of old messages.
