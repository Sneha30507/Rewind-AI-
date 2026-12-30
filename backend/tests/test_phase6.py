"""Phase 6: saved conversations, conversational memory, hybrid retrieval, summaries and recommendations.

As in Phase 5 the chat model is a fake that records the prompts it receives (no API key in tests); everything
else (database, extraction, embeddings, search, isolation) is real.
"""

import json

import pytest

from app.main import app
from app.routers.assistant import get_llm_dep
from tests.test_knowledge import COOKING_TEXT, POLICY_TEXT, make_pdf, upload


class ScriptedLLM:
    """Returns the given replies in order (the last one repeats) and records every call."""

    provider = "fake"
    model = "fake-1"

    def __init__(self, *replies):
        self.replies = list(replies) or ["OK."]
        self.calls: list[tuple[str, list]] = []

    def generate(self, system, messages, max_tokens=1024):
        self.calls.append((system, messages))
        index = min(len(self.calls) - 1, len(self.replies) - 1)
        return self.replies[index]


def use_llm(*replies) -> ScriptedLLM:
    llm = ScriptedLLM(*replies)
    app.dependency_overrides[get_llm_dep] = lambda: llm
    return llm


def no_llm() -> None:
    app.dependency_overrides[get_llm_dep] = lambda: None


def chat(client, headers, message, **extra):
    body = {"message": message, "use_documents": False, **extra}
    return client.post("/api/assistant/chat", headers=headers, json=body)


@pytest.fixture()
def handbook(client, auth_headers):
    r = upload(client, auth_headers, "handbook.pdf", make_pdf(POLICY_TEXT), "application/pdf")
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------- conversations (saved chat history)
def test_chat_creates_a_conversation_and_saves_both_messages(client, auth_headers):
    use_llm("Hello! How can I help?")
    body = chat(client, auth_headers, "Hi there").json()
    assert body["conversation_id"] and body["message_id"]
    conv = client.get(f"/api/conversations/{body['conversation_id']}", headers=auth_headers).json()
    assert conv["title"] == "Hi there" and conv["message_count"] == 2
    assert [(m["role"], m["content"]) for m in conv["messages"]] == [("user", "Hi there"), ("assistant", "Hello! How can I help?")]
    assert conv["messages"][1]["id"] == body["message_id"]


def test_follow_up_in_same_conversation_sends_saved_history_to_the_model(client, auth_headers):
    llm = use_llm("Paris.", "About 2 million people.")
    first = chat(client, auth_headers, "What is the capital of France?").json()
    second = chat(client, auth_headers, "And how many people live there?", conversation_id=first["conversation_id"]).json()
    assert second["conversation_id"] == first["conversation_id"]
    _, messages = llm.calls[1]
    assert [m.role for m in messages] == ["user", "assistant", "user"]
    assert messages[0].content == "What is the capital of France?" and messages[1].content == "Paris."
    detail = client.get(f"/api/conversations/{first['conversation_id']}", headers=auth_headers).json()
    assert detail["message_count"] == 4


def test_list_rename_and_delete_conversations(client, auth_headers):
    use_llm("ok")
    a = chat(client, auth_headers, "first topic").json()["conversation_id"]
    b = chat(client, auth_headers, "second topic").json()["conversation_id"]
    listed = client.get("/api/conversations", headers=auth_headers).json()
    assert listed["total"] == 2 and [c["id"] for c in listed["items"]] == [b, a]  # newest first
    chat(client, auth_headers, "more on the first", conversation_id=a)  # bumps it to the top
    assert client.get("/api/conversations", headers=auth_headers).json()["items"][0]["id"] == a

    renamed = client.patch(f"/api/conversations/{a}", headers=auth_headers, json={"title": "  Trip planning  "})
    assert renamed.status_code == 200 and renamed.json()["title"] == "Trip planning" and renamed.json()["message_count"] == 4
    assert client.patch(f"/api/conversations/{a}", headers=auth_headers, json={"title": "   "}).status_code == 422

    assert client.delete(f"/api/conversations/{a}", headers=auth_headers).status_code == 200
    assert client.get(f"/api/conversations/{a}", headers=auth_headers).status_code == 404
    assert client.delete(f"/api/conversations/{a}", headers=auth_headers).status_code == 404
    assert [c["id"] for c in client.get("/api/conversations", headers=auth_headers).json()["items"]] == [b]


