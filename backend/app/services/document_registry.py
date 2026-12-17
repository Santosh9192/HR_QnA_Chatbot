"""Persistent SQLite registry of uploaded HR PDF documents.

ChromaDB holds the searchable chunks. This registry holds the document list,
so the API can list documents without a full vector search. Each row uses the
same ``document_id`` as the chunk metadata.

The connection is short-lived and per call, so the registry is safe to use from
several request threads. The database file is created on first use.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import settings
from app.services.auth_repository import USERS_TABLE_SQL

logger = logging.getLogger(__name__)

# Registry status values. "failed" is used when a reindex fails.
STATUS_COMPLETED = "completed"
STATUS_NO_TEXT = "no_text"
STATUS_FAILED = "failed"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    total_pages INTEGER NOT NULL DEFAULT 0,
    total_chunks INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    ocr_warnings TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    sha256 TEXT NOT NULL DEFAULT '',
    ocr_status TEXT NOT NULL DEFAULT 'not_required'
);

CREATE TABLE IF NOT EXISTS document_access (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL
        REFERENCES documents(document_id) ON DELETE CASCADE,
    user_id TEXT NOT NULL
        REFERENCES users(id) ON DELETE CASCADE,
    assigned_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    assigned_at TEXT NOT NULL,
    UNIQUE (document_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_document_access_document_id
    ON document_access(document_id);
CREATE INDEX IF NOT EXISTS idx_document_access_user_id
    ON document_access(user_id);
"""

# Columns added after the first release. Older databases get them with an
# ALTER TABLE, so existing rows and files stay valid.
_ADDED_COLUMNS = (
    ("sha256", "TEXT NOT NULL DEFAULT ''"),
    ("ocr_status", "TEXT NOT NULL DEFAULT 'not_required'"),
)


class RegistryError(RuntimeError):
    """The document registry could not read or write data."""


class DuplicateAssignmentError(RegistryError):
    """This document is already assigned to this user."""


