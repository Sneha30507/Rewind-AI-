# Rewind AI Backend (Phases 2-5)

FastAPI + SQLAlchemy 2 + SQLite backend for the Rewind AI dashboard in `../rewind-ai-react/`.

**Includes:** health check, user registration/login (JWT), a Memories API (create, list, get, update, delete, search, per-category counts) and a Projects API (create, list, search, get, update, delete). Every user only sees their own data. The React frontend in `../rewind-ai-react/` uses all of these.

**Phase 5 adds:** Document Vault (PDF/TXT/DOCX upload, text extraction, chunking, embeddings, per-user vector search) and a real AI Assistant endpoint with document-grounded (RAG) answers. See "Phase 5" at the end of this file.

**Not included yet (later phases):** activity analytics, external integrations, OCR for scanned PDFs.

---

## 1. Setup

Requires **Python 3.10 or newer**. Run everything from the `backend/` folder.

**Windows (PowerShell)**
```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

**macOS / Linux**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

> If PowerShell blocks activation, run once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### Create your secret key (required)

Open `.env` and replace the `SECRET_KEY` placeholder with a random value. Generate one:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

The app **refuses to start** if `SECRET_KEY` is missing, shorter than 32 characters, or still the placeholder. Never commit `.env` (it is in `.gitignore`).

## 2. Run

```bash
uvicorn app.main:app --reload --port 8000
```

- API: http://localhost:8000
- Interactive docs (try every endpoint): http://localhost:8000/docs
- Health check: http://localhost:8000/api/health

Then run the frontend as usual (`npm run dev` in `rewind-ai-react/`, it serves on **http://localhost:3000**).

## 3. Configuration (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `SECRET_KEY` | *(required)* | Signs login tokens. 32+ random characters. |
| `CORS_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Frontend origins allowed to call the API. Taken from `vite.config.ts` (port 3000). |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Login token lifetime. |
| `DATABASE_URL` | `sqlite:///backend/rewind.db` | Leave unset for local development. |
| `ENVIRONMENT` | `development` | Label shown by `/api/health`. |

## 4. Authentication

Every `/api/memories/*` and `/api/projects/*` endpoint requires a logged-in user.

| Method | Path | What it does |
|---|---|---|
| POST | `/api/auth/register` | `{"email", "password"}` → creates account (password 8–128 chars) |
| POST | `/api/auth/login` | `{"email", "password"}` → `{"access_token", "token_type", "expires_in"}` |
| GET | `/api/auth/me` | Returns the logged-in user |

Send the token on every request: `Authorization: Bearer <access_token>`.

**In `/docs`:** register, log in, copy `access_token`, click **Authorize** (top right), paste the token. Then try the memory endpoints.

How it is kept safe:
- Passwords are hashed with **scrypt** and a random salt; plain-text passwords are never stored or returned.
- Tokens are signed with `SECRET_KEY` from the environment and expire.
- Each memory has an `owner_id`. All queries filter by the logged-in user, so another user's memory returns **404** (same as "does not exist").
- Wrong password and unknown email give the *same* error, so attackers cannot discover which emails are registered.

## 5. Memories API

| Method | Path | Notes |
|---|---|---|
| POST | `/api/memories` | Create. `title` required (1–200 chars, trimmed). Optional: `content` (≤50,000), `category` (default `general`, ≤50), `tags` (≤20 tags, each ≤30 chars; trimmed, de-duplicated). |
| GET | `/api/memories` | List, newest-updated first. Query: `category`, `limit` (1–100, default 20), `offset` (default 0). |
| GET | `/api/memories/search?q=...` | Case-insensitive search in title **or** content. Also accepts `category`, `limit`, `offset`. |
| GET | `/api/memories/categories` | `{"items":[{"category":"code","count":3}],"total":3}` — per-category counts (case-insensitive), used by the Vault counters. |
| GET | `/api/memories/{id}` | Get one. |
| PUT | `/api/memories/{id}` | **Replaces** the memory (send `title`, `content`, `category`, `tags`). |
| DELETE | `/api/memories/{id}` | Returns `{"deleted": true, "id": 1}`. |

