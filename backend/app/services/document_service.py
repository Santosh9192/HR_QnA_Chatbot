"""Ingest uploaded PDF files into the vector database.

One upload gets a UUID ``document_id``. The file is saved as
``documents/<document_id>.pdf``, so two PDFs with the same filename never
overwrite each other. The original filename stays in the chunk metadata for
citations. Chunk IDs start with the ``document_id``, so they are unique across
all uploads, including uploads that share a filename.

The saved file is removed again when ingestion fails at any step, except when
the PDF is valid but has no extractable text.
"""

from __future__ import annotations

import gc
import hashlib
import logging
import math
import os
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from numbers import Real
from pathlib import Path
from typing import Any, BinaryIO, TypedDict

from app.config import settings
from app.services.embedding_service import generate_chunk_embeddings
from app.services.ocr_service import (
    OCR_FAILED_WARNING,
    OCR_LIMIT_WARNING,
    OCR_STATUS_COMPLETED,
    OCR_STATUS_FAILED,
    OCR_STATUS_NO_TEXT,
    OCR_STATUS_NOT_REQUIRED,
    OCR_STATUS_PARTIAL,
    OCR_STATUS_UNAVAILABLE,
    OCR_UNAVAILABLE_WARNING,
    OCRError,
    OCRService,
)
from app.services.ocr_service import ocr_service as default_ocr_service
from app.services.pdf_processor import (
    OCR_WARNING,
    EmptyPDFError,
    InvalidPDFError,
    PageExtractionError,
    PasswordProtectedPDFError,
    PDFProcessingError,
    extract_text_from_pdf,
)
from app.services.text_chunker import chunk_pages
from app.services.vector_store import EMBEDDING_DIMENSION, VectorStore

logger = logging.getLogger(__name__)

# Ingestion status values.
STATUS_COMPLETED = "completed"
STATUS_NO_TEXT = "no_text"

# Fields the embedder must keep unchanged for every chunk.
PRESERVED_CHUNK_KEYS = ("chunk_id", "document_id", "filename", "page_number")


class DocumentServiceError(Exception):
    """Base error for document ingestion."""


class InvalidUploadError(DocumentServiceError, ValueError):
    """The upload is missing, not a PDF, or the PDF cannot be read."""


class UploadTooLargeError(InvalidUploadError):
    """The upload is larger than the configured maximum."""


class PasswordProtectedDocumentError(InvalidUploadError):
    """The uploaded PDF needs a password."""


class EmptyDocumentError(InvalidUploadError):
    """The uploaded PDF or its data is empty."""


class InvalidDocumentIdError(DocumentServiceError, ValueError):
    """The document ID is not a UUID."""


class IngestionFailureError(DocumentServiceError, RuntimeError):
    """An unexpected error stopped chunking, tagging or another step."""


class EmbeddingFailureError(DocumentServiceError, RuntimeError):
    """The chunks could not be turned into embeddings."""


class InvalidEmbeddingOutputError(EmbeddingFailureError):
    """The embedder returned the wrong number of records or a bad vector."""


class StorageFailureError(DocumentServiceError, RuntimeError):
    """The embedded chunks could not be stored."""


class OCRWarning(TypedDict):
    """One page that has no extractable text."""

    page_number: int
    message: str


class IngestionResult(TypedDict):
    """Information about one finished upload."""

    document_id: str
    filename: str
    total_pages: int
    extracted_pages: int
    total_chunks: int
    ocr_warnings: list[OCRWarning]
    ocr_status: str
    ocr_pages: int
    sha256: str
    status: str


# An embedder takes chunk records and returns them with an ``embedding`` key.
Embedder = Callable[[Sequence[Mapping[str, object]]], Sequence[Mapping[str, object]]]


def _validate_embedding(embedding: object, index: int) -> list[float]:
    """Check one embedder vector and return it as a list of floats."""
    if isinstance(embedding, (str, bytes)) or not isinstance(embedding, Sequence):
        raise InvalidEmbeddingOutputError(
            f"Chunk at index {index} has no embedding sequence."
        )

    if len(embedding) != EMBEDDING_DIMENSION:
        raise InvalidEmbeddingOutputError(
            f"Chunk at index {index} has {len(embedding)} dimensions, "
            f"expected {EMBEDDING_DIMENSION}."
        )

    values: list[float] = []
    for position, value in enumerate(embedding):
        if isinstance(value, bool) or not isinstance(value, Real):
            raise InvalidEmbeddingOutputError(
                f"Chunk at index {index} has a non-numeric embedding value "
                f"at index {position}."
            )
        number = float(value)
        if not math.isfinite(number):
            raise InvalidEmbeddingOutputError(
                f"Chunk at index {index} has a non-finite embedding value "
                f"at index {position}."
            )
        values.append(number)

    return values


