"""Tests for the admin employee-management API.

Uses temporary SQLite databases and dependency overrides. Argon2id parameters
stay unchanged. The module-level password hash fixture avoids repeated hashing.
"""

import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.auth_dependencies import get_auth_service
from app.config import settings
from app.main import app
from app.security.passwords import hash_password, verify_password
from app.security.tokens import hash_refresh_token
from app.services.auth_repository import AuthRepository
from app.services.auth_service import AuthService, LoginRateLimiter

ALLOWED_ORIGIN = "http://localhost:5173"
SECRET = "phase3-admin-api-test-key-0123456789-abcdefghijklmnopqrstuvwxyz"
PASSWORD = "Correct-Horse-42"
NEW_PASSWORD = "Brand-New-Pass-99"
COOKIE_NAME = "hr_refresh_token"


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
    limiter = LoginRateLimiter(max_attempts=100, window_seconds=60)
    service = AuthService(repository=repo, rate_limiter=limiter)
    app.dependency_overrides[get_auth_service] = lambda: service
    client = TestClient(app, base_url="https://testserver")
    try:
        yield SimpleNamespace(
            client=client,
            repo=repo,
            service=service,
            limiter=limiter,
            admin=admin,
            employee=employee,
        )
    finally:
        app.dependency_overrides.clear()
        client.close()


def make_headers(origin=ALLOWED_ORIGIN):
    return {"Origin": origin}


def do_login(api, email, password=PASSWORD):
    return api.client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers=make_headers(),
    )


def access_token(api, email, password=PASSWORD):
    response = do_login(api, email, password)
    assert response.status_code == 200
    return response.json()["access_token"]


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def admin_headers(api):
    return bearer(access_token(api, "admin@example.com"))


def employee_headers(api):
    return bearer(access_token(api, "employee@example.com"))


def refresh_with_token(api, token):
    return api.client.post(
        "/api/auth/refresh",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Cookie": f"{COOKIE_NAME}={token}",
        },
    )


def create_user_request(api, email="new.employee@example.com", password=PASSWORD, **extra):
    payload = {"email": email, "password": password, **extra}
    return api.client.post(
        "/api/admin/users", json=payload, headers=admin_headers(api)
    )


def update_user_request(api, user_id, headers, **payload):
    return api.client.patch(
        f"/api/admin/users/{user_id}", json=payload, headers=headers
    )


def session_revoked(api, token):
    session = api.repo.get_refresh_session_by_hash(hash_refresh_token(token))
    assert session is not None
    return session.revoked_at is not None


# ---------------------------------------------------------------------------
# List users
# ---------------------------------------------------------------------------


def test_admin_can_list_employees(api):
    response = api.client.get("/api/admin/users", headers=admin_headers(api))

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["users"] == [
        {
            "id": api.employee.id,
            "name": "",
            "email": "employee@example.com",
            "role": "employee",
            "is_active": True,
            "approval_status": "approved",
            "created_at": api.employee.created_at,
        }
    ]
    assert set(body["users"][0]) == {
        "id",
        "name",
        "email",
        "role",
        "is_active",
        "approval_status",
        "created_at",
    }


def test_admin_list_does_not_include_the_admin_account(api):
    response = api.client.get("/api/admin/users", headers=admin_headers(api))

    ids = [user["id"] for user in response.json()["users"]]
    assert api.admin.id not in ids


def test_employee_cannot_list_users(api):
    response = api.client.get(
        "/api/admin/users", headers=employee_headers(api)
    )

    assert response.status_code == 403


def test_unauthenticated_requests_are_rejected(api):
    list_response = api.client.get("/api/admin/users")
    create_response = api.client.post(
        "/api/admin/users",
        json={"email": "someone@example.com", "password": PASSWORD},
    )
    update_response = api.client.patch(
        f"/api/admin/users/{api.employee.id}",
        json={"is_active": False},
    )

    for response in (list_response, create_response, update_response):
        assert response.status_code == 401
        assert response.headers.get("www-authenticate") == "Bearer"


# ---------------------------------------------------------------------------
# Create employee
# ---------------------------------------------------------------------------


def test_admin_can_create_an_employee(api):
    response = create_user_request(
        api, email="  New.Employee@Example.COM ", password=PASSWORD
    )

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {
        "id",
        "name",
        "email",
        "role",
        "is_active",
        "approval_status",
        "created_at",
    }
    assert body["email"] == "new.employee@example.com"
    assert body["role"] == "employee"
    assert body["is_active"] is True
    assert body["approval_status"] == "approved"
    assert body["created_at"]

    stored = api.repo.get_user_by_id(body["id"])
    assert stored is not None
    assert stored.email == "new.employee@example.com"
    assert stored.role == "employee"
    assert stored.is_active is True
    assert stored.created_by == api.admin.id
    assert stored.password_hash.startswith("$argon2id$")
    assert verify_password(PASSWORD, stored.password_hash) is True


