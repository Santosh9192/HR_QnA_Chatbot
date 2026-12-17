"""Tests for the /api/chat endpoint.

The RAG service is a fake, so no model, database or Ollama server is needed.
The real RAG service is tested in test_rag_service.py.
"""

import pytest
from fastapi.testclient import TestClient

from app.auth_dependencies import get_auth_service
from app.config import settings
from app.main import app
from app.prompts.system_prompt import FALLBACK_ANSWER
from app.routes.chat import UNEXPECTED_ERROR_DETAIL, get_rag_service
from app.routes.documents import get_document_registry
from app.security.passwords import hash_password
from app.security.tokens import create_access_token
from app.services.auth_repository import AuthRepository
from app.services.auth_service import AuthService, LoginRateLimiter
from app.services.document_registry import DocumentRegistry
from app.services.rag_service import (
    SERVICE_ERROR_ANSWER,
    STATUS_ANSWERED,
    STATUS_LLM_ERROR,
    STATUS_NO_EVIDENCE,
    STATUS_RETRIEVAL_ERROR,
    InvalidRAGQuestionError,
)


def make_source(**overrides):
    source = {
        "document_id": "doc-uuid-1",
        "filename": "employee_handbook.pdf",
        "page": 5,
        "snippet": "Employees get 20 days of annual leave.",
    }
    source.update(overrides)
    return source


def make_result(**overrides):
    result = {
        "question": "What is the annual leave policy?",
        "answer": "You get 20 days (employee_handbook.pdf, page 5).",
        "sources": [make_source()],
        "status": STATUS_ANSWERED,
        "error": None,
    }
    result.update(overrides)
    return result


class FakeRAG:
    def __init__(self, result=None, error=None):
        self.result = make_result() if result is None else result
        self.error = error
        self.calls = []

    def answer(self, question, top_k=None, allowed_document_ids=None):
        self.calls.append((question, top_k))
        if self.error is not None:
            raise self.error
        return self.result


@pytest.fixture(scope="module")
def chat_password_hash():
    return hash_password("Phase5-Chat-Pass-1")


@pytest.fixture()
def make_client(tmp_path, monkeypatch, chat_password_hash):
    monkeypatch.setattr(
        settings,
        "auth_secret_key",
        "phase5-chat-api-test-key-0123456789-abcdefghijklmnopqrstuvwxyz",
    )
    registry = DocumentRegistry(tmp_path / "registry.db")
    auth_repo = AuthRepository(tmp_path / "registry.db")
    admin = auth_repo.create_user(
        "admin@example.com", chat_password_hash, role="admin"
    )
    auth_service = AuthService(
        repository=auth_repo,
        rate_limiter=LoginRateLimiter(max_attempts=100),
        registration_rate_limiter=LoginRateLimiter(max_attempts=100),
    )
    headers = {
        "Authorization": f"Bearer {create_access_token(admin.id, 'admin')}"
    }
    clients = []

    def _make(fake):
        app.dependency_overrides[get_rag_service] = lambda: fake
        app.dependency_overrides[get_auth_service] = lambda: auth_service
        app.dependency_overrides[get_document_registry] = lambda: registry
        client = TestClient(app)
        client.headers.update(headers)
        clients.append(client)
        return client

    yield _make

    app.dependency_overrides.clear()
    for client in clients:
        client.close()


def ask(client, question="What is the annual leave policy?", **extra):
    return client.post("/api/chat", json={"question": question, **extra})


# ---------------------------------------------------------------------------
# Answers
# ---------------------------------------------------------------------------


def test_successful_question_and_answer(make_client):
    client = make_client(FakeRAG())

    response = ask(client)

    assert response.status_code == 200
    assert response.json() == make_result()


def test_source_references_are_preserved(make_client):
    sources = [
        make_source(document_id="doc-a", filename="leave.pdf", page=2),
        make_source(
            document_id="doc-b",
            filename="pay.pdf",
            page=9,
            snippet="Salary is paid on the last working day.",
        ),
    ]
    fake = FakeRAG(make_result(sources=sources))
    client = make_client(fake)

    body = ask(client).json()

    assert body["sources"] == sources
    assert body["sources"][0]["document_id"] == "doc-a"
    assert body["sources"][0]["page"] == 2


def test_no_relevant_evidence_returns_exact_fallback(make_client):
    fake = FakeRAG(
        make_result(
            answer=FALLBACK_ANSWER,
            sources=[],
            status=STATUS_NO_EVIDENCE,
        )
    )
    client = make_client(fake)

    response = ask(client, "What is the dress code?")

    assert response.status_code == 200
    assert response.json()["answer"] == (
        "The requested information is not available in the provided HR documents."
    )
    assert response.json()["status"] == STATUS_NO_EVIDENCE
    assert response.json()["sources"] == []


def test_unsupported_answer_returns_fallback(make_client):
    fake = FakeRAG(
        make_result(
            answer=FALLBACK_ANSWER, sources=[], status="unsupported"
        )
    )
    client = make_client(fake)

    response = ask(client)

    assert response.status_code == 200
    assert response.json()["answer"] == FALLBACK_ANSWER
    assert response.json()["status"] == "unsupported"


