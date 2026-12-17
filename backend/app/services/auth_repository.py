"""SQLite storage for users and refresh sessions.

This repository uses the same database file and short-lived connection
pattern as ``document_registry.py``. Its tables are created with additive
``CREATE TABLE IF NOT EXISTS`` statements, so the existing ``documents``
table and its rows are never changed.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.config import settings

logger = logging.getLogger(__name__)

ROLE_ADMIN = "admin"
ROLE_EMPLOYEE = "employee"
VALID_ROLES = (ROLE_ADMIN, ROLE_EMPLOYEE)

APPROVAL_PENDING = "pending"
APPROVAL_APPROVED = "approved"
APPROVAL_REJECTED = "rejected"
VALID_APPROVAL_STATUSES = (
    APPROVAL_PENDING,
    APPROVAL_APPROVED,
    APPROVAL_REJECTED,
)

_EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")

USERS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'employee')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    approval_status TEXT NOT NULL DEFAULT 'approved'
        CHECK (approval_status IN ('pending', 'approved', 'rejected')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL
);
"""

_AUTH_SCHEMA = USERS_TABLE_SQL + """
CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);

CREATE TABLE IF NOT EXISTS refresh_sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    replaced_by TEXT REFERENCES refresh_sessions(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_refresh_sessions_user_id
    ON refresh_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_refresh_sessions_expires_at
    ON refresh_sessions(expires_at);
"""


class AuthRepositoryError(RuntimeError):
    """The authentication database could not read or write data."""


class DuplicateEmailError(AuthRepositoryError):
    """A user with this email already exists."""


class AdminAlreadyExistsError(AuthRepositoryError):
    """An admin account already exists, so initial bootstrap is disabled."""


class ForeignKeyViolationError(AuthRepositoryError):
    """The row points at a user or session that does not exist."""


class RefreshSessionError(AuthRepositoryError):
    """Base error for refresh-session state problems."""


class RefreshSessionNotFoundError(RefreshSessionError):
    """No refresh session matches the given ID."""


class RefreshSessionExpiredError(RefreshSessionError):
    """The refresh session is past its expiry time."""


class RefreshTokenReuseError(RefreshSessionError):
    """A rotated or revoked refresh token was used again."""


def _now() -> str:
    """Return the current UTC time as an ISO 8601 string."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_email(email: object) -> str:
    """Return a trimmed lowercase email, or raise ValueError."""
    if not isinstance(email, str) or not email.strip():
        raise ValueError("email must be a non-empty string.")
    return email.strip().lower()


def validate_email(email: object) -> str:
    """Return a normalized email, or raise ValueError when it is malformed."""
    normalized = normalize_email(email)
    if not _EMAIL_PATTERN.fullmatch(normalized):
        raise ValueError("email address is not valid.")
    return normalized


def _validate_role(role: object) -> str:
    if role not in VALID_ROLES:
        raise ValueError("role must be 'admin' or 'employee'.")
    return str(role)


def validate_approval_status(value: object) -> str:
    """Return a valid approval status, or raise ValueError."""
    if value not in VALID_APPROVAL_STATUSES:
        raise ValueError(
            "approval_status must be 'pending', 'approved' or 'rejected'."
        )
    return str(value)


def normalize_name(value: object) -> str:
    """Return a trimmed display name. Empty is allowed for legacy rows."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("name must be a string.")
    trimmed = value.strip()
    if len(trimmed) > 200:
        raise ValueError("name must be at most 200 characters.")
    return trimmed


@dataclass(frozen=True)
class UserRecord:
    """One row of the users table."""

    id: str
    email: str
    password_hash: str
    role: str
    is_active: bool
    created_at: str
    updated_at: str
    created_by: str | None = None
    name: str = ""
    approval_status: str = APPROVAL_APPROVED