def test_employee_cannot_create_another_employee(api):
    response = api.client.post(
        "/api/admin/users",
        json={"email": "another@example.com", "password": PASSWORD},
        headers=employee_headers(api),
    )

    assert response.status_code == 403
    assert api.repo.count_users() == 2
    assert api.repo.get_user_by_email("another@example.com") is None


def test_admin_routes_reject_unknown_paths(api):
    response = api.client.post(
        "/api/register",
        json={"email": "public@example.com", "password": PASSWORD},
    )

    assert response.status_code == 404
    assert api.repo.get_user_by_email("public@example.com") is None


def test_duplicate_email_is_rejected_case_insensitively(api):
    first = create_user_request(api, email="dup@example.com")
    second = create_user_request(api, email="DUP@Example.com")

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json() == {
        "detail": "A user with this email already exists."
    }
    assert api.repo.count_users() == 3


def test_duplicate_existing_employee_email_is_rejected(api):
    response = create_user_request(api, email="employee@example.com")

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
def test_invalid_email_is_rejected(api, bad_email):
    response = create_user_request(api, email=bad_email)

    assert response.status_code == 422
    assert api.repo.count_users() == 2


@pytest.mark.parametrize("bad_password", ["", "short", "1234567", "x" * 1025])
def test_weak_password_is_rejected(api, bad_password):
    response = create_user_request(api, password=bad_password)

    assert response.status_code == 422
    assert api.repo.count_users() == 2


def test_client_cannot_create_an_admin(api):
    response = create_user_request(
        api, email="sneaky@example.com", role="admin"
    )

    assert response.status_code == 422
    assert api.repo.count_admins() == 1
    assert api.repo.count_users() == 2
    assert api.repo.get_user_by_email("sneaky@example.com") is None


# ---------------------------------------------------------------------------
# Deactivate and reactivate
# ---------------------------------------------------------------------------


def test_admin_can_deactivate_an_employee(api):
    response = update_user_request(
        api, api.employee.id, admin_headers(api), is_active=False
    )

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "id",
        "name",
        "email",
        "role",
        "is_active",
        "approval_status",
        "created_at",
    }
    assert body["id"] == api.employee.id
    assert body["is_active"] is False
    assert api.repo.get_user_by_id(api.employee.id).is_active is False


def test_deactivated_employee_cannot_log_in(api):
    update_user_request(
        api, api.employee.id, admin_headers(api), is_active=False
    )

    response = do_login(api, "employee@example.com")

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password."}


def test_deactivated_employee_cannot_refresh(api):
    login = do_login(api, "employee@example.com")
    token = login.cookies.get(COOKIE_NAME)
    assert token

    update_user_request(
        api, api.employee.id, admin_headers(api), is_active=False
    )

    response = refresh_with_token(api, token)

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid refresh token."}


def test_deactivation_revokes_all_active_refresh_sessions(api):
    first = do_login(api, "employee@example.com").cookies.get(COOKIE_NAME)
    second = do_login(api, "employee@example.com").cookies.get(COOKIE_NAME)
    assert first and second and first != second

    connection = sqlite3.connect(api.repo.db_path)
    try:
        active_before = connection.execute(
            """
            SELECT COUNT(*) FROM refresh_sessions
            WHERE user_id = ? AND revoked_at IS NULL
            """,
            (api.employee.id,),
        ).fetchone()[0]
    finally:
        connection.close()
    assert active_before == 2

    response = update_user_request(
        api, api.employee.id, admin_headers(api), is_active=False
    )
    assert response.status_code == 200

    connection = sqlite3.connect(api.repo.db_path)
    try:
        active_after = connection.execute(
            """
            SELECT COUNT(*) FROM refresh_sessions
            WHERE user_id = ? AND revoked_at IS NULL
            """,
            (api.employee.id,),
        ).fetchone()[0]
    finally:
        connection.close()

    assert active_after == 0
    assert session_revoked(api, first)
    assert session_revoked(api, second)
    assert refresh_with_token(api, first).status_code == 401
    assert refresh_with_token(api, second).status_code == 401


def test_admin_can_reactivate_an_employee(api):
    update_user_request(
        api, api.employee.id, admin_headers(api), is_active=False
    )

    response = update_user_request(
        api, api.employee.id, admin_headers(api), is_active=True
    )

    assert response.status_code == 200
    assert response.json()["is_active"] is True
    assert api.repo.get_user_by_id(api.employee.id).is_active is True


