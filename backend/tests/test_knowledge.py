"""Phase 5: Knowledge Vault + RAG.

What is REAL here: file upload, PDF/DOCX/TXT extraction, chunking, vector storage in SQLite, similarity
search, per-user isolation, deletion, and the full request path to the assistant.
What is STUBBED: the chat model. No API key is available in tests, so a fake LLM records the prompt it
receives (that is how we check the right document context is passed). The real HTTP clients are tested
with httpx.MockTransport (request shape only), never against the live provider.
"""

import io

import httpx
import pytest
from docx import Document
from reportlab.pdfgen import canvas

from app.core.config import get_settings
from app.main import app
from app.models import KnowledgeChunk, KnowledgeDocument
from app.routers.assistant import get_llm_dep
from app.routers.knowledge import get_session_factory
from app.services.embeddings import LOCAL_DIM, EmbeddingError, LocalHashEmbedder, OpenAIEmbedder
from app.services.knowledge_chunker import chunk_text
from app.services.knowledge_extract import clean_filename
from app.services.llm import AnthropicClient, LLMError, OpenAIClient

POLICY_TEXT = [
    "Employee Handbook. Vacation policy: every full-time employee receives 25 days of paid vacation per year.",
    "Unused vacation days may be carried over, up to a maximum of 5 days, into the following year.",
    "Remote work: employees may work from home on Tuesdays and Thursdays with manager approval.",
]
COOKING_TEXT = [
    "Grandma's recipe book. Chocolate cake: mix flour, cocoa powder, sugar and eggs, then bake for 35 minutes.",
    "The secret ingredient for the frosting is a spoonful of espresso, which deepens the chocolate flavour.",
]