def test_create_empty_conversation(client, auth_headers):
    r = client.post("/api/conversations", headers=auth_headers, json={})
    assert r.status_code == 201 and r.json()["title"] == "New conversation" and r.json()["message_count"] == 0
    r2 = client.post("/api/conversations", headers=auth_headers, json={"title": "Reading list"})
    assert r2.json()["title"] == "Reading list"


def test_deleting_a_conversation_removes_its_messages(client, auth_headers):
    from app.models import ConversationMessage
    from tests.test_knowledge import session

    use_llm("ok")
    cid = chat(client, auth_headers, "to be deleted").json()["conversation_id"]
    db = session()
    assert db.query(ConversationMessage).filter_by(conversation_id=cid).count() == 2
    client.delete(f"/api/conversations/{cid}", headers=auth_headers)
    db.expire_all()
    assert db.query(ConversationMessage).filter_by(conversation_id=cid).count() == 0
    db.close()


def test_conversations_are_private_to_their_owner(client, auth_headers, other_headers):
    llm = use_llm("secret answer")
    cid = chat(client, auth_headers, "alice private question").json()["conversation_id"]
    assert client.get("/api/conversations", headers=other_headers).json()["total"] == 0
    assert client.get(f"/api/conversations/{cid}", headers=other_headers).status_code == 404
    assert client.patch(f"/api/conversations/{cid}", headers=other_headers, json={"title": "x"}).status_code == 404
    assert client.delete(f"/api/conversations/{cid}", headers=other_headers).status_code == 404
    calls_before = len(llm.calls)
    assert chat(client, other_headers, "hi", conversation_id=cid).status_code == 404
    assert len(llm.calls) == calls_before  # the model was never called with Alice's history
    assert client.get(f"/api/conversations/{cid}", headers=auth_headers).status_code == 200  # still there


def test_unknown_conversation_and_auth_required(client, auth_headers):
    use_llm("ok")
    assert chat(client, auth_headers, "hi", conversation_id=9999).status_code == 404
    assert client.get("/api/conversations").status_code == 401
    assert client.get("/api/conversations/1").status_code == 401
    assert client.post("/api/assistant/chat", json={"message": "x", "conversation_id": 1}).status_code == 401


def test_failed_model_call_does_not_leave_a_conversation_behind(client, auth_headers):
    from app.services.llm import LLMError

    class Boom:
        def generate(self, *a, **k):
            raise LLMError("provider down")

    app.dependency_overrides[get_llm_dep] = lambda: Boom()
    assert chat(client, auth_headers, "hello").status_code == 502
    assert client.get("/api/conversations", headers=auth_headers).json()["total"] == 0


def test_assistant_sources_are_saved_with_the_answer(client, auth_headers, handbook):
    use_llm("Employees get 25 days of vacation [1].")
    body = client.post("/api/assistant/chat", headers=auth_headers,
                       json={"message": "How many vacation days do employees get?"}).json()
    assert body["mode"] == "llm_rag" and body["sources"][0]["filename"] == "handbook.pdf"
    detail = client.get(f"/api/conversations/{body['conversation_id']}", headers=auth_headers).json()
    saved = detail["messages"][1]
    assert saved["mode"] == "llm_rag" and saved["sources"][0]["filename"] == "handbook.pdf"
    assert "25 days" in saved["sources"][0]["excerpt"]


# ---------------------------------------------------------------- conversational memory
def test_older_relevant_messages_are_recalled(client, auth_headers):
    llm = use_llm("ok")
    cid = chat(client, auth_headers, "Remember: our kubernetes namespace is payments-stg").json()["conversation_id"]
    for i in range(6):  # pushes the first turn out of the recent-history window
        chat(client, auth_headers, f"unrelated filler number {i}", conversation_id=cid)
    chat(client, auth_headers, "Which kubernetes namespace did I mention?", conversation_id=cid)
    _, messages = llm.calls[-1]
    last = messages[-1].content
    assert "Earlier in this conversation" in last and "payments-stg" in last
    assert not any("payments-stg" in m.content for m in messages[:-1])  # it was outside the recent window


def test_no_recall_block_when_nothing_older_matches(client, auth_headers):
    llm = use_llm("ok")
    cid = chat(client, auth_headers, "hello world").json()["conversation_id"]
    chat(client, auth_headers, "Explain recursion simply", conversation_id=cid)
    _, messages = llm.calls[-1]
    assert "Earlier in this conversation" not in messages[-1].content