def _row_to_user(row: sqlite3.Row) -> UserRecord:
    return UserRecord(
        id=str(row["id"]),
        email=str(row["email"]),
        password_hash=str(row["password_hash"]),
        role=str(row["role"]),
        is_active=bool(row["is_active"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        created_by=row["created_by"],
        name=str(row["name"]) if row["name"] is not None else "",
        approval_status=str(row["approval_status"]),
    )


@dataclass(frozen=True)
class RefreshSessionRecord:
    """One row of the refresh_sessions table. Holds only the token hash."""

    id: str
    user_id: str
    token_hash: str
    created_at: str
    expires_at: str
    revoked_at: str | None = None
    replaced_by: str | None = None


def _row_to_refresh_session(row: sqlite3.Row) -> RefreshSessionRecord:
    return RefreshSessionRecord(
        id=str(row["id"]),
        user_id=str(row["user_id"]),
        token_hash=str(row["token_hash"]),
        created_at=str(row["created_at"]),
        expires_at=str(row["expires_at"]),
        revoked_at=row["revoked_at"],
        replaced_by=row["replaced_by"],
    )


def _parse_timestamp(value: object) -> datetime | None:
    """Parse a stored UTC timestamp, or return None when it is malformed."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_expired(expires_at: object, now: datetime) -> bool:
    """Return True when the expiry time is gone or cannot be read."""
    parsed = _parse_timestamp(expires_at)
    return parsed is None or parsed <= now


def _migrate_auth_schema(connection: sqlite3.Connection) -> None:
    """Add new auth columns to an existing users table, preserving rows."""
    columns = {
        str(row["name"])
        for row in connection.execute("PRAGMA table_info(users)")
    }
    if "name" not in columns:
        connection.execute(
            "ALTER TABLE users ADD COLUMN name TEXT NOT NULL DEFAULT ''"
        )
    if "approval_status" not in columns:
        connection.execute(
            """
            ALTER TABLE users
            ADD COLUMN approval_status TEXT NOT NULL DEFAULT 'approved'
                CHECK (approval_status IN ('pending', 'approved', 'rejected'))
            """
        )
    connection.commit()


def _integrity_error(exc: sqlite3.IntegrityError) -> AuthRepositoryError:
    message = str(exc).lower()
    if "foreign key" in message:
        return ForeignKeyViolationError("The referenced record does not exist.")
    if "users.email" in message:
        return DuplicateEmailError("A user with this email already exists.")
    if "refresh_sessions.token_hash" in message:
        return AuthRepositoryError("This refresh session already exists.")
    return AuthRepositoryError("The authentication data could not be saved.")


class AuthRepository:
    """Read and write users and refresh sessions in the registry database."""

    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path or settings.registry_db_path)
        self._lock = threading.RLock()
        self._schema_ready = False

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def create_user(
        self,
        email: str,
        password_hash: str,
        role: str = ROLE_EMPLOYEE,
        created_by: str | None = None,
        is_active: bool = True,
        name: str = "",
        approval_status: str = APPROVAL_APPROVED,
    ) -> UserRecord:
        """Insert one user and return the stored record.

        New accounts default to approved for compatibility with existing
        callers. Public registration always passes ``approval_status='pending'``.

        Raises:
            ValueError: The email, role, name, approval status, password hash,
                or active flag is bad.
            DuplicateEmailError: The email is already used.
            ForeignKeyViolationError: ``created_by`` does not exist.
            AuthRepositoryError: The database write failed.
        """
        normalized_email = validate_email(email)
        checked_role = _validate_role(role)
        checked_name = normalize_name(name)
        checked_status = validate_approval_status(approval_status)
        if not isinstance(password_hash, str) or not password_hash.strip():
            raise ValueError("password_hash must be a non-empty string.")
        if not isinstance(is_active, bool):
            raise ValueError("is_active must be True or False.")
        if created_by is not None and (
            not isinstance(created_by, str) or not created_by.strip()
        ):
            raise ValueError("created_by must be a user ID or None.")

        now = _now()
        user_id = str(uuid.uuid4())
        try:
            with self._lock, self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO users (
                        id, email, name, password_hash, role, is_active,
                        approval_status, created_at, updated_at, created_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        normalized_email,
                        checked_name,
                        password_hash,
                        checked_role,
                        int(is_active),
                        checked_status,
                        now,
                        now,
                        created_by,
                    ),
                )
                connection.commit()
        except sqlite3.IntegrityError as exc:
            raise _integrity_error(exc) from exc
        except sqlite3.Error as exc:
            raise AuthRepositoryError("Could not create the user.") from exc

        logger.info("Created user '%s' with role '%s'.", user_id, checked_role)
        return UserRecord(
            id=user_id,
            email=normalized_email,
            password_hash=password_hash,
            role=checked_role,
            is_active=is_active,
            created_at=now,
            updated_at=now,
            created_by=created_by,
            name=checked_name,
            approval_status=checked_status,
        )

    def create_initial_admin(
        self, email: str, password_hash: str
    ) -> UserRecord:
        """Create the first admin account only when no admin exists.

        The check and the insert run in one immediate transaction, so two
        concurrent bootstrap runs cannot both create an initial admin.

        Raises:
            ValueError: The email or password hash is bad.
            AdminAlreadyExistsError: Any admin account already exists.
            DuplicateEmailError: The email is already used.
            AuthRepositoryError: The database write failed.
        """
        normalized_email = validate_email(email)
        if not isinstance(password_hash, str) or not password_hash.strip():
            raise ValueError("password_hash must be a non-empty string.")

        now = _now()
        user_id = str(uuid.uuid4())
        try:
            with self._lock, self._connect() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    existing = connection.execute(
                        "SELECT 1 FROM users WHERE role = ? LIMIT 1",
                        (ROLE_ADMIN,),
                    ).fetchone()
                    if existing is not None:
                        connection.rollback()
                        raise AdminAlreadyExistsError(
                            "An admin account already exists. "
                            "Initial admin creation is disabled."
                        )
                    connection.execute(
                        """
                        INSERT INTO users (
                            id, email, name, password_hash, role, is_active,
                            approval_status, created_at, updated_at, created_by
                        ) VALUES (?, ?, '', ?, ?, 1, ?, ?, ?, NULL)
                        """,
                        (
                            user_id,
                            normalized_email,
                            password_hash,
                            ROLE_ADMIN,
                            APPROVAL_APPROVED,
                            now,
                            now,
                        ),
                    )
                    connection.commit()
                except AdminAlreadyExistsError:
                    raise
                except Exception:
                    connection.rollback()
                    raise
        except AdminAlreadyExistsError:
            raise
        except sqlite3.IntegrityError as exc:
            raise _integrity_error(exc) from exc
        except sqlite3.Error as exc:
            raise AuthRepositoryError("Could not create the initial admin.") from exc

        logger.info("Created the initial admin user '%s'.", user_id)
        return UserRecord(
            id=user_id,
            email=normalized_email,
            password_hash=password_hash,
            role=ROLE_ADMIN,
            is_active=True,
            created_at=now,
            updated_at=now,
            created_by=None,
            name="",
            approval_status=APPROVAL_APPROVED,
        )

    def get_user_by_id(self, user_id: str) -> UserRecord | None:
        """Return one user by ID, or None."""
        if not isinstance(user_id, str) or not user_id.strip():
            return None
        with self._lock, self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT * FROM users WHERE id = ?", (user_id,)
                ).fetchone()
            except sqlite3.Error as exc:
                raise AuthRepositoryError("Could not read the user.") from exc
        return _row_to_user(row) if row is not None else None

    def get_user_by_email(self, email: str) -> UserRecord | None:
        """Return one user by email, case-insensitively, or None."""
        if not isinstance(email, str) or not email.strip():
            return None
        normalized_email = email.strip().lower()
        with self._lock, self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT * FROM users WHERE email = ? COLLATE NOCASE",
                    (normalized_email,),
                ).fetchone()
            except sqlite3.Error as exc:
                raise AuthRepositoryError("Could not read the user.") from exc
        return _row_to_user(row) if row is not None else None

    def count_users(self) -> int:
        """Return the number of user rows."""
        with self._lock, self._connect() as connection:
            try:
                row = connection.execute("SELECT COUNT(*) AS total FROM users").fetchone()
            except sqlite3.Error as exc:
                raise AuthRepositoryError("Could not count users.") from exc
        return int(row["total"]) if row is not None else 0

    def count_admins(self) -> int:
        """Return the number of admin rows, active or inactive."""
        with self._lock, self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT COUNT(*) AS total FROM users WHERE role = ?",
                    (ROLE_ADMIN,),
                ).fetchone()
            except sqlite3.Error as exc:
                raise AuthRepositoryError("Could not count admins.") from exc
        return int(row["total"]) if row is not None else 0

    def list_employees(self) -> list[UserRecord]:
        """Return all employee rows, oldest first. Admin rows are excluded."""
        with self._lock, self._connect() as connection:
            try:
                rows = connection.execute(
                    """
                    SELECT * FROM users
                    WHERE role = ?
                    ORDER BY created_at ASC, id ASC
                    """,
                    (ROLE_EMPLOYEE,),
                ).fetchall()
            except sqlite3.Error as exc:
                raise AuthRepositoryError("Could not list users.") from exc
        return [_row_to_user(row) for row in rows]

    def list_pending_registrations(self) -> list[UserRecord]:
        """Return pending employee registrations, oldest first."""
        with self._lock, self._connect() as connection:
            try:
                rows = connection.execute(
                    """
                    SELECT * FROM users
                    WHERE role = ? AND approval_status = ?
                    ORDER BY created_at ASC, id ASC
                    """,
                    (ROLE_EMPLOYEE, APPROVAL_PENDING),
                ).fetchall()
            except sqlite3.Error as exc:
                raise AuthRepositoryError(
                    "Could not list registrations."
                ) from exc
        return [_row_to_user(row) for row in rows]

    def set_approval_status(
        self, user_id: str, approval_status: str
    ) -> UserRecord | None:
        """Set one user's approval status atomically.

        Rejecting a user also revokes all active refresh sessions in the same
        transaction. The user row is never deleted. The role is not changed.

        Returns the updated row, or None when the user does not exist.

        Raises:
            ValueError: The user ID or approval status is bad.
            AuthRepositoryError: The database write failed.
        """
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id must be a non-empty string.")
        checked_status = validate_approval_status(approval_status)
        now = _now()
        try:
            with self._lock, self._connect() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    existing = connection.execute(
                        "SELECT * FROM users WHERE id = ?", (user_id,)
                    ).fetchone()
                    if existing is None:
                        connection.rollback()
                        return None
                    connection.execute(
                        """
                        UPDATE users
                        SET approval_status = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (checked_status, now, user_id),
                    )
                    if checked_status == APPROVAL_REJECTED:
                        connection.execute(
                            """
                            UPDATE refresh_sessions
                            SET revoked_at = ?
                            WHERE user_id = ? AND revoked_at IS NULL
                            """,
                            (now, user_id),
                        )
                    updated = connection.execute(
                        "SELECT * FROM users WHERE id = ?", (user_id,)
                    ).fetchone()
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise
        except sqlite3.Error as exc:
            raise AuthRepositoryError(
                "Could not update the approval status."
            ) from exc
        return _row_to_user(updated) if updated is not None else None

    def update_user(
        self,
        user_id: str,
        *,
        is_active: bool | None = None,
        password_hash: str | None = None,
    ) -> UserRecord | None:
        """Update one user's active flag and/or password hash atomically.

        Deactivation and password reset revoke all active refresh sessions of
        the user in the same transaction. Reactivation never restores revoked
        sessions.

        Returns the updated row, or None when the user does not exist.

        Raises:
            ValueError: An input is bad, or no field to update is given.
            AuthRepositoryError: The database write failed.
        """
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id must be a non-empty string.")
        if is_active is None and password_hash is None:
            raise ValueError("Provide is_active or password_hash.")
        if is_active is not None and not isinstance(is_active, bool):
            raise ValueError("is_active must be True or False.")
        if password_hash is not None and (
            not isinstance(password_hash, str) or not password_hash.strip()
        ):
            raise ValueError("password_hash must be a non-empty string.")

        now = _now()
        try:
            with self._lock, self._connect() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    existing = connection.execute(
                        "SELECT * FROM users WHERE id = ?", (user_id,)
                    ).fetchone()
                    if existing is None:
                        connection.rollback()
                        return None

                    assignments: list[str] = []
                    params: list[object] = []
                    if is_active is not None:
                        assignments.append("is_active = ?")
                        params.append(int(is_active))
                    if password_hash is not None:
                        assignments.append("password_hash = ?")
                        params.append(password_hash)
                    assignments.append("updated_at = ?")
                    params.append(now)
                    params.append(user_id)

                    connection.execute(
                        f"UPDATE users SET {', '.join(assignments)} WHERE id = ?",
                        params,
                    )
                    if is_active is False or password_hash is not None:
                        connection.execute(
                            """
                            UPDATE refresh_sessions
                            SET revoked_at = ?
                            WHERE user_id = ? AND revoked_at IS NULL
                            """,
                            (now, user_id),
                        )
                    updated = connection.execute(
                        "SELECT * FROM users WHERE id = ?", (user_id,)
                    ).fetchone()
                    connection.commit()
                except Exception:
                    connection.rollback()
                    raise
        except sqlite3.IntegrityError as exc:
            raise _integrity_error(exc) from exc
        except sqlite3.Error as exc:
            raise AuthRepositoryError("Could not update the user.") from exc

        return _row_to_user(updated) if updated is not None else None

    def create_refresh_session(
        self,
        user_id: str,
        token_hash: str,
        expires_at: str | None = None,
    ) -> str:
        """Store a refresh session hash and return the session ID.

        Raises:
            ValueError: The user ID or token hash is bad.
            ForeignKeyViolationError: The user does not exist.
            AuthRepositoryError: The database write failed.
        """
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id must be a non-empty string.")
        if not isinstance(token_hash, str) or not token_hash.strip():
            raise ValueError("token_hash must be a non-empty string.")
        now = _now()
        if expires_at is None:
            expires_at = (
                datetime.now(timezone.utc)
                + timedelta(days=settings.refresh_token_expire_days)
            ).isoformat(timespec="seconds")
        if not isinstance(expires_at, str) or not expires_at.strip():
            raise ValueError("expires_at must be an ISO 8601 string.")

        session_id = str(uuid.uuid4())
        try:
            with self._lock, self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO refresh_sessions (
                        id, user_id, token_hash, created_at, expires_at,
                        revoked_at, replaced_by
                    ) VALUES (?, ?, ?, ?, ?, NULL, NULL)
                    """,
                    (session_id, user_id, token_hash, now, expires_at),
                )
                connection.commit()
        except sqlite3.IntegrityError as exc:
            raise _integrity_error(exc) from exc
        except sqlite3.Error as exc:
            raise AuthRepositoryError("Could not create the refresh session.") from exc
        return session_id

    def get_refresh_session_by_hash(
        self, token_hash: str
    ) -> RefreshSessionRecord | None:
        """Return the refresh session for one token hash, or None."""
        if not isinstance(token_hash, str) or not token_hash.strip():
            return None
        with self._lock, self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT * FROM refresh_sessions WHERE token_hash = ?",
                    (token_hash,),
                ).fetchone()
            except sqlite3.Error as exc:
                raise AuthRepositoryError("Could not read the refresh session.") from exc
        return _row_to_refresh_session(row) if row is not None else None

    def rotate_refresh_session(
        self,
        old_session_id: str,
        new_token_hash: str,
        expires_at: str | None = None,
    ) -> RefreshSessionRecord:
        """Mark one session revoked and insert its replacement atomically.

        Reuse of a rotated or revoked session revokes every active session of
        the same user, then raises RefreshTokenReuseError.

        Raises:
            ValueError: An input is bad.
            RefreshSessionNotFoundError: The old session does not exist.
            RefreshTokenReuseError: The old token was already rotated or revoked.
            RefreshSessionExpiredError: The old session has expired.
            AuthRepositoryError: The database write failed.
        """
        if not isinstance(old_session_id, str) or not old_session_id.strip():
            raise ValueError("old_session_id must be a non-empty string.")
        if not isinstance(new_token_hash, str) or not new_token_hash.strip():
            raise ValueError("new_token_hash must be a non-empty string.")
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat(timespec="seconds")
        if expires_at is None:
            expires_at = (
                now_dt + timedelta(days=settings.refresh_token_expire_days)
            ).isoformat(timespec="seconds")
        if not isinstance(expires_at, str) or not expires_at.strip():
            raise ValueError("expires_at must be an ISO 8601 string.")

        new_session_id = str(uuid.uuid4())
        try:
            with self._lock, self._connect() as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    row = connection.execute(
                        "SELECT * FROM refresh_sessions WHERE id = ?",
                        (old_session_id,),
                    ).fetchone()
                    if row is None:
                        connection.rollback()
                        raise RefreshSessionNotFoundError(
                            "The refresh session does not exist."
                        )
                    user_id = str(row["user_id"])
                    if (
                        row["revoked_at"] is not None
                        or row["replaced_by"] is not None
                    ):
                        connection.execute(
                            """
                            UPDATE refresh_sessions
                            SET revoked_at = ?
                            WHERE user_id = ? AND revoked_at IS NULL
                            """,
                            (now, user_id),
                        )
                        connection.commit()
                        raise RefreshTokenReuseError(
                            "Refresh token reuse detected."
                        )
                    if _is_expired(row["expires_at"], now_dt):
                        connection.execute(
                            """
                            UPDATE refresh_sessions
                            SET revoked_at = ?
                            WHERE id = ? AND revoked_at IS NULL
                            """,
                            (now, old_session_id),
                        )
                        connection.commit()
                        raise RefreshSessionExpiredError(
                            "The refresh session has expired."
                        )
                    connection.execute(
                        """
                        INSERT INTO refresh_sessions (
                            id, user_id, token_hash, created_at, expires_at,
                            revoked_at, replaced_by
                        ) VALUES (?, ?, ?, ?, ?, NULL, NULL)
                        """,
                        (
                            new_session_id,
                            user_id,
                            new_token_hash,
                            now,
                            expires_at,
                        ),
                    )
                    connection.execute(
                        """
                        UPDATE refresh_sessions
                        SET revoked_at = ?, replaced_by = ?
                        WHERE id = ?
                        """,
                        (now, new_session_id, old_session_id),
                    )
                    connection.commit()
                except RefreshSessionError:
                    raise
                except Exception:
                    connection.rollback()
                    raise
        except RefreshSessionError:
            raise
        except sqlite3.IntegrityError as exc:
            raise _integrity_error(exc) from exc
        except sqlite3.Error as exc:
            raise AuthRepositoryError("Could not rotate the refresh session.") from exc

        return RefreshSessionRecord(
            id=new_session_id,
            user_id=user_id,
            token_hash=new_token_hash,
            created_at=now,
            expires_at=expires_at,
            revoked_at=None,
            replaced_by=None,
        )

    def revoke_refresh_session(self, token_hash: str) -> bool:
        """Revoke one active session by token hash.

        Returns True when an active session was revoked, False when no active
        session matched. Already revoked or unknown tokens are harmless.
        """
        if not isinstance(token_hash, str) or not token_hash.strip():
            return False
        now = _now()
        try:
            with self._lock, self._connect() as connection:
                cursor = connection.execute(
                    """
                    UPDATE refresh_sessions
                    SET revoked_at = ?
                    WHERE token_hash = ? AND revoked_at IS NULL
                    """,
                    (now, token_hash),
                )
                connection.commit()
                return cursor.rowcount > 0
        except sqlite3.Error as exc:
            raise AuthRepositoryError("Could not revoke the refresh session.") from exc

    def revoke_all_user_sessions(self, user_id: str) -> int:
        """Revoke every active refresh session of one user.

        Returns the number of sessions that changed. A bad user ID returns 0.
        """
        if not isinstance(user_id, str) or not user_id.strip():
            return 0
        now = _now()
        try:
            with self._lock, self._connect() as connection:
                cursor = connection.execute(
                    """
                    UPDATE refresh_sessions
                    SET revoked_at = ?
                    WHERE user_id = ? AND revoked_at IS NULL
                    """,
                    (now, user_id),
                )
                connection.commit()
                return int(cursor.rowcount)
        except sqlite3.Error as exc:
            raise AuthRepositoryError("Could not revoke the refresh sessions.") from exc

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open a connection, enable foreign keys, and ensure auth tables."""
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(str(self.db_path), timeout=10)
        except (OSError, sqlite3.Error) as exc:
            raise AuthRepositoryError(
                "Could not open the authentication database."
            ) from exc

        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            if not self._schema_ready:
                connection.executescript(_AUTH_SCHEMA)
                _migrate_auth_schema(connection)
                self._schema_ready = True
            yield connection
        finally:
            connection.close()


# Default repository for the app. The tables are created on first use.
auth_repository = AuthRepository()
