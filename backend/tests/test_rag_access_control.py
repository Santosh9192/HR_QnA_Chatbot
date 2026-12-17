"""Phase 5 tests: employee-specific secure retrieval, citations, and chat auth.

All databases, ChromaDB folders, and registries are temporary. The real
registry, real ChromaDB collection, and real PDFs are never modified.
"""

import json
import sqlite3
from types import SimpleNamespace

import pytest

from fastapi.testclient import TestClient

from app.access_dependencies import get_document_access_service
from app.auth_dependencies import get_auth_service
from app.config import settings
from app.main import app
from app.prompts.system_prompt import FALLBACK_ANSWER
from app.routes.chat import get_rag_service
from app.routes.documents import get_document_registry
from app.security.passwords import hash_password
from app.security.tokens import create_access_token
from app.services.auth_repository import AuthRepository
from app.services.auth_service import AuthService, LoginRateLimiter
from app.services.document_access_service import DocumentAccessService
from app.services.document_registry import DocumentRegistry
from app.services.rag_service import (
    STATUS_ANSWERED,
    STATUS_NO_EVIDENCE,
    STATUS_UNSUPPORTED,
    RAGService,
)
from app.services.retrieval_service import STATUS_NO_RESULTS, RetrievalService
from app.services.vector_store import VectorStore

SECRET = "phase5-rag-access-test-key-0123456789-abcdefghijklmnopqrstuvwxyz"
PASSWORD = "Correct-Horse-42"
DOC_A_TEXT = "Leave policy allows 20 days of annual leave."
DOC_B_TEXT = "Leave policy allows 30 days of annual leave."


def make_embedding(position=0):
    vector = [0.0] * 384
    vector[position] = 1.0
    return vector


class FakeQueryEmbedder:
    def __init__(self, position=1):
        self.position = position
        self.calls = []

    def __call__(self, texts):
        self.calls.append(list(texts))
        return [make_embedding(self.position) for _ in texts]


class RecordingLLM:
    """Return a valid claim for whichever allowed passage text is present."""

    def __init__(self):
        self.calls = []

    def generate(self, messages, json_mode=False):
        self.calls.append(messages)
        content = "\n".join(str(message.get("content", "")) for message in messages)
        if "30 days" in content:
            text = DOC_B_TEXT
        elif "20 days" in content:
            text = DOC_A_TEXT
        else:
            return json.dumps({"conflict": False, "claims": []})
        return json.dumps(
            {"conflict": False, "claims": [{"text": text, "passages": [1]}]}
        )


class ScriptedLLM:
    def __init__(self, answer=None, error=None):
        self.answer = answer or json.dumps(
            {"conflict": False, "claims": []}
        )
        self.error = error
        self.calls = []

    def generate(self, messages, json_mode=False):
        self.calls.append(messages)
        if self.error is not None:
            raise self.error
        return self.answer


def make_passage(**overrides):
    passage = {
        "document_id": "doc-a",
        "filename": "leave_a.pdf",
        "page_number": 3,
        "similarity": 0.9,
        "text": DOC_A_TEXT,
    }
    passage.update(overrides)
    return passage


class StaticRetrieval:
    def __init__(self, passages=None, status="ok"):
        self.passages = [] if passages is None else passages
        self.status = status
        self.calls = []

    def retrieve(self, question, top_k=None, allowed_document_ids=None):
        self.calls.append((question, top_k, allowed_document_ids))
        return {
            "question": question,
            "passages": self.passages,
            "status": self.status,
            "top_k": top_k or 4,
            "min_similarity": 0.4,
        }


@pytest.fixture(scope="module")
def password_hash():
    return hash_password(PASSWORD)


@pytest.fixture(autouse=True)
def auth_settings(monkeypatch):
    monkeypatch.setattr(settings, "auth_secret_key", SECRET)
    monkeypatch.setattr(settings, "cors_origins", "http://localhost:5173")
    monkeypatch.setattr(settings, "access_token_expire_minutes", 15)
    monkeypatch.setattr(settings, "refresh_token_expire_days", 7)
    monkeypatch.setattr(settings, "auth_cookie_name", "hr_refresh_token")
    monkeypatch.setattr(settings, "auth_cookie_secure", True)
    monkeypatch.setattr(settings, "auth_cookie_samesite", "strict")
    monkeypatch.setattr(settings, "auth_cookie_path", "/api/auth")
    monkeypatch.setattr(settings, "auth_cookie_domain", "")
    monkeypatch.setattr(settings, "auth_dev_mode", False)