def test_reactivated_employee_must_log_in_again(api):
    old_token = do_login(api, "employee@example.com").cookies.get(COOKIE_NAME)
    update_user_request(
        api, api.employee.id, admin_headers(api), is_active=False
    )
    update_user_request(
        api, api.employee.id, admin_headers(api), is_active=True
    )

    assert refresh_with_token(api, old_token).status_code == 401
    assert session_revoked(api, old_token)

    new_login = do_login(api, "employee@example.com")
    assert new_login.status_code == 200
    new_token = new_login.cookies.get(COOKIE_NAME)
    assert new_token and new_token != old_token
    assert refresh_with_token(api, new_token).status_code == 200


# ---------------------------------------------------------------------------
# Password reset
# ---------------------------------------------------------------------------


def test_admin_can_reset_employee_password(api):
    old_login = do_login(api, "employee@example.com")
    old_token = old_login.cookies.get(COOKIE_NAME)
    assert old_login.status_code == 200

    response = update_user_request(
        api,
        api.employee.id,
        admin_headers(api),
        password=NEW_PASSWORD,
    )

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "id",
        "name",
        "email",
        "role",
        "is_active",
        "approval_status",
        "created_at",
    }
    assert body["email"] == "employee@example.com"
    assert api.repo.get_user_by_id(api.employee.id).password_hash.startswith(
        "$argon2id$"
    )
    assert verify_password(
        NEW_PASSWORD, api.repo.get_user_by_id(api.employee.id).password_hash
    ) is True

    # Old sessions are revoked, old password fails, new password works.
    assert refresh_with_token(api, old_token).status_code == 401
    assert do_login(api, "employee@example.com", PASSWORD).status_code == 401
    assert do_login(api, "employee@example.com", NEW_PASSWORD).status_code == 200


def test_password_reset_rejects_weak_password(api):
    response = update_user_request(
        api, api.employee.id, admin_headers(api), password="short"
    )

    assert response.status_code == 422
    assert verify_password(
        PASSWORD, api.repo.get_user_by_id(api.employee.id).password_hash
    ) is True


# ---------------------------------------------------------------------------
# Safety rules
# ---------------------------------------------------------------------------


def test_admin_cannot_deactivate_their_own_account(api):
    response = update_user_request(
        api, api.admin.id, admin_headers(api), is_active=False
    )

    assert response.status_code == 400
    assert response.json() == {
        "detail": "Admins cannot deactivate their own account."
    }
    assert api.repo.get_user_by_id(api.admin.id).is_active is True
    assert api.repo.count_admins() == 1
    assert api.client.get(
        "/api/auth/me", headers=admin_headers(api)
    ).status_code == 200


def test_role_escalation_through_patch_is_rejected(api):
    response = update_user_request(
        api, api.employee.id, admin_headers(api), role="admin"
    )

    assert response.status_code == 422
    assert api.repo.get_user_by_id(api.employee.id).role == "employee"
    assert api.repo.count_admins() == 1


def test_patch_cannot_change_admin_password(api):
    response = update_user_request(
        api, api.admin.id, admin_headers(api), password=NEW_PASSWORD
    )

    assert response.status_code == 400
    assert verify_password(
        PASSWORD, api.repo.get_user_by_id(api.admin.id).password_hash
    ) is True


def test_employee_cannot_update_users(api):
    response = update_user_request(
        api,
        api.employee.id,
        employee_headers(api),
        is_active=False,
    )

    assert response.status_code == 403
    assert api.repo.get_user_by_id(api.employee.id).is_active is True


def test_update_unknown_user_returns_404(api):
    response = update_user_request(
        api, "not-a-user", admin_headers(api), is_active=False
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "User not found."}


@pytest.mark.parametrize("payload", [{}, {"is_active": None}, {"password": None}])
def test_empty_update_is_rejected(api, payload):
    response = update_user_request(
        api, api.employee.id, admin_headers(api), **payload
    )

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# No secret exposure
# ---------------------------------------------------------------------------


def test_responses_never_contain_password_hashes_or_token_data(api):
    created = create_user_request(api, email="safe@example.com")
    listed = api.client.get("/api/admin/users", headers=admin_headers(api))
    patched = update_user_request(
        api,
        api.employee.id,
        admin_headers(api),
        password=NEW_PASSWORD,
    )
    login = do_login(api, "employee@example.com", NEW_PASSWORD)

    for response in (created, listed, patched):
        assert response.status_code in (200, 201)
        text = response.text
        assert "password_hash" not in text
        assert "$argon2id$" not in text
        assert "token_hash" not in text
        assert "refresh_token" not in text
        assert "refresh_sessions" not in text
        assert PASSWORD not in text
        assert NEW_PASSWORD not in text

    created_keys = set(created.json())
    assert created_keys == {
        "id",
        "name",
        "email",
        "role",
        "is_active",
        "approval_status",
        "created_at",
    }
    assert "password_hash" not in login.text
    assert "token_hash" not in login.text
    assert "$argon2id$" not in login.text
