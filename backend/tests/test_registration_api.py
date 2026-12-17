"""Tests for public employee registration, approval, and approval checks.

Uses temporary SQLite databases and dependency overrides. Argon2id parameters
stay unchanged and the module-level password hash fixture is shared.
"""

import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.auth_dependencies import get_auth_service
from app.config import settings
from app.main import app
from app.scripts.create_admin import create_first_admin
from app.security.passwords import hash_password, verify_password
from app.security.tokens import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
)
from app.services.auth_repository import AuthRepository
from app.services.auth_service import AuthService, LoginRateLimiter

ALLOWED_ORIGIN = "http://localhost:5173"
SECRET = "phase3-registration-test-key-0123456789-abcdefghijklmnopqrstuvwxyz"
PASSWORD = "Correct-Horse-42"
NEW_PASSWORD = "Another-Strong-Pass-77"
COOKIE_NAME = "hr_refresh_token"
DUMMY_HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"


@pytest.fixture(scope="module")
def password_hash():
    return hash_password(PASSWORD)


@pytest.fixture(autouse=True)
def auth_settings(monkeypatch):
    monkeypatch.setattr(settings, "auth_secret_key", SECRET)
    monkeypatch.setattr(settings, "cors_origins", ALLOWED_ORIGIN)
    monkeypatch.setattr(settings, "access_token_expire_minutes", 15)
    monkeypatch.setattr(settings, "refresh_token_expire_days", 7)
    monkeypatch.setattr(settings, "auth_cookie_name", COOKIE_NAME)
    monkeypatch.setattr(settings, "auth_cookie_secure", True)
    monkeypatch.setattr(settings, "auth_cookie_samesite", "strict")
    monkeypatch.setattr(settings, "auth_cookie_path", "/api/auth")
    monkeypatch.setattr(settings, "auth_cookie_domain", "")
    monkeypatch.setattr(settings, "auth_dev_mode", False)


@pytest.fixture()
def api(tmp_path, password_hash):
    repo = AuthRepository(tmp_path / "registry.db")
    admin = repo.create_user("admin@example.com", password_hash, role="admin")
    employee = repo.create_user(
        "employee@example.com", password_hash, role="employee"
    )
    login_limiter = LoginRateLimiter(max_attempts=100, window_seconds=60)
    registration_limiter = LoginRateLimiter(max_attempts=3, window_seconds=60)
    service = AuthService(
        repository=repo,
        rate_limiter=login_limiter,
        registration_rate_limiter=registration_limiter,
    )
    app.dependency_overrides[get_auth_service] = lambda: service
    client = TestClient(app, base_url="https://testserver")
    try:
        yield SimpleNamespace(
            client=client,
            repo=repo,
            service=service,
            login_limiter=login_limiter,
            registration_limiter=registration_limiter,
            admin=admin,
            employee=employee,
        )
    finally:
        app.dependency_overrides.clear()
        client.close()


def origin_headers(origin=ALLOWED_ORIGIN):
    return {"Origin": origin}


def register(
    api,
    email="new.employee@example.com",
    password=PASSWORD,
    name="New Employee",
    origin=ALLOWED_ORIGIN,
    **extra,
):
    payload = {"name": name, "email": email, "password": password, **extra}
    headers = origin_headers(origin) if origin is not None else {}
    return api.client.post("/api/auth/register", json=payload, headers=headers)


def do_login(api, email, password=PASSWORD):
    return api.client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers=origin_headers(),
    )


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def admin_headers(api):
    response = do_login(api, "admin@example.com")
    assert response.status_code == 200
    return bearer(response.json()["access_token"])


def employee_headers(api):
    response = do_login(api, "employee@example.com")
    assert response.status_code == 200
    return bearer(response.json()["access_token"])


def register_and_get_id(api, email="new.employee@example.com", **kwargs):
    response = register(api, email=email, **kwargs)
    assert response.status_code == 201
    user = api.repo.get_user_by_email(email)
    assert user is not None
    return user.id


def approve(api, user_id):
    return api.client.post(
        f"/api/admin/registrations/{user_id}/approve",
        headers=admin_headers(api),
    )


def reject(api, user_id):
    return api.client.post(
        f"/api/admin/registrations/{user_id}/reject",
        headers=admin_headers(api),
    )


