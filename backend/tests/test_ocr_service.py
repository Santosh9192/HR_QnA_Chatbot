"""Tests for app.services.ocr_service.

No test needs Tesseract: the image reader is injected, or OCR is unavailable.
"""

import shutil

import pymupdf
import pytest

from app.services.ocr_service import (
    OCR_EMPTY_WARNING,
    OCR_FAILED_WARNING,
    OCR_TIMEOUT_WARNING,
    OCRProcessingError,
    OCRService,
    OCRUnavailableError,
    find_tesseract,
)


def make_pdf(path, texts):
    """Create a PDF. An empty string makes a page with no text layer."""
    document = pymupdf.open()
    try:
        for text in texts:
            page = document.new_page()
            if text:
                page.insert_text((72, 72), text)
        document.save(path)
    finally:
        document.close()
    return path


class FakeReader:
    """Return canned text, and record how often it was called."""

    def __init__(self, texts):
        self.texts = list(texts)
        self.calls = 0

    def __call__(self, png):
        assert png[:4] == b"\x89PNG", "OCR must receive a PNG image"
        index = min(self.calls, len(self.texts) - 1)
        self.calls += 1
        value = self.texts[index]
        if isinstance(value, Exception):
            raise value
        return value


def test_disabled_ocr_is_not_available():
    service = OCRService(enabled=False)

    available, reason = service.availability()

    assert available is False
    assert "turned off" in reason


def test_injected_reader_is_available_without_tesseract():
    available, reason = OCRService(ocr_image=lambda png: "text").availability()

    assert available is True
    assert "custom OCR reader" in reason


def test_missing_tesseract_reports_unavailable(tmp_path):
    service = OCRService(tesseract_cmd=str(tmp_path / "missing" / "tesseract.exe"))

    available, reason = service.availability()

    assert available is False
    assert "OCR is unavailable" in reason


def test_find_tesseract_uses_a_configured_file(tmp_path):
    executable = tmp_path / "tesseract.exe"
    executable.write_text("stub", encoding="utf-8")

    assert find_tesseract(str(executable)) == str(executable)


def test_find_tesseract_uses_path(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/tesseract" if name == "tesseract" else None)

    assert find_tesseract("") == "/usr/bin/tesseract"


def test_find_tesseract_returns_none_when_missing(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr("sys.platform", "linux")

    assert find_tesseract("") is None


def test_ocr_pages_keeps_page_order_and_numbers(tmp_path):
    pdf = make_pdf(tmp_path / "scan.pdf", ["", "", ""])
    reader = FakeReader(["Text from page 1", "Text from page 3"])
    service = OCRService(ocr_image=reader)

    results = service.ocr_pages(pdf, [0, 2])

    assert [result["page_index"] for result in results] == [0, 2]
    assert [result["text"] for result in results] == [
        "Text from page 1",
        "Text from page 3",
    ]
    assert all(result["error"] is None for result in results)


def test_ocr_page_failure_is_reported_not_raised(tmp_path):
    pdf = make_pdf(tmp_path / "scan.pdf", [""])

    results = OCRService(ocr_image=FakeReader([RuntimeError("boom")])).ocr_pages(pdf, [0])

    assert results[0]["text"] == ""
    assert results[0]["error"] == OCR_FAILED_WARNING


def test_ocr_timeout_is_reported(tmp_path):
    pdf = make_pdf(tmp_path / "scan.pdf", [""])

    results = OCRService(ocr_image=FakeReader([TimeoutError()])).ocr_pages(pdf, [0])

    assert results[0]["error"] == OCR_TIMEOUT_WARNING


def test_ocr_empty_result_is_reported(tmp_path):
    pdf = make_pdf(tmp_path / "scan.pdf", [""])

    results = OCRService(ocr_image=FakeReader(["   "])).ocr_pages(pdf, [0])

    assert results[0]["text"] == ""
    assert results[0]["error"] == OCR_EMPTY_WARNING


def test_ocr_out_of_range_page_is_reported(tmp_path):
    pdf = make_pdf(tmp_path / "scan.pdf", [""])

    results = OCRService(ocr_image=FakeReader(["text"])).ocr_pages(pdf, [5])

    assert results[0]["error"] == OCR_FAILED_WARNING


def test_ocr_page_limit_is_enforced(tmp_path):
    pdf = make_pdf(tmp_path / "scan.pdf", ["", "", ""])
    service = OCRService(ocr_image=FakeReader(["text"]), max_pages=2)

    with pytest.raises(OCRProcessingError):
        service.ocr_pages(pdf, [0, 1, 2])


def test_ocr_pages_raises_when_unavailable(tmp_path):
    pdf = make_pdf(tmp_path / "scan.pdf", [""])
    service = OCRService(enabled=False)

    with pytest.raises(OCRUnavailableError):
        service.ocr_pages(pdf, [0])


def test_no_reader_call_for_an_empty_request(tmp_path):
    pdf = make_pdf(tmp_path / "scan.pdf", [""])
    reader = FakeReader(["text"])

    assert OCRService(ocr_image=reader).ocr_pages(pdf, []) == []
    assert reader.calls == 0
