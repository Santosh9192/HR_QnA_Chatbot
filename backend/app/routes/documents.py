"""Document endpoints: upload, list, delete, reindex.

The SQLite registry holds the document list. ChromaDB holds the searchable
chunks, and ``backend/documents`` holds the PDF files. Every endpoint keeps
these three in step, and undoes its work when a step fails.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from starlette.concurrency import run_in_threadpool

from app.auth_dependencies import get_auth_service, get_current_user, require_admin
from app.schemas.document_schema import (
    DeleteResponse,
    DocumentInfo,
    DocumentListResponse,
    UploadResponse,
)
from app.services.auth_repository import UserRecord
from app.services.auth_service import AuthService
from app.services.document_access_service import DocumentAccessService
from app.services.document_registry import (
    STATUS_FAILED,
    DocumentAccessRecord,
    DocumentRecord,
    DocumentRegistry,
    RegistryError,
    document_registry,
)
from app.services.document_service import (
    DocumentService,
    DocumentServiceError,
    InvalidUploadError,
    StorageFailureError,
    UploadTooLargeError,
    document_service,
)

logger = logging.getLogger(__name__)

# A safe message for server-side failures. The detail stays in the log.
INTERNAL_ERROR_DETAIL = "The document could not be processed. Please try again later."

router = APIRouter(prefix="/api/documents", tags=["documents"])


def get_document_service() -> DocumentService:
    """Return the shared ingestion service. Tests override this."""
    return document_service


def get_document_registry() -> DocumentRegistry:
    """Return the shared SQLite registry. Tests override this."""
    return document_registry


def get_document_access_service(
    registry: DocumentRegistry = Depends(get_document_registry),
    auth: AuthService = Depends(get_auth_service),
) -> DocumentAccessService:
    """Build the access service from the current registry and auth service."""
    return DocumentAccessService(registry=registry, repository=auth.repository)


def _http_error(exc: DocumentServiceError) -> HTTPException:
    """Turn a service error into an HTTP error."""
    if isinstance(exc, UploadTooLargeError):
        return HTTPException(
            status_code=413,  # Content Too Large
            detail=str(exc),
        )
    if isinstance(exc, InvalidUploadError):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    # Unexpected failures may hold storage paths or driver messages. Log the
    # detail and send a short message to the client.
    logger.error("Document service failure: %s", exc, exc_info=True)
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=INTERNAL_ERROR_DETAIL,
    )


def _registry_http_error(exc: RegistryError) -> HTTPException:
    logger.error("Document registry failure: %s", exc, exc_info=True)
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=INTERNAL_ERROR_DETAIL,
    )


def _remove_saved_pdf(service: DocumentService, document_id: str) -> None:
    """Delete the saved PDF of a failed upload. Log any problem."""
    try:
        service.delete_document(document_id)
    except Exception:
        logger.error(
            "Could not undo the ingestion of document '%s'.",
            document_id,
            exc_info=True,
        )


@router.post(
    "/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    file: UploadFile = File(...),
    service: DocumentService = Depends(get_document_service),
    registry: DocumentRegistry = Depends(get_document_registry),
    admin: UserRecord = Depends(require_admin),
) -> UploadResponse:
    """Upload one PDF and ingest it.

    If the registry write fails, the new chunks and the saved PDF are removed,
    so no half-registered document stays behind. Every uploaded document is
    available to all employees right after the upload. No assignment step is
    needed.
    """
    data = await file.read()
    filename = file.filename or ""
    await file.close()

    # The same bytes must not be indexed twice. The check runs before the
    # file is saved, so a duplicate leaves no file or chunks behind.
    checksum = hashlib.sha256(data).hexdigest() if data else ""
    if checksum:
        try:
            existing = registry.find_by_checksum(checksum)
        except RegistryError as exc:
            raise _registry_http_error(exc) from exc
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"This PDF is already in your library as "
                    f"'{existing.filename}'. Delete that document first, or "
                    f"upload a different file."
                ),
            )

    try:
        result = await run_in_threadpool(service.ingest_pdf, data, filename)
    except DocumentServiceError as exc:
        logger.info("Upload of '%s' failed: %s", filename, exc)
        raise _http_error(exc) from exc

    try:
        record = registry.add(
            {
                "document_id": result["document_id"],
                "filename": result["filename"],
                "total_pages": result["total_pages"],
                "total_chunks": result["total_chunks"],
                "status": result["status"],
                "ocr_warnings": result["ocr_warnings"],
                "ocr_status": result["ocr_status"],
                "sha256": result["sha256"],
            }
        )
    except Exception as exc:
        _remove_saved_pdf(service, result["document_id"])
        if isinstance(exc, RegistryError):
            raise _registry_http_error(exc) from exc
        logger.error("Could not register the document: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=INTERNAL_ERROR_DETAIL,
        ) from exc

    logger.info("Document '%s' is available to all employees.", record.document_id)

    return UploadResponse(**result, created_at=record.created_at)


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    user: UserRecord = Depends(get_current_user),
    registry: DocumentRegistry = Depends(get_document_registry),
) -> DocumentListResponse:
    """List all documents for every authenticated user."""
    try:
        records = registry.list_documents()
    except RegistryError as exc:
        raise _registry_http_error(exc) from exc

    documents = [DocumentInfo(**record.to_dict()) for record in records]
    return DocumentListResponse(documents=documents, total=len(documents))


@router.delete("/{document_id}", response_model=DeleteResponse)
async def delete_document(
    document_id: str,
    service: DocumentService = Depends(get_document_service),
    registry: DocumentRegistry = Depends(get_document_registry),
    _admin: UserRecord = Depends(require_admin),
) -> DeleteResponse:
    """Delete one PDF, its chunks, its assignments and its registry row.

    The row is removed first, which cascades to document assignments. If the
    chunk deletion fails, the row and its assignments are put back, so the
    list still matches the stored data.
    """
    try:
        record = registry.get(document_id)
    except RegistryError as exc:
        raise _registry_http_error(exc) from exc

    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{document_id}' was not found.",
        )

    try:
        access_records = registry.list_access_for_document(record.document_id)
    except RegistryError as exc:
        raise _registry_http_error(exc) from exc

    try:
        registry.delete(record.document_id)
    except RegistryError as exc:
        raise _registry_http_error(exc) from exc

    try:
        deleted_chunks = service.delete_document(record.document_id)
    except DocumentServiceError as exc:
        _restore_registry_row(registry, record)
        _restore_access_records(registry, access_records)
        raise _http_error(exc) from exc
    except Exception as exc:
        _restore_registry_row(registry, record)
        _restore_access_records(registry, access_records)
        logger.error(
            "Could not delete document '%s'.", record.document_id, exc_info=True
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=INTERNAL_ERROR_DETAIL,
        ) from exc

    return DeleteResponse(
        document_id=record.document_id, deleted_chunks=deleted_chunks
    )


@router.post("/{document_id}/reindex", response_model=UploadResponse)
async def reindex_document(
    document_id: str,
    service: DocumentService = Depends(get_document_service),
    registry: DocumentRegistry = Depends(get_document_registry),
    _admin: UserRecord = Depends(require_admin),
) -> UploadResponse:
    """Reprocess one saved PDF with the same document ID.

    Old chunks are replaced by the new chunk set. If the reprocess fails, the
    saved PDF is put back and the row is marked ``failed``.
    """
    try:
        record = registry.get(document_id)
    except RegistryError as exc:
        raise _registry_http_error(exc) from exc

    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{document_id}' was not found.",
        )

    saved_path: Path = service.documents_dir / f"{record.document_id}.pdf"
    if not saved_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"The saved PDF for document '{document_id}' is missing.",
        )

    try:
        data = saved_path.read_bytes()
    except OSError as exc:
        logger.error("Could not read the saved PDF: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=INTERNAL_ERROR_DETAIL,
        ) from exc

    try:
        result = await run_in_threadpool(
            service.ingest_pdf,
            data,
            record.filename,
            document_id=record.document_id,
            replace_existing=True,
        )
    except DocumentServiceError as exc:
        # A failed ingest removes the saved file. Put it back for a retry.
        if not saved_path.exists():
            try:
                saved_path.write_bytes(data)
            except OSError:
                logger.error(
                    "Could not restore the saved PDF of document '%s'.",
                    record.document_id,
                    exc_info=True,
                )
        # A storage failure removes the old chunks, so the count is now 0.
        # Other failures happen before the chunk swap: the old chunks and
        # the old count are still correct.
        failed_chunk_count = (
            0 if isinstance(exc, StorageFailureError) else record.total_chunks
        )
        try:
            registry.update(
                record.document_id,
                status=STATUS_FAILED,
                total_chunks=failed_chunk_count,
            )
        except RegistryError:
            logger.error(
                "Could not mark document '%s' as failed.",
                record.document_id,
                exc_info=True,
            )
        raise _http_error(exc) from exc

    try:
        updated = registry.update(
            record.document_id,
            total_pages=result["total_pages"],
            total_chunks=result["total_chunks"],
            status=result["status"],
            ocr_warnings=result["ocr_warnings"],
            ocr_status=result["ocr_status"],
        )
    except RegistryError as exc:
        raise _registry_http_error(exc) from exc

    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{document_id}' was not found.",
        )

    return UploadResponse(**result, created_at=updated.created_at)


def _restore_registry_row(
    registry: DocumentRegistry, record: DocumentRecord
) -> None:
    """Put a deleted registry row back after a failed delete."""
    try:
        registry.add(record)
    except Exception:
        logger.error(
            "Could not restore the registry row of document '%s'.",
            record.document_id,
            exc_info=True,
        )


def _restore_access_records(
    registry: DocumentRegistry, records: list[DocumentAccessRecord]
) -> None:
    """Put deleted assignment rows back after a failed document delete."""
    if not records:
        return
    try:
        registry.restore_access_records(records)
    except Exception:
        logger.error(
            "Could not restore document assignment rows after a failed delete.",
            exc_info=True,
        )
