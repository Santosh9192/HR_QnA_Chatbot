"""Tests for Phase 4 document authorization and assignment management.

All tests use temporary SQLite, ChromaDB, and PDF folders. The real registry,
real ChromaDB data, and uploaded PDFs are never touched.
"""

import sqlite3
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
from app.services.document_registry import (  # noqa: E402
    DocumentRegistry,
    DuplicateAssignmentError,
    RegistryError,
)
from app.services.document_service import (  # noqa: E402
    DocumentService,
    StorageFailureError,
)
from app.services.ocr_service import OCRService  # noqa: E402
from app.services.vector_store import VectorStore  # noqa: E402

ALLOWED_ORIGIN = "http://localhost:5173"
SECRET = "phase4-document-access-test-key-0123456789-abcdefghijklmnopqrstuvwxyz"
PASSWORD = "Correct-Horse-42"


def make_pdf_bytes(pages):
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
    return [
        {**chunk, "embedding": make_embedding(index % 384)}
        for index, chunk in enumerate(chunks)
    ]


@pytest.fixture(scope="module")
def password_hash():
    return hash_password(PASSWORD)


@pytest.fixture(autouse=True)
def auth_settings(monkeypatch):
    monkeypatch.setattr(settings, "auth_secret_key", SECRET)
    monkeypatch.setattr(settings, "cors_origins", ALLOWED_ORIGIN)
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
    store = VectorStore(
        persist_dir=tmp_path / "chroma", collection_name="access_test"
    )
    registry = DocumentRegistry(tmp_path / "registry.db")
    auth_repo = AuthRepository(tmp_path / "registry.db")

    admin = auth_repo.create_user(
        "admin@example.com", password_hash, role="admin"
    )
    employee = auth_repo.create_user(
        "employee@example.com",
        password_hash,
        role="employee",
        name="Employee One",
    )
    employee_two = auth_repo.create_user(
        "employee2@example.com",
        password_hash,
        role="employee",
        name="Employee Two",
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

    auth_service = AuthService(
        repository=auth_repo,
        rate_limiter=LoginRateLimiter(max_attempts=100),
        registration_rate_limiter=LoginRateLimiter(max_attempts=100),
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
    try:
        yield SimpleNamespace(
            client=client,
            service=service,
            registry=registry,
            store=store,
            auth_repo=auth_repo,
            admin=admin,
            employee=employee,
            employee_two=employee_two,
            pending=pending,
            rejected=rejected,
            inactive=inactive,
            documents_dir=service.documents_dir,
        )
    finally:
        app.dependency_overrides.clear()
        client.close()


def auth_header(user):
    token = create_access_token(user.id, user.role)
    return {"Authorization": f"Bearer {token}"}


def admin_headers(api):
    return auth_header(api.admin)


def upload(api, filename="handbook.pdf", text="Leave policy text."):
    return api.client.post(
        "/api/documents/upload",
        files={"file": (filename, make_pdf_bytes([text]), "application/pdf")},
        headers=admin_headers(api),
    )


def upload_document(api, filename="handbook.pdf", text="Leave policy text."):
    response = upload(api, filename, text)
    assert response.status_code == 201
    return response.json()


def assign(api, document_id, user, headers=None):
    return api.client.post(
        f"/api/admin/documents/{document_id}/assignments",
        json={"user_id": user.id},
        headers=headers or admin_headers(api),
    )


def remove_assignment(api, document_id, user_id, headers=None):
    return api.client.delete(
        f"/api/admin/documents/{document_id}/assignments/{user_id}",
        headers=headers or admin_headers(api),
    )


def list_assignments(api, document_id, headers=None):
    return api.client.get(
        f"/api/admin/documents/{document_id}/assignments",
        headers=headers or admin_headers(api),
    )


def list_documents(api, user, extra_query=""):
    return api.client.get(
        f"/api/documents{extra_query}", headers=auth_header(user)
    )


def clear_assignments(api, document_id):
    """Remove the automatic assignments of one document."""
    for user in (api.employee, api.employee_two):
        api.client.delete(
            f"/api/admin/documents/{document_id}/assignments/{user.id}",
            headers=admin_headers(api),
        )


def access_row_count(api, document_id):
    connection = sqlite3.connect(api.registry.db_path)
    try:
        return connection.execute(
            "SELECT COUNT(*) FROM document_access WHERE document_id = ?",
            (document_id,),
        ).fetchone()[0]
    finally:
        connection.close()


# ---------------------------------------------------------------------------
# Admin authorization
# ---------------------------------------------------------------------------


def test_unauthenticated_document_and_assignment_requests_are_rejected(api):
    document = upload_document(api, text="Unauthenticated check.")

    responses = [
        api.client.get("/api/documents"),
        upload(api),
        api.client.delete(f"/api/documents/{document['document_id']}"),
        api.client.post(f"/api/documents/{document['document_id']}/reindex"),
        api.client.get(
            f"/api/admin/documents/{document['document_id']}/assignments"
        ),
        api.client.post(
            f"/api/admin/documents/{document['document_id']}/assignments",
            json={"user_id": api.employee.id},
        ),
        api.client.delete(
            f"/api/admin/documents/{document['document_id']}/assignments/{api.employee.id}"
        ),
    ]
    # The helper upload above already had admin auth; make a clean unauth call.
    responses[1] = api.client.post(
        "/api/documents/upload",
        files={
            "file": ("x.pdf", make_pdf_bytes(["x"]), "application/pdf")
        },
    )

    for response in responses:
        assert response.status_code == 401
        assert response.headers.get("www-authenticate") == "Bearer"


def test_employee_cannot_upload_documents(api):
    response = api.client.post(
        "/api/documents/upload",
        files={
            "file": ("x.pdf", make_pdf_bytes(["x"]), "application/pdf")
        },
        headers=auth_header(api.employee),
    )
    legacy = api.client.post(
        "/api/upload",
        files={
            "file": ("x.pdf", make_pdf_bytes(["x"]), "application/pdf")
        },
        headers=auth_header(api.employee),
    )

    assert response.status_code == 403
    assert legacy.status_code == 403
    assert api.registry.count() == 0


def test_employee_cannot_delete_or_reindex_documents(api):
    document = upload_document(api, text="Protected document.")
    document_id = document["document_id"]
    headers = auth_header(api.employee)

    deleted = api.client.delete(
        f"/api/documents/{document_id}", headers=headers
    )
    reindexed = api.client.post(
        f"/api/documents/{document_id}/reindex", headers=headers
    )

    assert deleted.status_code == 403
    assert reindexed.status_code == 403
    assert api.registry.get(document_id) is not None
    assert api.store.get_collection_count() == 1
    assert (api.documents_dir / f"{document_id}.pdf").is_file()


def test_employee_cannot_manage_document_assignments(api):
    document = upload_document(api, text="Assignment protected.")
    document_id = document["document_id"]
    headers = auth_header(api.employee)

    clear_assignments(api, document_id)
    listed = list_assignments(api, document_id, headers=headers)
    assigned = assign(api, document_id, api.employee_two, headers=headers)
    removed = remove_assignment(
        api, document_id, api.employee_two.id, headers=headers
    )

    assert listed.status_code == 403
    assert assigned.status_code == 403
    assert removed.status_code == 403
    assert access_row_count(api, document_id) == 0


# ---------------------------------------------------------------------------
# Document assignments
# ---------------------------------------------------------------------------


def test_admin_can_assign_document_to_approved_employee(api):
    document = upload_document(api, text="Assign me.")
    document_id = document["document_id"]
    clear_assignments(api, document_id)

    response = assign(api, document_id, api.employee)

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {
        "document_id",
        "user_id",
        "email",
        "name",
        "assigned_at",
        "assigned_by",
        "message",
    }
    assert body["document_id"] == document_id
    assert body["user_id"] == api.employee.id
    assert body["email"] == "employee@example.com"
    assert body["name"] == "Employee One"
    assert body["assigned_by"] == api.admin.id
    assert body["assigned_at"]

    listed = list_assignments(api, document_id)
    assert listed.status_code == 200
    listed_body = listed.json()
    assert listed_body["document_id"] == document_id
    assert listed_body["total"] == 1
    assert listed_body["assignments"] == [
        {
            "user_id": api.employee.id,
            "email": "employee@example.com",
            "name": "Employee One",
            "assigned_at": body["assigned_at"],
            "assigned_by": api.admin.id,
        }
    ]


def test_duplicate_assignment_is_rejected_safely(api):
    document_id = upload_document(api, text="Duplicate assignment.")[
        "document_id"
    ]
    clear_assignments(api, document_id)
    assert assign(api, document_id, api.employee).status_code == 201

    duplicate = assign(api, document_id, api.employee)

    assert duplicate.status_code == 409
    assert duplicate.json() == {
        "detail": "This document is already assigned to this employee."
    }
    assert access_row_count(api, document_id) == 1


def test_pending_rejected_deactivated_and_admin_users_cannot_be_assigned(api):
    document_id = upload_document(api, text="Invalid assignees.")["document_id"]
    clear_assignments(api, document_id)

    pending = assign(api, document_id, api.pending)
    rejected = assign(api, document_id, api.rejected)
    inactive = assign(api, document_id, api.inactive)
    admin_target = assign(api, document_id, api.admin)

    for response in (pending, rejected, inactive, admin_target):
        assert response.status_code == 400
        assert response.json() == {
            "detail": (
                "Only approved and active employee accounts can be assigned "
                "documents."
            )
        }
    assert access_row_count(api, document_id) == 0


def test_missing_document_and_missing_employee_are_handled(api):
    document_id = upload_document(api, text="Missing targets.")["document_id"]

    missing_document = assign(api, "not-a-document", api.employee)
    missing_employee = api.client.post(
        f"/api/admin/documents/{document_id}/assignments",
        json={"user_id": "not-a-user"},
        headers=admin_headers(api),
    )
    listed = list_assignments(api, "not-a-document")
    removed = remove_assignment(api, document_id, "not-a-user")
    removed_document = remove_assignment(api, "not-a-document", api.employee.id)

    assert missing_document.status_code == 404
    assert missing_employee.status_code == 404
    assert listed.status_code == 404
    assert removed.status_code == 404
    assert removed_document.status_code == 404


def test_assignment_request_rejects_extra_and_missing_fields(api):
    document_id = upload_document(api, text="Schema check.")["document_id"]
    clear_assignments(api, document_id)
    headers = admin_headers(api)

    missing = api.client.post(
        f"/api/admin/documents/{document_id}/assignments",
        json={},
        headers=headers,
    )
    extra_role = api.client.post(
        f"/api/admin/documents/{document_id}/assignments",
        json={"user_id": api.employee.id, "role": "admin"},
        headers=headers,
    )
    blank = api.client.post(
        f"/api/admin/documents/{document_id}/assignments",
        json={"user_id": "   "},
        headers=headers,
    )

    for response in (missing, extra_role, blank):
        assert response.status_code == 422
    assert access_row_count(api, document_id) == 0


def test_admin_can_remove_assignment_without_deleting_document(api):
    document_id = upload_document(api, text="Keep the document.")[
        "document_id"
    ]
    assert access_row_count(api, document_id) == 0
    assert assign(api, document_id, api.employee).status_code == 201

    response = remove_assignment(api, document_id, api.employee.id)

    assert response.status_code == 200
    assert response.json() == {
        "document_id": document_id,
        "user_id": api.employee.id,
        "message": "Assignment removed.",
    }
    assert access_row_count(api, document_id) == 0
    assert api.registry.get(document_id) is not None
    assert api.store.get_collection_count() == 1
    assert (api.documents_dir / f"{document_id}.pdf").is_file()
    # All employees keep access to every uploaded document.
    assert [
        item["document_id"]
        for item in list_documents(api, api.employee).json()["documents"]
    ] == [document_id]


# ---------------------------------------------------------------------------
# Employee document access
# ---------------------------------------------------------------------------


def test_employee_sees_all_documents_without_assignments(api):
    first = upload_document(api, filename="first.pdf", text="First doc.")
    second = upload_document(api, filename="second.pdf", text="Second doc.")
    assert access_row_count(api, first["document_id"]) == 0

    response = list_documents(api, api.employee)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert {item["document_id"] for item in body["documents"]} == {
        first["document_id"],
        second["document_id"],
    }
    assert "second.pdf" in response.text


def test_employee_without_assignments_sees_all_documents(api):
    document_id = upload_document(api, text="Shared with everyone.")[
        "document_id"
    ]
    assert access_row_count(api, document_id) == 0
    response = list_documents(api, api.employee)

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert [item["document_id"] for item in response.json()["documents"]] == [
        document_id
    ]


def test_employee_cannot_retrieve_assignment_lists(api):
    document_id = upload_document(api, text="Own assignment.")["document_id"]

    own_list = list_assignments(
        api, document_id, headers=auth_header(api.employee)
    )
    other_list = api.client.get(
        f"/api/admin/documents/{document_id}/assignments",
        headers=auth_header(api.employee_two),
    )

    assert own_list.status_code == 403
    assert other_list.status_code == 403


def test_employee_cannot_spoof_user_id_query_parameter(api):
    doc_one = upload_document(api, filename="one.pdf", text="Doc one.")
    doc_two = upload_document(api, filename="two.pdf", text="Doc two.")
    expected = {doc_one["document_id"], doc_two["document_id"]}

    spoofed_for_other = list_documents(
        api, api.employee, f"?user_id={api.employee_two.id}"
    )
    other_own = list_documents(api, api.employee_two)

    assert spoofed_for_other.status_code == 200
    assert {
        item["document_id"] for item in spoofed_for_other.json()["documents"]
    } == expected
    assert {
        item["document_id"] for item in other_own.json()["documents"]
    } == expected


def test_admin_sees_all_documents(api):
    assigned_doc = upload_document(api, filename="assigned.pdf", text="A.")
    unassigned_doc = upload_document(api, filename="unassigned.pdf", text="B.")

    response = list_documents(api, api.admin)

    assert response.status_code == 200
    ids = {item["document_id"] for item in response.json()["documents"]}
    assert ids == {
        assigned_doc["document_id"],
        unassigned_doc["document_id"],
    }
    assert response.json()["total"] == 2


def test_pending_and_rejected_accounts_cannot_list_documents(api):
    for user in (api.pending, api.rejected, api.inactive):
        response = list_documents(api, user)
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# Deletion and consistency
# ---------------------------------------------------------------------------


def test_deleting_document_removes_assignments_and_associated_data(api):
    document = upload_document(api, filename="delete-me.pdf", text="Delete me.")
    document_id = document["document_id"]
    keep = upload_document(api, filename="keep.pdf", text="Keep me.")
    assert assign(api, document_id, api.employee).status_code == 201
    assert access_row_count(api, document_id) == 1

    response = api.client.delete(
        f"/api/documents/{document_id}", headers=admin_headers(api)
    )

    assert response.status_code == 200
    assert response.json()["document_id"] == document_id
    assert response.json()["deleted_chunks"] == 1
    assert api.registry.get(document_id) is None
    assert access_row_count(api, document_id) == 0
    assert not (api.documents_dir / f"{document_id}.pdf").exists()
    # The other document, its PDF and its chunks stay intact.
    assert api.registry.get(keep["document_id"]) is not None
    assert (api.documents_dir / f"{keep['document_id']}.pdf").is_file()
    assert api.store.get_collection_count() == 1
    # The employee still sees the remaining uploaded document.
    assert [
        item["document_id"]
        for item in list_documents(api, api.employee).json()["documents"]
    ] == [keep["document_id"]]


def test_failed_deletion_restores_registry_row_and_assignments(api, monkeypatch):
    document = upload_document(api, filename="fail.pdf", text="Fail delete.")
    document_id = document["document_id"]
    assert assign(api, document_id, api.employee).status_code == 201
    assert access_row_count(api, document_id) == 1

    def failing_delete(_document_id):
        raise StorageFailureError("database is down at C:\\secret\\chroma")

    monkeypatch.setattr(api.service, "delete_document", failing_delete)

    response = api.client.delete(
        f"/api/documents/{document_id}", headers=admin_headers(api)
    )

    assert response.status_code == 500
    detail = response.json()["detail"]
    assert "database is down" not in detail
    assert "secret" not in detail
    assert "Traceback" not in detail

    assert api.registry.get(document_id) is not None
    assert access_row_count(api, document_id) == 1
    assert list_assignments(api, document_id).json()["total"] == 1
    assert api.store.get_collection_count() == 1
    assert (api.documents_dir / f"{document_id}.pdf").is_file()


def test_assignment_table_enforces_uniqueness_and_cascades(api):
    document_id = upload_document(api, text="Table rules.")["document_id"]
    clear_assignments(api, document_id)

    with pytest.raises(DuplicateAssignmentError):
        api.registry.assign_access(document_id, api.employee.id, api.admin.id)
        api.registry.assign_access(document_id, api.employee.id, api.admin.id)

    assert access_row_count(api, document_id) == 1
    with pytest.raises(RegistryError):
        api.registry.assign_access("missing-doc", api.employee.id, api.admin.id)
    with pytest.raises(RegistryError):
        api.registry.assign_access(document_id, "missing-user", api.admin.id)

    assert api.registry.delete(document_id) is True
    assert access_row_count(api, document_id) == 0
    assert api.registry.get(document_id) is None


def test_upload_is_available_to_every_approved_employee_without_assignment(api):
    document = upload_document(api, text="Shared with everyone.")
    document_id = document["document_id"]

    assert access_row_count(api, document_id) == 0
    for user in (api.employee, api.employee_two):
        assert [
            item["document_id"]
            for item in list_documents(api, user).json()["documents"]
        ] == [document_id]


def test_approving_an_employee_shares_all_existing_documents(api):
    document = upload_document(api, text="Uploaded before approval.")
    document_id = document["document_id"]

    approved = api.client.post(
        f"/api/admin/registrations/{api.pending.id}/approve",
        headers=admin_headers(api),
    )

    assert approved.status_code == 200
    assert approved.json()["approval_status"] == "approved"
    assert [
        item["document_id"]
        for item in list_documents(api, api.pending).json()["documents"]
    ] == [document_id]
    assert access_row_count(api, document_id) == 0


def test_only_authorized_delete_changes_existing_documents(api):
    document = upload_document(api, filename="safe.pdf", text="Safe content.")
    document_id = document["document_id"]

    # Employee delete is forbidden.
    assert api.client.delete(
        f"/api/documents/{document_id}", headers=auth_header(api.employee)
    ).status_code == 403
    # Unknown document delete is a safe 404.
    assert api.client.delete(
        "/api/documents/not-there", headers=admin_headers(api)
    ).status_code == 404

    assert api.registry.get(document_id) is not None
    assert api.store.get_collection_count() == 1
    assert (api.documents_dir / f"{document_id}.pdf").is_file()
