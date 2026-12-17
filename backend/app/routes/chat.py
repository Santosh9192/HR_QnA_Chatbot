"""Chat endpoint: answer a question from uploaded HR PDFs.

The route is thin. It checks the request, calls the existing RAG service,
and maps the result to HTTP. The RAG service owns retrieval, the prompt, the
LLM call, the fallback answer and the source references.

Error responses never include stack traces, paths, URLs or model details.
"""

from __future__ import annotations

import inspect
import logging

from fastapi import APIRouter, Depends, HTTPException, Response, status
from starlette.concurrency import run_in_threadpool

from app.access_dependencies import get_document_access_service
from app.auth_dependencies import get_current_user
from app.schemas.chat_schema import ChatRequest, ChatResponse
from app.services.auth_repository import AuthRepositoryError, UserRecord
from app.services.document_access_service import DocumentAccessService
from app.services.document_registry import RegistryError
from app.services.rag_service import (
    STATUS_LLM_ERROR,
    STATUS_RETRIEVAL_ERROR,
    InvalidRAGQuestionError,
    RAGService,
    rag_service,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"])

# A short, safe message for failures that the RAG service does not expect.
UNEXPECTED_ERROR_DETAIL = "The chat service failed. Please try again later."
ACCESS_ERROR_DETAIL = "The chat service is unavailable. Please try again later."


def get_rag_service() -> RAGService:
    """Return the shared RAG service. Tests override this."""
    return rag_service


def _answer_with_access(rag, question, top_k, allowed_ids):
    """Call the RAG service with server-computed allowed document IDs."""
    method = rag.answer
    try:
        parameters = inspect.signature(method).parameters
    except (TypeError, ValueError):
        parameters = {}
    accepts_kwargs = any(
        parameter.kind == inspect.Parameter.VAR_KEYWORD
        for parameter in parameters.values()
    )
    if "allowed_document_ids" in parameters or accepts_kwargs:
        return method(
            question, top_k=top_k, allowed_document_ids=allowed_ids
        )
    return method(question, top_k=top_k)


@router.post(
    "",
    response_model=ChatResponse,
    responses={
        422: {"description": "The request body is invalid."},
        503: {
            "model": ChatResponse,
            "description": "Retrieval or the local LLM is unavailable.",
        },
    },
)
async def chat(
    request: ChatRequest,
    response: Response,
    user: UserRecord = Depends(get_current_user),
    rag: RAGService = Depends(get_rag_service),
    access: DocumentAccessService = Depends(get_document_access_service),
) -> ChatResponse:
    """Answer one question with evidence from allowed HR PDFs only.

    Admin can use all registered documents. An employee can use only documents
    assigned to the authenticated server-side user. Authentication failures
    return 401. Success and "no evidence" both return 200. The fallback answer
    is used when no allowed document can answer the question. A retrieval or
    LLM failure returns 503, with the RAG status in the body.
    """
    try:
        allowed_ids = access.allowed_document_ids(user)
    except (RegistryError, AuthRepositoryError):
        logger.exception("Could not resolve allowed documents for chat.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=ACCESS_ERROR_DETAIL,
        )

    try:
        # Retrieval and Ollama are blocking calls. Run them off the event loop
        # so other requests can continue while the model generates.
        result = await run_in_threadpool(
            _answer_with_access,
            rag,
            request.question,
            request.top_k,
            allowed_ids,
        )
    except InvalidRAGQuestionError as exc:
        raise HTTPException(
            status_code=422,  # Unprocessable Content
            detail="The question must not be empty.",
        ) from exc
    except Exception:
        # Log the detail for the operator. Do not send it to the user.
        logger.exception("Unexpected chat failure.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=UNEXPECTED_ERROR_DETAIL,
        )

    body = ChatResponse(
        question=result["question"],
        answer=result["answer"],
        sources=result["sources"],
        status=result["status"],
        # Internal reasons stay in the log, not in the API response.
        error=None,
    )

    if result["status"] in (STATUS_RETRIEVAL_ERROR, STATUS_LLM_ERROR):
        logger.warning(
            "Chat request ended with status '%s': %s",
            result["status"],
            result.get("error"),
        )
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return body
