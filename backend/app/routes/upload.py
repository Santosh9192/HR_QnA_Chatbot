"""Legacy upload path.

New clients use ``POST /api/documents/upload``. This path stays for older
clients and runs the same handler.
"""

from fastapi import APIRouter, Depends, File, UploadFile, status

from app.auth_dependencies import require_admin
from app.routes.documents import (
    get_document_registry,
    get_document_service,
    upload_document,
)
from app.schemas.document_schema import UploadResponse
from app.services.auth_repository import UserRecord
from app.services.document_registry import DocumentRegistry
from app.services.document_service import DocumentService

router = APIRouter(prefix="/api/upload", tags=["upload"])


@router.post("", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_pdf(
    file: UploadFile = File(...),
    service: DocumentService = Depends(get_document_service),
    registry: DocumentRegistry = Depends(get_document_registry),
    admin: UserRecord = Depends(require_admin),
) -> UploadResponse:
    """Upload one PDF through the legacy path. Admin only."""
    return await upload_document(file, service, registry, admin)
