"""Tests for the auth SQLite repository and additive schema creation."""

import sqlite3

import pytest

from app.security.passwords import hash_password, verify_password
from app.services.auth_repository import (
    AdminAlreadyExistsError,
    AuthRepository,
    AuthRepositoryError,
    DuplicateEmailError,
    ForeignKeyViolationError,
)
from app.services.document_registry import DocumentRegistry

DUMMY_HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"


@pytest.fixture()
def repo(tmp_path):
    return AuthRepository(tmp_path / "registry.db")


def test_auth_tables_and_indexes_are_created(repo):
    user = repo.create_user("admin@example.com", DUMMY_HASH)

    assert user.id
    connection = sqlite3.connect(repo.db_path)
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            )
        }
    finally:
        connection.close()

    assert {"users", "refresh_sessions"} <= tables
    assert "idx_users_role" in indexes
    assert "idx_refresh_sessions_user_id" in indexes
    assert "idx_refresh_sessions_expires_at" in indexes


def test_schema_creation_is_idempotent_and_keeps_rows(tmp_path):
    db_path = tmp_path / "registry.db"
    first = AuthRepository(db_path)
    created = first.create_user("person@example.com", DUMMY_HASH)

    second = AuthRepository(db_path)
    loaded = second.get_user_by_id(created.id)

    assert loaded == created
    assert second.count_users() == 1


def test_email_is_normalized_to_lowercase(repo):
    user = repo.create_user("  Mixed.Case@Example.COM ", DUMMY_HASH)

    assert user.email == "mixed.case@example.com"
    assert repo.get_user_by_email("MIXED.CASE@example.com").id == user.id


@pytest.mark.parametrize(
    "bad_email",
    ["", "   ", "plainaddress", "no-at.example.com", "a@b", "a b@example.com", None],
)
def test_invalid_email_is_rejected(repo, bad_email):
    with pytest.raises(ValueError):
        repo.create_user(bad_email, DUMMY_HASH)


def test_duplicate_email_is_rejected_case_insensitively(repo):
    repo.create_user("Admin@Example.com", DUMMY_HASH)

    with pytest.raises(DuplicateEmailError):
        repo.create_user("admin@example.com", DUMMY_HASH)

    assert repo.count_users() == 1


def test_invalid_role_is_rejected_by_repository(repo):
    with pytest.raises(ValueError):
        repo.create_user("user@example.com", DUMMY_HASH, role="owner")

    assert repo.count_users() == 0


def test_invalid_role_is_rejected_by_database_check(repo):
    repo.count_users()  # Create the tables.

    connection = sqlite3.connect(repo.db_path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO users (
                    id, email, password_hash, role, is_active,
                    created_at, updated_at
                ) VALUES ('id-1', 'x@example.com', 'hash', 'owner', 1,
                          '2026-01-01T00:00:00+00:00',
                          '2026-01-01T00:00:00+00:00')
                """
            )
    finally:
        connection.close()


def test_password_is_stored_only_as_argon2id_hash(repo):
    password = "Correct-Horse-42"
    hashed = hash_password(password)

    user = repo.create_user("person@example.com", hashed)
    stored = repo.get_user_by_id(user.id)

    assert stored.password_hash == hashed
    assert stored.password_hash != password
    assert stored.password_hash.startswith("$argon2id$")
    assert password not in stored.password_hash
    assert verify_password(password, stored.password_hash) is True


def test_invalid_password_hash_is_rejected(repo):
    with pytest.raises(ValueError):
        repo.create_user("person@example.com", "   ")


def test_is_active_is_stored(repo):
    active = repo.create_user("active@example.com", DUMMY_HASH)
    inactive = repo.create_user(
        "inactive@example.com", DUMMY_HASH, is_active=False
    )

    assert repo.get_user_by_id(active.id).is_active is True
    assert repo.get_user_by_id(inactive.id).is_active is False


def test_missing_user_returns_none(repo):
    assert repo.get_user_by_id("not-there") is None
    assert repo.get_user_by_email("not-there@example.com") is None


def test_foreign_key_blocks_session_for_missing_user(repo):
    with pytest.raises(ForeignKeyViolationError):
        repo.create_refresh_session("missing-user", "a" * 64)


def test_foreign_key_blocks_unknown_created_by(repo):
    with pytest.raises(ForeignKeyViolationError):
        repo.create_user("person@example.com", DUMMY_HASH, created_by="missing")


def test_foreign_key_cascade_removes_sessions_with_user(repo):
    user = repo.create_user("person@example.com", DUMMY_HASH)
    repo.create_refresh_session(user.id, "b" * 64)

    connection = sqlite3.connect(repo.db_path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("DELETE FROM users WHERE id = ?", (user.id,))
        connection.commit()
        remaining = connection.execute(
            "SELECT COUNT(*) FROM refresh_sessions"
        ).fetchone()[0]
    finally:
        connection.close()

    assert remaining == 0


def test_duplicate_refresh_token_hash_is_rejected(repo):
    user = repo.create_user("person@example.com", DUMMY_HASH)
    repo.create_refresh_session(user.id, "c" * 64)

    with pytest.raises(AuthRepositoryError) as error:
        repo.create_refresh_session(user.id, "c" * 64)

    assert not isinstance(error.value, (DuplicateEmailError, ForeignKeyViolationError))


def test_initial_admin_creation_and_duplicate_refusal(repo):
    admin = repo.create_initial_admin("First.Admin@Example.com", DUMMY_HASH)

    assert admin.role == "admin"
    assert admin.email == "first.admin@example.com"
    assert admin.is_active is True
    assert repo.count_admins() == 1

    with pytest.raises(AdminAlreadyExistsError):
        repo.create_initial_admin("second.admin@example.com", DUMMY_HASH)

    assert repo.count_admins() == 1
    assert repo.count_users() == 1


def test_initial_admin_refused_when_inactive_admin_exists(repo):
    repo.create_user("old.admin@example.com", DUMMY_HASH, role="admin", is_active=False)

    with pytest.raises(AdminAlreadyExistsError):
        repo.create_initial_admin("new.admin@example.com", DUMMY_HASH)

    assert repo.count_admins() == 1


def test_auth_tables_do_not_change_existing_documents_table(tmp_path):
    db_path = tmp_path / "registry.db"
    registry = DocumentRegistry(db_path)
    record = registry.add(
        {
            "document_id": "11111111-1111-4111-8111-111111111111",
            "filename": "handbook.pdf",
            "total_pages": 3,
            "total_chunks": 5,
            "status": "completed",
            "ocr_warnings": [],
            "created_at": "2026-01-01T10:00:00+00:00",
            "sha256": "a" * 64,
            "ocr_status": "completed",
        }
    )

    connection = sqlite3.connect(db_path)
    try:
        columns_before = [
            row[1] for row in connection.execute("PRAGMA table_info(documents)")
        ]
        rows_before = connection.execute(
            "SELECT * FROM documents ORDER BY document_id"
        ).fetchall()
    finally:
        connection.close()

    repo = AuthRepository(db_path)
    repo.create_user("person@example.com", DUMMY_HASH)

    connection = sqlite3.connect(db_path)
    try:
        columns_after = [
            row[1] for row in connection.execute("PRAGMA table_info(documents)")
        ]
        rows_after = connection.execute(
            "SELECT * FROM documents ORDER BY document_id"
        ).fetchall()
    finally:
        connection.close()

    assert columns_after == columns_before
    assert rows_after == rows_before
    assert registry.get(record.document_id) == record
    assert registry.count() == 1
