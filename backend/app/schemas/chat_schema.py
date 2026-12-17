"""Schemas for chat requests and answers."""

from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1)
    top_k: int | None = Field(default=None, ge=1)

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, value: str) -> str:
        """Reject a question that holds only spaces. Trim the rest."""
        if not value.strip():
            raise ValueError("question must not be empty or whitespace only")
        return value.strip()


class SourceReference(BaseModel):
    document_id: str
    filename: str
    page: int
    snippet: str


class ChatResponse(BaseModel):
    question: str
    answer: str
    sources: list[SourceReference] = []
    status: str
    error: str | None = None