def test_top_k_is_passed_to_the_rag_service(make_client):
    fake = FakeRAG()
    client = make_client(fake)

    ask(client, top_k=2)

    assert fake.calls == [("What is the annual leave policy?", 2)]


def test_question_is_trimmed_before_the_rag_call(make_client):
    fake = FakeRAG()
    client = make_client(fake)

    ask(client, "  What is the annual leave policy?  ")

    assert fake.calls[0][0] == "What is the annual leave policy?"


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("question", ["", "   ", "\n\t "])
def test_empty_or_blank_question_is_rejected(make_client, question):
    fake = FakeRAG()
    client = make_client(fake)

    response = ask(client, question)

    assert response.status_code == 422
    assert fake.calls == []


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"question": None},
        {"question": 123},
        {"question": "Valid?", "top_k": 0},
        {"question": "Valid?", "top_k": -1},
        {"question": "Valid?", "top_k": "many"},
    ],
)
def test_malformed_request_is_rejected(make_client, payload):
    fake = FakeRAG()
    client = make_client(fake)

    response = client.post("/api/chat", json=payload)

    assert response.status_code == 422
    assert fake.calls == []


def test_invalid_json_body_is_rejected(make_client):
    fake = FakeRAG()
    client = make_client(fake)

    response = client.post(
        "/api/chat",
        content=b"this is not json",
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert fake.calls == []


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


def test_retrieval_error_returns_503_without_internal_details(make_client):
    fake = FakeRAG(
        make_result(
            answer=SERVICE_ERROR_ANSWER,
            sources=[],
            status=STATUS_RETRIEVAL_ERROR,
            error="database is down at C:\\secret\\chroma",
        )
    )
    client = make_client(fake)

    response = ask(client)

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == STATUS_RETRIEVAL_ERROR
    assert body["answer"] == SERVICE_ERROR_ANSWER
    assert body["error"] is None
    assert "database is down" not in response.text
    assert "secret" not in response.text


def test_llm_error_returns_503_without_internal_details(make_client):
    fake = FakeRAG(
        make_result(
            answer=SERVICE_ERROR_ANSWER,
            sources=[make_source()],
            status=STATUS_LLM_ERROR,
            error="http://localhost:11434/api/chat timed out",
        )
    )
    client = make_client(fake)

    response = ask(client)

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == STATUS_LLM_ERROR
    assert body["error"] is None
    assert "11434" not in response.text


def test_unexpected_error_returns_generic_500(make_client):
    fake = FakeRAG(error=RuntimeError("secret stack trace"))
    client = make_client(fake)

    response = ask(client)

    assert response.status_code == 500
    assert response.json()["detail"] == UNEXPECTED_ERROR_DETAIL
    assert "secret stack trace" not in response.text


def test_service_rejects_question_with_422(make_client):
    # Defensive: the schema catches blank input first, but the route maps
    # the service error to 422 too, not to 500.
    fake = FakeRAG(error=InvalidRAGQuestionError("The question is empty."))
    client = make_client(fake)

    response = ask(client, "Valid?")

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# No bypass of the RAG service
# ---------------------------------------------------------------------------


def test_endpoint_uses_the_rag_service(make_client):
    fake = FakeRAG(make_result(answer="Only the RAG answer."))
    client = make_client(fake)

    body = ask(client).json()

    assert len(fake.calls) == 1
    assert body["answer"] == "Only the RAG answer."
    assert body["status"] == STATUS_ANSWERED


# ---------------------------------------------------------------------------
# Existing APIs still work
# ---------------------------------------------------------------------------


def test_health_and_document_apis_still_work(make_client, tmp_path, monkeypatch):
    monkeypatch.setattr(
        settings,
        "auth_secret_key",
        "phase4-chat-api-test-key-0123456789-abcdefghijklmnopqrstuvwxyz",
    )
    client = make_client(FakeRAG())
    registry = DocumentRegistry(tmp_path / "registry.db")
    auth_repo = AuthRepository(tmp_path / "registry.db")
    admin = auth_repo.create_user(
        "docadmin@example.com",
        hash_password("Phase5-Doc-Admin-Pass-1"),
        role="admin",
    )
    auth_service = AuthService(
        repository=auth_repo,
        rate_limiter=LoginRateLimiter(max_attempts=100),
    )
    app.dependency_overrides[get_document_registry] = lambda: registry
    app.dependency_overrides[get_auth_service] = lambda: auth_service
    headers = {"Authorization": f"Bearer {create_access_token(admin.id, 'admin')}"}

    assert client.get("/api/health").status_code == 200
    assert client.get("/health").status_code == 200

    listing = client.get("/api/documents", headers=headers)
    assert listing.status_code == 200
    assert listing.json() == {"documents": [], "total": 0}

    missing = client.delete("/api/documents/unknown-id", headers=headers)
    assert missing.status_code == 404