List/search response:
```json
{ "items": [ { "id": 1, "title": "...", "content": "...", "category": "work",
               "tags": ["a"], "created_at": "2026-10-27T10:00:00+00:00",
               "updated_at": "2026-10-27T10:00:00+00:00" } ],
  "total": 1, "limit": 20, "offset": 0 }
```

All errors use one format:
```json
{ "error": { "code": "validation_error", "message": "Request validation failed",
             "details": [ { "field": "body.title", "message": "String should have at least 1 character" } ] } }
```
Status codes: `401` not logged in, `404` not found, `409` email already registered, `422` invalid input, `500` database error (details are logged on the server, not sent to the client).

Search treats `%` and `_` as normal characters, not SQL wildcards. SQLite's case-insensitive matching is reliable for English/ASCII letters only.

### Example with curl (macOS/Linux; on Windows use `/docs` instead)
```bash
curl -X POST localhost:8000/api/auth/register -H "Content-Type: application/json" \
  -d '{"email":"me@example.com","password":"a-long-password"}'
TOKEN=$(curl -s -X POST localhost:8000/api/auth/login -H "Content-Type: application/json" \
  -d '{"email":"me@example.com","password":"a-long-password"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
curl -X POST localhost:8000/api/memories -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"title":"Deploy notes","content":"Run build, upload dist","category":"work","tags":["deploy"]}'
curl "localhost:8000/api/memories/search?q=deploy" -H "Authorization: Bearer $TOKEN"
```

## 5b. Projects API

| Method | Path | Notes |
|---|---|---|
| POST | `/api/projects` | Create. `title` required (1–200 chars, trimmed). Optional: `description` (≤10,000, default `""`), `status` (`planning` \| `active` \| `on_hold` \| `completed`, default `active`), `progress` (integer 0–100, default 0), `tags` (same rules as memories). |
| GET | `/api/projects` | List, newest-updated first. Query: `q` (case-insensitive search in title **or** description), `status`, `limit` (1–100, default 20), `offset`. |
| GET | `/api/projects/{id}` | Get one. |
| PUT | `/api/projects/{id}` | **Replaces** the project (send `title`, `description`, `status`, `progress`, `tags`). |
| DELETE | `/api/projects/{id}` | Returns `{"deleted": true, "id": 1}`. |

Response fields: `id`, `title`, `description`, `status`, `progress`, `tags`, `created_at`, `updated_at`. The owner is stored (`projects.owner_id`) and enforced on every query but is not returned, matching memories. Another user's project gives **404**, the same as a missing one. `progress` and `tags` exist because the existing "My Projects" cards show a progress bar and tag chips.

## 6. Database

- **SQLite** file at `backend/rewind.db` (created automatically, ignored by Git). No database server needed.
- **Tables** (`users`, `memories`, `projects`) are created on startup with `Base.metadata.create_all()`. This only creates *missing* tables; it never deletes data and never changes existing tables.
- **Phase 2 database change:** one new table, `projects`. An existing Phase 1 `rewind.db` is upgraded automatically on the next start: `create_all` adds the missing table and leaves `users` and `memories` untouched (no manual migration step, nothing to delete). `tests/test_phase1_upgrade.py` checks exactly this. **Back up `rewind.db` first if it holds data you care about.**
- **Alembic is not used yet.** For a first phase with 2 tables, `create_all` is simpler to learn. Once the schema starts changing (new columns), switch to Alembic migrations so existing data can be upgraded. Moving to PostgreSQL later is mostly a `DATABASE_URL` change.
- **If you change a model** during development, delete `rewind.db` and restart (this erases your local data) or use Alembic.
- Data persists across restarts because it is stored in the file, not in memory.

## 7. Tests

```bash
pytest
```

Tests use a temporary in-memory database and their own test secret, so they never touch your real `rewind.db` or `.env`. They cover health/CORS, registration/login/tokens, password hashing, memory CRUD, validation, pagination, search, categories, project CRUD/validation/search/status filter, per-user isolation, persistence across engine restarts and the Phase 1 → Phase 2 database upgrade.

## 8. How the frontend connects