@pytest.fixture()
def api(tmp_path, password_hash):
    registry = DocumentRegistry(tmp_path / "registry.db")
    auth_repo = AuthRepository(tmp_path / "registry.db")
    admin = auth_repo.create_user("admin@example.com", password_hash, role="admin")
    employee_a = auth_repo.create_user(
        "a@example.com", password_hash, role="employee", name="A"
    )
    employee_b = auth_repo.create_user(
        "b@example.com", password_hash, role="employee", name="B"
    )
    no_docs = auth_repo.create_user(
        "none@example.com", password_hash, role="employee", name="None"
    )
    pending = auth_repo.create_user(
        "pending@example.com",
        password_hash,
        role="employee",
        approval_status="pending",
    )
    rejected = auth_repo.create_user(
        "rejected@example.com",
        password_hash,
        role="employee",
        approval_status="rejected",
    )
    inactive = auth_repo.create_user(
        "inactive@example.com",
        password_hash,
        role="employee",
        is_active=False,
    )

    for doc_id, filename, text in (
        ("doc-a", "leave_a.pdf", DOC_A_TEXT),
        ("doc-b", "leave_b.pdf", DOC_B_TEXT),
    ):
        registry.add(
            {
                "document_id": doc_id,
                "filename": filename,
                "total_pages": 5,
                "total_chunks": 1,
                "status": "completed",
                "ocr_warnings": [],
                "created_at": "2026-01-01T10:00:00+00:00",
                "sha256": f"sha-{doc_id}",
                "ocr_status": "not_required",
            }
        )

    assert registry.assign_access("doc-a", employee_a.id, admin.id)
    assert registry.assign_access("doc-b", employee_b.id, admin.id)

    store = VectorStore(
        persist_dir=tmp_path / "chroma", collection_name="phase5_test"
    )
    store.add_chunks(
        [
            {
                "chunk_id": "doc-a::p3::c1",
                "document_id": "doc-a",
                "filename": "leave_a.pdf",
                "page_number": 3,
                "text": DOC_A_TEXT,
                "embedding": make_embedding(0),
            },
            {
                "chunk_id": "doc-b::p4::c1",
                "document_id": "doc-b",
                "filename": "leave_b.pdf",
                "page_number": 4,
                "text": DOC_B_TEXT,
                "embedding": make_embedding(1),
            },
        ]
    )

    embedder = FakeQueryEmbedder(position=1)  # doc-b is the nearest chunk.
    retrieval = RetrievalService(
        vector_store=store,
        embedder=embedder,
        top_k=4,
        min_similarity=0.0,
    )
    llm = RecordingLLM()
    rag = RAGService(retrieval=retrieval, llm=llm)
    auth_service = AuthService(
        repository=auth_repo,
        rate_limiter=LoginRateLimiter(max_attempts=100),
        registration_rate_limiter=LoginRateLimiter(max_attempts=100),
    )
    access = DocumentAccessService(registry=registry, repository=auth_repo)

    app.dependency_overrides[get_document_registry] = lambda: registry
    app.dependency_overrides[get_auth_service] = lambda: auth_service
    app.dependency_overrides[get_rag_service] = lambda: rag
    app.dependency_overrides[get_document_access_service] = lambda: access
    client = TestClient(app)
    try:
        yield SimpleNamespace(
            client=client,
            registry=registry,
            auth_repo=auth_repo,
            store=store,
            embedder=embedder,
            llm=llm,
            rag=rag,
            access=access,
            admin=admin,
            employee_a=employee_a,
            employee_b=employee_b,
            no_docs=no_docs,
            pending=pending,
            rejected=rejected,
            inactive=inactive,
        )
    finally:
        app.dependency_overrides.clear()
        client.close()


def auth_header(user):
    return {
        "Authorization": f"Bearer {create_access_token(user.id, user.role)}"
    }


def ask(api, user=None, question="What is the leave policy?", **extra):
    headers = auth_header(user) if user is not None else {}
    payload = {"question": question, **extra}
    return api.client.post("/api/chat", json=payload, headers=headers)


# ---------------------------------------------------------------------------
# Chat API authorization
# ---------------------------------------------------------------------------


def test_unauthenticated_chat_is_rejected(api):
    response = api.client.post(
        "/api/chat", json={"question": "What is the leave policy?"}
    )

    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"
    assert api.llm.calls == []


