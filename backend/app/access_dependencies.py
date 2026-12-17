"""Shared FastAPI dependency for document access rules."""

from __future__ import annotations

from fastapi import Depends

from app.auth_dependencies import get_auth_service
from app.routes.documents import get_document_registry
from app.services.auth_service import AuthService
from app.services.document_access_service import DocumentAccessService
from app.services.document_registry import DocumentRegistry


def get_document_access_service(
    registry: DocumentRegistry = Depends(get_document_registry),
    auth: AuthService = Depends(get_auth_service),
) -> DocumentAccessService:
    """Build the access service from the current registry and auth service."""
    return DocumentAccessService(
        registry=registry, repository=auth.repository
    )