def make_pdf(lines: list[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800
    for line in lines:
        c.drawString(40, y, line[:110])
        y -= 24
    c.showPage()
    c.save()
    return buf.getvalue()


def make_docx(paragraphs: list[str]) -> bytes:
    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def upload(client, headers, name: str, data: bytes, content_type="application/octet-stream"):
    return client.post("/api/knowledge/documents", headers=headers, files={"file": (name, data, content_type)})


def session():
    return app.dependency_overrides[get_session_factory]()()


class FakeLLM:
    provider = "fake"
    model = "fake-1"

    def __init__(self, reply="The vacation allowance is 25 days [1]."):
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


@pytest.fixture()
def policy_doc(client, auth_headers):
    r = upload(client, auth_headers, "handbook.pdf", make_pdf(POLICY_TEXT), "application/pdf")
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------- 1-3: upload, extraction, embeddings
def test_upload_pdf_is_processed_and_listed(client, auth_headers, policy_doc):
    assert policy_doc["filename"] == "handbook.pdf" and policy_doc["file_type"] == "pdf"
    listed = client.get("/api/knowledge/documents", headers=auth_headers).json()
    assert listed["total"] == 1
    item = listed["items"][0]
    assert item["status"] == "ready", item
    assert item["chunk_count"] >= 1 and item["char_count"] > 100
    assert item["error_message"] is None and item["created_at"]


def test_pdf_text_is_extracted(client, auth_headers, policy_doc):
    detail = client.get(f"/api/knowledge/documents/{policy_doc['id']}", headers=auth_headers).json()
    assert "25 days of paid vacation" in detail["text_preview"]
    assert "Tuesdays and Thursdays" in detail["text_preview"]


def test_embeddings_are_generated_and_stored(client, auth_headers, policy_doc):
    with session() as db:
        chunks = db.query(KnowledgeChunk).filter_by(document_id=policy_doc["id"]).all()
        doc = db.get(KnowledgeDocument, policy_doc["id"])
        assert len(chunks) == doc.chunk_count >= 1
        for ch in chunks:
            assert ch.dim == LOCAL_DIM and len(ch.embedding) == LOCAL_DIM * 4
            assert ch.embedding_model == "local:hash-1024" and ch.owner_id == doc.owner_id
        assert doc.embedding_model == "local:hash-1024"


def test_docx_and_txt_uploads(client, auth_headers):
    d = upload(client, auth_headers, "notes.docx", make_docx(COOKING_TEXT)).json()
    t = upload(client, auth_headers, "plain.txt", "Café opening hours: 9am to 5pm daily.".encode("cp1252")).json()
    for doc in (d, t):
        got = client.get(f"/api/knowledge/documents/{doc['id']}", headers=auth_headers).json()
        assert got["status"] == "ready", got
    assert "espresso" in client.get(f"/api/knowledge/documents/{d['id']}", headers=auth_headers).json()["text_preview"]
    assert "Café" in client.get(f"/api/knowledge/documents/{t['id']}", headers=auth_headers).json()["text_preview"]


# ---------------------------------------------------------------- 4: semantic search
def test_search_finds_relevant_excerpt(client, auth_headers, policy_doc):
    upload(client, auth_headers, "recipes.txt", "\n\n".join(COOKING_TEXT).encode())
    r = client.post("/api/knowledge/search", headers=auth_headers,
                    json={"query": "How many vacation days do employees get?"})
    assert r.status_code == 200
    body = r.json()
    assert body["is_semantic"] is False and body["embedding_model"] == "local:hash-1024"
    assert body["results"], body
    top = body["results"][0]
    assert top["filename"] == "handbook.pdf" and "25 days" in top["excerpt"] and 0 < top["score"] <= 1
    assert all(h["filename"] != "recipes.txt" for h in body["results"])


def test_search_with_no_match_returns_nothing(client, auth_headers, policy_doc):
    r = client.post("/api/knowledge/search", headers=auth_headers, json={"query": "quantum chromodynamics gluon"})
    assert r.status_code == 200 and r.json()["results"] == []


def test_search_validates_input(client, auth_headers):
    assert client.post("/api/knowledge/search", headers=auth_headers, json={"query": "   "}).status_code == 422
    assert client.post("/api/knowledge/search", headers=auth_headers, json={"query": "x", "top_k": 99}).status_code == 422


# ---------------------------------------------------------------- 5-6: RAG answers use the right context
def test_assistant_answers_from_correct_document(client, auth_headers, fake_llm, policy_doc):
    upload(client, auth_headers, "recipes.txt", "\n\n".join(COOKING_TEXT).encode())
    r = client.post("/api/assistant/chat", headers=auth_headers,
                    json={"message": "How many vacation days do employees get?"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "llm_rag" and "25 days" in body["answer"]
    assert [s["filename"] for s in body["sources"]] == ["handbook.pdf"]
    assert "25 days of paid vacation" in body["sources"][0]["excerpt"]
    # The prompt that reached the model contains the handbook excerpt and NOT the recipe.
    system, messages = fake_llm.calls[0]
    prompt = messages[-1].content
    assert "25 days of paid vacation" in prompt and "espresso" not in prompt
    assert "ONLY" in system and "NOT_FOUND" in system


def test_assistant_says_so_when_documents_do_not_contain_answer(client, auth_headers, fake_llm, policy_doc):
    # No chunk is relevant -> the model is not even called, and nothing is invented.
    r = client.post("/api/assistant/chat", headers=auth_headers, json={"message": "Who won the 1998 World Cup?"})
    body = r.json()
    assert body["mode"] == "no_context" and body["sources"] == []
    assert "couldn't find" in body["answer"] and fake_llm.calls == []


def test_model_not_found_is_reported_as_unavailable(client, auth_headers, policy_doc):
    llm = FakeLLM(reply="NOT_FOUND")
    app.dependency_overrides[get_llm_dep] = lambda: llm
    body = client.post("/api/assistant/chat", headers=auth_headers,
                       json={"message": "What is the vacation policy for contractors?"}).json()
    assert body["mode"] == "not_in_documents" and body["sources"] == []
    assert "couldn't find" in body["answer"]


def test_without_llm_returns_excerpts_not_a_fake_answer(client, auth_headers, policy_doc):
    app.dependency_overrides[get_llm_dep] = lambda: None
    body = client.post("/api/assistant/chat", headers=auth_headers,
                       json={"message": "vacation days for employees"}).json()
    assert body["mode"] == "extractive" and "not configured" in body["answer"]
    assert body["sources"] and body["sources"][0]["filename"] == "handbook.pdf"
    plain = client.post("/api/assistant/chat", headers=auth_headers,
                        json={"message": "hello", "use_documents": False}).json()
    assert plain["mode"] == "not_configured" and plain["sources"] == []


def test_chat_without_documents_and_history_handling(client, auth_headers, fake_llm):
    body = client.post("/api/assistant/chat", headers=auth_headers, json={"message": "hi"}).json()
    assert body["mode"] == "no_documents" and fake_llm.calls == []
    r = client.post("/api/assistant/chat", headers=auth_headers, json={
        "message": "and now?", "use_documents": False,
        "history": [{"role": "assistant", "content": "welcome"}, {"role": "user", "content": "hello"},
                    {"role": "assistant", "content": "hi!"}],
    })
    assert r.json()["mode"] == "llm"
    _, msgs = fake_llm.calls[-1]
    assert [m.role for m in msgs] == ["user", "assistant", "user"] and msgs[0].content == "hello"


def test_chat_requires_login_and_validates(client, auth_headers):
    assert client.post("/api/assistant/chat", json={"message": "x"}).status_code == 401
    assert client.post("/api/assistant/chat", headers=auth_headers, json={"message": ""}).status_code == 422
    bad = client.post("/api/assistant/chat", headers=auth_headers,
                      json={"message": "x", "history": [{"role": "system", "content": "evil"}]})
    assert bad.status_code == 422


def test_provider_failure_becomes_clean_502(client, auth_headers, policy_doc):
    class Boom(FakeLLM):
        def generate(self, *a, **k):
            raise LLMError("Could not reach the AI provider.")

    app.dependency_overrides[get_llm_dep] = lambda: Boom()
    r = client.post("/api/assistant/chat", headers=auth_headers, json={"message": "vacation days employees"})
    assert r.status_code == 502 and r.json()["error"]["code"] == "ai_provider_error"


# ---------------------------------------------------------------- 7: isolation between users
def test_other_user_cannot_access_document(client, auth_headers, other_headers, fake_llm, policy_doc):
    doc_id = policy_doc["id"]
    assert client.get(f"/api/knowledge/documents/{doc_id}", headers=other_headers).status_code == 404
    assert client.delete(f"/api/knowledge/documents/{doc_id}", headers=other_headers).status_code == 404
    assert client.post(f"/api/knowledge/documents/{doc_id}/reindex", headers=other_headers).status_code == 404
    assert client.get("/api/knowledge/documents", headers=other_headers).json()["total"] == 0

    search = client.post("/api/knowledge/search", headers=other_headers,
                         json={"query": "vacation days employees", "document_ids": [doc_id]})
    assert search.json()["results"] == []

    chat = client.post("/api/assistant/chat", headers=other_headers,
                       json={"message": "vacation days employees", "document_ids": [doc_id]}).json()
    assert chat["mode"] == "no_documents" and chat["sources"] == []
    assert fake_llm.calls == []  # Alice's text never reached the model for Bob

    # Still intact for the owner.
    assert client.get(f"/api/knowledge/documents/{doc_id}", headers=auth_headers).status_code == 200


def test_requires_authentication(client):
    assert client.get("/api/knowledge/documents").status_code == 401
    assert client.post("/api/knowledge/search", json={"query": "x"}).status_code == 401
    assert client.get("/api/assistant/status").status_code == 401
    r = client.post("/api/knowledge/documents", files={"file": ("a.txt", b"hi", "text/plain")})
    assert r.status_code == 401


# ---------------------------------------------------------------- 8: deletion
def test_delete_removes_document_chunks_and_search_hits(client, auth_headers, policy_doc):
    doc_id = policy_doc["id"]
    with session() as db:
        assert db.query(KnowledgeChunk).filter_by(document_id=doc_id).count() >= 1
    r = client.delete(f"/api/knowledge/documents/{doc_id}", headers=auth_headers)
    assert r.status_code == 200 and r.json()["id"] == doc_id
    assert client.get(f"/api/knowledge/documents/{doc_id}", headers=auth_headers).status_code == 404
    with session() as db:
        assert db.query(KnowledgeChunk).filter_by(document_id=doc_id).count() == 0
        assert db.query(KnowledgeDocument).count() == 0
    again = client.post("/api/knowledge/search", headers=auth_headers, json={"query": "vacation days employees"})
    assert again.json()["results"] == []
    assert client.delete(f"/api/knowledge/documents/{doc_id}", headers=auth_headers).status_code == 404


# ---------------------------------------------------------------- bad files
def test_unsupported_type_rejected(client, auth_headers):
    r = upload(client, auth_headers, "virus.exe", b"MZ\x90\x00")
    assert r.status_code == 415 and r.json()["error"]["code"] == "unsupported_file_type"
    assert upload(client, auth_headers, "noext", b"hello").status_code == 415


def test_empty_file_rejected(client, auth_headers):
    r = upload(client, auth_headers, "empty.txt", b"")
    assert r.status_code == 422 and r.json()["error"]["code"] == "empty_file"


def test_oversized_file_rejected(client, auth_headers):
    small = get_settings().model_copy(update={"knowledge_max_upload_mb": 1})
    app.dependency_overrides[get_settings] = lambda: small
    r = upload(client, auth_headers, "big.txt", b"a" * (1024 * 1024 + 1))
    assert r.status_code == 413 and r.json()["error"]["code"] == "file_too_large"
    assert client.get("/api/knowledge/documents", headers=auth_headers).json()["total"] == 0


def test_renamed_binary_rejected_up_front(client, auth_headers):
    assert upload(client, auth_headers, "fake.pdf", b"MZ not a pdf at all").status_code == 422
    assert upload(client, auth_headers, "fake.docx", b"plain text pretending").status_code == 422
    assert upload(client, auth_headers, "bin.txt", b"\x00\x01\x02\x03" * 50).status_code == 422


def test_corrupted_pdf_is_marked_failed_with_reason(client, auth_headers):
    good = make_pdf(POLICY_TEXT)
    r = upload(client, auth_headers, "broken.pdf", good[: len(good) // 3])
    assert r.status_code == 201
    doc = client.get(f"/api/knowledge/documents/{r.json()['id']}", headers=auth_headers).json()
    assert doc["status"] == "failed" and doc["error_message"] and doc["chunk_count"] == 0


def test_corrupted_docx_is_marked_failed(client, auth_headers):
    r = upload(client, auth_headers, "broken.docx", b"PK\x03\x04 this is not really a zip archive")
    doc = client.get(f"/api/knowledge/documents/{r.json()['id']}", headers=auth_headers).json()
    assert doc["status"] == "failed" and "corrupted" in doc["error_message"]


def test_pdf_without_text_is_marked_failed(client, auth_headers):
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.showPage()
    c.save()
    r = upload(client, auth_headers, "scan.pdf", buf.getvalue())
    doc = client.get(f"/api/knowledge/documents/{r.json()['id']}", headers=auth_headers).json()
    assert doc["status"] == "failed" and "No readable text" in doc["error_message"]


def test_whitespace_only_txt_is_marked_failed(client, auth_headers):
    r = upload(client, auth_headers, "blank.txt", b"   \n\n  \t ")
    doc = client.get(f"/api/knowledge/documents/{r.json()['id']}", headers=auth_headers).json()
    assert doc["status"] == "failed"


def test_filename_is_sanitised(client, auth_headers):
    r = upload(client, auth_headers, "../../etc/passwd.txt", b"hello world")
    assert r.status_code == 201 and r.json()["filename"] == "passwd.txt"
    assert clean_filename("C:\\Users\\me\\a\x00b.pdf") == "ab.pdf"


# ---------------------------------------------------------------- reindex / status / limits
def test_reindex_after_embedding_model_change(client, auth_headers, policy_doc):
    with session() as db:
        db.query(KnowledgeChunk).update({"embedding_model": "openai:old-model"})
        db.query(KnowledgeDocument).update({"embedding_model": "openai:old-model"})
        db.commit()
    stale = client.post("/api/knowledge/search", headers=auth_headers, json={"query": "vacation days employees"}).json()
    assert stale["results"] == [] and stale["stale_documents"] == 1  # old vectors are never compared
    assert client.get("/api/assistant/status", headers=auth_headers).json()["stale_documents"] == 1
    r = client.post(f"/api/knowledge/documents/{policy_doc['id']}/reindex", headers=auth_headers)
    assert r.status_code == 200
    fresh = client.post("/api/knowledge/search", headers=auth_headers, json={"query": "vacation days employees"}).json()
    assert fresh["results"] and fresh["stale_documents"] == 0


def test_status_never_leaks_keys(client, auth_headers):
    s = get_settings().model_copy(update={"llm_provider": "anthropic", "anthropic_api_key": "sk-ant-SECRET123"})
    app.dependency_overrides[get_settings] = lambda: s
    r = client.get("/api/assistant/status", headers=auth_headers)
    assert r.status_code == 200 and "SECRET123" not in r.text
    body = r.json()
    assert body["llm_configured"] is True and body["llm_provider"] == "anthropic"
    assert body["embedding_is_semantic"] is False and body["max_upload_mb"] == 10


def test_document_limit_per_user(client, auth_headers):
    s = get_settings().model_copy(update={"knowledge_max_documents_per_user": 1})
    app.dependency_overrides[get_settings] = lambda: s
    assert upload(client, auth_headers, "a.txt", b"first doc").status_code == 201
    r = upload(client, auth_headers, "b.txt", b"second doc")
    assert r.status_code == 409 and r.json()["error"]["code"] == "document_limit_reached"


def test_pagination(client, auth_headers):
    for i in range(3):
        upload(client, auth_headers, f"d{i}.txt", f"document number {i}".encode())
    page = client.get("/api/knowledge/documents?limit=2&offset=0", headers=auth_headers).json()
    assert page["total"] == 3 and len(page["items"]) == 2
    assert page["items"][0]["filename"] == "d2.txt"  # newest first


# ---------------------------------------------------------------- units: chunker, embedder, providers
def test_chunker_respects_size_and_overlaps():
    text = "\n\n".join(f"Paragraph {i}. " + ("word " * 60).strip() + "." for i in range(12))
    chunks = chunk_text(text, size=500, overlap=100)
    assert len(chunks) > 3 and all(len(c) <= 500 for c in chunks)
    assert chunk_text("short text", 500, 50) == ["short text"]
    assert chunk_text("", 500, 50) == []
    long_sentence = chunk_text("x" * 1800, size=500, overlap=50)
    assert all(len(c) <= 500 for c in long_sentence) and len(long_sentence) >= 4
    # overlap: the start of chunk n+1 repeats words from the end of chunk n
    assert any(w in chunks[1] for w in chunks[0].split()[-5:])


def test_local_embedder_is_deterministic_and_normalised():
    import numpy as np
    e = LocalHashEmbedder()
    a = e.embed(["Employees get paid vacation"])
    b = e.embed(["Employees get paid vacation"])
    assert (a == b).all() and abs(float(np.linalg.norm(a[0])) - 1.0) < 1e-5
    same = float(e.embed(["employee vacations"])[0] @ a[0])
    other = float(e.embed(["chocolate cake frosting"])[0] @ a[0])
    assert same > 0.3 > other


def test_openai_embedder_request_shape_and_errors():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        import json
        body = json.loads(request.content)
        seen["body"] = body
        data = [{"index": i, "embedding": [1.0, 0.0, 0.0] if i == 0 else [0.0, 2.0, 0.0]} for i in range(len(body["input"]))]
        return httpx.Response(200, json={"data": list(reversed(data))})

    s = get_settings().model_copy(update={"openai_api_key": "sk-test", "embedding_provider": "openai"})
    e = OpenAIEmbedder(s, transport=httpx.MockTransport(handler))
    out = e.embed(["a", "b"])
    assert seen["auth"] == "Bearer sk-test" and seen["body"]["model"] == s.embedding_model
    assert out.shape == (2, 3) and abs(out[1][1] - 1.0) < 1e-6  # normalised, order restored
    assert e.info.is_semantic and e.info.signature == f"openai:{s.embedding_model}"

    bad = OpenAIEmbedder(s, transport=httpx.MockTransport(lambda r: httpx.Response(401, json={})))
    with pytest.raises(EmbeddingError) as exc:
        bad.embed(["x"])
    assert "sk-test" not in str(exc.value)
    nokey = OpenAIEmbedder(get_settings().model_copy(update={"openai_api_key": ""}))
    with pytest.raises(EmbeddingError):
        nokey.embed(["x"])


def test_anthropic_client_request_shape():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json
        seen.update(url=str(request.url), key=request.headers["x-api-key"], ver=request.headers["anthropic-version"],
                    body=json.loads(request.content))
        return httpx.Response(200, json={"content": [{"type": "text", "text": "Hello [1]"}]})

    s = get_settings().model_copy(update={"anthropic_api_key": "sk-ant-x", "llm_provider": "anthropic"})
    c = AnthropicClient(s, transport=httpx.MockTransport(handler))
    from app.services.llm import ChatMessage
    assert c.generate("sys", [ChatMessage("user", "q")]) == "Hello [1]"
    assert seen["url"] == "https://api.anthropic.com/v1/messages" and seen["key"] == "sk-ant-x"
    assert seen["body"]["system"] == "sys" and seen["body"]["messages"] == [{"role": "user", "content": "q"}]
    err = AnthropicClient(s, transport=httpx.MockTransport(lambda r: httpx.Response(500, json={})))
    with pytest.raises(LLMError) as exc:
        err.generate("sys", [ChatMessage("user", "q")])
    assert "sk-ant-x" not in str(exc.value)


def test_openai_client_request_shape():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json
        seen.update(url=str(request.url), auth=request.headers["authorization"], body=json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    s = get_settings().model_copy(update={"openai_api_key": "sk-o", "llm_provider": "openai"})
    c = OpenAIClient(s, transport=httpx.MockTransport(handler))
    from app.services.llm import ChatMessage
    assert c.generate("sys", [ChatMessage("user", "q")]) == "ok"
    assert seen["url"].endswith("/chat/completions") and seen["auth"] == "Bearer sk-o"
    assert seen["body"]["messages"][0] == {"role": "system", "content": "sys"}