def refresh_with_token(api, token):
    return api.client.post(
        "/api/auth/refresh",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Cookie": f"{COOKIE_NAME}={token}",
        },
    )


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def test_successful_employee_registration(api):
    response = register(
        api,
        name="  Jane Doe  ",
        email="  Jane.Doe@Example.COM ",
        password=PASSWORD,
    )

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"message", "approval_status"}
    assert body["approval_status"] == "pending"
    assert "pending" in body["message"].lower()
    assert "admin" in body["message"].lower()

    user = api.repo.get_user_by_email("jane.doe@example.com")
    assert user is not None
    assert user.name == "Jane Doe"
    assert user.email == "jane.doe@example.com"
    assert user.role == "employee"
    assert user.approval_status == "pending"
    assert user.is_active is True


def test_new_account_password_is_stored_as_argon2id_hash(api):
    register(api, email="hash@example.com")

    user = api.repo.get_user_by_email("hash@example.com")
    assert user.password_hash.startswith("$argon2id$")
    assert user.password_hash != PASSWORD
    assert PASSWORD not in user.password_hash
    assert verify_password(PASSWORD, user.password_hash) is True


def test_registration_issues_no_token_or_refresh_cookie(api):
    response = register(api, email="notoken@example.com")

    assert response.status_code == 201
    body = response.json()
    assert "access_token" not in body
    assert "token_type" not in body
    assert "refresh_token" not in body
    assert COOKIE_NAME not in response.headers.get("set-cookie", "")
    assert "set-cookie" not in {key.lower() for key in response.headers}
    assert api.repo.count_users() == 3


def test_duplicate_registration_is_rejected(api):
    first = register(api, email="dup@example.com")
    second = register(api, email="dup@example.com")

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json() == {
        "detail": "A user with this email already exists."
    }
    assert api.repo.count_users() == 3


def test_duplicate_email_is_case_insensitive(api):
    first = register(api, email="Case@Example.com")
    second = register(api, email="CASE@example.COM")

    assert first.status_code == 201
    assert second.status_code == 409
    assert api.repo.get_user_by_email("case@example.com") is not None
    assert api.repo.count_users() == 3


def test_duplicate_of_existing_account_is_rejected(api):
    response = register(api, email="employee@example.com")

    assert response.status_code == 409
    assert api.repo.count_users() == 2


@pytest.mark.parametrize(
    "bad_email",
    [
        "",
        "   ",
        "notanemail",
        "a@b",
        "a b@example.com",
        "@example.com",
        "user@",
        None,
        123,
    ],
)
def test_invalid_registration_email_is_rejected(api, bad_email):
    response = register(api, email=bad_email)

    assert response.status_code == 422
    assert api.repo.count_users() == 2


@pytest.mark.parametrize("bad_password", ["", "short", "123456789", "x" * 1025])
def test_weak_registration_password_is_rejected(api, bad_password):
    response = register(api, password=bad_password)

    assert response.status_code == 422
    assert api.repo.count_users() == 2


@pytest.mark.parametrize("bad_name", ["", "   ", "x" * 201, None])
def test_invalid_registration_name_is_rejected(api, bad_name):
    response = register(api, name=bad_name)

    assert response.status_code == 422
    assert api.repo.count_users() == 2


@pytest.mark.parametrize(
    "extra",
    [
        {"role": "admin"},
        {"role": "employee"},
        {"approval_status": "approved"},
        {"approval_status": "pending"},
        {"is_active": True},
        {"is_active": 1},
    ],
)
def test_client_cannot_submit_privilege_fields(api, extra):
    response = register(api, email="privileged@example.com", **extra)

    assert response.status_code == 422
    assert api.repo.get_user_by_email("privileged@example.com") is None
    assert api.repo.count_users() == 2
    assert api.repo.count_admins() == 1


def test_registration_rejects_invalid_origin_and_missing_origin(api):
    bad = register(api, origin="https://evil.example")
    missing = register(api, origin=None)

    for response in (bad, missing):
        assert response.status_code == 403
        assert response.json() == {"detail": "Invalid request origin."}
    assert api.repo.get_user_by_email("new.employee@example.com") is None


