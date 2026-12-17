"""Tests for the document API endpoints.

The tests override the FastAPI dependencies with a service and a registry that
use temporary folders. The real embedding model is not loaded.
"""

from types import SimpleNamespace

import pytest

pytest.importorskip("chromadb")
pytest.importorskip("pymupdf")

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - depends on the environment
    import fitz  # type: ignore[no-redef]

from fastapi.testclient import TestClient  # noqa: E402

from app.auth_dependencies import get_auth_service  # noqa: E402
from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.routes.documents import (  # noqa: E402
    get_document_registry,
    get_document_service,
)
from app.security.passwords import hash_password  # noqa: E402
from app.security.tokens import create_access_token  # noqa: E402
from app.services.auth_repository import AuthRepository  # noqa: E402
from app.services.auth_service import AuthService, LoginRateLimiter  # noqa: E402
from app.services.document_registry import DocumentRegistry  # noqa: E402
from app.services.document_service import (  # noqa: E402
    DocumentService,
    StorageFailureError,
    UploadTooLargeError,
)
from app.services.ocr_service import OCRService  # noqa: E402
from app.services.vector_store import VectorStore  # noqa: E402


def make_pdf_bytes(pages):
    """Build a PDF in memory. An empty string gives a page with no text."""
    document = fitz.open()
    try:
        for text in pages:
            page = document.new_page()
            if text:
                page.insert_text((72, 72), text)
        return document.tobytes()
    finally:
        document.close()


def make_embedding(position=0):
    vector = [0.0] * 384
    vector[position] = 1.0
    return vector


def fake_embed(chunks):
    """Stand-in for generate_chunk_embeddings: no model download."""
    return [
        {**chunk, "embedding": make_embedding(index % 384)}
        for index, chunk in enumerate(chunks)
    ]


@pytest.fixture(scope="module")
def admin_password_hash():
    return hash_password("Phase4-Admin-Pass-1")


@pytest.fixture()
def api(tmp_path, monkeypatch, admin_password_hash):
    monkeypatch.setattr(
        settings,
        "auth_secret_key",
        "phase4-documents-api-test-key-0123456789-abcdefghijklmnopqrstuvwxyz",
    )
    store = VectorStore(
        persist_dir=tmp_path / "chroma", collection_name="api_test"
    )
    registry = DocumentRegistry(tmp_path / "registry.db")
    auth_repo = AuthRepository(tmp_path / "registry.db")
    admin = auth_repo.create_user(
        "admin@example.com", admin_password_hash, role="admin"
    )
    auth_service = AuthService(
        repository=auth_repo,
        rate_limiter=LoginRateLimiter(max_attempts=100),
    )
    service = DocumentService(
        documents_dir=tmp_path / "documents",
        vector_store=store,
        embedder=fake_embed,
        ocr=OCRService(enabled=False),
    )
    app.dependency_overrides[get_document_service] = lambda: service
    app.dependency_overrides[get_document_registry] = lambda: registry
    app.dependency_overrides[get_auth_service] = lambda: auth_service

    client = TestClient(app)
    client.headers.update(
        {"Authorization": f"Bearer {create_access_token(admin.id, 'admin')}"}
    )
    try:
        yield SimpleNamespace(
            client=client,
            service=service,
            registry=registry,
            store=store,
            auth_repo=auth_repo,
            admin=admin,
            documents_dir=service.documents_dir,
        )
    finally:
        app.dependency_overrides.clear()


def upload(api, data, filename="handbook.pdf"):
    return api.client.post(
        "/api/documents/upload",
        files={"file": (filename, data, "application/pdf")},
    )


def saved_pdfs(api):
    return sorted(api.documents_dir.glob("*.pdf"))


