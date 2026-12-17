"""Extract text from PDF files with PyMuPDF (``fitz``).

The public function :func:`extract_text_from_pdf` returns one record per page.
It raises a clear error for missing, empty, corrupted and encrypted files.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TypedDict

try:
    # PyMuPDF 2.2+ uses the package name ``pymupdf``. Older versions use ``fitz``.
    import pymupdf as fitz
except ImportError:  # pragma: no cover - depends on the environment
    try:
        import fitz  # type: ignore[no-redef]
    except ImportError as exc:
        raise ImportError(
            "PyMuPDF is not installed. Install it with: pip install pymupdf"
        ) from exc

logger = logging.getLogger(__name__)

OCR_WARNING = "No extractable text on this page. The page may be a scan and OCR may be required."


class PDFProcessingError(Exception):
    """Base class for all PDF text extraction errors."""


class InvalidPDFError(PDFProcessingError):
    """The file is missing, not a file, empty, or not a readable PDF."""


class PasswordProtectedPDFError(PDFProcessingError):
    """The PDF is encrypted and needs a password to open."""


class EmptyPDFError(PDFProcessingError):
    """The PDF opened, but it has no pages."""


class PageExtractionError(PDFProcessingError):
    """Text extraction failed on a specific page."""


class PageRecord(TypedDict):
    """One page of a PDF."""

    filename: str
    page_number: int
    text: str
    needs_ocr: bool
    warning: str | None


def _validate_pdf_path(pdf_path: str) -> Path:
    """Check that the path points to a non-empty file."""
    path = Path(pdf_path)

    if not path.exists():
        raise InvalidPDFError(f"File not found: {path}")
    if not path.is_file():
        raise InvalidPDFError(f"Path is not a file: {path}")
    if path.stat().st_size == 0:
        raise InvalidPDFError(f"File is empty (0 bytes): {path}")

    return path


def _extract_page(document: fitz.Document, page_index: int, filename: str) -> PageRecord:
    """Extract the text of one page and flag pages that need OCR."""
    page_number = page_index + 1

    try:
        page = document.load_page(page_index)
        text = page.get_text("text") or ""
    except Exception as exc:
        # Do not skip a broken page. Stop and say which page failed.
        raise PageExtractionError(
            f"Failed to extract text from page {page_number} of '{filename}': {exc}"
        ) from exc

    needs_ocr = not text.strip()
    if needs_ocr:
        logger.warning(
            "Page %s of '%s' has no extractable text. OCR may be required.",
            page_number,
            filename,
        )

    return PageRecord(
        filename=filename,
        page_number=page_number,
        text=text,
        needs_ocr=needs_ocr,
        warning=OCR_WARNING if needs_ocr else None,
    )


def extract_text_from_pdf(pdf_path: str) -> list[PageRecord]:
    """Extract text from every page of a PDF file.

    Args:
        pdf_path: Path to the PDF file.

    Returns:
        A list of page records. Each record has ``filename``,
        ``page_number`` (starts at 1), ``text``, ``needs_ocr`` and
        ``warning`` keys.

    Raises:
        InvalidPDFError: The file is missing, empty or not a valid PDF.
        PasswordProtectedPDFError: The PDF needs a password.
        EmptyPDFError: The PDF has zero pages.
        PageExtractionError: A page failed during text extraction.
    """
    path = _validate_pdf_path(pdf_path)

    # Open the file. A corrupted or non-PDF file fails here.
    try:
        document = fitz.open(path)
    except Exception as exc:
        raise InvalidPDFError(
            f"Could not open '{path.name}' as a PDF. The file may be corrupted: {exc}"
        ) from exc

    try:
        # Encrypted PDFs are refused with a clear message.
        if document.needs_pass:
            raise PasswordProtectedPDFError(
                f"PDF '{path.name}' is password protected. Remove the password and try again."
            )

        page_count = document.page_count
        if page_count == 0:
            raise EmptyPDFError(f"PDF '{path.name}' has no pages.")

        # Extract every page in order, starting at page 1.
        return [
            _extract_page(document, page_index, path.name)
            for page_index in range(page_count)
        ]
    finally:
        # Always release the file handle, even when an error is raised.
        document.close()


class PDFProcessor:
    """Thin class wrapper around :func:`extract_text_from_pdf`."""

    def extract_pages(self, file_path: str | Path) -> list[PageRecord]:
        return extract_text_from_pdf(str(file_path))