def test_registration_rate_limiting_is_separate(api):
    for index in range(3):
        response = register(api, email=f"person{index}@example.com")
        assert response.status_code == 201

    blocked = register(api, email="person4@example.com")

    assert blocked.status_code == 429
    assert blocked.json() == {
        "detail": "Too many registration attempts. Please wait and try again."
    }
    assert int(blocked.headers["retry-after"]) >= 1
    # Login rate limiting is a separate limiter and still works.
    assert do_login(api, "admin@example.com").status_code == 200


def test_failed_logins_do_not_consume_registration_limit(api):
    for _ in range(3):
        assert do_login(
            api, "admin@example.com", "Wrong-Password-1"
        ).status_code == 401

    # Registration limiter is a separate instance and remains open.
    assert register(api, email="fresh@example.com").status_code == 201


# ---------------------------------------------------------------------------
# Login and refresh approval checks
# ---------------------------------------------------------------------------


def test_pending_account_cannot_log_in(api):
    register(api, email="pending@example.com", password=PASSWORD)

    response = do_login(api, "pending@example.com", PASSWORD)

    assert response.status_code == 403
    assert response.json() == {
        "detail": "Your account is pending admin approval."
    }
    assert COOKIE_NAME not in response.headers.get("set-cookie", "")
    assert "access_token" not in response.text


def test_rejected_account_cannot_log_in(api):
    user_id = register_and_get_id(api, email="rejected@example.com")
    assert reject(api, user_id).status_code == 200

    response = do_login(api, "rejected@example.com", PASSWORD)

    assert response.status_code == 403
    assert response.json() == {
        "detail": "Your account has been rejected by an admin."
    }
    assert "access_token" not in response.text


def test_approved_account_can_log_in(api):
    user_id = register_and_get_id(api, email="approved@example.com")
    approval = approve(api, user_id)
    assert approval.status_code == 200
    assert approval.json()["approval_status"] == "approved"

    response = do_login(api, "approved@example.com", PASSWORD)

    assert response.status_code == 200
    assert response.json()["user"]["role"] == "employee"
    assert response.json()["user"]["email"] == "approved@example.com"


def test_wrong_password_for_pending_account_stays_generic(api):
    register(api, email="pending2@example.com", password=PASSWORD)

    response = do_login(api, "pending2@example.com", "Wrong-Password-1")

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password."}


def test_pending_and_rejected_access_tokens_are_rejected(api):
    user_id = register_and_get_id(api, email="pendingtoken@example.com")
    pending_token = create_access_token(user_id, "employee")

    pending_me = api.client.get("/api/auth/me", headers=bearer(pending_token))
    assert pending_me.status_code == 401

    assert approve(api, user_id).status_code == 200
    approved_token = do_login(api, "pendingtoken@example.com").json()[
        "access_token"
    ]
    assert api.client.get(
        "/api/auth/me", headers=bearer(approved_token)
    ).status_code == 200

    connection = sqlite3.connect(api.repo.db_path)
    try:
        connection.execute(
            "UPDATE users SET approval_status = 'rejected' WHERE id = ?",
            (user_id,),
        )
        connection.commit()
    finally:
        connection.close()

    rejected_me = api.client.get(
        "/api/auth/me", headers=bearer(approved_token)
    )
    assert rejected_me.status_code == 401


def test_rejected_account_cannot_refresh_and_sessions_are_revoked(api):
    user_id = register_and_get_id(api, email="rejectrefresh@example.com")
    assert approve(api, user_id).status_code == 200
    login = do_login(api, "rejectrefresh@example.com", PASSWORD)
    token = login.cookies.get(COOKIE_NAME)
    assert token

    connection = sqlite3.connect(api.repo.db_path)
    try:
        connection.execute(
            "UPDATE users SET approval_status = 'rejected' WHERE id = ?",
            (user_id,),
        )
        connection.commit()
    finally:
        connection.close()

    response = refresh_with_token(api, token)

    assert response.status_code == 401
    session = api.repo.get_refresh_session_by_hash(hash_refresh_token(token))
    assert session.revoked_at is not None


def test_pending_user_with_forced_session_cannot_refresh(api):
    user_id = register_and_get_id(api, email="pendingsession@example.com")
    token = generate_refresh_token()
    api.repo.create_refresh_session(
        user_id, hash_refresh_token(token)
    )

    response = refresh_with_token(api, token)

    assert response.status_code == 401
    session = api.repo.get_refresh_session_by_hash(hash_refresh_token(token))
    assert session.revoked_at is not None