@pytest.mark.parametrize("user_attr", ["pending", "rejected", "inactive"])
def test_unapproved_or_inactive_users_cannot_chat(api, user_attr):
    user = getattr(api, user_attr)

    response = ask(api, user)

    assert response.status_code == 401
    assert api.llm.calls == []


def test_admin_can_chat_across_all_registered_documents(api):
    response = ask(api, api.admin, top_k=1)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == STATUS_ANSWERED
    assert body["answer"] == (
        f"{DOC_B_TEXT[:-1]} (leave_b.pdf, page 4)."
    )
    assert body["sources"] == [
        {
            "document_id": "doc-b",
            "filename": "leave_b.pdf",
            "page": 4,
            "snippet": DOC_B_TEXT,
        }
    ]
    assert set(api.access.allowed_document_ids(api.admin)) == {
        "doc-a",
        "doc-b",
    }


def test_employee_a_can_chat_across_all_documents(api):
    response = ask(api, api.employee_a, top_k=1)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == STATUS_ANSWERED
    assert "30 days" in body["answer"]
    assert [source["document_id"] for source in body["sources"]] == ["doc-b"]
    assert set(api.access.allowed_document_ids(api.employee_a)) == {
        "doc-a",
        "doc-b",
    }
    llm_content = "\n".join(
        str(message["content"]) for message in api.llm.calls[-1]
    )
    assert DOC_B_TEXT in llm_content


def test_employee_b_can_chat_across_all_documents(api):
    response = ask(api, api.employee_b, top_k=1)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == STATUS_ANSWERED
    assert "30 days" in body["answer"]
    assert [source["document_id"] for source in body["sources"]] == ["doc-b"]
    assert set(api.access.allowed_document_ids(api.employee_b)) == {
        "doc-a",
        "doc-b",
    }


def test_employee_without_any_assignments_can_chat(api):
    # no_docs has no assignment rows, but every document is shared.
    response = ask(api, api.no_docs, top_k=1)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == STATUS_ANSWERED
    assert "30 days" in body["answer"]
    assert set(api.access.allowed_document_ids(api.no_docs)) == {
        "doc-a",
        "doc-b",
    }


def test_employee_cannot_spoof_document_id_in_request(api):
    response = api.client.post(
        "/api/chat",
        json={
            "question": "What is the leave policy?",
            "top_k": 1,
            "user_id": api.employee_b.id,
            "document_id": "doc-a",
            "document_ids": ["doc-a"],
            "allowed_document_ids": ["doc-a"],
            "role": "admin",
        },
        headers=auth_header(api.employee_a),
    )

    # Server-computed allowed IDs are all documents, so the closer doc-b wins.
    assert response.status_code == 200
    body = response.json()
    assert [source["document_id"] for source in body["sources"]] == ["doc-b"]


def test_different_employees_receive_the_same_shared_results(api):
    first = ask(api, api.employee_a, top_k=1).json()
    second = ask(api, api.employee_b, top_k=1).json()

    assert first["sources"][0]["document_id"] == "doc-b"
    assert second["sources"][0]["document_id"] == "doc-b"
    assert "30 days" in first["answer"]
    assert "30 days" in second["answer"]


# ---------------------------------------------------------------------------
# Vector store and retrieval filtering
# ---------------------------------------------------------------------------


class FakeCollection:
    def __init__(self, count=2):
        self.count_value = count
        self.query_calls = []

    def count(self):
        return self.count_value

    def query(self, **kwargs):
        self.query_calls.append(kwargs)
        metadata = {
            "filename": "leave_a.pdf",
            "page_number": 3,
            "document_id": "doc-a",
        }
        return {
            "ids": [["doc-a::p3::c1"]],
            "documents": [[DOC_A_TEXT]],
            "metadatas": [[metadata]],
            "distances": [[0.1]],
        }


def test_chromadb_query_uses_authorized_document_id_filter(tmp_path):
    store = VectorStore(
        persist_dir=tmp_path / "chroma", collection_name="fake_query"
    )
    fake = FakeCollection()
    store._collection = fake

    results = store.search_chunks(
        make_embedding(0), top_k=2, allowed_document_ids=["doc-a"]
    )

    assert len(results) == 1
    assert fake.query_calls == [
        {
            "query_embeddings": [make_embedding(0)],
            "n_results": 2,
            "include": ["documents", "metadatas", "distances"],
            "where": {"document_id": {"$in": ["doc-a"]}},
        }
    ]


