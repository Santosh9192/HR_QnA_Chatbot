"""Tests for app.services.document_service.

PDFs are built in memory with PyMuPDF. A fake embedder and a fake vector store
keep the real Sentence Transformers model and the real database out of these
tests, except for the last test, which uses a temporary ChromaDB folder.
"""

import re

import pytest

pytest.importorskip("chromadb")
pytest.importorskip("pymupdf")

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - depends on the environment
    import fitz  # type: ignore[no-redef]

from app.config import settings  # noqa: E402
from app.services.document_service import (  # noqa: E402
    STATUS_COMPLETED,
    STATUS_NO_TEXT,
    DocumentService,
    EmbeddingFailureError,
    EmptyDocumentError,
    IngestionFailureError,
    InvalidDocumentIdError,
    InvalidEmbeddingOutputError,
    InvalidUploadError,
    PasswordProtectedDocumentError,
    StorageFailureError,
    UploadTooLargeError,
)
from app.services.pdf_processor import (  # noqa: E402
    InvalidPDFError,
    PageExtractionError,
    PasswordProtectedPDFError,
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
    """Make a 384-dimension unit vector."""
    vector = [0.0] * 384
    vector[position] = 1.0
    return vector


def fake_embed(chunks):
    """Stand-in for generate_chunk_embeddings: no model download."""
    return [
        {**chunk, "embedding": make_embedding(index % 384)}
        for index, chunk in enumerate(chunks)
    ]


class FakeVectorStore:
    """In-memory store that records calls and can fail on purpose."""

    def __init__(self, fail_on_add=False):
        self.chunks = []
        self.deleted = []
        self.fail_on_add = fail_on_add

    def add_chunks(self, chunks):
        if self.fail_on_add:
            raise RuntimeError("database is down")
        self.chunks.extend(chunks)
        return len(chunks)

    def delete_document_by_id(self, document_id):
        self.deleted.append(document_id)
        before = len(self.chunks)
        self.chunks = [c for c in self.chunks if c.get("document_id") != document_id]
        return before - len(self.chunks)


@pytest.fixture()
def documents_dir(tmp_path):
    return tmp_path / "documents"


@pytest.fixture()
def store():
    return FakeVectorStore()


def make_service(documents_dir, store, **kwargs):
    kwargs.setdefault("embedder", fake_embed)
    # Tests never need Tesseract. OCR tests inject their own reader.
    kwargs.setdefault("ocr", OCRService(enabled=False))
    return DocumentService(
        documents_dir=documents_dir, vector_store=store, **kwargs
    )


def saved_pdfs(documents_dir):
    return sorted(documents_dir.glob("*.pdf"))


def test_ingest_single_pdf(documents_dir, store):
    service = make_service(documents_dir, store)

    result = service.ingest_pdf(
        make_pdf_bytes(["Annual leave is 20 days.", "Sick leave needs a note."]),
        "handbook.pdf",
    )

    assert result["filename"] == "handbook.pdf"
    assert result["total_pages"] == 2
    assert result["extracted_pages"] == 2
    assert result["total_chunks"] == 2
    assert result["ocr_warnings"] == []
    assert result["status"] == STATUS_COMPLETED
    # A UUID, not the filename, identifies the stored file.
    assert result["document_id"] != "handbook.pdf"
    assert len(result["document_id"]) == 36

    saved = saved_pdfs(documents_dir)
    assert [path.name for path in saved] == [f"{result['document_id']}.pdf"]

    assert len(store.chunks) == 2
    assert all(chunk["document_id"] == result["document_id"] for chunk in store.chunks)
    assert all(chunk["filename"] == "handbook.pdf" for chunk in store.chunks)
    assert [chunk["page_number"] for chunk in store.chunks] == [1, 2]
    # Stored records carry their embeddings.
    assert all(len(chunk["embedding"]) == 384 for chunk in store.chunks)


def test_ingest_multiple_pdfs(documents_dir, store):
    service = make_service(documents_dir, store)

    first = service.ingest_pdf(make_pdf_bytes(["Leave policy."]), "leave.pdf")
    second = service.ingest_pdf(make_pdf_bytes(["Pay policy."]), "pay.pdf")

    assert first["document_id"] != second["document_id"]
    assert first["total_chunks"] == 1
    assert second["total_chunks"] == 1
    assert len(saved_pdfs(documents_dir)) == 2
    assert {chunk["filename"] for chunk in store.chunks} == {"leave.pdf", "pay.pdf"}


def test_two_pdfs_with_the_same_filename(documents_dir, store):
    service = make_service(documents_dir, store)
    data = make_pdf_bytes(["First copy of the handbook."])

    first = service.ingest_pdf(data, "handbook.pdf")
    second = service.ingest_pdf(data, "handbook.pdf")

    assert first["document_id"] != second["document_id"]
    assert first["filename"] == second["filename"] == "handbook.pdf"
    # Both files are kept, under different UUID names.
    assert len(saved_pdfs(documents_dir)) == 2
    assert {chunk["document_id"] for chunk in store.chunks} == {
        first["document_id"],
        second["document_id"],
    }


def test_chunk_ids_are_unique(documents_dir, store):
    service = make_service(documents_dir, store)
    data = make_pdf_bytes(["Repeated text on a page.", "More repeated text."])

    service.ingest_pdf(data, "same.pdf")
    service.ingest_pdf(data, "same.pdf")
    service.ingest_pdf(data, "other.pdf")

    chunk_ids = [chunk["chunk_id"] for chunk in store.chunks]
    assert len(chunk_ids) == len(set(chunk_ids))
    # Chunk IDs no longer start with the filename.
    assert all(not chunk_id.startswith("same.pdf") for chunk_id in chunk_ids)


def test_ocr_warning_for_page_without_text(documents_dir, store):
    service = make_service(documents_dir, store)

    result = service.ingest_pdf(
        make_pdf_bytes(["This page has text.", ""]), "scanned.pdf"
    )

    assert result["status"] == STATUS_COMPLETED
    assert result["total_pages"] == 2
    assert result["extracted_pages"] == 1
    assert len(result["ocr_warnings"]) == 1
    warning = result["ocr_warnings"][0]
    assert warning["page_number"] == 2
    assert "OCR" in warning["message"]
    assert result["total_chunks"] == 1


def test_empty_document_keeps_file_and_stores_nothing(documents_dir, store):
    service = make_service(documents_dir, store)

    result = service.ingest_pdf(make_pdf_bytes(["", ""]), "scan_only.pdf")

    assert result["status"] == STATUS_NO_TEXT
    assert result["total_pages"] == 2
    assert result["extracted_pages"] == 0
    assert result["total_chunks"] == 0
    assert [warning["page_number"] for warning in result["ocr_warnings"]] == [1, 2]
    assert store.chunks == []
    assert len(saved_pdfs(documents_dir)) == 1


def test_empty_upload_is_rejected(documents_dir, store):
    service = make_service(documents_dir, store)

    with pytest.raises(EmptyDocumentError):
        service.ingest_pdf(b"", "empty.pdf")

    assert saved_pdfs(documents_dir) == []


def test_invalid_pdf_is_rejected_and_removed(documents_dir, store):
    service = make_service(documents_dir, store)

    with pytest.raises(InvalidUploadError):
        service.ingest_pdf(b"this is not a PDF", "broken.pdf")

    assert saved_pdfs(documents_dir) == []
    assert store.chunks == []


def test_non_pdf_filename_is_rejected(documents_dir, store):
    service = make_service(documents_dir, store)

    with pytest.raises(InvalidUploadError):
        service.ingest_pdf(make_pdf_bytes(["Text."]), "notes.txt")


def test_password_protected_pdf_error_is_mapped(documents_dir, store):
    def protected_extractor(_path):
        raise PasswordProtectedPDFError("needs a password")

    service = make_service(documents_dir, store, extractor=protected_extractor)

    with pytest.raises(PasswordProtectedDocumentError):
        service.ingest_pdf(make_pdf_bytes(["Text."]), "locked.pdf")

    assert saved_pdfs(documents_dir) == []


def test_extraction_failure_removes_file(documents_dir, store):
    def failing_extractor(_path):
        raise PageExtractionError("page 1 failed")

    service = make_service(documents_dir, store, extractor=failing_extractor)

    with pytest.raises(InvalidUploadError):
        service.ingest_pdf(make_pdf_bytes(["Text."]), "broken.pdf")

    assert saved_pdfs(documents_dir) == []
    assert store.chunks == []


def test_embedding_failure_removes_file(documents_dir, store):
    def failing_embedder(_chunks):
        raise RuntimeError("model unavailable")

    service = make_service(documents_dir, store, embedder=failing_embedder)

    with pytest.raises(EmbeddingFailureError):
        service.ingest_pdf(make_pdf_bytes(["Text."]), "handbook.pdf")

    assert saved_pdfs(documents_dir) == []
    assert store.chunks == []


def test_storage_failure_removes_partial_records(documents_dir, store):
    failing_store = FakeVectorStore(fail_on_add=True)
    service = make_service(documents_dir, failing_store)

    with pytest.raises(StorageFailureError):
        service.ingest_pdf(make_pdf_bytes(["Text."]), "handbook.pdf")

    assert saved_pdfs(documents_dir) == []
    # The service asks the store to remove a half-written document.
    assert len(failing_store.deleted) == 1


def test_delete_one_document_keeps_same_filename_document(tmp_path):
    real_store = VectorStore(
        persist_dir=tmp_path / "chroma", collection_name="test_document_delete"
    )
    service = DocumentService(
        documents_dir=tmp_path / "documents",
        vector_store=real_store,
        embedder=fake_embed,
    )
    data = make_pdf_bytes(["Leave policy, first copy.", "Second page."])

    first = service.ingest_pdf(data, "handbook.pdf")
    second = service.ingest_pdf(data, "handbook.pdf")
    assert real_store.get_collection_count() == 4

    deleted = real_store.delete_document_by_id(first["document_id"])

    assert deleted == 2
    assert real_store.get_collection_count() == 2
    results = real_store.search_chunks(make_embedding(0), top_k=10)
    assert {result["filename"] for result in results} == {"handbook.pdf"}
    assert all(
        result["chunk_id"].startswith(second["document_id"]) for result in results
    )


# ---------------------------------------------------------------------------
# Cleanup when chunking, tagging or another step fails
# ---------------------------------------------------------------------------


def test_chunker_failure_removes_file(documents_dir, store):
    def failing_chunker(*_args, **_kwargs):
        raise RuntimeError("chunker exploded")

    service = make_service(documents_dir, store, chunker=failing_chunker)

    with pytest.raises(IngestionFailureError):
        service.ingest_pdf(make_pdf_bytes(["Text."]), "handbook.pdf")

    assert saved_pdfs(documents_dir) == []
    assert store.chunks == []


def test_bad_chunk_record_removes_file(documents_dir, store):
    def bad_chunker(*_args, **_kwargs):
        return [object()]  # Not a mapping: _tag_chunk cannot read it.

    service = make_service(documents_dir, store, chunker=bad_chunker)

    with pytest.raises(IngestionFailureError):
        service.ingest_pdf(make_pdf_bytes(["Text."]), "handbook.pdf")

    assert saved_pdfs(documents_dir) == []
    assert store.chunks == []


def test_unexpected_error_in_ingestion_removes_file(documents_dir):
    class BrokenStore(FakeVectorStore):
        def add_chunks(self, chunks):
            # Fail with an error type the service does not map.
            raise KeyError("unexpected")

    service = make_service(documents_dir, BrokenStore())

    with pytest.raises(StorageFailureError):
        service.ingest_pdf(make_pdf_bytes(["Text."]), "handbook.pdf")

    assert saved_pdfs(documents_dir) == []


# ---------------------------------------------------------------------------
# Embedder output validation
# ---------------------------------------------------------------------------


def embedder_returning(build_output):
    """Wrap a function that builds the embedder output from the input."""

    def embed(chunks):
        return build_output(list(chunks))

    return embed


def test_embedder_wrong_record_count_removes_file(documents_dir, store):
    service = make_service(
        documents_dir, store, embedder=embedder_returning(lambda chunks: chunks[:1])
    )
    data = make_pdf_bytes(["Page one text.", "Page two text."])

    with pytest.raises(InvalidEmbeddingOutputError):
        service.ingest_pdf(data, "handbook.pdf")

    assert saved_pdfs(documents_dir) == []
    assert store.chunks == []


def test_embedder_non_sequence_output_removes_file(documents_dir, store):
    service = make_service(
        documents_dir, store, embedder=embedder_returning(lambda _chunks: "nope")
    )

    with pytest.raises(InvalidEmbeddingOutputError):
        service.ingest_pdf(make_pdf_bytes(["Text."]), "handbook.pdf")

    assert saved_pdfs(documents_dir) == []


def test_embedder_non_mapping_record_removes_file(documents_dir, store):
    service = make_service(
        documents_dir, store, embedder=embedder_returning(lambda _chunks: [1])
    )

    with pytest.raises(InvalidEmbeddingOutputError):
        service.ingest_pdf(make_pdf_bytes(["Text."]), "handbook.pdf")

    assert saved_pdfs(documents_dir) == []


def test_embedder_dropped_metadata_removes_file(documents_dir, store):
    def drop_document_id(chunks):
        record = {**chunks[0], "embedding": make_embedding(0)}
        del record["document_id"]
        return [record]

    service = make_service(
        documents_dir, store, embedder=drop_document_id
    )

    with pytest.raises(InvalidEmbeddingOutputError):
        service.ingest_pdf(make_pdf_bytes(["Text."]), "handbook.pdf")

    assert saved_pdfs(documents_dir) == []


def test_embedder_changed_metadata_removes_file(documents_dir, store):
    def change_filename(chunks):
        return [{**chunks[0], "filename": "other.pdf", "embedding": make_embedding(0)}]

    service = make_service(documents_dir, store, embedder=change_filename)

    with pytest.raises(InvalidEmbeddingOutputError):
        service.ingest_pdf(make_pdf_bytes(["Text."]), "handbook.pdf")

    assert saved_pdfs(documents_dir) == []


@pytest.mark.parametrize(
    "bad_embedding",
    [
        None,
        "text",
        [0.0] * 10,
        ["a"] * 384,
        [True] * 384,
        [float("nan")] * 384,
        [float("inf")] * 384,
    ],
    ids=["missing", "string", "short", "text-values", "bools", "nan", "inf"],
)
def test_embedder_invalid_vector_removes_file(documents_dir, store, bad_embedding):
    def bad_vector(chunks):
        return [{**chunks[0], "embedding": bad_embedding}]

    service = make_service(documents_dir, store, embedder=bad_vector)

    with pytest.raises(InvalidEmbeddingOutputError):
        service.ingest_pdf(make_pdf_bytes(["Text."]), "handbook.pdf")

    assert saved_pdfs(documents_dir) == []
    assert store.chunks == []


def test_valid_embedder_output_keeps_metadata(documents_dir, store):
    service = make_service(documents_dir, store)

    result = service.ingest_pdf(make_pdf_bytes(["Text."]), "handbook.pdf")

    stored = store.chunks[0]
    assert stored["chunk_id"].startswith(result["document_id"])
    assert stored["document_id"] == result["document_id"]
    assert stored["filename"] == "handbook.pdf"
    assert stored["page_number"] == 1
    assert len(stored["embedding"]) == 384


# ---------------------------------------------------------------------------
# Maximum upload size
# ---------------------------------------------------------------------------


def test_upload_too_large_is_rejected(documents_dir, store):
    service = make_service(documents_dir, store, max_upload_size_bytes=100)
    data = make_pdf_bytes(["Text."])
    assert len(data) > 100

    with pytest.raises(UploadTooLargeError):
        service.ingest_pdf(data, "big.pdf")

    assert saved_pdfs(documents_dir) == []


def test_upload_at_the_limit_is_accepted(documents_dir, store):
    data = make_pdf_bytes(["Text."])
    service = make_service(
        documents_dir, store, max_upload_size_bytes=len(data)
    )

    result = service.ingest_pdf(data, "handbook.pdf")

    assert result["status"] == STATUS_COMPLETED


def test_default_max_upload_size_comes_from_settings(documents_dir, store):
    service = make_service(documents_dir, store)

    assert service.max_upload_size_bytes == settings.max_upload_size_bytes
    assert service.max_upload_size_bytes == settings.max_upload_size_mb * 1024 * 1024


def test_invalid_max_upload_size_is_rejected(documents_dir, store):
    with pytest.raises(ValueError):
        make_service(documents_dir, store, max_upload_size_bytes=0)


# ---------------------------------------------------------------------------
# Deletion always uses the document ID
# ---------------------------------------------------------------------------


def test_delete_document_uses_document_id(tmp_path):
    real_store = VectorStore(
        persist_dir=tmp_path / "chroma", collection_name="test_service_delete"
    )
    documents_dir = tmp_path / "documents"
    service = DocumentService(
        documents_dir=documents_dir,
        vector_store=real_store,
        embedder=fake_embed,
    )
    data = make_pdf_bytes(["Leave policy.", "Second page."])

    first = service.ingest_pdf(data, "handbook.pdf")
    second = service.ingest_pdf(data, "handbook.pdf")

    deleted = service.delete_document(first["document_id"])

    assert deleted == 2
    assert real_store.get_collection_count() == 2
    results = real_store.search_chunks(make_embedding(0), top_k=10)
    assert all(
        result["document_id"] == second["document_id"] for result in results
    )
    assert saved_pdfs(documents_dir) == [
        documents_dir / f"{second['document_id']}.pdf"
    ]


def test_delete_document_rejects_filename(documents_dir, store):
    service = make_service(documents_dir, store)

    with pytest.raises(InvalidDocumentIdError):
        service.delete_document("handbook.pdf")

    with pytest.raises(InvalidDocumentIdError):
        service.delete_document("../../etc/passwd")


def test_delete_missing_document_returns_zero(documents_dir, store):
    service = make_service(documents_dir, store)

    assert service.delete_document("00000000-0000-4000-8000-000000000000") == 0


def test_extraction_error_hides_the_internal_file_name(documents_dir, store):
    """The client must see its own filename, not documents/<uuid>.pdf."""

    def failing_extractor(path):
        name = path.replace("\\", "/").rsplit("/", 1)[-1]
        raise InvalidPDFError(f"Could not open '{name}' as a PDF.")

    service = make_service(documents_dir, store, extractor=failing_extractor)

    with pytest.raises(InvalidUploadError) as info:
        service.ingest_pdf(make_pdf_bytes(["Text."]), "broken.pdf")

    message = str(info.value)
    assert "broken.pdf" in message
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", message)
    assert saved_pdfs(documents_dir) == []


