"""Optional OCR for scanned PDF pages with Tesseract.

Normal text pages always use PyMuPDF. This module handles only pages that
have no extractable text layer, for example pages made from a scan or a photo.

Tesseract is optional. The ``pytesseract`` package and the Tesseract program
are imported or looked up only when OCR is needed, so the app starts and
uploads PDFs when OCR is not installed. In that case the document reports
``ocr_status = "unavailable"`` and the normal upload flow still completes.

No PDF text is executed and no instruction inside a PDF changes this flow.
"""

from __future__ import annotations

import io
import logging
import os
import shutil
import sys
from collections.abc import Callable, Sequence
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

# OCR status values stored with each document.
OCR_STATUS_NOT_REQUIRED = "not_required"
OCR_STATUS_COMPLETED = "completed"
OCR_STATUS_PARTIAL = "partial"
OCR_STATUS_NO_TEXT = "no_text"
OCR_STATUS_UNAVAILABLE = "unavailable"
OCR_STATUS_FAILED = "failed"

OCR_STATUSES = (
    OCR_STATUS_NOT_REQUIRED,
    OCR_STATUS_COMPLETED,
    OCR_STATUS_PARTIAL,
    OCR_STATUS_NO_TEXT,
    OCR_STATUS_UNAVAILABLE,
    OCR_STATUS_FAILED,
)

OCR_UNAVAILABLE_WARNING = (
    "This page has no text layer and OCR is not available. "
    "Install Tesseract or set TESSERACT_CMD to read scanned pages."
)
OCR_FAILED_WARNING = "OCR could not read this page. The page was skipped."
OCR_TIMEOUT_WARNING = "OCR took too long on this page. The page was skipped."
OCR_LIMIT_WARNING = (
    "OCR was skipped on this page because the OCR page limit was reached."
)
OCR_EMPTY_WARNING = "OCR found no readable text on this page."


class OCRError(Exception):
    """Base error for OCR work."""


class OCRUnavailableError(OCRError):
    """OCR is disabled, or Tesseract or pytesseract is not installed."""


class OCRProcessingError(OCRError):
    """OCR could not process a page."""


class OCRPageResult(TypedDict):
    """The OCR result for one page."""

    page_index: int
    text: str
    error: str | None


# An OCR function takes PNG image bytes and returns the text it reads.
ImageOCR = Callable[[bytes], str]

# Common Windows install locations, checked when ``tesseract`` is not on PATH.
_WINDOWS_CANDIDATES = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)


def find_tesseract(configured: str = "") -> str | None:
    """Return the Tesseract program path, or None when it is not found.

    A configured path wins. Next is ``tesseract`` on PATH, then the common
    Windows install folders.
    """
    if configured and configured.strip():
        candidate = Path(configured.strip())
        if candidate.is_file():
            return str(candidate)
        found = shutil.which(configured.strip())
        return found

    found = shutil.which("tesseract")
    if found:
        return found

    if sys.platform.startswith("win"):
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        candidates = list(_WINDOWS_CANDIDATES)
        if local_app_data:
            candidates.append(
                str(Path(local_app_data) / "Tesseract-OCR" / "tesseract.exe")
            )
        for path in candidates:
            if Path(path).is_file():
                return path

    return None