# ---------------------------------------------------------------------------
# Admin registrations
# ---------------------------------------------------------------------------


def test_admin_can_list_pending_registrations(api):
    register(api, email="one@example.com", name="One Person")
    user_id = register_and_get_id(api, email="two@example.com", name="Two Person")

    response = api.client.get(
        "/api/admin/registrations", headers=admin_headers(api)
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert {item["id"] for item in body["registrations"]} == {
        api.repo.get_user_by_email("one@example.com").id,
        user_id,
    }
    sample = body["registrations"][0]
    assert set(sample) == {
        "id",
        "name",
        "email",
        "created_at",
        "approval_status",
    }
    assert sample["approval_status"] == "pending"


def test_pending_list_excludes_approved_rejected_and_admins(api):
    register(api, email="approvedlist@example.com")
    rejected_id = register_and_get_id(api, email="rejectedlist@example.com")
    assert reject(api, rejected_id).status_code == 200
    approved_id = register_and_get_id(api, email="approvedlist2@example.com")
    assert approve(api, approved_id).status_code == 200

    response = api.client.get(
        "/api/admin/registrations", headers=admin_headers(api)
    )

    emails = {item["email"] for item in response.json()["registrations"]}
    assert "approvedlist2@example.com" not in emails
    assert "rejectedlist@example.com" not in emails
    assert "admin@example.com" not in emails
    assert "approvedlist@example.com" in emails


def test_employee_cannot_list_or_approve_registrations(api):
    user_id = register_and_get_id(api, email="selfapprove@example.com")
    headers = employee_headers(api)

    listed = api.client.get("/api/admin/registrations", headers=headers)
    approved = api.client.post(
        f"/api/admin/registrations/{user_id}/approve", headers=headers
    )
    rejected = api.client.post(
        f"/api/admin/registrations/{user_id}/reject", headers=headers
    )

    assert listed.status_code == 403
    assert approved.status_code == 403
    assert rejected.status_code == 403
    assert api.repo.get_user_by_id(user_id).approval_status == "pending"


def test_employee_cannot_approve_themselves(api):
    response = api.client.post(
        f"/api/admin/registrations/{api.employee.id}/approve",
        headers=employee_headers(api),
    )

    assert response.status_code == 403


def test_unauthenticated_requests_are_rejected(api):
    user_id = register_and_get_id(api, email="unauth@example.com")

    responses = [
        api.client.get("/api/admin/registrations"),
        api.client.post(f"/api/admin/registrations/{user_id}/approve"),
        api.client.post(f"/api/admin/registrations/{user_id}/reject"),
        api.client.get("/api/admin/users"),
    ]

    for response in responses:
        assert response.status_code == 401
        assert response.headers.get("www-authenticate") == "Bearer"


def test_admin_can_approve_pending_account(api):
    user_id = register_and_get_id(
        api, email="approve@example.com", name="Approve Me"
    )

    response = approve(api, user_id)

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == user_id
    assert body["name"] == "Approve Me"
    assert body["email"] == "approve@example.com"
    assert body["role"] == "employee"
    assert body["approval_status"] == "approved"
    assert body["is_active"] is True
    stored = api.repo.get_user_by_id(user_id)
    assert stored.approval_status == "approved"
    assert stored.role == "employee"


def test_admin_can_reject_pending_account_without_deleting_it(api):
    user_id = register_and_get_id(api, email="reject@example.com")

    response = reject(api, user_id)

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == user_id
    assert body["approval_status"] == "rejected"
    stored = api.repo.get_user_by_id(user_id)
    assert stored is not None
    assert stored.approval_status == "rejected"
    assert stored.role == "employee"


def test_reject_revokes_active_refresh_sessions(api):
    user_id = register_and_get_id(api, email="rejectsession@example.com")
    token = generate_refresh_token()
    api.repo.create_refresh_session(
        user_id, hash_refresh_token(token)
    )

    response = reject(api, user_id)

    assert response.status_code == 200
    session = api.repo.get_refresh_session_by_hash(hash_refresh_token(token))
    assert session.revoked_at is not None
    assert refresh_with_token(api, token).status_code == 401


def test_only_pending_registrations_can_be_approved_or_rejected(api):
    approved_id = register_and_get_id(api, email="alreadyapproved@example.com")
    assert approve(api, approved_id).status_code == 200
    rejected_id = register_and_get_id(api, email="alreadyrejected@example.com")
    assert reject(api, rejected_id).status_code == 200

    assert approve(api, approved_id).status_code == 409
    assert reject(api, approved_id).status_code == 409
    assert approve(api, rejected_id).status_code == 409
    assert reject(api, rejected_id).status_code == 409


def test_approval_cannot_change_role(api):
    user_id = register_and_get_id(api, email="norole@example.com")

    response = api.client.post(
        f"/api/admin/registrations/{user_id}/approve",
        json={"role": "admin"},
        headers=admin_headers(api),
    )

    # The route takes no body, so the role is ignored and stays employee.
    assert response.status_code == 200
    assert response.json()["role"] == "employee"
    assert api.repo.get_user_by_id(user_id).role == "employee"
    assert api.repo.count_admins() == 1


def test_unknown_or_admin_registration_id_returns_404(api):
    assert approve(api, "not-a-user").status_code == 404
    assert reject(api, "not-a-user").status_code == 404
    assert approve(api, api.admin.id).status_code == 404
    assert reject(api, api.admin.id).status_code == 404


# ---------------------------------------------------------------------------
# Admin user management with approval status
# ---------------------------------------------------------------------------


def test_admin_can_list_employee_accounts_with_status(api):
    pending_id = register_and_get_id(api, email="pendinguser@example.com")
    approved_id = register_and_get_id(api, email="approveduser@example.com")
    assert approve(api, approved_id).status_code == 200
    rejected_id = register_and_get_id(api, email="rejecteduser@example.com")
    assert reject(api, rejected_id).status_code == 200

    response = api.client.get("/api/admin/users", headers=admin_headers(api))

    assert response.status_code == 200
    users = {user["id"]: user for user in response.json()["users"]}
    assert users[pending_id]["approval_status"] == "pending"
    assert users[approved_id]["approval_status"] == "approved"
    assert users[rejected_id]["approval_status"] == "rejected"
    assert api.admin.id not in users
    sample = users[pending_id]
    assert set(sample) == {
        "id",
        "name",
        "email",
        "role",
        "is_active",
        "approval_status",
        "created_at",
    }


def test_admin_can_deactivate_and_reactivate_approved_employee(api):
    user_id = register_and_get_id(api, email="active@example.com")
    assert approve(api, user_id).status_code == 200
    login = do_login(api, "active@example.com", PASSWORD)
    old_token = login.cookies.get(COOKIE_NAME)
    assert login.status_code == 200

    deactivated = api.client.patch(
        f"/api/admin/users/{user_id}",
        json={"is_active": False},
        headers=admin_headers(api),
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    assert do_login(api, "active@example.com", PASSWORD).status_code == 401
    assert refresh_with_token(api, old_token).status_code == 401

    reactivated = api.client.patch(
        f"/api/admin/users/{user_id}",
        json={"is_active": True},
        headers=admin_headers(api),
    )
    assert reactivated.status_code == 200
    assert reactivated.json()["is_active"] is True
    assert refresh_with_token(api, old_token).status_code == 401
    assert do_login(api, "active@example.com", PASSWORD).status_code == 200


def test_admin_can_reset_employee_password(api):
    user_id = register_and_get_id(api, email="resetpass@example.com")
    assert approve(api, user_id).status_code == 200
    old_login = do_login(api, "resetpass@example.com", PASSWORD)
    old_token = old_login.cookies.get(COOKIE_NAME)
    assert old_login.status_code == 200

    response = api.client.patch(
        f"/api/admin/users/{user_id}",
        json={"password": NEW_PASSWORD},
        headers=admin_headers(api),
    )

    assert response.status_code == 200
    assert do_login(api, "resetpass@example.com", PASSWORD).status_code == 401
    assert (
        do_login(api, "resetpass@example.com", NEW_PASSWORD).status_code == 200
    )
    assert refresh_with_token(api, old_token).status_code == 401


def test_admin_cannot_modify_own_account_through_user_management(api):
    headers = admin_headers(api)
    deactivate = api.client.patch(
        f"/api/admin/users/{api.admin.id}",
        json={"is_active": False},
        headers=headers,
    )
    reset = api.client.patch(
        f"/api/admin/users/{api.admin.id}",
        json={"password": NEW_PASSWORD},
        headers=headers,
    )

    assert deactivate.status_code == 400
    assert reset.status_code == 400
    admin = api.repo.get_user_by_id(api.admin.id)
    assert admin.is_active is True
    assert verify_password(PASSWORD, admin.password_hash) is True


def test_employee_management_rejects_role_escalation_and_unknown_fields(api):
    response = api.client.patch(
        f"/api/admin/users/{api.employee.id}",
        json={"role": "admin"},
        headers=admin_headers(api),
    )
    approval = api.client.patch(
        f"/api/admin/users/{api.employee.id}",
        json={"approval_status": "rejected"},
        headers=admin_headers(api),
    )

    assert response.status_code == 422
    assert approval.status_code == 422
    stored = api.repo.get_user_by_id(api.employee.id)
    assert stored.role == "employee"
    assert stored.approval_status == "approved"


# ---------------------------------------------------------------------------
# Migration and secrets
# ---------------------------------------------------------------------------


def test_additive_migration_preserves_legacy_user_as_approved(tmp_path):
    db_path = tmp_path / "legacy.db"
    connection = sqlite3.connect(db_path)
    try:
        connection.executescript(
            """
            CREATE TABLE users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'employee')),
                is_active INTEGER NOT NULL DEFAULT 1
                    CHECK (is_active IN (0, 1)),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                created_by TEXT REFERENCES users(id) ON DELETE SET NULL
            );
            INSERT INTO users (
                id, email, password_hash, role, is_active,
                created_at, updated_at, created_by
            ) VALUES (
                'legacy-admin', 'legacy@example.com', 'hash', 'admin', 1,
                '2026-01-01T00:00:00+00:00',
                '2026-01-01T00:00:00+00:00', NULL
            );
            """
        )
        connection.commit()
    finally:
        connection.close()

    repo = AuthRepository(db_path)
    user = repo.get_user_by_id("legacy-admin")

    assert user is not None
    assert user.email == "legacy@example.com"
    assert user.role == "admin"
    assert user.approval_status == "approved"
    assert user.name == ""
    assert repo.count_users() == 1
    assert repo.count_admins() == 1

    connection = sqlite3.connect(db_path)
    try:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(users)")
        }
    finally:
        connection.close()
    assert {"name", "approval_status"} <= columns


def test_repository_rejects_invalid_approval_status(tmp_path):
    repo = AuthRepository(tmp_path / "registry.db")

    with pytest.raises(ValueError):
        repo.create_user(
            "badstatus@example.com", DUMMY_HASH, approval_status="owner"
        )
    assert repo.count_users() == 0


def test_bootstrap_admin_is_approved(tmp_path):
    repo = AuthRepository(tmp_path / "registry.db")

    admin = create_first_admin("bootstrap@example.com", PASSWORD, repo)

    assert admin.role == "admin"
    assert admin.approval_status == "approved"
    assert DO_LOGIN_READY(repo.get_user_by_id(admin.id)) is True


def DO_LOGIN_READY(user):
    return user.is_active is True and user.approval_status == "approved"


def test_responses_never_expose_password_or_token_hashes(api):
    register_response = register(
        api, email="secrets@example.com", name="Secret Check"
    )
    user_id = api.repo.get_user_by_email("secrets@example.com").id
    listed = api.client.get(
        "/api/admin/registrations", headers=admin_headers(api)
    )
    approved = approve(api, user_id)
    rejected_id = register_and_get_id(api, email="secrets2@example.com")
    rejected = reject(api, rejected_id)
    users = api.client.get("/api/admin/users", headers=admin_headers(api))

    for response in (register_response, listed, approved, rejected, users):
        assert response.status_code in (200, 201)
        text = response.text
        assert "password_hash" not in text
        assert "$argon2id$" not in text
        assert "token_hash" not in text
        assert "refresh_token" not in text
        assert "refresh_sessions" not in text
        assert PASSWORD not in text
        assert "access_token" not in text
