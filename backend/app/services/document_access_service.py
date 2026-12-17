"""Document assignment rules and employee access checks.

This service reuses the existing document registry and auth repository.
It never stores or returns password hashes or token data.
"""

from __future__ import annotations

from app.services.auth_repository import (
    APPROVAL_APPROVED,
    ROLE_ADMIN,
    ROLE_EMPLOYEE,
    AuthRepository,
    UserRecord,
    auth_repository,
)
from app.services.document_registry import (
    DocumentAccessRecord,
    DocumentRegistry,
    DocumentRecord,
    DuplicateAssignmentError,
    document_registry,
)


class DocumentAccessServiceError(Exception):
    """Base error for document assignment operations."""


class DocumentNotFoundError(DocumentAccessServiceError):
    """The document does not exist."""


class AssigneeNotFoundError(DocumentAccessServiceError):
    """The employee account does not exist."""


class InvalidAssigneeError(DocumentAccessServiceError):
    """The target account is not an active, approved employee."""


class AssignmentNotFoundError(DocumentAccessServiceError):
    """The assignment does not exist."""


class AssignmentConflictError(DocumentAccessServiceError):
    """The document is already assigned to this employee."""


class DocumentAccessService:
    """Validate assignments and decide which documents a user can list."""

    def __init__(
        self,
        registry: DocumentRegistry | None = None,
        repository: AuthRepository | None = None,
    ):
        self.registry = registry or document_registry
        self.repository = repository or auth_repository

    def _require_document(self, document_id: str) -> DocumentRecord:
        if not isinstance(document_id, str) or not document_id.strip():
            raise DocumentNotFoundError("Document not found.")
        record = self.registry.get(document_id.strip())
        if record is None:
            raise DocumentNotFoundError("Document not found.")
        return record

    def list_assignments(self, document_id: str) -> list[DocumentAccessRecord]:
        """Return assignments for one document after checking it exists."""
        document = self._require_document(document_id)
        return self.registry.list_access_for_document(document.document_id)

    def assign_document(
        self,
        document_id: str,
        user_id: str,
        assigned_by: str | None,
    ) -> DocumentAccessRecord:
        """Assign one document to an approved, active employee."""
        document = self._require_document(document_id)
        if not isinstance(user_id, str) or not user_id.strip():
            raise AssigneeNotFoundError("User not found.")

        user = self.repository.get_user_by_id(user_id.strip())
        if user is None:
            raise AssigneeNotFoundError("User not found.")
        if (
            user.role != ROLE_EMPLOYEE
            or not user.is_active
            or user.approval_status != APPROVAL_APPROVED
        ):
            raise InvalidAssigneeError(
                "Only approved and active employee accounts can be assigned documents."
            )

        try:
            return self.registry.assign_access(
                document.document_id, user.id, assigned_by
            )
        except DuplicateAssignmentError as exc:
            raise AssignmentConflictError(
                "This document is already assigned to this employee."
            ) from exc

    def assign_document_to_all_employees(
        self, document_id: str, assigned_by: str | None
    ) -> int:
        """Assign one document to every approved, active employee.

        This runs after an upload, so a new document is usable by all
        employees without a manual step. An employee who already has the
        document is skipped. An admin can still remove one assignment later.

        Returns:
            The number of new assignments.
        """
        document = self._require_document(document_id)
        created = 0
        for user in self.repository.list_employees():
            if not user.is_active or user.approval_status != APPROVAL_APPROVED:
                continue
            try:
                self.registry.assign_access(
                    document.document_id, user.id, assigned_by
                )
            except DuplicateAssignmentError:
                continue
            created += 1
        return created

    def assign_all_documents_to_employee(
        self, user_id: str, assigned_by: str | None
    ) -> int:
        """Assign every existing document to one approved, active employee.

        A newly approved employee then sees the documents that were uploaded
        before the account was approved. An already assigned document is
        skipped.

        Returns:
            The number of new assignments.
        """
        if not isinstance(user_id, str) or not user_id.strip():
            raise AssigneeNotFoundError("User not found.")

        user = self.repository.get_user_by_id(user_id.strip())
        if user is None:
            raise AssigneeNotFoundError("User not found.")
        if (
            user.role != ROLE_EMPLOYEE
            or not user.is_active
            or user.approval_status != APPROVAL_APPROVED
        ):
            raise InvalidAssigneeError(
                "Only approved and active employee accounts can be assigned documents."
            )

        created = 0
        for document in self.registry.list_documents():
            try:
                self.registry.assign_access(document.document_id, user.id, assigned_by)
            except DuplicateAssignmentError:
                continue
            created += 1
        return created

    def remove_assignment(self, document_id: str, user_id: str) -> None:
        """Remove one assignment without changing the document itself."""
        document = self._require_document(document_id)
        if not isinstance(user_id, str) or not user_id.strip():
            raise AssignmentNotFoundError("Assignment not found.")
        removed = self.registry.remove_access(
            document.document_id, user_id.strip()
        )
        if not removed:
            raise AssignmentNotFoundError("Assignment not found.")

    def list_documents_for_user(self, user: UserRecord) -> list[DocumentRecord]:
        """Return all documents for any authenticated user.

        Every uploaded document is shared with all employees. Assignments
        do not restrict which documents a user can list or use.
        """
        return self.registry.list_documents()

    def allowed_document_ids(self, user: UserRecord) -> list[str]:
        """Return every document ID for any authenticated database user.

        All employees can chat about all uploaded documents without a
        manual assignment step.
        """
        return self.registry.list_document_ids()
