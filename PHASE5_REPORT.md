# Rewind AI - Phase 5 Report: Knowledge Vault + RAG

## 0. Phase 4 verification (done first, as requested)
**Phase 4 "Real AI Assistant" was NOT integrated in the uploaded code.**
- `rewind-ai-react/src/pages/Assistant.tsx` was a hardcoded demo (`craftReply()` + `setTimeout`; the page said "Demo mode: replies are simulated").
- The backend had no assistant endpoint, no LLM client, no embeddings and no AI-provider settings. (The Phase 4 agent and engineering planner are rule-based, with no LLM.)
- Both READMEs listed AI replies, embeddings, semantic search and file upload as "not included yet".

So there was no existing AI provider config to reuse. I built the minimum real pieces Phase 5 needs (provider-configurable LLM + embeddings, `/api/assistant/chat`) and wired the existing Assistant page to them.

## 1. Completed (all tested)
| Feature | Status |
|---|---|
| Upload PDF / TXT / DOCX (type, size and content-signature validation) | Done |
| Document list: filename, type, size, upload date, status (Processing / Ready / Failed), view, delete, loading + error states | Done |
| Text extraction (PDF via pypdf, DOCX via python-docx, TXT with encoding fallback) | Done |
| Empty / corrupted / encrypted / scanned / unsupported / oversized / renamed-binary files | Done (clear messages) |
| Chunking (paragraph/sentence aware, overlapping) | Done |
| Embeddings: `local` (offline) and `openai` (OpenAI-compatible); keys backend-only | Done |
| Vector store: SQLite table + exact cosine search, filtered per user | Done |
| Semantic search endpoint + UI (file names, excerpts, match %) | Done |
| RAG answers via `/api/assistant/chat` with sources; does not invent; says when info is unavailable | Done |
| Existing Assistant page is now real (history, sources, "Answer from my documents" toggle, error bubbles) | Done |
| Sidebar item "Documents (RAG)" + `/documents` route, dark charcoal/purple styling | Done |
| User isolation (404 for other users' documents; search and chat return nothing) | Done |
| Delete removes document + text + embeddings | Done |
| Re-index endpoint/button; stuck "processing" documents recovered on restart | Done |

## 2. Pending / not done
- **Real LLM and real OpenAI embeddings were never called** (no API keys in my environment). Request/response formats are tested with mocked HTTP only. Your first run with real keys is the true acceptance test.
- Default `local` embeddings are keyword-based, **not semantic**. Short queries against long chunks score low (about 0.13-0.33 in my runs). Use `EMBEDDING_PROVIDER=openai` for real semantic search.
- No OCR: scanned PDFs fail with a clear message. Original files are not kept, only extracted text.
- The UI was not opened in a real browser (none available here). It was type-checked and built, and driven in jsdom against the live backend.
- The existing "Knowledge Vault" page (`/vault`, your saved memories) is unchanged. Documents live on the new page so nothing existing breaks.
- Phase 6 not started.

## 3. Test results
| # | Required test | Result |
|---|---|---|
| 1 | Upload a PDF | PASS (pytest + live server + UI) |
| 2 | Extract text from the PDF | PASS |
| 3 | Embeddings generated and stored (dimension, model, owner checked in the DB) | PASS |
| 4 | Search inside the document | PASS (relevant file ranked first; unrelated query returns nothing) |
| 5 | Ask the Assistant about the document | PASS with a **stub** LLM; on the live server without an LLM it returns the excerpts |
| 6 | Answer uses the correct document context | PASS: the prompt sent to the model contains the right file's text and not the other file's |
| 7 | Another user cannot access it | PASS: GET/DELETE/reindex give 404, list is empty, search + chat return nothing, the model is never called |
| 8 | Delete cleans associated data | PASS: document row and chunk rows gone, search empty |
| 9 | Phase 4 features still work | PASS: all 139 original backend tests still pass |

Totals: backend **174 passed** (139 existing + 35 new in `tests/test_knowledge.py`); `npm run build` OK; jsdom UI run (upload, ready, search, view, unsupported-file error, delete, assistant excerpts + "couldn't find") 2/2 against a live uvicorn with a real SQLite file.

## 4. Files
**New backend:** `models/knowledge.py`, `schemas/knowledge.py`, `routers/knowledge.py`, `routers/assistant.py`, `services/{knowledge_extract, knowledge_chunker, embeddings, llm, vector_store, knowledge_service, rag_service}.py`, `tests/test_knowledge.py`.
**Changed backend:** `main.py`, `core/config.py`, `models/__init__.py`, `requirements.txt`, `.env.example`, `README.md`, `tests/conftest.py` (one added override line).
**New frontend:** `pages/Documents.tsx`.
**Changed frontend:** `pages/Assistant.tsx`, `api.ts` (optional multipart), `endpoints.ts`, `types.ts`, `data.ts` (nav), `App.tsx`, `format.ts`, README.
**DB changes:** tables `knowledge_documents` and `knowledge_chunks` (auto-created on startup; existing data untouched).

## 5. Run on Windows PowerShell
Backend (terminal 1):
```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env      # skip if you already have a .env
# SECRET_KEY must already be set in .env. Optional AI keys: see the Phase 5 block at the bottom of .env.example
uvicorn app.main:app --reload --port 8000
```
Frontend (terminal 2):
```powershell
cd rewind-ai-react
npm install
npm run dev
```
Open http://localhost:3000, log in, open **Documents (RAG)**, upload a PDF, then ask in **AI Assistant**.
Tests: `cd backend; pytest` and `cd rewind-ai-react; npm run build`.
If port 3000 is busy: `taskkill /IM node.exe /F`. If activation is blocked: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

For real AI answers add this to `backend/.env`, then restart uvicorn:
```
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=your-key
EMBEDDING_PROVIDER=openai
OPENAI_API_KEY=your-openai-key
```
After switching the embedding provider, click **Re-index** on each document.
