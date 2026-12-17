"""OCR integration tests for DocumentService.

The OCR reader is a fake, so Tesseract is not needed on any machine.
"""

import hashlib

import pymupdf
import pytest

from app.services.document_service import (
    STATUS_COMPLETED,
    STATUS_NO_TEXT,
    DocumentService,
    InvalidUploadError,
)
from app.services.ocr_service import (
    OCR_LIMIT_WARNING,
    OCR_STATUS_COMPLETED,
    OCR_STATUS_NO_TEXT,
    OCR_STATUS_FAILED,
    OCR_STATUS_NOT_REQUIRED,
    OCR_STATUS_PARTIAL,
    OCR_STATUS_UNAVAILABLE,
    OCRService,
)
from app.services.vector_store import VectorStore


def make_embedding(position=0):
    vector = [0.0] * 384
    vector[position] = 1.0
    return vector


def fake_embed(chunks):
    return [
        {**chunk, "embedding": make_embedding(index % 384)}
        for index, chunk in enumerate(chunks)
    ]


class FakeStore:
    """In-memory store with upsert-by-chunk-id behavior."""

    def __init__(self):
        self.chunks = {}

    def add_chunks(self, chunks):
        for chunk in chunks:
            self.chunks[chunk["chunk_id"]] = chunk
        return len(chunks)

    def delete_document_by_id(self, document_id):
        before = len(self.chunks)
        self.chunks = {
            key: value
            for key, value in self.chunks.items()
            if value.get("document_id") != document_id
        }
        return before - len(self.chunks)


def make_pdf_bytes(pages):
    """Build a PDF. An empty string makes a page with no text layer."""
    document = pymupdf.open()
    try:
        for text in pages:
            page = document.new_page()
            if text:
                page.insert_text((72, 72), text)
        return document.tobytes()
    finally:
        document.close()


class FakeReader:
    def __init__(self, texts):
        self.texts = list(texts)
        self.calls = 0

    def __call__(self, png):
        index = min(self.calls, len(self.texts) - 1)
        self.calls += 1
        value = self.texts[index]
        if isinstance(value, Exception):
            raise value
        return value


@pytest.fixture()
def documents_dir(tmp_path):
    return tmp_path / "documents"


def make_service(documents_dir, ocr, store=None, **kwargs):
    return DocumentService(
        documents_dir=documents_dir,
        vector_store=store or FakeStore(),
        embedder=fake_embed,
        ocr=ocr,
        **kwargs,
    )


def test_normal_text_pdf_does_not_use_ocr(documents_dir):
    reader = FakeReader([AssertionError("OCR must not run")])
    service = make_service(documents_dir, OCRService(ocr_image=reader))

    result = service.ingest_pdf(make_pdf_bytes(["Leave is 20 days."]), "leave.pdf")

    assert result["status"] == STATUS_COMPLETED
    assert result["ocr_status"] == OCR_STATUS_NOT_REQUIRED
    assert result["ocr_pages"] == 0
    assert result["ocr_warnings"] == []
    assert reader.calls == 0


def test_mixed_pdf_ocr_reads_only_the_scanned_page(documents_dir):
    reader = FakeReader(["Scanned page two text: sick leave is 10 days."])
    service = make_service(documents_dir, OCRService(ocr_image=reader))

    result = service.ingest_pdf(
        make_pdf_bytes(["Page one has a text layer.", ""]), "mixed.pdf"
    )

    assert result["status"] == STATUS_COMPLETED
    assert result["ocr_status"] == OCR_STATUS_COMPLETED
    assert result["ocr_pages"] == 1
    assert reader.calls == 1
    assert result["total_pages"] == 2
    assert result["extracted_pages"] == 2
    assert result["ocr_warnings"] == []


def test_scanned_pdf_with_ocr_is_chunked_with_correct_pages(documents_dir):
    store = FakeStore()
    service = make_service(
        documents_dir,
        OCRService(ocr_image=FakeReader(["Scan page one", "Scan page two"])),
        store=store,
    )

    result = service.ingest_pdf(make_pdf_bytes(["", ""]), "scan.pdf")

    assert result["status"] == STATUS_COMPLETED
    assert result["ocr_status"] == OCR_STATUS_COMPLETED
    assert result["ocr_pages"] == 2
    assert result["total_chunks"] == 2
    chunks = sorted(store.chunks.values(), key=lambda chunk: chunk["page_number"])
    assert [(chunk["page_number"], chunk["text"]) for chunk in chunks] == [
        (1, "Scan page one"),
        (2, "Scan page two"),
    ]


