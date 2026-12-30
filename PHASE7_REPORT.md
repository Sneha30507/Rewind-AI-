# Phase 7: Autonomous AI Agent

Phase 4 already had the agent (tables, executor, retries, approvals, history, UI). Phase 7 extends it.

## Files
New: backend/app/services/llm_planner.py, backend/tests/test_phase7.py, PHASE7_REPORT.md
Changed: services/agent_tools.py, services/agent_service.py, routers/agent.py, tests/conftest.py,
TaskComposer.tsx, ExecutionView.tsx

## Features
- AI planning (LLM_PROVIDER) with validation against the tool registry, dependencies and simple/complex class.
- Clarifying question (HTTP 422 `needs_clarification`) when information is missing.
- New tools: search_documents, summarize_document, extract_information.
- Plan is shown first; nothing runs until Approve & run. Data-changing steps need a second approval.
- Atomic start, so a task cannot launch twice.

## API and database
No new endpoints or tables. Under /api/agent: plan-preview, tasks, tasks/{id}, start (approve plan),
cancel (reject), retry, steps/{id}/approve|reject|complete, dashboard, report.

## Run
backend: pip install -r requirements.txt; in .env set LLM_PROVIDER and ANTHROPIC_API_KEY or OPENAI_API_KEY;
uvicorn app.main:app --reload
frontend: npm install; npm run dev

## Testing
222 backend tests pass (216 earlier, 6 new); frontend production build succeeds.
The AI was faked in tests: no real model call and no browser click-through was done.

## Known limitations
- Without a provider, the old keyword planner is used (the task log says so).
- The planner sees document names, not saved memories; recall runs only if it is planned.
- No automatic re-planning after a failure. A clarification means editing the instruction and resubmitting.
- Preview and Generate each call the model, so the two plans can differ.
- Summaries and extraction read the first 40,000 characters.

## Phase 8 candidates
Memory-aware planning, follow-up answers to clarifications, re-planning, streaming progress.
