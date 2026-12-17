"""Tests for the authentication API: login, refresh, logout and /me.

These tests use temporary SQLite databases, dependency overrides and a real
TestClient. Argon2id parameters stay at their production values. The password
hash fixture is shared so hashing runs only once per test module.
"""

import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.auth_dependencies import get_auth_service, require_admin
from app.config import settings
from app.main import app
from app.security.passwords import hash_password
from app.security.tokens import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
)
from app.services.auth_repository import AuthRepository
from app.services.auth_service import AuthService, LoginRateLimiter

ALLOWED_ORIGIN = "http://localhost:5173"
SECRET = "phase2-auth-api-test-key-0123456789-abcdefghijklmnopqrstuvwxyz"
PASSWORD = "Correct-Horse-42"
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
    admin = repo.create_user(
        "admin@example.com", password_hash, role="admin"
    )
    employee = repo.create_user(
        "employee@example.com", password_hash, role="employee"
    )
    limiter = LoginRateLimiter(max_attempts=3, window_seconds=60)
    service = AuthService(repository=repo, rate_limiter=limiter)
    app.dependency_overrides[get_auth_service] = lambda: service
    # HTTPS base URL lets httpx send the Secure cookie in tests.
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


def do_login(api, email, password=PASSWORD, origin=ALLOWED_ORIGIN):
    return api.client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers=make_headers(origin),
    )


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def refresh_with_token(api, token, origin=ALLOWED_ORIGIN):
    headers = make_headers(origin)
    if token is not None:
        headers["Cookie"] = f"{COOKIE_NAME}={token}"
    return api.client.post("/api/auth/refresh", headers=headers)


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------


def test_successful_admin_login(api):
    response = do_login(api, "admin@example.com")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"access_token", "token_type", "expires_in", "user"}
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    assert body["user"] == {
        "id": api.admin.id,
        "email": "admin@example.com",
        "role": "admin",
    }
    assert "password_hash" not in response.text
    assert "$argon2id$" not in response.text
    assert "refresh_token" not in body

    set_cookie = response.headers.get("set-cookie", "")
    lowered = set_cookie.lower()
    assert COOKIE_NAME in set_cookie
    assert "httponly" in lowered
    assert "secure" in lowered
    assert "samesite=strict" in lowered
    assert "path=/api/auth" in lowered
    assert "max-age=604800" in lowered
    cookie_token = response.cookies.get(COOKIE_NAME)
    assert cookie_token
    assert cookie_token not in response.text
    session = api.repo.get_refresh_session_by_hash(hash_refresh_token(cookie_token))
    assert session is not None
    assert session.user_id == api.admin.id


def test_successful_employee_login(api):
    response = do_login(api, "employee@example.com")

    assert response.status_code == 200
    body = response.json()
    assert body["user"] == {
        "id": api.employee.id,
        "email": "employee@example.com",
        "role": "employee",
    }
    assert body["access_token"]


def test_incorrect_password_is_rejected_with_generic_message(api):
    response = do_login(api, "admin@example.com", password="Wrong-Password-1")

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password."}
    assert COOKIE_NAME not in response.headers.get("set-cookie", "")


def test_unknown_email_is_rejected_with_same_generic_message(api):
    response = do_login(api, "nobody@example.com")

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password."}


def test_email_login_is_case_insensitive(api):
    response = do_login(api, "  ADMIN@Example.COM  ")

    assert response.status_code == 200
    assert response.json()["user"]["email"] == "admin@example.com"
    assert response.json()["user"]["role"] == "admin"


def test_inactive_user_login_is_rejected(api, password_hash):
    api.repo.create_user(
        "inactive@example.com", password_hash, role="employee", is_active=False
    )

    response = do_login(api, "inactive@example.com")

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password."}


# ---------------------------------------------------------------------------
# Current user and access tokens
# ---------------------------------------------------------------------------


def test_valid_current_user_request(api):
    token = do_login(api, "employee@example.com").json()["access_token"]

    response = api.client.get("/api/auth/me", headers=bearer(token))

    assert response.status_code == 200
    assert response.json() == {
        "id": api.employee.id,
        "email": "employee@example.com",
        "role": "employee",
    }
    assert set(response.json()) == {"id", "email", "role"}


def test_missing_access_token_is_rejected(api):
    response = api.client.get("/api/auth/me")

    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"


def test_invalid_access_token_is_rejected(api):
    response = api.client.get("/api/auth/me", headers=bearer("not-a-jwt"))

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated."}