def test_health(api):
    response = api.client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_legacy_health(api):
    response = api.client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_upload_ingests_and_registers(api):
    response = upload(api, make_pdf_bytes(["Leave policy.", "Pay policy."]))

    assert response.status_code == 201
    body = response.json()
    assert body["filename"] == "handbook.pdf"
    assert body["total_pages"] == 2
    assert body["extracted_pages"] == 2
    assert body["total_chunks"] == 2
    assert body["status"] == "completed"
    assert body["ocr_warnings"] == []
    assert body["created_at"]

    record = api.registry.get(body["document_id"])
    assert record is not None
    assert record.filename == "handbook.pdf"
    assert record.total_chunks == 2
    assert record.status == "completed"
    assert api.store.get_collection_count() == 2
    assert saved_pdfs(api) == [
        api.documents_dir / f"{body['document_id']}.pdf"
    ]


def test_upload_same_filename_twice(api):
    """Same filename, different content: both documents are kept."""
    first = upload(api, make_pdf_bytes(["First version."])).json()
    second = upload(api, make_pdf_bytes(["Second version."])).json()

    assert first["document_id"] != second["document_id"]
    assert api.registry.count() == 2
    assert len(saved_pdfs(api)) == 2


def test_duplicate_content_is_rejected(api):
    """The same bytes must not be indexed twice."""
    data = make_pdf_bytes(["Annual leave is 20 days."])

    first = upload(api, data)
    second = upload(api, data)

    assert first.status_code == 201
    assert second.status_code == 409
    assert "already in your library" in second.json()["detail"]
    assert api.registry.count() == 1
    assert len(saved_pdfs(api)) == 1


def test_upload_invalid_pdf_is_rejected_and_not_registered(api):
    response = upload(api, b"this is not a PDF")

    assert response.status_code == 400
    assert api.registry.count() == 0
    assert saved_pdfs(api) == []
    assert api.store.get_collection_count() == 0


def test_upload_too_large(api):
    api.service.max_upload_size_bytes = 100

    response = upload(api, make_pdf_bytes(["Text."]))

    assert response.status_code == 413
    assert api.registry.count() == 0
    assert saved_pdfs(api) == []


def test_upload_non_pdf_filename(api):
    response = upload(api, make_pdf_bytes(["Text."]), filename="notes.txt")

    assert response.status_code == 400
    assert api.registry.count() == 0


def test_registry_failure_removes_chunks_and_file(api, monkeypatch):
    def failing_add(_document):
        raise RuntimeError("disk full")

    monkeypatch.setattr(api.registry, "add", failing_add)

    response = upload(api, make_pdf_bytes(["Text."]))

    assert response.status_code == 500
    # The body must not hold the internal exception text or a storage path.
    detail = response.json()["detail"]
    assert "disk full" not in detail
    assert "Traceback" not in detail
    assert api.registry.count() == 0
    assert api.store.get_collection_count() == 0
    assert saved_pdfs(api) == []


def test_list_documents(api):
    first = upload(api, make_pdf_bytes(["One."]), filename="one.pdf").json()
    second = upload(api, make_pdf_bytes(["Two."]), filename="two.pdf").json()

    response = api.client.get("/api/documents")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    ids = [document["document_id"] for document in body["documents"]]
    assert ids == [second["document_id"], first["document_id"]]
    document = body["documents"][0]
    assert set(document) == {
        "document_id",
        "filename",
        "total_pages",
        "total_chunks",
        "status",
        "ocr_warnings",
        "created_at",
        "ocr_status",
    }


def test_list_documents_is_empty(api):
    response = api.client.get("/api/documents")

    assert response.status_code == 200
    assert response.json() == {"documents": [], "total": 0}


def test_delete_document(api):
    document = upload(api, make_pdf_bytes(["Text.", "More."])).json()

    response = api.client.delete(f"/api/documents/{document['document_id']}")

    assert response.status_code == 200
    assert response.json()["document_id"] == document["document_id"]
    assert response.json()["deleted_chunks"] == 2
    assert api.registry.get(document["document_id"]) is None
    assert api.store.get_collection_count() == 0
    assert saved_pdfs(api) == []


