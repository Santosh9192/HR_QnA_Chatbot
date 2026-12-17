"""Schemas for the document registry endpoints."""

from pydantic import BaseModel, ConfigDict, Field, field_validator


class OCRWarningModel(BaseModel):
    """One page that has no extractable text."""

    page_number: int
    message: str


class DocumentInfo(BaseModel):
    """One registered document."""

    document_id: str
    filename: str
    total_pages: int
    total_chunks: int
    status: str
    ocr_warnings: list[OCRWarningModel] = []
    created_at: str
    # not_required, completed, partial, no_text, unavailable or failed.
    ocr_status: str = "not_required"


class DocumentListResponse(BaseModel):
    """All registered documents."""

    documents: list[DocumentInfo]
    total: int


class UploadResponse(BaseModel):
    """Result of one upload or reindex."""

    document_id: str
    filename: str
    total_pages: int
    extracted_pages: int
    total_chunks: int
    ocr_warnings: list[OCRWarningModel] = []
    ocr_status: str = "not_required"
    ocr_pages: int = 0
    status: str
    created_at: str


class DeleteResponse(BaseModel):
    """Result of deleting one document."""

    document_id: str
    deleted_chunks: int
    message: str = "Document deleted."


class DocumentAssignmentRequest(BaseModel):
    """Assign one document to one employee user ID only."""

    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=100)

    @field_validator("user_id")
    @classmethod
    def _trim_user_id(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("user_id must not be blank.")
        return trimmed


class DocumentAssignmentInfo(BaseModel):
    """Safe view of one employee document assignment."""

    user_id: str
    email: str
    name: str
    assigned_at: str
    assigned_by: str | None = None


class DocumentAssignmentListResponse(BaseModel):
    """Assignments for one document."""

    document_id: str
    assignments: list[DocumentAssignmentInfo]
    total: int


class DocumentAssignmentResponse(DocumentAssignmentInfo):
    """Safe result of assigning one document."""

    document_id: str
    message: str = "Document assigned."


class DocumentUnassignmentResponse(BaseModel):
    """Safe result of removing one assignment."""

    document_id: str
    user_id: str
    message: str = "Assignment removed."


class HealthResponse(BaseModel):
    """Backend health check."""

    status: str = Field(default="ok")