def test_follow_up_question_is_rewritten_before_searching(client, auth_headers, handbook):
    llm = use_llm("Employees get 25 days of vacation [1].", "unused vacation days carried over", "Up to 5 days [1].")
    first = client.post("/api/assistant/chat", headers=auth_headers,
                        json={"message": "How many vacation days do employees get?"}).json()
    second = client.post("/api/assistant/chat", headers=auth_headers,
                         json={"message": "and can they be carried over?",
                               "conversation_id": first["conversation_id"]}).json()
    assert second["search_query"] == "unused vacation days carried over"
    assert second["mode"] == "llm_rag" and second["sources"][0]["filename"] == "handbook.pdf"
    _, messages = llm.calls[2]  # call 0 = first answer, call 1 = query rewrite, call 2 = second answer
    assert "5 days" in messages[-1].content and "and can they be carried over?" in messages[-1].content


def test_follow_up_without_model_uses_previous_question_as_context(client, auth_headers, handbook):
    first = use_llm("Employees get 25 days of vacation [1].")
    r1 = client.post("/api/assistant/chat", headers=auth_headers,
                     json={"message": "How many vacation days do employees get?"}).json()
    no_llm()
    r2 = client.post("/api/assistant/chat", headers=auth_headers,
                     json={"message": "and carried over?", "conversation_id": r1["conversation_id"]}).json()
    assert r2["search_query"].startswith("How many vacation days do employees get?")
    assert r2["mode"] == "extractive" and r2["sources"]
    assert len(first.calls) == 1


# ---------------------------------------------------------------- hybrid retrieval
def test_hybrid_search_finds_the_right_document_and_ignores_noise(client, auth_headers, handbook):
    upload(client, auth_headers, "recipes.txt", "\n\n".join(COOKING_TEXT).encode())
    r = client.post("/api/knowledge/search", headers=auth_headers,
                    json={"query": "vacation days employees", "mode": "hybrid"})
    assert r.status_code == 200, r.text
    results = r.json()["results"]
    assert results and results[0]["filename"] == "handbook.pdf" and "25 days" in results[0]["excerpt"]
    assert all(h["filename"] != "recipes.txt" for h in results)
    none = client.post("/api/knowledge/search", headers=auth_headers,
                       json={"query": "quantum chromodynamics gluon", "mode": "hybrid"})
    assert none.status_code == 200 and none.json()["results"] == []


def test_hybrid_search_spreads_results_over_several_documents(client, auth_headers, handbook):
    other = ("Vacation days request form for employees. Employees request vacation days from their manager.\n\n"
             "Vacation days are paid and approved by the manager for every full-time employee.")
    upload(client, auth_headers, "vacation-form.txt", other.encode())
    results = client.post("/api/knowledge/search", headers=auth_headers,
                          json={"query": "vacation days employees", "mode": "hybrid", "top_k": 5}).json()["results"]
    assert {h["filename"] for h in results} == {"handbook.pdf", "vacation-form.txt"}


def test_search_mode_is_validated_and_default_is_unchanged(client, auth_headers, handbook):
    bad = client.post("/api/knowledge/search", headers=auth_headers, json={"query": "vacation", "mode": "bogus"})
    assert bad.status_code == 422
    plain = client.post("/api/knowledge/search", headers=auth_headers, json={"query": "vacation days employees"})
    assert plain.status_code == 200 and plain.json()["results"][0]["filename"] == "handbook.pdf"


def test_hybrid_search_never_returns_other_users_documents(client, auth_headers, other_headers, handbook):
    r = client.post("/api/knowledge/search", headers=other_headers,
                    json={"query": "vacation days employees", "mode": "hybrid"})
    assert r.status_code == 200 and r.json()["results"] == []


# ---------------------------------------------------------------- summaries
SUMMARY_JSON = json.dumps({
    "short_summary": "Company handbook covering vacation and remote work.",
    "detailed_summary": "The handbook states that full-time employees receive 25 vacation days, can carry over 5, and may work from home twice a week.",
    "key_points": ["25 vacation days", "Carry over up to 5 days", "Remote work Tuesday and Thursday"],
    "insights": ["Remote work needs manager approval"],
})