def test_delete_unknown_document(api):
    response = api.client.delete("/api/documents/not-a-document")

    assert response.status_code == 404


def test_failed_delete_keeps_the_registry_row(api, monkeypatch):
    document = upload(api, make_pdf_bytes(["Text."])).json()

    def failing_delete(_document_id):
        raise StorageFailureError("database is down")

    monkeypatch.setattr(api.service, "delete_document", failing_delete)

    response = api.client.delete(f"/api/documents/{document['document_id']}")

    assert response.status_code == 500
    assert "database is down" not in response.json()["detail"]
    assert "Traceback" not in response.json()["detail"]
    assert api.registry.get(document["document_id"]) is not None
    assert api.store.get_collection_count() == 1


def test_reindex_document(api):
    document = upload(api, make_pdf_bytes(["Text.", "More."])).json()

    response = api.client.post(
        f"/api/documents/{document['document_id']}/reindex"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["document_id"] == document["document_id"]
    assert body["total_pages"] == 2
    assert body["total_chunks"] == 2
    assert body["status"] == "completed"
    assert len(saved_pdfs(api)) == 1
    assert api.store.get_collection_count() == 2
    assert api.registry.get(document["document_id"]).status == "completed"


def test_reindex_uses_the_new_file_content(api):
    document = upload(api, make_pdf_bytes(["Old text."])).json()
    saved_path = api.documents_dir / f"{document['document_id']}.pdf"
    saved_path.write_bytes(make_pdf_bytes(["New text.", "Second page."]))

    response = api.client.post(
        f"/api/documents/{document['document_id']}/reindex"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total_pages"] == 2
    assert body["total_chunks"] == 2
    record = api.registry.get(document["document_id"])
    assert record.total_pages == 2
    assert record.total_chunks == 2


def test_failed_reindex_keeps_old_chunks_and_marks_failed(api):
    document = upload(api, make_pdf_bytes(["Text."])).json()
    saved_path = api.documents_dir / f"{document['document_id']}.pdf"
    saved_path.write_bytes(b"this is not a PDF")

    response = api.client.post(
        f"/api/documents/{document['document_id']}/reindex"
    )

    assert response.status_code == 400
    # The old PDF and the old chunks are still there, so the row keeps its
    # old chunk count and only reports the failed attempt.
    record = api.registry.get(document["document_id"])
    assert record.status == "failed"
    assert record.total_chunks == 1
    assert api.store.get_collection_count() == 1
    assert saved_path.is_file()


def test_failed_reindex_storage_sets_chunk_count_to_zero(api, monkeypatch):
    document = upload(api, make_pdf_bytes(["Text."])).json()

    def failing_add(_chunks):
        raise RuntimeError("database is down")

    monkeypatch.setattr(api.store, "add_chunks", failing_add)

    response = api.client.post(
        f"/api/documents/{document['document_id']}/reindex"
    )

    assert response.status_code == 500
    record = api.registry.get(document["document_id"])
    assert record.status == "failed"
    assert record.total_chunks == 0
    assert api.store.get_collection_count() == 0


def test_reindex_unknown_document(api):
    response = api.client.post("/api/documents/not-a-document/reindex")

    assert response.status_code == 404


def test_reindex_without_saved_file(api):
    document = upload(api, make_pdf_bytes(["Text."])).json()
    (api.documents_dir / f"{document['document_id']}.pdf").unlink()

    response = api.client.post(
        f"/api/documents/{document['document_id']}/reindex"
    )

    assert response.status_code == 404


def test_legacy_upload_path_works(api):
    response = api.client.post(
        "/api/upload",
        files={"file": ("handbook.pdf", make_pdf_bytes(["Text."]), "application/pdf")},
    )

    assert response.status_code == 201
    assert api.registry.count() == 1