`rewind-ai-react/src/api.ts` is the single HTTP client (base URL from `VITE_API_BASE_URL`), `src/endpoints.ts` has one typed function per endpoint, and `src/auth.tsx` handles login state. The Vault page uses Memories (the Vault's type — doc / code / link / image / general — is stored as the memory `category`), My Projects and the Home page use Projects. The Vault's **file upload** is not supported by the API; the page creates text memories and links instead.

## 9. Security notes and limitations

- Login has basic brute-force protection: 5 failed attempts per (client address + email) in 15 minutes returns `429` with a `Retry-After` header (`LOGIN_MAX_FAILURES`, `LOGIN_WINDOW_SECONDS`). The counter is in memory (one process); use a shared store such as Redis if you run several workers. There is still no account lockout, CAPTCHA or per-IP global limit.
- Use **HTTPS** in production and set a strong, private `SECRET_KEY` and a real `CORS_ORIGINS`.
- Tokens cannot be revoked before they expire. "Log out" in the UI only deletes the token in the browser; there is no refresh or server-side logout endpoint. Keep the lifetime short.
- No email verification or password reset yet.
- The frontend keeps the token in `localStorage` (simplest option), which any script on the page can read (XSS). Acceptable for local development; consider httpOnly cookies before deploying.
- SQLite is for local development. Use PostgreSQL for a deployed multi-user app.
- Authentication and ownership checks are in place, but this has not had a professional security review. Do not treat it as production-ready.

## 10. Project structure

```
backend/
├── app/
│   ├── main.py            # app creation, CORS, startup (create tables)
│   ├── database.py        # engine, session, Base
│   ├── dependencies.py    # DB session + "current user" from token
│   ├── core/              # config (.env), security (hash/JWT), errors
│   ├── models/            # SQLAlchemy tables: User, Memory, Project
│   ├── schemas/           # Pydantic request/response models + validation
│   ├── routers/           # URL endpoints: health, auth, memories, projects
│   └── services/          # database logic (kept out of routers)
├── tests/
├── requirements.txt
├── pytest.ini
├── .env.example
└── .gitignore
```

# Phase 3: Engineering Workspace

The existing Phase 1/2 authentication, project and memory APIs remain in place. Phase 3 adds the following owner-scoped endpoints, all requiring a bearer token:

- `POST/GET /api/engineering/workflows` creates and pages through persisted workflows.
- `GET /api/engineering/workflows/{id}` returns the workflow, proposed changes and event timeline.
- `POST /api/engineering/workflows/{id}/plan` creates an explicitly labelled `rule_based_fallback` plan. No LLM provider is configured, and this planner does not inspect project files.
- `PUT /api/engineering/workflows/{id}/plan` saves an edited plan; `POST .../approve` records plan approval.
- `POST /api/engineering/workflows/{id}/changes` stores a reviewable patch record after plan approval. Paths are project-relative; absolute, drive-prefixed and parent traversal paths are rejected. Approval records review only and never writes files.
- `POST /api/engineering/workflows/{id}/changes/{change_id}/approve|reject` records an individual decision.
- `POST /api/engineering/workflows/{id}/checks` returns explicit runner availability. Currently no isolated runner exists, so no shell command executes and the response says `executed: false`.
- `GET/POST /api/engineering/memories` searches/lists and creates project engineering notes with keyword matching.

Additive tables are `engineering_workflows`, `workflow_events`, `proposed_changes`, and `project_engineering_memories`. Startup `create_all` adds these missing tables while preserving existing tables and records. It does not modify existing columns; use versioned migrations for future column changes.

The frontend workspace is at `/engineering`. It provides workflow creation/history, labelled plan review and approval, patch proposal/review, runner status, a timeline and project memory. It uses the existing API client and project selector.

## Phase 3 verification

From `backend/`, run `pytest`. From `rewind-ai-react/`, run `npm run build`. Tests use a temporary SQLite database. No API key is needed for the rule-based plan or memory search. A configured LLM and an isolated target-project runner are not included; see the security limitations above.


---

# Phase 4: Autonomous AI Agent

An agent that turns an instruction into a dependency-aware plan, executes it step by step on **your real data**, retries recoverable failures, asks for approval before changing anything, and writes a report.

## What it can and cannot do (read this first)

- **Planning is rule-based**, not an LLM. It detects three intents from keywords: *project analysis* (analyze / improve / review / audit...), *memory cleanup* (duplicate / clean / tidy + memories) and *planning* (everything else: your request is split into a prioritized checklist). No API key is needed or used.
- **Analysis is metadata-level.** It inspects projects (status, progress, description, tags, staleness), engineering workflows, project notes and the Knowledge Vault. It does **not** read source code or files, so it is not a code review.
- **Tools are a fixed whitelist** (`app/services/agent_tools.py`). There is no shell, file-system or network access, and the instruction text is never executed.
- **Write/delete tools need your approval per step:** `save_insight_memory` (creates one memory) and `remove_duplicate_memories` (deletes duplicates, keeping the oldest of each group). Until you approve, nothing is written.
- **Time estimates are heuristics**, shown as such.
- **Retry policy:** only errors classified as recoverable (e.g. a briefly locked database) are retried, up to 3 attempts. Everything else fails immediately with a plain-language cause and suggestion. A step is never marked completed unless its tool returned normally; steps that depend on a failed step are *skipped*, not run.
- Execution runs in a background thread of the API process. If the server restarts mid-task, the task is marked **failed (interrupted)** on next start and can be retried.

## New files

| File | Purpose |
|---|---|
| `app/models/agent.py` | Tables `agent_tasks`, `agent_steps`, `agent_logs`, `agent_reports` (created automatically on startup; existing data untouched) |
| `app/services/agent_planner.py` | Intent detection, task breakdown, priorities, dependencies, estimates |
| `app/services/agent_tools.py` | Tool registry (the only things the agent can do) |
| `app/services/agent_executor.py` | Step runner: dependencies, approvals, retries, error explanations, crash recovery |
| `app/services/agent_reports.py` | Structured report + Markdown |
| `app/services/agent_service.py` | Task lifecycle, views, dashboard |
| `app/services/memory_intelligence.py` | Relevance search, related memories, duplicate detection |
| `app/routers/agent.py`, `app/schemas/agent.py` | API |
| `tests/test_agent.py`, `tests/test_memory_intelligence.py` | 31 new tests |

Modified: `app/main.py` (router + startup recovery), `app/models/__init__.py`, `app/core/config.py` (two optional settings), `app/core/utils.py` (two helpers). Phases 1-3 code is otherwise unchanged.

## Optional settings (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `AGENT_RETRY_DELAY_SECONDS` | `0.5` | Base back-off between retries of a recoverable error |
| `AGENT_MAX_RUNNING_TASKS` | `2` | Tasks one user may run at the same time |

## Endpoints (all require `Authorization: Bearer <token>`; everything is scoped to the signed-in user)

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/agent/plan-preview` | Show the plan for an instruction; creates nothing |
| POST | `/api/agent/tasks` | Create + plan a task (`auto_start: true` also runs it) |
| GET | `/api/agent/tasks` | Execution history (`status`, `limit`, `offset`) |
| GET | `/api/agent/tasks/{id}` | Task with steps, progress, context and logs (poll this) |
| POST | `/api/agent/tasks/{id}/start` \| `cancel` \| `retry` | Run, cancel, retry failed/skipped steps |
| DELETE | `/api/agent/tasks/{id}` | Delete task, steps, logs and report |
| POST | `/api/agent/tasks/{id}/steps/{step_id}/approve` \| `reject` | Decide a step that needs approval |
| POST | `/api/agent/tasks/{id}/steps/{step_id}/complete` | Mark one of *your* checklist steps done |
| GET | `/api/agent/tasks/{id}/report` | Structured report + Markdown |
| POST | `/api/agent/tasks/{id}/report/save` | Save the report to the Knowledge Vault (once; never duplicates) |
| GET | `/api/agent/dashboard` | Counts, active task, recent tasks and failures, memory stats |
| GET | `/api/agent/memory/search?q=` | Ranked search over memories, project notes, projects, earlier tasks |
| GET | `/api/agent/memory/{id}/related` | Memories connected by shared tags/vocabulary |
| GET | `/api/agent/memory/duplicates` | Duplicate groups (deleting uses the existing `DELETE /api/memories/{id}`) |

Task statuses: `planned`, `running`, `awaiting_approval`, `awaiting_user`, `completed`, `failed`, `cancelled`.

## Phase 4 verification

```powershell
cd backend
.venv\Scripts\Activate.ps1
python -m pytest -q          # 139 tests: 108 from Phases 1-3 + 31 new
```


---

## Phase 5: Document Vault + RAG

### What is real
- `POST /api/knowledge/documents` (multipart `file`) validates type, size and content signature, then **processes in the background**: extract text, split into overlapping chunks, embed, store.
- Vectors are stored in the SQLite table `knowledge_chunks`; search is exact cosine similarity (numpy) and **always filtered by the logged-in user**. Another user's document returns 404.
- `POST /api/assistant/chat` retrieves the best chunks, asks the configured LLM to answer **only** from them, and returns the answer plus source file names and excerpts. If nothing relevant is found, or the model says it is not in the documents, the answer says so and the model is not allowed to guess.

### Endpoints
| Method | Path | Purpose |
|---|---|---|
| POST | `/api/knowledge/documents` | Upload (PDF/TXT/DOCX, max `KNOWLEDGE_MAX_UPLOAD_MB`) |
| GET | `/api/knowledge/documents` | List (filename, type, size, status, date) |
| GET | `/api/knowledge/documents/{id}` | Details + extracted text preview |
| DELETE | `/api/knowledge/documents/{id}` | Delete document, text and all its embeddings |
| POST | `/api/knowledge/documents/{id}/reindex` | Re-embed from stored text (after changing embedding provider) |
| POST | `/api/knowledge/search` | Semantic search: `{query, top_k?, document_ids?}` |
| GET | `/api/assistant/status` | What is configured (booleans only, never keys) |
| POST | `/api/assistant/chat` | `{message, history?, use_documents?, document_ids?}` |

### Database changes
Two new tables, created automatically on startup (existing tables are untouched): `knowledge_documents` and `knowledge_chunks` (both cascade-delete with the user / document).

### Honest limitations
- **Default embeddings are not semantic.** `EMBEDDING_PROVIDER=local` matches shared words (with light stemming), not meaning. It is for trying the feature offline. Use `EMBEDDING_PROVIDER=openai` for real semantic search.
- **No LLM key = no generated answers.** The assistant then returns the matching excerpts only.
- Only the extracted text is stored, not the original file. Scanned (image-only) PDFs fail with a clear message; there is no OCR.
- The vector store is a brute-force SQLite implementation: fine for personal libraries, replace `services/vector_store.py` (Chroma / pgvector / Qdrant) if you outgrow it.
- Live calls to Anthropic / OpenAI were **not** run in the automated tests (no key available there); request formats are tested with mocked HTTP.


---

# Completion pass (after Phase 5)

- **Assistant uses your memories and projects.** With "Answer from my documents" switched OFF, `/api/assistant/chat` now adds the signed-in user's memories and projects that match words in the question to the model prompt (keyword match, owner-filtered, max 5 of each). With documents ON, answers still come only from document excerpts.
- **Login rate limiting** (see section 9).
- **Fix:** Latin-1 / Windows-1252 `.txt` files could be decoded as UTF-16 garbage; UTF-16 is now used only when the file has a byte-order mark.
- New tests: `tests/test_completion.py`. These were written without being able to run the backend, so run `pytest` first.
- Still not done: OCR, original-file storage, real-key verification of Anthropic/OpenAI, Activity History / Settings backend, token revocation, email verification and password reset, Alembic migrations, PostgreSQL.


---

# Phase 6: AI Intelligence & Personal Knowledge Assistant

Phase 6 extends Phase 5; nothing was removed. All new endpoints require `Authorization: Bearer <token>` and only ever
touch the signed-in user's data (another user's ids return `404`).

## What was added

| Feature | Where |
|---|---|
| Saved conversations + conversational memory | `models/conversation.py`, `services/conversation_service.py`, `routers/conversations.py` |
| Hybrid retrieval, multi-document results, follow-up questions | `services/retrieval.py`, `services/text_terms.py` |
| Context-aware assistant (documents + memories + projects + earlier turns) | `services/rag_service.py`, `routers/assistant.py` |
| Document summaries (short, detailed, key points, insights) | `services/summarization_service.py`, `services/summary_utils.py`, `routers/insights.py` |
| Smart recommendations / related documents | `services/recommendations_service.py`, `services/recommend_utils.py`, `routers/insights.py` |

New tables (`conversations`, `conversation_messages`, `document_summaries`) are created automatically at startup. No existing table was changed, so no migration is needed.

## API

**Assistant** (extended, still backward compatible)

`POST /api/assistant/chat` body: `{ "message": "...", "use_documents": true, "conversation_id": 12 }`
- Without `conversation_id` a new conversation is created (titled from the first message); with it, the saved history is used (`history` is ignored).
- Response adds: `conversation_id`, `message_id`, `search_query` (what was really searched, different from the question for follow-ups) and `related` (suggested documents / memories / projects).
- `404` for a conversation that is not yours. A failed model call (`502`) saves nothing.

**Conversations**

| Method + path | Purpose |
|---|---|
| `GET /api/conversations?limit&offset` | List, newest activity first, with `message_count` |
| `POST /api/conversations` `{title?}` | Create an empty conversation |
| `GET /api/conversations/{id}` | Conversation with all messages (each assistant message keeps its `sources`) |
| `PATCH /api/conversations/{id}` `{title}` | Rename |
| `DELETE /api/conversations/{id}` | Delete it and all its messages |

**Retrieval**: `POST /api/knowledge/search` accepts `"mode": "hybrid"` (default `"semantic"` = Phase 5 behaviour).

**Summaries**

| Method + path | Purpose |
|---|---|
| `POST /api/knowledge/documents/{id}/summary` `{regenerate?}` | Generate (or return the cached) summary. `409` if the document is not ready, `502` if the model fails |
| `GET /api/knowledge/documents/{id}/summary` | Read the cached summary (`404 no_summary` if none) |

Response: `short_summary`, `detailed_summary`, `key_points[]`, `insights[]`, `method` (`llm` or `extractive`), `model`.

**Recommendations**

| Method + path | Purpose |
|---|---|
| `GET /api/knowledge/documents/{id}/related` | Documents with similar content, with the shared topics as the reason |
| `GET /api/recommendations?q=...&document_id=...` | Documents, memories and projects related to a question and/or a document |

## How it works

- **Conversational memory.** Every turn is saved. The last 10 messages go to the model as history. Older messages of the same conversation that share words with the new question are added as an "Earlier in this conversation" note, so something said 30 messages ago can still be recalled. A follow-up such as "and can they be carried over?" is rewritten into a standalone search query (by the model if configured, otherwise by prefixing the previous question) before searching.
- **Retrieval.** Vector score (75%) + keyword overlap (25%), weak passages (below half of the best score) removed, and the best passage of each document taken first, so several documents can contribute to one answer. Answers cite sources; the model is told to answer only from the excerpts and to say so when the answer is not in them.
- **Summaries.** With an LLM configured the model writes the summary as JSON; documents longer than ~12,000 characters are summarised in up to 8 sections first, then combined. Without an LLM an extractive summary (most representative sentences + frequent topics) is produced and labelled `extractive`; it is upgraded to an AI summary the next time you request one with a model configured.
- **Recommendations.** Each document's vector is the average of its passage vectors; documents are ranked by cosine similarity. Memories and projects are matched by keyword. Everything is filtered by owner.

## Setup

1. `pip install -r requirements.txt` (no new required packages).
2. Keep your Phase 5 `.env` (`LLM_PROVIDER`, `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`, `EMBEDDING_PROVIDER`). Use `EMBEDDING_PROVIDER=openai` for real semantic search and re-index documents after switching.
3. PostgreSQL (optional): `pip install "psycopg[binary]"` and set `DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/rewind`. The new models use only portable column types. Vectors are stored as bytea and compared in Python, so no `pgvector` extension is required. Existing SQLite data is not migrated automatically.
4. Run `pytest`. New tests: `tests/test_phase6.py`.

## Known limits

- Retrieval is exact brute-force over the user's own vectors (fine for personal libraries). Switch `vector_store.py` to pgvector/Qdrant for very large ones.
- Conversation recall and personal (memory/project) matching are keyword-based, not semantic.
- A summary of a very long document samples at most 8 sections.
- Answers are returned in one piece (no token streaming).


## Connecting your AI API key (easy way)

From the `backend` folder run `python scripts/configure_ai.py`. It asks which provider you use (Anthropic or OpenAI), reads your key with hidden typing and writes `LLM_PROVIDER`, the key and `EMBEDDING_PROVIDER` into `backend/.env` (created if missing; other lines are kept). The key is never printed or stored anywhere else. Restart the backend afterwards.