def test_empty_allowed_ids_never_query_chromadb(tmp_path):
    store = VectorStore(
        persist_dir=tmp_path / "chroma", collection_name="fake_empty"
    )
    fake = FakeCollection()
    store._collection = fake

    assert (
        store.search_chunks(
            make_embedding(0), top_k=2, allowed_document_ids=[]
        )
        == []
    )
    assert fake.query_calls == []


class LeakyStore:
    def __init__(self, results):
        self.results = results
        self.calls = []

    def search_chunks(
        self, query_embedding, top_k, allowed_document_ids=None
    ):
        self.calls.append((top_k, allowed_document_ids))
        return self.results


def test_retrieval_post_filters_unauthorized_and_malformed_results():
    # The store ignores the filter and also returns malformed rows.
    store = LeakyStore(
        [
            {
                "chunk_id": "c1",
                "document_id": "doc-a",
                "filename": "leave_a.pdf",
                "page_number": 3,
                "text": DOC_A_TEXT,
                "similarity": 0.8,
            },
            {
                "chunk_id": "c2",
                "document_id": "doc-b",
                "filename": "leave_b.pdf",
                "page_number": 4,
                "text": DOC_B_TEXT,
                "similarity": 0.99,
            },
            {
                "chunk_id": "c3",
                "filename": "missing_id.pdf",
                "page_number": 1,
                "text": "Malformed chunk without document_id.",
                "similarity": 0.9,
            },
            {
                "chunk_id": "c4",
                "document_id": "doc-a",
                "filename": "broken.pdf",
                "page_number": 0,
                "text": "Bad page.",
                "similarity": 0.9,
            },
        ]
    )
    service = RetrievalService(
        vector_store=store,
        embedder=FakeQueryEmbedder(),
        top_k=4,
        min_similarity=0.0,
    )

    response = service.retrieve("Leave?", allowed_document_ids=["doc-a"])

    assert store.calls == [(4, ["doc-a"])]
    assert [passage["document_id"] for passage in response["passages"]] == [
        "doc-a"
    ]
    assert response["passages"][0]["text"] == DOC_A_TEXT


def test_empty_allowed_ids_skip_embedding_and_search():
    store = LeakyStore([{"document_id": "doc-a"}])
    embedder = FakeQueryEmbedder()
    service = RetrievalService(
        vector_store=store, embedder=embedder, min_similarity=0.0
    )

    response = service.retrieve("Leave?", allowed_document_ids=[])

    assert response["status"] == STATUS_NO_RESULTS
    assert response["passages"] == []
    assert store.calls == []
    assert embedder.calls == []


# ---------------------------------------------------------------------------
# LLM and citation protection
# ---------------------------------------------------------------------------


def test_unauthorized_chunks_never_reach_llm_and_sources_are_safe():
    retrieval = StaticRetrieval(
        [
            make_passage(document_id="doc-a", text=DOC_A_TEXT),
            make_passage(
                document_id="doc-b",
                filename="leave_b.pdf",
                page_number=4,
                text=DOC_B_TEXT,
            ),
        ]
    )
    llm = ScriptedLLM(
        json.dumps(
            {
                "conflict": False,
                "claims": [
                    {"text": DOC_A_TEXT, "passages": [1], "document_id": "doc-b"}
                ],
            }
        )
    )
    service = RAGService(retrieval=retrieval, llm=llm)

    response = service.answer("Leave?", allowed_document_ids=["doc-a"])

    assert response["status"] == STATUS_ANSWERED
    assert response["answer"] == (
        f"{DOC_A_TEXT[:-1]} (leave_a.pdf, page 3)."
    )
    assert [source["document_id"] for source in response["sources"]] == ["doc-a"]
    llm_content = "\n".join(
        str(message["content"]) for message in llm.calls[0]
    )
    assert DOC_A_TEXT in llm_content
    assert DOC_B_TEXT not in llm_content
    assert "leave_b.pdf" not in llm_content
    assert retrieval.calls[0][2] == ["doc-a"]


def test_malformed_chunks_without_document_ids_are_rejected():
    retrieval = StaticRetrieval(
        [
            make_passage(
                document_id="",
                filename="no_id.pdf",
                text="Chunk with no document ID.",
            )
        ]
    )
    llm = ScriptedLLM()
    response = RAGService(retrieval=retrieval, llm=llm).answer(
        "Leave?", allowed_document_ids=["doc-a"]
    )

    assert response["answer"] == FALLBACK_ANSWER
    assert response["sources"] == []
    assert response["status"] == STATUS_NO_EVIDENCE
    assert llm.calls == []


