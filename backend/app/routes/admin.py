"""Admin-only user management endpoints for employee accounts.

Every route requires an active admin access token. Responses never include
password hashes, refresh-token data, or internal secrets. No route can create
or promote an admin account.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status

from app.access_dependencies import get_document_access_service
from app.auth_dependencies import get_auth_service, require_admin
from app.schemas.auth_schema import (
    AdminRegistrationListResponse,
    AdminRegistrationResponse,
    AdminUserCreateRequest,
    AdminUserListResponse,
    AdminUserResponse,
    AdminUserUpdateRequest,
)
from app.schemas.document_schema import (
    DocumentAssignmentInfo,
    DocumentAssignmentListResponse,
    DocumentAssignmentRequest,
    DocumentAssignmentResponse,
    DocumentUnassignmentResponse,
)
from app.services.auth_repository import (
    AuthRepositoryError,
    DuplicateEmailError,
    UserRecord,
)
from app.services.auth_service import (
    AuthService,
    InvalidRegistrationStateError,
    NonEmployeeAccountError,
    RegistrationNotFoundError,
    SelfDeactivationError,
    UserNotFoundError,
)
from app.services.document_access_service import (
    AssigneeNotFoundError,
    AssignmentConflictError,
    AssignmentNotFoundError,
    DocumentAccessService,
    DocumentNotFoundError,
    InvalidAssigneeError,
)
from app.services.document_registry import RegistryError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["admin"])

USER_NOT_FOUND_DETAIL = "User not found."
DUPLICATE_EMAIL_DETAIL = "A user with this email already exists."
INVALID_USER_DATA_DETAIL = "The email or password is invalid."
UNAVAILABLE_DETAIL = (
    "The authentication service is unavailable. Please try again later."
)
SELF_DEACTIVATION_DETAIL = "Admins cannot deactivate their own account."
NON_EMPLOYEE_DETAIL = "Only employee accounts can be modified here."
DOCUMENT_NOT_FOUND_DETAIL = "Document not found."
ASSIGNMENT_NOT_FOUND_DETAIL = "Assignment not found."
INVALID_ASSIGNEE_DETAIL = (
    "Only approved and active employee accounts can be assigned documents."
)
DUPLICATE_ASSIGNMENT_DETAIL = (
    "This document is already assigned to this employee."
)
DOCUMENT_SERVICE_UNAVAILABLE_DETAIL = (
    "The document service is unavailable. Please try again later."
)


def _assignment_info(record) -> DocumentAssignmentInfo:
    return DocumentAssignmentInfo(
        user_id=record.user_id,
        email=record.email,
        name=record.name,
        assigned_at=record.assigned_at,
        assigned_by=record.assigned_by,
    )


def _user_response(user: UserRecord) -> AdminUserResponse:
    return AdminUserResponse(
        id=user.id,
        name=user.name,
        email=user.email,
        role=user.role,
        is_active=user.is_active,
        approval_status=user.approval_status,
        created_at=user.created_at,
    )


def _registration_response(user: UserRecord) -> AdminRegistrationResponse:
    return AdminRegistrationResponse(
        id=user.id,
        name=user.name,
        email=user.email,
        created_at=user.created_at,
        approval_status="pending",
    )


def _registration_error(exc: Exception) -> HTTPException:
    if isinstance(exc, RegistrationNotFoundError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Registration not found.",
        )
    if isinstance(exc, InvalidRegistrationStateError):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
    logger.error("Registration action failed.")
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=UNAVAILABLE_DETAIL,
    )


@router.get(
    "/registrations",
    response_model=AdminRegistrationListResponse,
    responses={
        401: {"description": "Not authenticated."},
        403: {"description": "Admin access is required."},
    },
)
def list_registrations(
    _admin: UserRecord = Depends(require_admin),
    service: AuthService = Depends(get_auth_service),
) -> AdminRegistrationListResponse:
    """List pending employee registrations for admin review."""
    try:
        pending = service.list_pending_registrations()
    except AuthRepositoryError:
        logger.error("Could not list pending registrations.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=UNAVAILABLE_DETAIL,
        )
    registrations = [_registration_response(user) for user in pending]
    return AdminRegistrationListResponse(
        registrations=registrations, total=len(registrations)
    )


@router.post(
    "/registrations/{user_id}/approve",
    response_model=AdminUserResponse,
    responses={
        401: {"description": "Not authenticated."},
        403: {"description": "Admin access is required."},
        404: {"description": "Registration not found."},
        409: {"description": "Registration is not pending."},
    },
)
def approve_registration(
    user_id: str,
    _admin: UserRecord = Depends(require_admin),
    service: AuthService = Depends(get_auth_service),
) -> AdminUserResponse:
    """Approve one pending employee registration.

    After approval, the employee can use all HR documents in the chatbot
    without a manual assignment step.
    """
    try:
        user = service.approve_registration(user_id)
    except (RegistrationNotFoundError, InvalidRegistrationStateError) as exc:
        raise _registration_error(exc)
    except AuthRepositoryError:
        raise _registration_error(exc)
    return _user_response(user)


@router.post(
    "/registrations/{user_id}/reject",
    response_model=AdminUserResponse,
    responses={
        401: {"description": "Not authenticated."},
        403: {"description": "Admin access is required."},
        404: {"description": "Registration not found."},
        409: {"description": "Registration is not pending."},
    },
)
def reject_registration(
    user_id: str,
    _admin: UserRecord = Depends(require_admin),
    service: AuthService = Depends(get_auth_service),
) -> AdminUserResponse:
    """Reject one pending employee registration and revoke its sessions."""
    try:
        user = service.reject_registration(user_id)
    except (RegistrationNotFoundError, InvalidRegistrationStateError) as exc:
        raise _registration_error(exc)
    except AuthRepositoryError:
        raise _registration_error(exc)
    return _user_response(user)


@router.get(
    "/users",
    response_model=AdminUserListResponse,
    responses={
        401: {"description": "Not authenticated."},
        403: {"description": "Admin access is required."},
    },
)
def list_users(
    _admin: UserRecord = Depends(require_admin),
    service: AuthService = Depends(get_auth_service),
) -> AdminUserListResponse:
    """List employee accounts with safe fields only."""
    try:
        employees = service.list_employees()
    except AuthRepositoryError:
        logger.error("Could not list employee accounts.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=UNAVAILABLE_DETAIL,
        )

    users = [_user_response(user) for user in employees]
    return AdminUserListResponse(users=users, total=len(users))


@router.post(
    "/users",
    response_model=AdminUserResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Not authenticated."},
        403: {"description": "Admin access is required."},
        409: {"description": "Email already exists."},
        422: {"description": "Invalid email or password."},
    },
)
def create_user(
    payload: AdminUserCreateRequest,
    admin: UserRecord = Depends(require_admin),
    service: AuthService = Depends(get_auth_service),
) -> AdminUserResponse:
    """Create one employee account. The role is always employee."""
    try:
        user = service.create_employee(
            payload.email, payload.password, created_by=admin.id
        )
    except DuplicateEmailError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=DUPLICATE_EMAIL_DETAIL,
        )
    except ValueError:
        raise HTTPException(
            status_code=422,  # Unprocessable Content
            detail=INVALID_USER_DATA_DETAIL,
        )
    except AuthRepositoryError:
        logger.error("Could not create the employee account.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=UNAVAILABLE_DETAIL,
        )
    return _user_response(user)


@router.patch(
    "/users/{user_id}",
    response_model=AdminUserResponse,
    responses={
        400: {"description": "Action is not allowed."},
        401: {"description": "Not authenticated."},
        403: {"description": "Admin access is required."},
        404: {"description": "User not found."},
        422: {"description": "Invalid update request."},
    },
)
def update_user(
    user_id: str,
    payload: AdminUserUpdateRequest,
    admin: UserRecord = Depends(require_admin),
    service: AuthService = Depends(get_auth_service),
) -> AdminUserResponse:
    """Deactivate, reactivate, or reset the password of one employee."""
    try:
        user = service.update_employee(
            admin.id,
            user_id,
            is_active=payload.is_active,
            password=payload.password,
        )
    except UserNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=USER_NOT_FOUND_DETAIL,
        )
    except SelfDeactivationError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=SELF_DEACTIVATION_DETAIL,
        )
    except NonEmployeeAccountError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=NON_EMPLOYEE_DETAIL,
        )
    except ValueError:
        raise HTTPException(
            status_code=422,  # Unprocessable Content
            detail=INVALID_USER_DATA_DETAIL,
        )
    except AuthRepositoryError:
        logger.error("Could not update the employee account.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=UNAVAILABLE_DETAIL,
        )
    return _user_response(user)


# ---------------------------------------------------------------------------
# Document assignments
# ---------------------------------------------------------------------------


@router.get(
    "/documents/{document_id}/assignments",
    response_model=DocumentAssignmentListResponse,
    responses={
        401: {"description": "Not authenticated."},
        403: {"description": "Admin access is required."},
        404: {"description": "Document not found."},
    },
)
def list_document_assignments(
    document_id: str,
    _admin: UserRecord = Depends(require_admin),
    access: DocumentAccessService = Depends(get_document_access_service),
) -> DocumentAssignmentListResponse:
    """List employees assigned to one document."""
    try:
        records = access.list_assignments(document_id)
    except DocumentNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=DOCUMENT_NOT_FOUND_DETAIL,
        )
    except RegistryError:
        logger.error("Could not list document assignments.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=DOCUMENT_SERVICE_UNAVAILABLE_DETAIL,
        )
    assignments = [_assignment_info(record) for record in records]
    return DocumentAssignmentListResponse(
        document_id=document_id,
        assignments=assignments,
        total=len(assignments),
    )


@router.post(
    "/documents/{document_id}/assignments",
    response_model=DocumentAssignmentResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"description": "User cannot receive assignments."},
        401: {"description": "Not authenticated."},
        403: {"description": "Admin access is required."},
        404: {"description": "Document or user not found."},
        409: {"description": "Assignment already exists."},
        422: {"description": "Invalid request body."},
    },
)
def assign_document(
    document_id: str,
    payload: DocumentAssignmentRequest,
    admin: UserRecord = Depends(require_admin),
    access: DocumentAccessService = Depends(get_document_access_service),
) -> DocumentAssignmentResponse:
    """Assign one document to one approved and active employee."""
    try:
        record = access.assign_document(document_id, payload.user_id, admin.id)
    except DocumentNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=DOCUMENT_NOT_FOUND_DETAIL,
        )
    except AssigneeNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=USER_NOT_FOUND_DETAIL,
        )
    except InvalidAssigneeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=INVALID_ASSIGNEE_DETAIL,
        )
    except AssignmentConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=DUPLICATE_ASSIGNMENT_DETAIL,
        )
    except (RegistryError, AuthRepositoryError):
        logger.error("Could not assign the document.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=DOCUMENT_SERVICE_UNAVAILABLE_DETAIL,
        )
    return DocumentAssignmentResponse(
        document_id=record.document_id,
        user_id=record.user_id,
        email=record.email,
        name=record.name,
        assigned_at=record.assigned_at,
        assigned_by=record.assigned_by,
    )


@router.delete(
    "/documents/{document_id}/assignments/{user_id}",
    response_model=DocumentUnassignmentResponse,
    responses={
        401: {"description": "Not authenticated."},
        403: {"description": "Admin access is required."},
        404: {"description": "Document or assignment not found."},
    },
)
def remove_document_assignment(
    document_id: str,
    user_id: str,
    _admin: UserRecord = Depends(require_admin),
    access: DocumentAccessService = Depends(get_document_access_service),
) -> DocumentUnassignmentResponse:
    """Remove one employee's document assignment."""
    try:
        access.remove_assignment(document_id, user_id)
    except DocumentNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=DOCUMENT_NOT_FOUND_DETAIL,
        )
    except AssignmentNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ASSIGNMENT_NOT_FOUND_DETAIL,
        )
    except RegistryError:
        logger.error("Could not remove the document assignment.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=DOCUMENT_SERVICE_UNAVAILABLE_DETAIL,
        )
    return DocumentUnassignmentResponse(
        document_id=document_id, user_id=user_id
    )