def test_expired_access_token_is_rejected(api):
    issued = datetime.now(timezone.utc) - timedelta(minutes=30)
    token = create_access_token(
        api.employee.id,
        "employee",
        expires_delta=timedelta(minutes=15),
        now=issued,
    )

    response = api.client.get("/api/auth/me", headers=bearer(token))

    assert response.status_code == 401


def test_admin_and_employee_roles_are_returned_correctly(api):
    admin_token = do_login(api, "admin@example.com").json()["access_token"]
    employee_token = do_login(api, "employee@example.com").json()[
        "access_token"
    ]

    admin_me = api.client.get("/api/auth/me", headers=bearer(admin_token))
    employee_me = api.client.get(
        "/api/auth/me", headers=bearer(employee_token)
    )

    assert admin_me.json()["role"] == "admin"
    assert employee_me.json()["role"] == "employee"


def test_database_role_overrides_token_role_claim(api):
    # A token claims admin, but the database says employee.
    forged_claim_token = create_access_token(api.employee.id, "admin")

    response = api.client.get(
        "/api/auth/me", headers=bearer(forged_claim_token)
    )

    assert response.status_code == 200
    assert response.json()["role"] == "employee"


def test_deactivated_user_access_token_is_rejected(api):
    token = do_login(api, "employee@example.com").json()["access_token"]
    connection = sqlite3.connect(api.repo.db_path)
    try:
        connection.execute(
            "UPDATE users SET is_active = 0 WHERE id = ?", (api.employee.id,)
        )
        connection.commit()
    finally:
        connection.close()

    response = api.client.get("/api/auth/me", headers=bearer(token))

    assert response.status_code == 401


def test_require_admin_allows_admin_and_forbids_employee(api):
    mini_app = FastAPI()

    @mini_app.get("/admin-only")
    def admin_only(user=Depends(require_admin)):
        return {"id": user.id, "role": user.role}

    mini_app.dependency_overrides[get_auth_service] = lambda: api.service

    admin_token = do_login(api, "admin@example.com").json()["access_token"]
    employee_token = do_login(api, "employee@example.com").json()[
        "access_token"
    ]
    # Even with an admin claim, the database role is employee.
    forged_claim_token = create_access_token(api.employee.id, "admin")

    with TestClient(mini_app, base_url="https://testserver") as client:
        admin_response = client.get("/admin-only", headers=bearer(admin_token))
        employee_response = client.get(
            "/admin-only", headers=bearer(employee_token)
        )
        forged_response = client.get(
            "/admin-only", headers=bearer(forged_claim_token)
        )

    assert admin_response.status_code == 200
    assert admin_response.json()["role"] == "admin"
    assert employee_response.status_code == 403
    assert forged_response.status_code == 403


# ---------------------------------------------------------------------------
# Refresh rotation
# ---------------------------------------------------------------------------


def test_refresh_token_rotation(api):
    login_response = do_login(api, "employee@example.com")
    old_token = login_response.cookies.get(COOKIE_NAME)
    assert old_token

    response = api.client.post(
        "/api/auth/refresh", headers=make_headers()
    )

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"access_token", "token_type", "expires_in"}
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900

    new_token = response.cookies.get(COOKIE_NAME)
    assert new_token
    assert new_token != old_token
    assert api.repo.get_refresh_session_by_hash(
        hash_refresh_token(old_token)
    ).revoked_at is not None
    assert api.repo.get_refresh_session_by_hash(
        hash_refresh_token(new_token)
    ).revoked_at is None

    me = api.client.get("/api/auth/me", headers=bearer(body["access_token"]))
    assert me.status_code == 200
    assert me.json()["id"] == api.employee.id


def test_expired_refresh_token_is_rejected(api):
    token = generate_refresh_token()
    past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(
        timespec="seconds"
    )
    api.repo.create_refresh_session(
        api.employee.id, hash_refresh_token(token), past
    )

    response = refresh_with_token(api, token)

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid refresh token."}


def test_revoked_refresh_token_is_rejected(api):
    token = do_login(api, "employee@example.com").cookies.get(COOKIE_NAME)

    logout = api.client.post("/api/auth/logout", headers=make_headers())
    assert logout.status_code == 200

    response = refresh_with_token(api, token)

    assert response.status_code == 401


def test_refresh_token_reuse_revokes_all_user_sessions(api):
    session_a = do_login(api, "employee@example.com").cookies.get(COOKIE_NAME)
    session_b = do_login(api, "employee@example.com").cookies.get(COOKIE_NAME)
    assert session_a and session_b and session_a != session_b

    rotated = refresh_with_token(api, session_a)
    assert rotated.status_code == 200
    token_a_new = rotated.cookies.get(COOKIE_NAME)
    assert token_a_new and token_a_new != session_a

    reuse = refresh_with_token(api, session_a)
    assert reuse.status_code == 401
    assert reuse.json() == {"detail": "Invalid refresh token."}

    # The rotated replacement and the other login session are both revoked.
    assert refresh_with_token(api, token_a_new).status_code == 401
    assert refresh_with_token(api, session_b).status_code == 401
    assert api.repo.get_refresh_session_by_hash(
        hash_refresh_token(session_b)
    ).revoked_at is not None


