"""Tests for the completion pass: login rate limiting, TXT encoding fix, assistant using memories/projects."""

import pytest

from app.main import app
from app.routers.assistant import get_llm_dep
from app.services.knowledge_extract import extract_text

PASSWORD = "correct-horse-battery"


class FakeLLM:
    provider = "fake"
    model = "fake-1"

    def __init__(self, reply="Here you go."):
        self.reply = reply
        self.calls: list[tuple[str, list]] = []

    def generate(self, system, messages, max_tokens=1024):
        self.calls.append((system, messages))
        return self.reply


@pytest.fixture()
def fake_llm():
    llm = FakeLLM()
    app.dependency_overrides[get_llm_dep] = lambda: llm
    return llm


def login(client, email, password):
    return client.post("/api/auth/login", json={"email": email, "password": password})


# ---------------------------------------------------------------- login rate limiting
def test_login_is_blocked_after_too_many_failures(client):
    client.post("/api/auth/register", json={"email": "carol@example.com", "password": PASSWORD})
    for _ in range(5):
        assert login(client, "carol@example.com", "wrong-password-1").status_code == 401
    blocked = login(client, "carol@example.com", "wrong-password-1")
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "too_many_attempts"
    assert int(blocked.headers["Retry-After"]) > 0
    # Even the right password is refused while blocked.
    assert login(client, "carol@example.com", PASSWORD).status_code == 429


def test_failures_for_one_email_do_not_block_another(client):
    client.post("/api/auth/register", json={"email": "dave@example.com", "password": PASSWORD})
    client.post("/api/auth/register", json={"email": "erin@example.com", "password": PASSWORD})
    for _ in range(6):
        login(client, "dave@example.com", "wrong-password-1")
    assert login(client, "erin@example.com", PASSWORD).status_code == 200


def test_successful_login_clears_the_failure_count(client):
    client.post("/api/auth/register", json={"email": "frank@example.com", "password": PASSWORD})
    for _ in range(4):
        login(client, "frank@example.com", "wrong-password-1")
    assert login(client, "frank@example.com", PASSWORD).status_code == 200
    for _ in range(4):
        assert login(client, "frank@example.com", "wrong-password-1").status_code == 401


# ---------------------------------------------------------------- TXT encoding
@pytest.mark.parametrize("text", ["Résumé of the café menu!", "café", "plain ascii text here"])
def test_latin1_text_files_are_decoded_correctly(text):
    assert extract_text("txt", text.encode("latin-1")) == text


def test_utf8_and_utf16_text_files_still_work():
    assert extract_text("txt", "héllo wörld".encode("utf-8")) == "héllo wörld"
    assert extract_text("txt", "héllo wörld".encode("utf-16")) == "héllo wörld"


# ---------------------------------------------------------------- assistant uses memories and projects
def _memory(client, headers, title, content):
    r = client.post("/api/memories", headers=headers, json={"title": title, "content": content, "category": "work", "tags": []})
    assert r.status_code == 201, r.text


def _project(client, headers, title, description):
    r = client.post("/api/projects", headers=headers, json={"title": title, "description": description, "status": "active", "progress": 40, "tags": []})
    assert r.status_code == 201, r.text


def chat(client, headers, message, use_documents=False):
    return client.post("/api/assistant/chat", headers=headers, json={"message": message, "use_documents": use_documents})


def test_plain_chat_includes_the_users_matching_memories_and_projects(client, auth_headers, fake_llm):
    _memory(client, auth_headers, "Kubernetes notes", "Staging cluster uses namespace payments-stg")
    _project(client, auth_headers, "Weather App", "Forecast dashboard built with React")
    body = chat(client, auth_headers, "What namespace does the kubernetes staging cluster use?").json()
    assert body["mode"] == "llm" and body["answer"] == "Here you go."
    system, _ = fake_llm.calls[0]
    assert "payments-stg" in system
    assert "Weather App" not in system  # unrelated project is not sent


def test_plain_chat_matches_projects_too(client, auth_headers, fake_llm):
    _project(client, auth_headers, "Weather App", "Forecast dashboard built with React")
    chat(client, auth_headers, "Summarize my weather project")
    system, _ = fake_llm.calls[0]
    assert "Weather App" in system and "Forecast dashboard" in system


def test_plain_chat_never_leaks_another_users_data(client, auth_headers, other_headers, fake_llm):
    _memory(client, auth_headers, "Secret plan", "Alice's launch codename is BLUEFIN")
    chat(client, other_headers, "What is the launch codename plan?")
    system, _ = fake_llm.calls[0]
    assert "BLUEFIN" not in system and "Secret plan" not in system


def test_plain_chat_without_matches_uses_the_normal_prompt(client, auth_headers, fake_llm):
    chat(client, auth_headers, "Explain recursion simply")
    system, _ = fake_llm.calls[0]
    assert "saved memories and projects" not in system


def test_percent_and_underscore_in_questions_do_not_break_the_search(client, auth_headers, fake_llm):
    _memory(client, auth_headers, "Discount", "Offer is 50% off")
    resp = chat(client, auth_headers, "what about 50% or snake_case?")
    assert resp.status_code == 200
