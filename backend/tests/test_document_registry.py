"""Tests for app.services.document_registry."""

import sqlite3

import pytest

from app.services.document_registry import (
    DocumentRecord,
    DocumentRegistry,
    RegistryError,
)


@pytest.fixture()
def registry(tmp_path):
    return DocumentRegistry(tmp_path / "registry.db")


def make_record(**overrides):
    values = {
        "document_id": "11111111-1111-4111-8111-111111111111",
        "filename": "handbook.pdf",
        "total_pages": 3,
        "total_chunks": 5,
        "status": "completed",
        "ocr_warnings": [],
        "created_at": "2026-01-01T10:00:00+00:00",
    }
    values.update(overrides)
    return DocumentRecord(**values)


def test_add_and_get(registry):
    record = make_record()

    registered = registry.add(record)

    assert registered == record
    assert registry.get(record.document_id) == record
    assert registry.count() == 1


def test_database_file_is_created_on_first_use(tmp_path):
    db_path = tmp_path / "lazy.db"
    registry = DocumentRegistry(db_path)
    assert not db_path.exists()

    registry.count()

    assert db_path.exists()


def test_add_replaces_the_same_document_id(registry):
    registry.add(make_record(total_chunks=5, status="completed"))
    registry.add(make_record(total_chunks=2, status="no_text"))

    stored = registry.get(make_record().document_id)

    assert stored.total_chunks == 2
    assert stored.status == "no_text"
    assert registry.count() == 1


def test_add_mapping_fills_created_at(registry):
    record = registry.add(
        {
            "document_id": "22222222-2222-4222-8222-222222222222",
            "filename": "leave.pdf",
            "total_pages": 1,
            "total_chunks": 1,
            "status": "completed",
            "ocr_warnings": [{"page_number": 1, "message": "Scan"}],
        }
    )

    assert record.created_at
    assert record.ocr_warnings == [{"page_number": 1, "message": "Scan"}]
    assert registry.get(record.document_id) == record


def test_invalid_mapping_is_rejected(registry):
    with pytest.raises(ValueError):
        registry.add({"filename": "handbook.pdf", "status": "completed"})


def test_list_documents_is_newest_first(registry):
    old = make_record(
        document_id="33333333-3333-4333-8333-333333333333",
        created_at="2026-01-01T09:00:00+00:00",
    )
    new = make_record(
        document_id="44444444-4444-4444-8444-444444444444",
        created_at="2026-01-02T09:00:00+00:00",
    )
    registry.add(old)
    registry.add(new)

    assert [record.document_id for record in registry.list_documents()] == [
        new.document_id,
        old.document_id,
    ]


def test_update_fields(registry):
    registry.add(make_record())

    updated = registry.update(
        make_record().document_id, status="failed", total_chunks=0
    )

    assert updated is not None
    assert updated.status == "failed"
    assert updated.total_chunks == 0
    assert updated.filename == "handbook.pdf"


def test_update_ocr_warnings(registry):
    registry.add(make_record())

    registry.update(
        make_record().document_id,
        ocr_warnings=[{"page_number": 2, "message": "OCR needed"}],
    )

    stored = registry.get(make_record().document_id)
    assert stored.ocr_warnings == [{"page_number": 2, "message": "OCR needed"}]


def test_update_unknown_field_is_rejected(registry):
    registry.add(make_record())

    with pytest.raises(ValueError):
        registry.update(make_record().document_id, password="secret")


def test_update_missing_document_returns_none(registry):
    assert registry.update("not-there", status="failed") is None


def test_delete(registry):
    registry.add(make_record())

    assert registry.delete(make_record().document_id) is True
    assert registry.delete(make_record().document_id) is False
    assert registry.get(make_record().document_id) is None
    assert registry.count() == 0


def test_data_survives_a_new_registry_instance(tmp_path):
    db_path = tmp_path / "registry.db"
    first = DocumentRegistry(db_path)
    first.add(make_record())

    second = DocumentRegistry(db_path)

    assert second.get(make_record().document_id) == make_record()


def test_unreadable_warnings_json_gives_empty_list(registry):
    registry.add(make_record())
    with sqlite3.connect(registry.db_path) as connection:
        connection.execute(
            "UPDATE documents SET ocr_warnings = ? WHERE document_id = ?",
            ("not json", make_record().document_id),
        )
        connection.commit()

    stored = registry.get(make_record().document_id)

    assert stored.ocr_warnings == []


def test_registry_error_on_bad_database_path(tmp_path):
    folder = tmp_path / "blocked"
    folder.mkdir()
    registry = DocumentRegistry(folder)  # A folder cannot be a database file.

    with pytest.raises(RegistryError):
        registry.count()
