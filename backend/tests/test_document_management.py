"""Tests for document management: checksums, migration and citation dedupe."""

import hashlib
import sqlite3

from app.services.document_registry import DocumentRegistry
from app.services.rag_service import build_sources


def make_record(**overrides):
    values = {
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
    values.update(overrides)
    return values


def test_checksum_and_ocr_status_are_stored_and_listed(tmp_path):
    registry = DocumentRegistry(tmp_path / "registry.db")
    registry.add(make_record())

    stored = registry.get("11111111-1111-4111-8111-111111111111")

    assert stored.sha256 == "a" * 64
    assert stored.ocr_status == "completed"
    assert registry.list_documents()[0].to_dict()["ocr_status"] == "completed"


def test_find_by_checksum(tmp_path):
    registry = DocumentRegistry(tmp_path / "registry.db")
    registry.add(make_record())
    registry.add(
        make_record(
            document_id="22222222-2222-4222-8222-222222222222",
            filename="other.pdf",
            sha256="b" * 64,
        )
    )

    found = registry.find_by_checksum("b" * 64)

    assert found is not None
    assert found.filename == "other.pdf"
    assert registry.find_by_checksum("c" * 64) is None
    assert registry.find_by_checksum("") is None


def test_old_registry_gets_new_columns_without_losing_rows(tmp_path):
    db_path = tmp_path / "old.db"
    connection = sqlite3.connect(db_path)
    connection.executescript(
        """
        CREATE TABLE documents (
            document_id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            total_pages INTEGER NOT NULL DEFAULT 0,
            total_chunks INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            ocr_warnings TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        );
        INSERT INTO documents VALUES (
            '33333333-3333-4333-8333-333333333333', 'old.pdf', 2, 3,
            'completed', '[]', '2026-01-01T10:00:00+00:00'
        );
        """
    )
    connection.commit()
    connection.close()

    registry = DocumentRegistry(db_path)
    old = registry.get("33333333-3333-4333-8333-333333333333")

    assert old is not None
    assert old.filename == "old.pdf"
    assert old.sha256 == ""
    assert old.ocr_status == "not_required"
    assert registry.find_by_checksum("") is None

    registry.update(
        "33333333-3333-4333-8333-333333333333",
        sha256=hashlib.sha256(b"x").hexdigest(),
        ocr_status="completed",
    )
    assert registry.get("33333333-3333-4333-8333-333333333333").ocr_status == "completed"


def test_sources_dedupe_by_document_and_page():
    passages = [
        {"document_id": "doc-1", "filename": "a.pdf", "page_number": 2, "text": "x"},
        {"document_id": "doc-1", "filename": "a.pdf", "page_number": 2, "text": "y"},
    ]

    assert len(build_sources(passages)) == 1


def test_sources_keep_same_filename_from_different_documents():
    passages = [
        {"document_id": "doc-1", "filename": "same.pdf", "page_number": 2, "text": "x"},
        {"document_id": "doc-2", "filename": "same.pdf", "page_number": 2, "text": "y"},
    ]

    sources = build_sources(passages)

    assert [source["document_id"] for source in sources] == ["doc-1", "doc-2"]