class DocumentService:
    """Save, extract, chunk, embed and store one uploaded PDF."""

    def __init__(
        self,
        documents_dir: str | Path | None = None,
        vector_store: VectorStore | None = None,
        embedder: Embedder | None = None,
        extractor: Callable[[str], Sequence[Mapping[str, object]]] | None = None,
        chunker: Callable[..., Sequence[Mapping[str, object]]] | None = None,
        chunk_size: int | None = None,
        overlap: int | None = None,
        max_upload_size_bytes: int | None = None,
        ocr: OCRService | None = None,
        max_pdf_pages: int | None = None,
    ):
        """Create the service.

        Args:
            documents_dir: Folder for saved PDFs. Default ``backend/documents``.
            vector_store: Store to use. Default: ``backend/chroma_db``.
            embedder: Embedding function. Default: ``generate_chunk_embeddings``.
                Tests use a fake here, so the real model does not load.
            extractor: PDF text function. Default: ``extract_text_from_pdf``.
            chunker: Chunking function. Default: ``chunk_pages``.
            chunk_size: Chunk size in characters. Default from settings.
            overlap: Chunk overlap in characters. Default from settings.
            max_upload_size_bytes: Largest accepted upload. Default from
                ``settings.max_upload_size_mb``.
            ocr: OCR reader for pages with no text layer. Tests inject a fake.
            max_pdf_pages: Largest accepted page count. Default from
                ``settings.max_pdf_pages``.
        """
        maximum = (
            settings.max_upload_size_bytes
            if max_upload_size_bytes is None
            else max_upload_size_bytes
        )
        if isinstance(maximum, bool) or not isinstance(maximum, int) or maximum <= 0:
            raise ValueError("max_upload_size_bytes must be a positive integer.")

        self.documents_dir = Path(documents_dir or settings.documents_dir)
        self.vector_store = vector_store or VectorStore(
            persist_dir=settings.chroma_dir,
            collection_name=settings.chroma_collection,
        )
        self._embedder: Embedder = embedder or generate_chunk_embeddings
        self._extractor = extractor or extract_text_from_pdf
        self._chunker = chunker or chunk_pages
        self.chunk_size = settings.chunk_size if chunk_size is None else chunk_size
        self.overlap = settings.chunk_overlap if overlap is None else overlap
        self.max_upload_size_bytes = maximum
        self.ocr = ocr or default_ocr_service
        page_limit = (
            settings.max_pdf_pages if max_pdf_pages is None else max_pdf_pages
        )
        if isinstance(page_limit, bool) or not isinstance(page_limit, int) or page_limit <= 0:
            raise ValueError("max_pdf_pages must be a positive integer.")
        self.max_pdf_pages = page_limit

    def ingest_pdf(
        self,
        upload: bytes | bytearray | BinaryIO,
        filename: str,
        document_id: str | None = None,
        replace_existing: bool = False,
    ) -> IngestionResult:
        """Ingest one uploaded PDF.

        Args:
            upload: The PDF bytes, or a binary file object with ``read()``.
                An ``UploadFile`` is read in the API layer, then passed here.
            filename: The name the user uploaded. Used for citations only.
            document_id: Use this UUID instead of a new one. A reindex of an
                existing document uses its own ID.
            replace_existing: Delete the stored chunks of ``document_id``
                before storing the new ones. Use this for a reindex, so old
                chunks do not stay behind.

        Returns:
            The document ID, page and chunk counts, OCR warnings and status.
            ``status`` is ``"completed"``, or ``"no_text"`` when no page had
            extractable text (the file is kept, but nothing is stored).

        Raises:
            InvalidUploadError: The upload, filename or PDF text is invalid.
            InvalidDocumentIdError: A given document_id is not a UUID.
            UploadTooLargeError: The upload is larger than the maximum size.
            PasswordProtectedDocumentError: The PDF needs a password.
            EmptyDocumentError: The PDF has no pages or no bytes.
            IngestionFailureError: An unexpected step failed.
            EmbeddingFailureError: The embedding step failed or returned
                invalid data.
            StorageFailureError: The database step failed. Any records that
                were written are deleted again.
        """
        safe_filename = self._validate_filename(filename)
        data = self._read_upload(upload)
        if not data:
            raise EmptyDocumentError("The uploaded file is empty (0 bytes).")
        checksum = hashlib.sha256(data).hexdigest()

        self.documents_dir.mkdir(parents=True, exist_ok=True)
        if document_id is None:
            checked_id = str(uuid.uuid4())
        else:
            checked_id = self._validate_document_id(document_id)
        saved_path = self.documents_dir / f"{checked_id}.pdf"

        self._save_file(data, saved_path)

        # A successful result or a "no text" result keeps the file. Every
        # other exit, including an unexpected error, removes it.
        keep_file = False
        try:
            result = self._ingest_saved_file(
                saved_path, checked_id, safe_filename, replace_existing, checksum
            )
            keep_file = True
            return result
        except DocumentServiceError:
            # These errors already cleaned up what they had to clean up.
            raise
        except Exception as exc:
            # Unexpected errors: remove records and the file, then report.
            logger.error(
                "Unexpected failure while ingesting document '%s'.",
                checked_id,
                exc_info=True,
            )
            self._delete_stored_records(checked_id)
            raise IngestionFailureError(
                f"Unexpected failure while ingesting '{safe_filename}': {exc}"
            ) from exc
        finally:
            if not keep_file:
                self._remove_file(saved_path)

    def delete_document(self, document_id: str) -> int:
        """Delete one document: its stored chunks and its saved PDF.

        Deletion always uses the document ID, never the filename, so another
        upload with the same filename is not touched.

        Args:
            document_id: The UUID string given by :meth:`ingest_pdf`.

        Returns:
            Number of deleted chunks. Zero means no chunks were found.

        Raises:
            InvalidDocumentIdError: The ID is not a valid UUID.
            StorageFailureError: ChromaDB fails to delete.
        """
        checked_id = self._validate_document_id(document_id)

        try:
            deleted = self.vector_store.delete_document_by_id(checked_id)
        except Exception as exc:
            raise StorageFailureError(
                f"Could not delete document '{checked_id}': {exc}"
            ) from exc

        self._remove_file(self.documents_dir / f"{checked_id}.pdf")
        logger.info(
            "Deleted document '%s' (%s chunk(s)).", checked_id, deleted
        )
        return deleted

    # ------------------------------------------------------------------
    # Ingestion steps
    # ------------------------------------------------------------------

    def _ingest_saved_file(
        self,
        saved_path: Path,
        document_id: str,
        safe_filename: str,
        replace_existing: bool = False,
        checksum: str = "",
    ) -> IngestionResult:
        """Run every step after the file is on disk."""
        # 1. Extract the text of each page. The error is built in
        # _extract_pages() and raised here, after PyMuPDF has released the
        # file handle. The caller then removes the saved file.
        pages, extraction_error = self._extract_pages(saved_path, safe_filename)
        if extraction_error is not None:
            raise extraction_error

        if not pages:
            raise EmptyDocumentError(f"PDF '{safe_filename}' has no pages.")

        # Keep the original name for citations, not the UUID file name.
        page_records = [{**page, "filename": safe_filename} for page in pages]

        total_pages = len(page_records)
        if total_pages > self.max_pdf_pages:
            raise InvalidUploadError(
                f"PDF '{safe_filename}' has {total_pages} pages. "
                f"The maximum is {self.max_pdf_pages} pages."
            )

        # OCR runs only on pages that have no text layer. A normal PDF does
        # no OCR work at all.
        ocr_status, ocr_pages, ocr_warnings = self._apply_ocr(
            page_records, saved_path
        )
        extracted_pages = sum(
            1 for page in page_records if str(page.get("text") or "").strip()
        )

        # 2. Make chunks. They never cross a page boundary. 3. Give every
        # chunk a document-scoped ID and the document_id.
        try:
            chunks = list(
                self._chunker(
                    page_records, chunk_size=self.chunk_size, overlap=self.overlap
                )
            )
            tagged_chunks = [
                self._tag_chunk(chunk, document_id, index)
                for index, chunk in enumerate(chunks)
            ]
        except Exception as exc:
            raise IngestionFailureError(
                f"Could not split document '{document_id}' into chunks: {exc}"
            ) from exc

        if not tagged_chunks:
            # Valid PDF, but no extractable text on any page. This is often a
            # scan. Keep the file and tell the caller to run OCR.
            logger.warning(
                "Document '%s' has no extractable text.", document_id
            )
            return IngestionResult(
                document_id=document_id,
                filename=safe_filename,
                total_pages=total_pages,
                extracted_pages=0,
                total_chunks=0,
                ocr_warnings=ocr_warnings,
                ocr_status=(
                    OCR_STATUS_NO_TEXT
                    if ocr_pages or ocr_status == OCR_STATUS_FAILED
                    else ocr_status
                ),
                ocr_pages=ocr_pages,
                sha256=checksum,
                status=STATUS_NO_TEXT,
            )

        # 4. Embed the chunk texts, then check the embedder output.
        try:
            embedded = self._embedder(tagged_chunks)
            stored_records = self._validate_embedded_chunks(
                tagged_chunks, embedded, document_id
            )
        except DocumentServiceError:
            raise
        except Exception as exc:
            raise EmbeddingFailureError(
                f"Could not embed document '{document_id}': {exc}"
            ) from exc

        # 5. Store the vectors. A reindex clears the old chunks first, so
        # the new chunk set replaces the old one completely.
        try:
            if replace_existing:
                self.vector_store.delete_document_by_id(document_id)
            self.vector_store.add_chunks(stored_records)
        except Exception as exc:
            # Remove partial records, so a retry does not find leftovers.
            self._delete_stored_records(document_id)
            raise StorageFailureError(
                f"Could not store document '{document_id}': {exc}"
            ) from exc

        logger.info(
            "Ingested document '%s' (%s): %s page(s), %s chunk(s).",
            document_id,
            safe_filename,
            total_pages,
            len(stored_records),
        )
        return IngestionResult(
            document_id=document_id,
            filename=safe_filename,
            total_pages=total_pages,
            extracted_pages=extracted_pages,
            total_chunks=len(stored_records),
            ocr_warnings=ocr_warnings,
            ocr_status=ocr_status,
            ocr_pages=ocr_pages,
            sha256=checksum,
            status=STATUS_COMPLETED,
        )

    def _validate_embedded_chunks(
        self,
        tagged_chunks: Sequence[Mapping[str, object]],
        embedded: object,
        document_id: str,
    ) -> list[dict[str, object]]:
        """Check the embedder output, and build the records to store.

        The output must have one record per input chunk, in the same order.
        Each record must keep ``chunk_id``, ``document_id``, ``filename`` and
        ``page_number``, and hold a valid 384-number embedding.
        """
        if isinstance(embedded, (str, bytes)) or not isinstance(
            embedded, Sequence
        ):
            raise InvalidEmbeddingOutputError(
                f"Embedder for document '{document_id}' must return a "
                f"sequence of chunk records."
            )

        embedded_records = list(embedded)
        if len(embedded_records) != len(tagged_chunks):
            raise InvalidEmbeddingOutputError(
                f"Embedder for document '{document_id}' returned "
                f"{len(embedded_records)} record(s) for "
                f"{len(tagged_chunks)} chunk(s)."
            )

        stored: list[dict[str, object]] = []
        for index, (source, record) in enumerate(
            zip(tagged_chunks, embedded_records)
        ):
            if not isinstance(record, Mapping):
                raise InvalidEmbeddingOutputError(
                    f"Embedded record at index {index} is not a mapping."
                )

            for key in PRESERVED_CHUNK_KEYS:
                if key not in record:
                    raise InvalidEmbeddingOutputError(
                        f"Embedded record at index {index} is missing {key}."
                    )
                if record[key] != source[key]:
                    raise InvalidEmbeddingOutputError(
                        f"Embedded record at index {index} changed {key}."
                    )

            embedding = _validate_embedding(record.get("embedding"), index)
            stored.append({**source, "embedding": embedding})

        return stored

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _extract_pages(
        self, saved_path: Path, filename: str
    ) -> tuple[list[dict[str, object]] | None, DocumentServiceError | None]:
        """Extract pages, and turn PDF errors into document errors.

        Returns ``(pages, None)`` or ``(None, error)``. The caller removes the
        saved file before it raises the error.
        """
        try:
            pages = self._extractor(str(saved_path))
        except PasswordProtectedPDFError as exc:
            logger.debug("PDF '%s' is password protected.", saved_path)
            return None, PasswordProtectedDocumentError(
                f"PDF '{filename}' is password protected. {exc}"
            )
        except EmptyPDFError as exc:
            logger.debug("PDF '%s' has no pages.", saved_path)
            return None, EmptyDocumentError(f"PDF '{filename}' has no pages.")
        except (InvalidPDFError, PageExtractionError) as exc:
            logger.debug("PDF '%s' is invalid.", saved_path)
            return None, InvalidUploadError(
                f"Could not read PDF '{filename}': "
                f"{self._client_safe_detail(exc, saved_path, filename)}"
            )
        except PDFProcessingError as exc:
            logger.debug("Text extraction failed for '%s'.", saved_path)
            return None, InvalidUploadError(
                f"Text extraction failed for '{filename}': "
                f"{self._client_safe_detail(exc, saved_path, filename)}"
            )

        return [dict(page) for page in pages], None

    @staticmethod
    def _client_safe_detail(
        exc: Exception, saved_path: Path, filename: str
    ) -> str:
        """Hide the internal UUID file name in an error message.

        The extractor sees ``documents/<uuid>.pdf``. The client must see the
        name it uploaded, never the server storage name.
        """
        return str(exc).replace(saved_path.name, filename)

    @staticmethod
    def _validate_filename(filename: object) -> str:
        """Return a safe PDF filename, or raise InvalidUploadError."""
        if not isinstance(filename, str) or not filename.strip():
            raise InvalidUploadError("An upload filename is required.")

        # Drop any folder part, so the name cannot leave documents_dir.
        name = Path(filename).name.strip()
        if not name:
            raise InvalidUploadError("An upload filename is required.")
        if not name.lower().endswith(".pdf"):
            raise InvalidUploadError(f"'{name}' is not a PDF file.")
        if not Path(name).stem.strip():
            raise InvalidUploadError(f"'{name}' has no file name.")
        return name

    @staticmethod
    def _validate_document_id(document_id: object) -> str:
        """Return a normal UUID string, or raise InvalidDocumentIdError."""
        if not isinstance(document_id, str) or not document_id.strip():
            raise InvalidDocumentIdError("A document_id is required.")

        try:
            return str(uuid.UUID(document_id.strip()))
        except ValueError as exc:
            raise InvalidDocumentIdError(
                f"'{document_id}' is not a valid document ID."
            ) from exc

    def _read_upload(self, upload: object) -> bytes:
        """Read the upload bytes, from bytes or a binary file object."""
        if isinstance(upload, (bytes, bytearray)):
            data = bytes(upload)
        else:
            reader = getattr(upload, "read", None)
            if not callable(reader):
                raise InvalidUploadError(
                    "upload must be bytes or a binary file object."
                )

            try:
                data = reader()
            except Exception as exc:
                raise InvalidUploadError(
                    f"Could not read the upload: {exc}"
                ) from exc

            if isinstance(data, str) or not isinstance(data, (bytes, bytearray)):
                raise InvalidUploadError("The upload must be read as bytes.")
            data = bytes(data)

        if len(data) > self.max_upload_size_bytes:
            limit_mb = self.max_upload_size_bytes / (1024 * 1024)
            raise UploadTooLargeError(
                f"The upload is {len(data)} bytes. The maximum is "
                f"{self.max_upload_size_bytes} bytes ({limit_mb:g} MB)."
            )

        return data

    @staticmethod
    def _save_file(data: bytes, saved_path: Path) -> None:
        """Write the PDF to a temporary file, then rename it into place."""
        temp_path = saved_path.with_name(f".{saved_path.name}.tmp")
        try:
            with temp_path.open("wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, saved_path)
        except OSError as exc:
            temp_path.unlink(missing_ok=True)
            raise StorageFailureError(
                f"Could not save the PDF: {exc}"
            ) from exc

    @staticmethod
    def _remove_file(path: Path) -> None:
        """Delete a file and ignore a missing file.

        On Windows, PyMuPDF can hold the file handle for a short time after a
        failed open. A garbage collection and one retry release it.
        """
        for attempt in range(2):
            try:
                path.unlink(missing_ok=True)
                return
            except OSError:
                if attempt == 0:
                    gc.collect()
                    time.sleep(0.05)
                else:
                    logger.warning(
                        "Could not remove file '%s'.", path, exc_info=True
                    )

    def _delete_stored_records(self, document_id: str) -> None:
        """Delete the chunks of one document, and log a failure."""
        try:
            self.vector_store.delete_document_by_id(document_id)
        except Exception:
            logger.error(
                "Could not remove partial records of document '%s'.",
                document_id,
                exc_info=True,
            )

    def _apply_ocr(
        self,
        page_records: list[dict[str, object]],
        saved_path: Path,
    ) -> tuple[str, int, list[OCRWarning]]:
        """Read pages without a text layer with OCR, when it is available.

        Returns:
            ``(ocr_status, ocr_page_count, warnings)``. Pages that OCR reads
            get their text filled in, so chunking and citations keep the
            original page number. Pages with no text layer and no OCR keep a
            warning, and the normal upload flow continues.
        """
        missing = [
            index
            for index, page in enumerate(page_records)
            if not str(page.get("text") or "").strip()
        ]
        if not missing:
            return OCR_STATUS_NOT_REQUIRED, 0, []

        available, reason = self.ocr.availability()
        if not available:
            logger.info(
                "OCR was not used for document '%s': %s", saved_path.name, reason
            )
            warnings = self._collect_ocr_warnings(page_records, len(page_records))
            for warning in warnings:
                warning["message"] = OCR_UNAVAILABLE_WARNING
            return OCR_STATUS_UNAVAILABLE, 0, warnings

        limit = getattr(self.ocr, "max_pages", len(missing)) or len(missing)
        indexes = missing[:limit]
        skipped = missing[limit:]

        try:
            results = self.ocr.ocr_pages(saved_path, indexes)
        except OCRError:
            logger.warning(
                "OCR failed for document '%s'.", saved_path.name, exc_info=True
            )
            warnings = self._collect_ocr_warnings(page_records, len(page_records))
            for warning in warnings:
                warning["message"] = OCR_FAILED_WARNING
            return OCR_STATUS_FAILED, 0, warnings

        by_index = {result["page_index"]: result for result in results}
        ocr_pages = 0
        warnings: list[OCRWarning] = []

        for index in indexes:
            result = by_index.get(index)
            text = (result or {}).get("text") or ""
            if text.strip():
                page_records[index]["text"] = text
                page_records[index]["needs_ocr"] = False
                page_records[index]["warning"] = None
                ocr_pages += 1
                continue
            warnings.append(
                OCRWarning(
                    page_number=index + 1,
                    message=(result or {}).get("error") or OCR_FAILED_WARNING,
                )
            )

        for index in skipped:
            warnings.append(
                OCRWarning(
                    page_number=index + 1,
                    message=OCR_LIMIT_WARNING,
                )
            )

        if ocr_pages == len(missing):
            status = OCR_STATUS_COMPLETED
        elif ocr_pages:
            status = OCR_STATUS_PARTIAL
        else:
            status = OCR_STATUS_FAILED

        logger.info(
            "OCR read %s of %s needed page(s) for document '%s'.",
            ocr_pages,
            len(missing),
            saved_path.name,
        )
        return status, ocr_pages, warnings

    @staticmethod
    def _collect_ocr_warnings(
        pages: Sequence[Mapping[str, Any]], total_pages: int
    ) -> list[OCRWarning]:
        """Make one warning for each page that needs OCR."""
        warnings: list[OCRWarning] = []
        for index, page in enumerate(pages):
            if not page.get("needs_ocr"):
                continue
            page_number = page.get("page_number")
            if isinstance(page_number, bool) or not isinstance(page_number, int):
                page_number = index + 1
            message = page.get("warning") or OCR_WARNING
            warnings.append(
                OCRWarning(page_number=page_number, message=str(message))
            )

        if warnings:
            logger.warning(
                "%s of %s page(s) need OCR.", len(warnings), total_pages
            )
        return warnings

    @staticmethod
    def _tag_chunk(
        chunk: Mapping[str, object], document_id: str, index: int
    ) -> dict[str, object]:
        """Copy one chunk, add document_id, and make a unique chunk ID."""
        page_number = chunk.get("page_number")
        original_id = str(chunk.get("chunk_id") or f"c{index + 1}")
        # Keep the page/chunk part, but put the document ID in front. The same
        # filename from two uploads then gets different chunk IDs.
        suffix = original_id.split("::", 1)[1] if "::" in original_id else original_id
        return {
            **chunk,
            "chunk_id": f"{document_id}::{suffix}",
            "document_id": document_id,
            "page_number": page_number,
        }


# A default service for the app. Tests create their own with a temporary folder.
document_service = DocumentService()


def ingest_pdf(
    upload: bytes | bytearray | BinaryIO, filename: str
) -> IngestionResult:
    """Ingest one PDF with the default service (backend/documents)."""
    return document_service.ingest_pdf(upload, filename)


def delete_document(document_id: str) -> int:
    """Delete one document, by its document ID, from the default service."""
    return document_service.delete_document(document_id)