def test_empty_allowed_ids_never_cause_unrestricted_retrieval():
    retrieval = StaticRetrieval([make_passage()])
    llm = ScriptedLLM()
    service = RAGService(retrieval=retrieval, llm=llm)

    response = service.answer("Leave?", allowed_document_ids=[])

    assert response["answer"] == FALLBACK_ANSWER
    assert response["sources"] == []
    assert response["status"] == STATUS_NO_EVIDENCE
    assert retrieval.calls == []
    assert llm.calls == []


def test_unauthorized_retrieval_result_is_rejected_before_llm():
    retrieval = StaticRetrieval(
        [
            make_passage(
                document_id="doc-b",
                filename="leave_b.pdf",
                page_number=4,
                text=DOC_B_TEXT,
            )
        ]
    )
    llm = ScriptedLLM()
    service = RAGService(retrieval=retrieval, llm=llm)

    response = service.answer("Leave?", allowed_document_ids=["doc-a"])

    assert response["answer"] == FALLBACK_ANSWER
    assert response["sources"] == []
    assert response["status"] == STATUS_NO_EVIDENCE
    assert llm.calls == []
    assert "leave_b.pdf" not in response["answer"]


def test_fabricated_passage_ids_and_document_ids_are_rejected():
    retrieval = StaticRetrieval(
        [
            make_passage(document_id="doc-a", page_number=3),
            make_passage(
                document_id="doc-a",
                page_number=5,
                text="Sick leave needs a medical note.",
            ),
        ]
    )
    bad_passage = ScriptedLLM(
        json.dumps(
            {
                "conflict": False,
                "claims": [
                    {"text": DOC_A_TEXT, "passages": [99], "document_id": "fake"}
                ],
            }
        )
    )
    response = RAGService(retrieval=retrieval, llm=bad_passage).answer(
        "Leave?", allowed_document_ids=["doc-a"]
    )

    assert response["answer"] == FALLBACK_ANSWER
    assert response["sources"] == []
    assert response["status"] == STATUS_UNSUPPORTED

    # Extra LLM-supplied document IDs never replace server citations.
    extra_id = ScriptedLLM(
        json.dumps(
            {
                "conflict": False,
                "claims": [
                    {
                        "text": DOC_A_TEXT,
                        "passages": [1],
                        "document_id": "doc-b",
                        "filename": "fake.pdf",
                    }
                ],
            }
        )
    )
    response = RAGService(retrieval=retrieval, llm=extra_id).answer(
        "Leave?", allowed_document_ids=["doc-a"]
    )
    assert response["status"] == STATUS_ANSWERED
    assert [source["document_id"] for source in response["sources"]] == ["doc-a"]
    assert "fake.pdf" not in response["answer"]
    assert "(leave_a.pdf, page 3)" in response["answer"]


def test_valid_citation_preserves_name_and_page_number():
    retrieval = StaticRetrieval(
        [
            make_passage(
                document_id="doc-a",
                filename="annual_leave.pdf",
                page_number=7,
                text="Employees get 20 days of annual leave.",
            )
        ]
    )
    llm = ScriptedLLM(
        json.dumps(
            {
                "conflict": False,
                "claims": [
                    {
                        "text": "Employees get 20 days of annual leave.",
                        "passages": [1],
                    }
                ],
            }
        )
    )

    response = RAGService(retrieval=retrieval, llm=llm).answer(
        "Leave?", allowed_document_ids=["doc-a"]
    )

    assert response["status"] == STATUS_ANSWERED
    assert response["answer"] == (
        "Employees get 20 days of annual leave "
        "(annual_leave.pdf, page 7)."
    )
    assert response["sources"] == [
        {
            "document_id": "doc-a",
            "filename": "annual_leave.pdf",
            "page": 7,
            "snippet": "Employees get 20 days of annual leave.",
        }
    ]


def test_no_evidence_answer_has_no_citations():
    service = RAGService(
        retrieval=StaticRetrieval([], status="no_results"),
        llm=ScriptedLLM(
            json.dumps(
                {
                    "conflict": False,
                    "claims": [{"text": DOC_A_TEXT, "passages": [1]}],
                }
            )
        ),
    )

    response = service.answer("Leave?", allowed_document_ids=["doc-a"])

    assert response["answer"] == (
        "The requested information is not available in the provided HR documents."
    )
    assert response["sources"] == []
    assert response["status"] == STATUS_NO_EVIDENCE
    assert "(" not in response["answer"]