def test_scanned_pdf_with_ocr_disabled_keeps_existing_behavior(documents_dir):
    store = FakeStore()
    service = make_service(documents_dir, OCRService(enabled=False), store=store)

    result = service.ingest_pdf(make_pdf_bytes(["", ""]), "scan.pdf")

    assert result["status"] == STATUS_NO_TEXT
    assert result["ocr_status"] == OCR_STATUS_UNAVAILABLE
    assert result["ocr_pages"] == 0
    assert result["total_chunks"] == 0
    assert [warning["page_number"] for warning in result["ocr_warnings"]] == [1, 2]
    assert all("OCR" in warning["message"] for warning in result["ocr_warnings"])
    assert store.chunks == {}
    assert len(list(documents_dir.glob("*.pdf"))) == 1


def test_missing_tesseract_reports_unavailable_without_crash(documents_dir, tmp_path):
    service = make_service(
        documents_dir,
        OCRService(tesseract_cmd=str(tmp_path / "no" / "tesseract.exe")),
    )

    result = service.ingest_pdf(make_pdf_bytes([""]), "scan.pdf")

    assert result["status"] == STATUS_NO_TEXT
    assert result["ocr_status"] == OCR_STATUS_UNAVAILABLE
    assert result["ocr_warnings"][0]["page_number"] == 1


def test_ocr_failure_is_reported_safely(documents_dir):
    service = make_service(
        documents_dir, OCRService(ocr_image=FakeReader([RuntimeError("boom")]))
    )

    result = service.ingest_pdf(make_pdf_bytes([""]), "scan.pdf")

    assert result["status"] == STATUS_NO_TEXT
    assert result["ocr_status"] == OCR_STATUS_NO_TEXT
    assert "OCR" in result["ocr_warnings"][0]["message"]
    assert "boom" not in result["ocr_warnings"][0]["message"]


def test_partial_ocr_keeps_the_pages_it_could_read(documents_dir):
    store = FakeStore()
    service = make_service(
        documents_dir,
        OCRService(ocr_image=FakeReader(["Readable page", "   "])),
        store=store,
    )

    result = service.ingest_pdf(make_pdf_bytes(["", ""]), "scan.pdf")

    assert result["ocr_status"] == OCR_STATUS_PARTIAL
    assert result["ocr_pages"] == 1
    assert result["total_chunks"] == 1
    assert [chunk["page_number"] for chunk in store.chunks.values()] == [1]
    assert result["ocr_warnings"][0]["page_number"] == 2


def test_ocr_page_limit_warns_and_continues(documents_dir):
    store = FakeStore()
    service = make_service(
        documents_dir,
        OCRService(ocr_image=FakeReader(["Text"]), max_pages=1),
        store=store,
    )

    result = service.ingest_pdf(make_pdf_bytes(["", ""]), "scan.pdf")

    assert result["ocr_status"] == OCR_STATUS_PARTIAL
    assert result["ocr_pages"] == 1
    assert result["ocr_warnings"] == [
        {"page_number": 2, "message": OCR_LIMIT_WARNING}
    ]


def test_sha256_checksum_is_returned(documents_dir):
    data = make_pdf_bytes(["Checksum test page."])
    service = make_service(documents_dir, OCRService(enabled=False))

    result = service.ingest_pdf(data, "checksum.pdf")

    assert result["sha256"] == hashlib.sha256(data).hexdigest()


def test_page_limit_rejects_the_document(documents_dir):
    store = FakeStore()
    service = make_service(
        documents_dir, OCRService(enabled=False), store=store, max_pdf_pages=2
    )

    with pytest.raises(InvalidUploadError):
        service.ingest_pdf(make_pdf_bytes(["One.", "Two.", "Three."]), "long.pdf")

    assert store.chunks == {}
    assert list(documents_dir.glob("*.pdf")) == []


def test_reindex_does_not_create_duplicate_chunks(documents_dir, tmp_path):
    pytest.importorskip("chromadb")
    store = VectorStore(persist_dir=tmp_path / "chroma", collection_name="ocr_reindex")
    service = make_service(documents_dir, OCRService(enabled=False), store=store)

    first = service.ingest_pdf(make_pdf_bytes(["Text."]), "doc.pdf")
    service.ingest_pdf(
        make_pdf_bytes(["Text."]),
        "doc.pdf",
        document_id=first["document_id"],
        replace_existing=True,
    )

    assert store.collection.count() == 1


def test_ocr_citation_uses_the_real_page_number(documents_dir):
    from app.services.rag_service import build_sources

    store = FakeStore()
    service = make_service(
        documents_dir,
        OCRService(ocr_image=FakeReader(["Scan page one", "Sick leave is 10 days."])),
        store=store,
    )
    result = service.ingest_pdf(make_pdf_bytes(["", ""]), "scan.pdf")

    passages = [
        {
            "document_id": result["document_id"],
            "filename": "scan.pdf",
            "page_number": chunk["page_number"],
            "text": chunk["text"],
        }
        for chunk in store.chunks.values()
    ]
    sources = build_sources(passages)

    assert sorted(source["page"] for source in sources) == [1, 2]