def test_summary_is_generated_by_the_model_and_cached(client, auth_headers, handbook):
    llm = use_llm(SUMMARY_JSON)
    r = client.post(f"/api/knowledge/documents/{handbook['id']}/summary", headers=auth_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["method"] == "llm" and body["model"] == "fake-1"
    assert body["short_summary"].startswith("Company handbook")
    assert body["key_points"] == ["25 vacation days", "Carry over up to 5 days", "Remote work Tuesday and Thursday"]
    assert body["insights"] == ["Remote work needs manager approval"]
    _, messages = llm.calls[0]
    assert "25 days of paid vacation" in messages[0].content  # the real document text was sent

    again = client.post(f"/api/knowledge/documents/{handbook['id']}/summary", headers=auth_headers)
    assert again.status_code == 200 and len(llm.calls) == 1  # cached, no second model call
    assert client.get(f"/api/knowledge/documents/{handbook['id']}/summary", headers=auth_headers).json()["short_summary"] == body["short_summary"]
    regen = client.post(f"/api/knowledge/documents/{handbook['id']}/summary", headers=auth_headers, json={"regenerate": True})
    assert regen.status_code == 200 and len(llm.calls) == 2


def test_summary_without_a_model_is_extractive_and_labelled(client, auth_headers, handbook):
    no_llm()
    r = client.post(f"/api/knowledge/documents/{handbook['id']}/summary", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["method"] == "extractive" and body["model"] == ""
    assert body["short_summary"] and "vacation" in body["detailed_summary"].lower()
    # Once a model is configured the extractive summary is upgraded automatically.
    use_llm(SUMMARY_JSON)
    upgraded = client.post(f"/api/knowledge/documents/{handbook['id']}/summary", headers=auth_headers).json()
    assert upgraded["method"] == "llm"


def test_summary_handles_non_json_model_output(client, auth_headers, handbook):
    use_llm("The handbook covers vacation.\n- 25 days of vacation\n- Remote work on Tuesdays")
    body = client.post(f"/api/knowledge/documents/{handbook['id']}/summary", headers=auth_headers).json()
    assert body["method"] == "llm" and body["detailed_summary"].startswith("The handbook covers vacation")
    assert body["key_points"] == ["25 days of vacation", "Remote work on Tuesdays"]


def test_long_documents_are_summarised_in_sections(client, auth_headers):
    long_text = "\n\n".join(f"Section {i}. " + ("The quarterly revenue grew steadily across regions. " * 40) for i in range(30))
    r = upload(client, auth_headers, "report.txt", long_text.encode())
    assert r.status_code == 201

    class SectionAwareLLM(ScriptedLLM):
        def generate(self, system, messages, max_tokens=1024):
            self.calls.append((system, messages))
            return SUMMARY_JSON if "JSON object" in system else "partial summary"

    llm = SectionAwareLLM()
    app.dependency_overrides[get_llm_dep] = lambda: llm
    body = client.post(f"/api/knowledge/documents/{r.json()['id']}/summary", headers=auth_headers).json()
    assert body["method"] == "llm" and body["short_summary"].startswith("Company handbook")
    assert 2 < len(llm.calls) <= 9  # several section summaries + one final call


def test_summary_errors_and_isolation(client, auth_headers, other_headers, handbook):
    assert client.get(f"/api/knowledge/documents/{handbook['id']}/summary", headers=auth_headers).status_code == 404
    assert client.post("/api/knowledge/documents/9999/summary", headers=auth_headers).status_code == 404
    use_llm(SUMMARY_JSON)
    client.post(f"/api/knowledge/documents/{handbook['id']}/summary", headers=auth_headers)
    assert client.post(f"/api/knowledge/documents/{handbook['id']}/summary", headers=other_headers).status_code == 404
    assert client.get(f"/api/knowledge/documents/{handbook['id']}/summary", headers=other_headers).status_code == 404
    assert client.get(f"/api/knowledge/documents/{handbook['id']}/summary").status_code == 401


def test_model_failure_while_summarising_returns_502(client, auth_headers, handbook):
    from app.services.llm import LLMError

    class Boom:
        model = "x"

        def generate(self, *a, **k):
            raise LLMError("provider down")

    app.dependency_overrides[get_llm_dep] = lambda: Boom()
    r = client.post(f"/api/knowledge/documents/{handbook['id']}/summary", headers=auth_headers)
    assert r.status_code == 502 and r.json()["error"]["code"] == "ai_provider_error"


def test_deleting_a_document_deletes_its_summary(client, auth_headers, handbook):
    from app.models import DocumentSummary
    from tests.test_knowledge import session

    use_llm(SUMMARY_JSON)
    client.post(f"/api/knowledge/documents/{handbook['id']}/summary", headers=auth_headers)
    db = session()
    assert db.query(DocumentSummary).count() == 1
    client.delete(f"/api/knowledge/documents/{handbook['id']}", headers=auth_headers)
    db.expire_all()
    assert db.query(DocumentSummary).count() == 0
    db.close()


# ---------------------------------------------------------------- recommendations
def test_related_documents_rank_similar_content_first(client, auth_headers, handbook):
    similar = ["Employee Handbook addendum. Vacation policy: every full-time employee receives 25 days of paid vacation per year.",
               "Remote work: employees may work from home on Tuesdays and Thursdays with manager approval."]
    s = upload(client, auth_headers, "handbook-addendum.txt", "\n\n".join(similar).encode()).json()
    r = upload(client, auth_headers, "recipes.txt", "\n\n".join(COOKING_TEXT).encode()).json()
    body = client.get(f"/api/knowledge/documents/{handbook['id']}/related", headers=auth_headers)
    assert body.status_code == 200, body.text
    items = body.json()["items"]
    assert items and items[0]["id"] == s["id"] and items[0]["kind"] == "document"
    assert handbook["id"] not in [i["id"] for i in items]
    assert items[0]["reason"]
    recipe_scores = [i["score"] for i in items if i["id"] == r["id"]]
    assert all(items[0]["score"] > sc for sc in recipe_scores)


def test_related_documents_isolation_and_unknown_document(client, auth_headers, other_headers, handbook):
    assert client.get(f"/api/knowledge/documents/{handbook['id']}/related", headers=other_headers).status_code == 404
    assert client.get("/api/knowledge/documents/9999/related", headers=auth_headers).status_code == 404
    assert client.get(f"/api/knowledge/documents/{handbook['id']}/related", headers=auth_headers).json()["items"] == []  # only one document


def test_recommendations_for_a_question_include_documents_memories_and_projects(client, auth_headers, handbook):
    client.post("/api/memories", headers=auth_headers,
                json={"title": "Vacation planning", "content": "Book flights before the vacation days run out", "category": "personal", "tags": []})
    client.post("/api/projects", headers=auth_headers,
                json={"title": "Vacation tracker", "description": "App to track vacation days", "status": "active", "progress": 10, "tags": []})
    r = client.get("/api/recommendations", headers=auth_headers, params={"q": "vacation days"})
    assert r.status_code == 200, r.text
    kinds = {(i["kind"], i["title"]) for i in r.json()["items"]}
    assert ("document", "handbook.pdf") in kinds
    assert ("memory", "Vacation planning") in kinds and ("project", "Vacation tracker") in kinds


def test_recommendations_never_include_other_users_data(client, auth_headers, other_headers, handbook):
    client.post("/api/memories", headers=auth_headers,
                json={"title": "Vacation planning", "content": "private", "category": "personal", "tags": []})
    r = client.get("/api/recommendations", headers=other_headers, params={"q": "vacation days"})
    assert r.status_code == 200 and r.json()["items"] == []


def test_recommendations_validate_input_and_need_login(client, auth_headers):
    assert client.get("/api/recommendations", headers=auth_headers, params={"q": ""}).status_code == 422
    assert client.get("/api/recommendations", headers=auth_headers, params={"document_id": 0}).status_code == 422
    assert client.get("/api/recommendations").status_code == 401
    assert client.get("/api/recommendations", headers=auth_headers).json()["items"] == []  # nothing asked, nothing suggested


def test_chat_answers_include_related_suggestions(client, auth_headers, handbook):
    similar = "Employee Handbook addendum. Vacation policy: every full-time employee receives 25 days of paid vacation per year."
    addendum = upload(client, auth_headers, "handbook-addendum.txt", similar.encode()).json()
    client.post("/api/memories", headers=auth_headers,
                json={"title": "Vacation notes", "content": "ask HR about vacation days", "category": "work", "tags": []})
    use_llm("Employees get 25 days of vacation [1].")
    body = client.post("/api/assistant/chat", headers=auth_headers,
                       json={"message": "How many vacation days do employees get?",
                             "document_ids": [handbook["id"]]}).json()
    assert body["mode"] == "llm_rag"
    related = {(i["kind"], i["id"]) for i in body["related"]}
    assert ("document", addendum["id"]) in related
    assert any(i["kind"] == "memory" and i["title"] == "Vacation notes" for i in body["related"])
    assert ("document", handbook["id"]) not in related  # the cited document is not "related"