def _now() -> str:
    """Return the current UTC time as an ISO 8601 string."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class DocumentRecord:
    """One row of the document registry."""

    document_id: str
    filename: str
    total_pages: int
    total_chunks: int
    status: str
    ocr_warnings: list[dict[str, Any]]
    created_at: str
    sha256: str = ""
    ocr_status: str = "not_required"

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "filename": self.filename,
            "total_pages": self.total_pages,
            "total_chunks": self.total_chunks,
            "status": self.status,
            "ocr_warnings": self.ocr_warnings,
            "created_at": self.created_at,
            "ocr_status": self.ocr_status,
        }


@dataclass(frozen=True)
class DocumentAccessRecord:
    """One row of the document_access table, with safe user details."""

    id: str
    document_id: str
    user_id: str
    assigned_by: str | None
    assigned_at: str
    email: str = ""
    name: str = ""


def _row_to_access(row: sqlite3.Row) -> DocumentAccessRecord:
    return DocumentAccessRecord(
        id=str(row["id"]),
        document_id=str(row["document_id"]),
        user_id=str(row["user_id"]),
        assigned_by=row["assigned_by"],
        assigned_at=str(row["assigned_at"]),
        email=str(row["email"] or ""),
        name=str(row["name"] or ""),
    )


def _parse_warnings(raw: object) -> list[dict[str, Any]]:
    """Turn the stored JSON text back into a list. Bad data gives []."""
    if not isinstance(raw, str) or not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("Ignoring unreadable ocr_warnings value.")
        return []
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _row_to_record(row: sqlite3.Row) -> DocumentRecord:
    return DocumentRecord(
        document_id=str(row["document_id"]),
        filename=str(row["filename"]),
        total_pages=int(row["total_pages"]),
        total_chunks=int(row["total_chunks"]),
        status=str(row["status"]),
        ocr_warnings=_parse_warnings(row["ocr_warnings"]),
        created_at=str(row["created_at"]),
        sha256=str(row["sha256"] or ""),
        ocr_status=str(row["ocr_status"] or "not_required"),
    )


class DocumentRegistry:
    """Read and write the SQLite document registry."""

    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path or settings.registry_db_path)
        self._lock = threading.RLock()
        self._schema_ready = False

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def add(self, document: DocumentRecord | Mapping[str, object]) -> DocumentRecord:
        """Insert one document. An existing document ID is replaced.

        Raises:
            RegistryError: The database write failed.
        """
        record = self._coerce(document)
        with self._lock, self._connect() as connection:
            try:
                connection.execute(
                    """
                    INSERT INTO documents (
                        document_id, filename, total_pages, total_chunks,
                        status, ocr_warnings, created_at, sha256, ocr_status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(document_id) DO UPDATE SET
                        filename = excluded.filename,
                        total_pages = excluded.total_pages,
                        total_chunks = excluded.total_chunks,
                        status = excluded.status,
                        ocr_warnings = excluded.ocr_warnings,
                        created_at = excluded.created_at,
                        sha256 = excluded.sha256,
                        ocr_status = excluded.ocr_status
                    """,
                    (
                        record.document_id,
                        record.filename,
                        record.total_pages,
                        record.total_chunks,
                        record.status,
                        json.dumps(record.ocr_warnings),
                        record.created_at,
                        record.sha256,
                        record.ocr_status,
                    ),
                )
                connection.commit()
            except sqlite3.Error as exc:
                raise RegistryError(
                    f"Could not register document '{record.document_id}': {exc}"
                ) from exc

        logger.info("Registered document '%s'.", record.document_id)
        return record

    def get(self, document_id: str) -> DocumentRecord | None:
        """Return one document, or None when the ID is not registered."""
        with self._lock, self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT * FROM documents WHERE document_id = ?",
                    (document_id,),
                ).fetchone()
            except sqlite3.Error as exc:
                raise RegistryError(
                    f"Could not read document '{document_id}': {exc}"
                ) from exc

        return _row_to_record(row) if row is not None else None

    def list_documents(self) -> list[DocumentRecord]:
        """Return all documents, newest first."""
        with self._lock, self._connect() as connection:
            try:
                rows = connection.execute(
                    "SELECT * FROM documents ORDER BY created_at DESC, rowid DESC"
                ).fetchall()
            except sqlite3.Error as exc:
                raise RegistryError(
                    f"Could not list documents: {exc}"
                ) from exc

        return [_row_to_record(row) for row in rows]

    def update(self, document_id: str, **fields: object) -> DocumentRecord | None:
        """Update some columns of one document, and return the new record.

        Allowed fields: ``filename``, ``total_pages``, ``total_chunks``,
        ``status``, ``ocr_warnings``, ``created_at``.

        Returns:
            The updated record, or None when the ID is not registered.

        Raises:
            ValueError: A field name is not allowed.
            RegistryError: The database write failed.
        """
        allowed = {
            "filename",
            "total_pages",
            "total_chunks",
            "status",
            "ocr_warnings",
            "created_at",
            "sha256",
            "ocr_status",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(
                f"Unknown document fields: {', '.join(sorted(unknown))}."
            )
        if not fields:
            return self.get(document_id)

        with self._lock, self._connect() as connection:
            try:
                exists = connection.execute(
                    "SELECT 1 FROM documents WHERE document_id = ?",
                    (document_id,),
                ).fetchone()
                if exists is None:
                    return None

                assignments: list[str] = []
                values: list[object] = []
                for key, value in fields.items():
                    assignments.append(f"{key} = ?")
                    if key == "ocr_warnings":
                        values.append(json.dumps(value))
                    else:
                        values.append(value)
                values.append(document_id)

                connection.execute(
                    f"UPDATE documents SET {', '.join(assignments)} "
                    f"WHERE document_id = ?",
                    values,
                )
                connection.commit()
                row = connection.execute(
                    "SELECT * FROM documents WHERE document_id = ?",
                    (document_id,),
                ).fetchone()
            except sqlite3.Error as exc:
                raise RegistryError(
                    f"Could not update document '{document_id}': {exc}"
                ) from exc

        return _row_to_record(row) if row is not None else None

    def delete(self, document_id: str) -> bool:
        """Delete one document row.

        Returns:
            True when a row was deleted, False when the ID was not found.
        """
        with self._lock, self._connect() as connection:
            try:
                cursor = connection.execute(
                    "DELETE FROM documents WHERE document_id = ?",
                    (document_id,),
                )
                connection.commit()
            except sqlite3.Error as exc:
                raise RegistryError(
                    f"Could not delete document '{document_id}': {exc}"
                ) from exc

        deleted = cursor.rowcount > 0
        if deleted:
            logger.info("Removed document '%s' from the registry.", document_id)
        return deleted

    def count(self) -> int:
        """Return the number of registered documents."""
        with self._lock, self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT COUNT(*) AS total FROM documents"
                ).fetchone()
            except sqlite3.Error as exc:
                raise RegistryError(f"Could not count documents: {exc}") from exc

        return int(row["total"]) if row is not None else 0

    # ------------------------------------------------------------------
    # Document access assignments
    # ------------------------------------------------------------------

    def list_access_for_document(self, document_id: str) -> list[DocumentAccessRecord]:
        """Return employee assignments for one document, oldest first."""
        if not isinstance(document_id, str) or not document_id.strip():
            return []
        with self._lock, self._connect() as connection:
            try:
                rows = connection.execute(
                    """
                    SELECT
                        a.id, a.document_id, a.user_id, a.assigned_by,
                        a.assigned_at,
                        COALESCE(u.email, '') AS email,
                        COALESCE(u.name, '') AS name
                    FROM document_access a
                    LEFT JOIN users u ON u.id = a.user_id
                    WHERE a.document_id = ?
                    ORDER BY a.assigned_at ASC, a.id ASC
                    """,
                    (document_id.strip(),),
                ).fetchall()
            except sqlite3.Error as exc:
                raise RegistryError(
                    f"Could not list document assignments: {exc}"
                ) from exc
        return [_row_to_access(row) for row in rows]

    def assign_access(
        self,
        document_id: str,
        user_id: str,
        assigned_by: str | None = None,
    ) -> DocumentAccessRecord:
        """Assign one document to one user and return the new record.

        Raises:
            ValueError: An ID is missing or not text.
            DuplicateAssignmentError: The pair already exists.
            RegistryError: A foreign key or database write failed.
        """
        if not isinstance(document_id, str) or not document_id.strip():
            raise ValueError("document_id must be a non-empty string.")
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id must be a non-empty string.")
        if assigned_by is not None and (
            not isinstance(assigned_by, str) or not assigned_by.strip()
        ):
            raise ValueError("assigned_by must be a user ID or None.")

        access_id = str(uuid.uuid4())
        now = _now()
        checked_document = document_id.strip()
        checked_user = user_id.strip()
        checked_admin = assigned_by.strip() if assigned_by is not None else None
        try:
            with self._lock, self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO document_access (
                        id, document_id, user_id, assigned_by, assigned_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        access_id,
                        checked_document,
                        checked_user,
                        checked_admin,
                        now,
                    ),
                )
                connection.commit()
                row = connection.execute(
                    """
                    SELECT
                        a.id, a.document_id, a.user_id, a.assigned_by,
                        a.assigned_at,
                        COALESCE(u.email, '') AS email,
                        COALESCE(u.name, '') AS name
                    FROM document_access a
                    LEFT JOIN users u ON u.id = a.user_id
                    WHERE a.id = ?
                    """,
                    (access_id,),
                ).fetchone()
        except sqlite3.IntegrityError as exc:
            message = str(exc).lower()
            if "unique" in message:
                raise DuplicateAssignmentError(
                    "This document is already assigned to this user."
                ) from exc
            raise RegistryError(
                "The document or user for this assignment does not exist."
            ) from exc
        except sqlite3.Error as exc:
            raise RegistryError(
                f"Could not assign document access: {exc}"
            ) from exc
        return _row_to_access(row)

    def remove_access(self, document_id: str, user_id: str) -> bool:
        """Remove one assignment. Returns True when a row was removed."""
        if not isinstance(document_id, str) or not document_id.strip():
            return False
        if not isinstance(user_id, str) or not user_id.strip():
            return False
        with self._lock, self._connect() as connection:
            try:
                cursor = connection.execute(
                    """
                    DELETE FROM document_access
                    WHERE document_id = ? AND user_id = ?
                    """,
                    (document_id.strip(), user_id.strip()),
                )
                connection.commit()
            except sqlite3.Error as exc:
                raise RegistryError(
                    f"Could not remove document access: {exc}"
                ) from exc
        return cursor.rowcount > 0

    def list_document_ids(self) -> list[str]:
        """Return the IDs of all currently registered documents."""
        with self._lock, self._connect() as connection:
            try:
                rows = connection.execute(
                    "SELECT document_id FROM documents ORDER BY document_id ASC"
                ).fetchall()
            except sqlite3.Error as exc:
                raise RegistryError(
                    f"Could not list document IDs: {exc}"
                ) from exc
        return [str(row["document_id"]) for row in rows]

    def list_assigned_document_ids(self, user_id: str) -> list[str]:
        """Return existing document IDs assigned to one user."""
        if not isinstance(user_id, str) or not user_id.strip():
            return []
        with self._lock, self._connect() as connection:
            try:
                rows = connection.execute(
                    """
                    SELECT a.document_id
                    FROM document_access a
                    INNER JOIN documents d
                        ON d.document_id = a.document_id
                    WHERE a.user_id = ?
                    ORDER BY a.document_id ASC
                    """,
                    (user_id.strip(),),
                ).fetchall()
            except sqlite3.Error as exc:
                raise RegistryError(
                    f"Could not list assigned document IDs: {exc}"
                ) from exc
        return [str(row["document_id"]) for row in rows]

    def list_accessible_documents(self, user_id: str) -> list[DocumentRecord]:
        """Return only documents assigned to one user, newest first."""
        if not isinstance(user_id, str) or not user_id.strip():
            return []
        with self._lock, self._connect() as connection:
            try:
                rows = connection.execute(
                    """
                    SELECT d.*
                    FROM documents d
                    INNER JOIN document_access a
                        ON a.document_id = d.document_id
                    WHERE a.user_id = ?
                    ORDER BY d.created_at DESC, d.rowid DESC
                    """,
                    (user_id.strip(),),
                ).fetchall()
            except sqlite3.Error as exc:
                raise RegistryError(
                    f"Could not list accessible documents: {exc}"
                ) from exc
        return [_row_to_record(row) for row in rows]

    def restore_access_records(
        self, records: Sequence[DocumentAccessRecord]
    ) -> None:
        """Put saved assignment rows back after a failed document delete."""
        if not records:
            return
        with self._lock, self._connect() as connection:
            try:
                connection.executemany(
                    """
                    INSERT OR IGNORE INTO document_access (
                        id, document_id, user_id, assigned_by, assigned_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            record.id,
                            record.document_id,
                            record.user_id,
                            record.assigned_by,
                            record.assigned_at,
                        )
                        for record in records
                    ],
                )
                connection.commit()
            except sqlite3.Error as exc:
                raise RegistryError(
                    f"Could not restore document assignments: {exc}"
                ) from exc

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _coerce(document: DocumentRecord | Mapping[str, object]) -> DocumentRecord:
        """Accept a record or a mapping and return a full record."""
        if isinstance(document, DocumentRecord):
            return document

        if not isinstance(document, Mapping):
            raise ValueError("document must be a DocumentRecord or a mapping.")

        document_id = document.get("document_id")
        filename = document.get("filename")
        status = document.get("status")
        if not isinstance(document_id, str) or not document_id.strip():
            raise ValueError("document_id must be a non-empty string.")
        if not isinstance(filename, str) or not filename.strip():
            raise ValueError("filename must be a non-empty string.")
        if not isinstance(status, str) or not status.strip():
            raise ValueError("status must be a non-empty string.")

        warnings = document.get("ocr_warnings") or []
        if not isinstance(warnings, Sequence) or isinstance(warnings, (str, bytes)):
            raise ValueError("ocr_warnings must be a list.")

        created_at = document.get("created_at")
        if not isinstance(created_at, str) or not created_at.strip():
            created_at = _now()

        sha256 = document.get("sha256") or ""
        if not isinstance(sha256, str):
            sha256 = ""

        ocr_status = document.get("ocr_status") or "not_required"
        if not isinstance(ocr_status, str) or not ocr_status.strip():
            ocr_status = "not_required"

        return DocumentRecord(
            document_id=document_id,
            filename=filename,
            total_pages=int(document.get("total_pages") or 0),
            total_chunks=int(document.get("total_chunks") or 0),
            status=status,
            ocr_warnings=[dict(item) for item in warnings],
            created_at=created_at,
            sha256=sha256,
            ocr_status=ocr_status,
        )

    @staticmethod
    def _add_missing_columns(connection: sqlite3.Connection) -> None:
        """Add new columns to a database from an older release.

        SQLite cannot add a column with ``IF NOT EXISTS``, so the current
        columns are read first. Existing rows get the column defaults.
        """
        existing = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(documents)")
        }
        for name, definition in _ADDED_COLUMNS:
            if name not in existing:
                connection.execute(
                    f"ALTER TABLE documents ADD COLUMN {name} {definition}"
                )
                logger.info("Added column '%s' to the document registry.", name)

    def find_by_checksum(self, sha256: str) -> DocumentRecord | None:
        """Return the document with this SHA-256 checksum, or None.

        An empty checksum never matches, because documents stored before the
        checksum column have no value.
        """
        if not isinstance(sha256, str) or not sha256.strip():
            return None

        with self._lock, self._connect() as connection:
            try:
                row = connection.execute(
                    "SELECT * FROM documents WHERE sha256 = ? LIMIT 1",
                    (sha256.strip(),),
                ).fetchone()
            except sqlite3.Error as exc:
                raise RegistryError(
                    f"Could not search documents by checksum: {exc}"
                ) from exc

        return _row_to_record(row) if row is not None else None

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open a connection, create the table once, and always close."""
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(str(self.db_path), timeout=10)
        except (OSError, sqlite3.Error) as exc:
            raise RegistryError(
                f"Could not open the document registry at '{self.db_path}': {exc}"
            ) from exc

        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            if not self._schema_ready:
                # document_access references users, so make sure the users
                # table exists even when the registry is used on its own.
                connection.execute(USERS_TABLE_SQL)
                connection.executescript(_SCHEMA)
                self._add_missing_columns(connection)
                connection.commit()
                self._schema_ready = True
            yield connection
        finally:
            connection.close()


# Default registry for the app. The file is created on first use.
document_registry = DocumentRegistry()