class OCRService:
    """Read scanned PDF pages with Tesseract, when it is available."""

    def __init__(
        self,
        enabled: bool = True,
        tesseract_cmd: str = "",
        language: str = "eng",
        dpi: int = 200,
        page_timeout: float = 30.0,
        max_pages: int = 50,
        ocr_image: ImageOCR | None = None,
    ):
        """Create the service.

        Args:
            enabled: Try OCR for pages with no text layer.
            tesseract_cmd: Full path to the Tesseract program. Empty means
                auto-detect.
            language: Tesseract language code, for example ``eng``.
            dpi: Render resolution for OCR. Higher is slower.
            page_timeout: Seconds to wait for one page.
            max_pages: Most pages to OCR in one document.
            ocr_image: Optional image-to-text function. Tests use a fake here,
                so Tesseract is not needed.
        """
        self.enabled = bool(enabled)
        self.tesseract_cmd = tesseract_cmd or ""
        self.language = language or "eng"
        self.dpi = int(dpi)
        self.page_timeout = float(page_timeout)
        self.max_pages = int(max_pages)
        self._ocr_image = ocr_image
        self._cached_availability: tuple[bool, str] | None = None

    def availability(self) -> tuple[bool, str]:
        """Return (available, reason). The check runs once per instance.

        The reason is safe to show to a user. Exception details stay in the
        log.
        """
        if self._cached_availability is not None:
            return self._cached_availability

        if not self.enabled:
            reason = "OCR is turned off in the server settings."
            self._cached_availability = (False, reason)
            logger.info(reason)
            return self._cached_availability

        if self._ocr_image is not None:
            # A test or a custom reader supplies the text. No Tesseract needed.
            self._cached_availability = (True, "A custom OCR reader is in use.")
            return self._cached_availability

        try:
            import pytesseract  # noqa: F401
        except ImportError:
            reason = (
                "OCR is unavailable: the 'pytesseract' package is not installed."
            )
            self._cached_availability = (False, reason)
            logger.info(reason)
            return self._cached_availability

        executable = find_tesseract(self.tesseract_cmd)
        if not executable:
            reason = (
                "OCR is unavailable: the Tesseract program was not found. "
                "Install Tesseract or set TESSERACT_CMD."
            )
            self._cached_availability = (False, reason)
            logger.info(reason)
            return self._cached_availability

        try:
            import pytesseract

            pytesseract.pytesseract.tesseract_cmd = executable
            version = pytesseract.get_tesseract_version()
        except Exception:
            logger.warning("Tesseract could not start.", exc_info=True)
            reason = "OCR is unavailable: Tesseract could not start."
            self._cached_availability = (False, reason)
            return self._cached_availability

        logger.info("OCR is available with Tesseract %s.", version)
        self._cached_availability = (True, f"Tesseract {version} is available.")
        return self._cached_availability

    def ocr_pages(
        self, pdf_path: str | Path, page_indexes: Sequence[int]
    ) -> list[OCRPageResult]:
        """OCR the given zero-based page indexes of one PDF.

        Args:
            pdf_path: Path to a readable PDF.
            page_indexes: Zero-based page positions to read.

        Returns:
            One result per index, in the given order. A page failure has an
            empty text and a short safe error message.

        Raises:
            OCRUnavailableError: OCR is off or Tesseract is missing.
            OCRProcessingError: The PDF could not be opened.
        """
        available, reason = self.availability()
        if not available:
            raise OCRUnavailableError(reason)

        indexes = [index for index in page_indexes if isinstance(index, int)]
        if not indexes:
            return []
        if len(indexes) > self.max_pages:
            raise OCRProcessingError(
                f"OCR was asked for {len(indexes)} pages. The limit is "
                f"{self.max_pages}."
            )

        try:
            document = fitz.open(str(pdf_path))
        except Exception as exc:
            raise OCRProcessingError(
                f"Could not open the PDF for OCR: {exc}"
            ) from exc

        results: list[OCRPageResult] = []
        try:
            page_count = document.page_count
            for index in indexes:
                if index < 0 or index >= page_count:
                    results.append(
                        OCRPageResult(
                            page_index=index,
                            text="",
                            error=OCR_FAILED_WARNING,
                        )
                    )
                    continue
                results.append(self._ocr_one_page(document, index))
        finally:
            document.close()

        successful = sum(1 for result in results if result["text"].strip())
        logger.info(
            "OCR read %s of %s page(s).", successful, len(results)
        )
        return results

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _ocr_one_page(self, document: "fitz.Document", index: int) -> OCRPageResult:
        """Render one page to PNG and read its text."""
        try:
            page = document.load_page(index)
            pixmap = page.get_pixmap(dpi=self.dpi, colorspace=fitz.csRGB, alpha=False)
            png = pixmap.tobytes("png")
        except Exception:
            logger.warning(
                "Could not render PDF page %s for OCR.", index + 1, exc_info=True
            )
            return OCRPageResult(
                page_index=index, text="", error=OCR_FAILED_WARNING
            )

        try:
            text = self._read_image(png)
        except TimeoutError:
            logger.warning("OCR timed out on page %s.", index + 1)
            return OCRPageResult(
                page_index=index, text="", error=OCR_TIMEOUT_WARNING
            )
        except Exception:
            logger.warning("OCR failed on page %s.", index + 1, exc_info=True)
            return OCRPageResult(
                page_index=index, text="", error=OCR_FAILED_WARNING
            )

        clean = (text or "").strip()
        if not clean:
            return OCRPageResult(
                page_index=index, text="", error=OCR_EMPTY_WARNING
            )
        return OCRPageResult(page_index=index, text=clean, error=None)

    def _read_image(self, png: bytes) -> str:
        """Run the image reader. Tests inject their own function."""
        if self._ocr_image is not None:
            return self._ocr_image(png)

        import pytesseract
        from PIL import Image

        with Image.open(io.BytesIO(png)) as image:
            return pytesseract.image_to_string(
                image,
                lang=self.language,
                timeout=self.page_timeout,
            )


# Default service for the app, built from the settings.
def build_ocr_service() -> OCRService:
    """Create the app OCR service from ``.env`` settings."""
    from app.config import settings

    return OCRService(
        enabled=settings.ocr_enabled,
        tesseract_cmd=settings.tesseract_cmd,
        language=settings.ocr_language,
        dpi=settings.ocr_dpi,
        page_timeout=settings.ocr_page_timeout_seconds,
        max_pages=settings.ocr_max_pages,
    )


ocr_service = build_ocr_service()