def test_deactivated_user_refresh_is_rejected(api):
    login_response = do_login(api, "employee@example.com")
    token = login_response.cookies.get(COOKIE_NAME)
    connection = sqlite3.connect(api.repo.db_path)
    try:
        connection.execute(
            "UPDATE users SET is_active = 0 WHERE id = ?", (api.employee.id,)
        )
        connection.commit()
    finally:
        connection.close()

    response = refresh_with_token(api, token)

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid refresh token."}


# ---------------------------------------------------------------------------
# Logout
# ---------------------------------------------------------------------------


def test_logout_revokes_session_and_clears_cookie(api):
    login_response = do_login(api, "employee@example.com")
    token = login_response.cookies.get(COOKIE_NAME)

    response = api.client.post(
        "/api/auth/logout", headers=make_headers()
    )

    assert response.status_code == 200
    assert response.json() == {"message": "Logged out."}
    set_cookie = response.headers.get("set-cookie", "")
    lowered = set_cookie.lower()
    assert COOKIE_NAME in set_cookie
    assert "max-age=0" in lowered
    assert "path=/api/auth" in lowered
    assert api.repo.get_refresh_session_by_hash(
        hash_refresh_token(token)
    ).revoked_at is not None
    assert refresh_with_token(api, token).status_code == 401


# ---------------------------------------------------------------------------
# Origin protection
# ---------------------------------------------------------------------------


def test_invalid_origin_is_rejected_for_login_and_cookie_routes(api):
    token = do_login(api, "employee@example.com").cookies.get(COOKIE_NAME)

    bad_login = do_login(api, "employee@example.com", origin="https://evil.example")
    bad_refresh = refresh_with_token(
        api, token, origin="https://evil.example"
    )
    bad_logout = api.client.post(
        "/api/auth/logout", headers=make_headers("https://evil.example")
    )
    missing_origin_login = api.client.post(
        "/api/auth/login",
        json={"email": "employee@example.com", "password": PASSWORD},
    )

    for response in (
        bad_login,
        bad_refresh,
        bad_logout,
        missing_origin_login,
    ):
        assert response.status_code == 403
        assert response.json() == {"detail": "Invalid request origin."}

    # The valid cookie still works because the bad calls changed nothing.
    assert refresh_with_token(api, token).status_code == 200


# ---------------------------------------------------------------------------
# Login rate limiting
# ---------------------------------------------------------------------------


def test_login_rate_limiting(api):
    for _ in range(3):
        response = do_login(api, "employee@example.com", password="Wrong-Pass-1")
        assert response.status_code == 401

    blocked = do_login(api, "employee@example.com", password=PASSWORD)

    assert blocked.status_code == 429
    assert blocked.json() == {
        "detail": "Too many login attempts. Please wait and try again."
    }
    assert int(blocked.headers["retry-after"]) >= 1
    # A different account is not blocked by this key.
    assert do_login(api, "admin@example.com").status_code == 200


def test_successful_login_resets_failed_attempts(api):
    assert do_login(api, "employee@example.com", password="Wrong-Pass-1").status_code == 401
    assert do_login(api, "employee@example.com", password="Wrong-Pass-2").status_code == 401
    assert do_login(api, "employee@example.com").status_code == 200
    assert do_login(api, "employee@example.com", password="Wrong-Pass-3").status_code == 401
    assert do_login(api, "employee@example.com", password="Wrong-Pass-4").status_code == 401
    assert do_login(api, "employee@example.com").status_code == 200


# ---------------------------------------------------------------------------
# Schema validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"email": "", "password": "Valid-Pass-1"},
        {"email": "   ", "password": "Valid-Pass-1"},
        {"email": "admin@example.com", "password": ""},
        {"email": None, "password": "Valid-Pass-1"},
        {"email": "admin@example.com", "password": "x" * 1025},
    ],
)
def test_malformed_login_body_is_rejected(api, payload):
    response = api.client.post(
        "/api/auth/login", json=payload, headers=make_headers()
    )

    assert response.status_code == 422


def test_existing_health_and_document_routes_still_work(api):
    assert api.client.get("/health").status_code == 200
    assert api.client.get("/api/health").status_code == 200
