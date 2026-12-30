"""Phase 7: AI planning (with a fake model), clarification, validation, approval, retry, isolation."""

import json

import pytest

from app.services import agent_executor, agent_service, agent_tools
from app.services.llm import LLMError


class FakeLLM:
    provider, model = "fake", "fake-1"

    def __init__(self, *replies):
        self.replies = list(replies)

    def generate(self, system, messages, max_tokens=1024):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def use(monkeypatch, *replies):
    fake = FakeLLM(*replies)
    monkeypatch.setattr(agent_service, "get_llm_client", lambda _s: fake)
    monkeypatch.setattr(agent_tools, "get_llm_client", lambda _s: fake)
    monkeypatch.setattr(agent_executor.time, "sleep", lambda _s: None)


def plan(*tools):
    return json.dumps({"title": "T", "complexity": "complex", "steps": [
        {"title": t, "tool": t, "depends_on": [i] if i else [], "params": {"query": "x"}} for i, t in enumerate(tools)]})


def create(client, headers):
    return client.post("/api/agent/tasks", json={"instruction": "do the thing"}, headers=headers)


def test_ai_plan_runs_only_after_start_and_is_private(client, auth_headers, other_headers, monkeypatch):
    use(monkeypatch, plan("search_documents", "save_insight_memory"))
    task = create(client, auth_headers).json()
    assert task["status"] == "planned" and task["steps"][1]["requires_approval"]
    url = f"/api/agent/tasks/{task['id']}"
    assert client.get(url, headers=other_headers).status_code == 404
    assert client.post(url + "/start", headers=other_headers).status_code == 404
    assert client.post(url + "/start", headers=auth_headers).status_code == 200
    assert client.post(url + "/start", headers=auth_headers).status_code == 409


@pytest.mark.parametrize("reply,status,code", [
    (json.dumps({"question": "Which document?"}), 422, "needs_clarification"),
    (plan("run_shell"), 502, "invalid_plan"),
    ("not json", 502, "invalid_plan"),
    (LLMError("down"), 502, "llm_error"),
])
def test_bad_or_incomplete_plans_create_nothing(client, auth_headers, monkeypatch, reply, status, code):
    use(monkeypatch, reply)
    response = create(client, auth_headers)
    assert response.status_code == status and code in response.text
    assert client.get("/api/agent/tasks", headers=auth_headers).json()["total"] == 0


def test_missing_document_fails_honestly(client, auth_headers, monkeypatch):
    use(monkeypatch, plan("summarize_document"))
    task = create(client, auth_headers).json()
    client.post(f"/api/agent/tasks/{task['id']}/start", headers=auth_headers)
    done = client.get(f"/api/agent/tasks/{task['id']}", headers=auth_headers).json()
    assert done["status"] == "failed" and "not found" in done["steps"][0]["error"]["message"]
