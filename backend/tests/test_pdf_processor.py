"""Tests for app.services.pdf_processor.

PDF files are created in pytest's tmp_path with PyMuPDF. No test reads a
file outside tmp_path.
"""

import pymupdf
import pytest

from app.services.pdf_processor import (
    OCR_WARNING,
    EmptyPDFError,
    InvalidPDFError,
    PasswordProtectedPDFError,
    extract_text_from_pdf,
)


def make_pdf(path, pages, **save_kwargs):
    """Create a PDF at ``path``. Each item in ``pages`` is a list of text lines.

    An empty list makes a blank page.
    """
    document = pymupdf.open()

    for lines in pages:
        page = document.new_page()
        y = 72
        for line in lines:
            page.insert_text((72, y), line)
            y += 20

    document.save(path, **save_kwargs)
    document.close()
    return path


def make_zero_page_pdf(path):
    """Write a valid PDF with an empty page tree (zero pages).

    PyMuPDF cannot save a document with zero pages, so the file is built
    from raw PDF objects.
    """
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [] /Count 0 >>",
    ]

    content = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(content))
        content += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"

    xref_position = len(content)
    content += f"xref\n0 {len(objects) + 1}\n".encode()
    content += b"0000000000 65535 f \n"
    for offset in offsets:
        content += f"{offset:010d} 00000 n \n".encode()
    content += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_position}\n%%EOF\n"
    ).encode()

    path.write_bytes(bytes(content))
    return path


def test_valid_pdf_with_text_on_two_pages(tmp_path):
    pdf_path = make_pdf(
        tmp_path / "handbook.pdf",
        [["Welcome to HR", "First page text"], ["Second page text"]],
    )

    pages = extract_text_from_pdf(str(pdf_path))

    assert len(pages) == 2
    assert [page["page_number"] for page in pages] == [1, 2]
    assert all(page["filename"] == "handbook.pdf" for page in pages)
    assert "Welcome to HR" in pages[0]["text"]
    assert "First page text" in pages[0]["text"]
    assert "Second page text" in pages[1]["text"]
    assert all(page["needs_ocr"] is False for page in pages)
    assert all(page["warning"] is None for page in pages)


def test_blank_page_is_flagged_for_ocr(tmp_path):
    pdf_path = make_pdf(
        tmp_path / "blank.pdf",
        [[], ["This page has text"]],
    )

    pages = extract_text_from_pdf(str(pdf_path))

    assert len(pages) == 2
    assert pages[0]["page_number"] == 1
    assert pages[0]["text"].strip() == ""
    assert pages[0]["needs_ocr"] is True
    assert pages[0]["warning"] == OCR_WARNING
    assert pages[1]["page_number"] == 2
    assert pages[1]["needs_ocr"] is False
    assert pages[1]["warning"] is None


def test_missing_file_raises_invalid_pdf_error(tmp_path):
    with pytest.raises(InvalidPDFError):
        extract_text_from_pdf(str(tmp_path / "missing.pdf"))


def test_empty_file_raises_invalid_pdf_error(tmp_path):
    empty_path = tmp_path / "empty.pdf"
    empty_path.touch()

    with pytest.raises(InvalidPDFError):
        extract_text_from_pdf(str(empty_path))


def test_non_pdf_file_raises_invalid_pdf_error(tmp_path):
    text_path = tmp_path / "notes.pdf"
    text_path.write_text("This is plain text, not a PDF.", encoding="utf-8")

    with pytest.raises(InvalidPDFError):
        extract_text_from_pdf(str(text_path))


def test_encrypted_pdf_raises_password_protected_error(tmp_path):
    pdf_path = make_pdf(
        tmp_path / "locked.pdf",
        [["Secret HR data"]],
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        user_pw="secret",
        owner_pw="secret",
    )

    with pytest.raises(PasswordProtectedPDFError):
        extract_text_from_pdf(str(pdf_path))


def test_zero_page_pdf_raises_empty_pdf_error(tmp_path):
    pdf_path = make_zero_page_pdf(tmp_path / "zero_pages.pdf")

    with pytest.raises(EmptyPDFError):
        extract_text_from_pdf(str(pdf_path))
