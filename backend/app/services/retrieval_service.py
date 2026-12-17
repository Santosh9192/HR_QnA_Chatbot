"""Find the HR passages that are closest to a user question.

The flow is small and separate from the rest of the app:

1. Check the question.
2. Embed the question with ``embedding_service.generate_embeddings``.
3. Search with ``VectorStore.search_chunks``.
4. Drop passages below a minimum cosine similarity.

Security note: the retrieved text comes from uploaded PDFs and is untrusted
evidence. This module never interprets it as instructions, never runs it, and
never lets it change the question, the threshold or the search settings.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from numbers import Real
from typing import NotRequired, TypedDict

from app.config import settings
from app.services.embedding_service import (
    EMBEDDING_DIMENSION,
    EmbeddingEncodingError,
    EmbeddingModelError,
    generate_embeddings,
)
from app.services.vector_store import VectorStore

logger = logging.getLogger(__name__)

# Retrieval status values.
STATUS_OK = "ok"
STATUS_NO_RESULTS = "no_results"

# An embedder takes a list of texts and returns one vector per text.
Embedder = Callable[[list[str]], Sequence[Sequence[Real]]]


class RetrievalError(Exception):
    """Base error for retrieval."""


class InvalidQuestionError(RetrievalError, ValueError):
    """The question is not a non-empty string."""


class InvalidRetrievalOptionError(RetrievalError, ValueError):
    """top_k or min_similarity has an invalid value."""


class QueryEmbeddingError(RetrievalError, RuntimeError):
    """The question could not be turned into a valid embedding."""


class RetrievalSearchError(RetrievalError, RuntimeError):
    """The vector store failed during the search."""


class InvalidRetrievalResultError(RetrievalError, RuntimeError):
    """The vector store returned malformed search results."""


class Passage(TypedDict):
    """One relevant PDF passage, with its citation and score."""

    document_id: str
    filename: str
    page_number: int
    section: NotRequired[str]
    similarity: float
    text: str


class RetrievalResponse(TypedDict):
    """The answer data for one question. No model has seen it yet."""

    question: str
    passages: list[Passage]
    status: str
    top_k: int
    min_similarity: float


def validate_top_k(top_k: object) -> int:
    """Return top_k as an int, or raise InvalidRetrievalOptionError."""
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k <= 0:
        raise InvalidRetrievalOptionError("top_k must be a positive integer.")
    return top_k


def validate_min_similarity(min_similarity: object) -> float:
    """Return the threshold as a float in the cosine range -1..1."""
    if isinstance(min_similarity, bool) or not isinstance(min_similarity, Real):
        raise InvalidRetrievalOptionError(
            "min_similarity must be a number between -1 and 1."
        )

    value = float(min_similarity)
    if not math.isfinite(value) or not -1.0 <= value <= 1.0:
        raise InvalidRetrievalOptionError(
            "min_similarity must be a number between -1 and 1."
        )
    return value


def validate_allowed_document_ids(value: object) -> list[str] | None:
    """Return sorted unique allowed document IDs, or None for no filter."""
    if value is None:
        return None
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise InvalidRetrievalOptionError(
            "allowed_document_ids must be a sequence of document IDs."
        )
    ids: set[str] = set()
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise InvalidRetrievalOptionError(
                "allowed_document_ids must contain non-empty document IDs."
            )
        ids.add(item.strip())
    return sorted(ids)


def validate_question(question: object) -> str:
    """Return the stripped question, or raise InvalidQuestionError."""
    if not isinstance(question, str) or not question.strip():
        raise InvalidQuestionError("The question must not be empty.")
    return question.strip()


def _validate_query_embedding(embedding: object) -> list[float]:
    """Check the one query vector that the embedder returned."""
    if isinstance(embedding, (str, bytes)) or not isinstance(
        embedding, Sequence
    ):
        raise QueryEmbeddingError(
            "The question embedding must be a sequence of numbers."
        )

    if len(embedding) != EMBEDDING_DIMENSION:
        raise QueryEmbeddingError(
            f"The question embedding has {len(embedding)} dimensions, "
            f"expected {EMBEDDING_DIMENSION}."
        )

    values: list[float] = []
    for position, value in enumerate(embedding):
        if isinstance(value, bool) or not isinstance(value, Real):
            raise QueryEmbeddingError(
                f"The question embedding has a non-numeric value at "
                f"index {position}."
            )
        number = float(value)
        if not math.isfinite(number):
            raise QueryEmbeddingError(
                f"The question embedding has a non-finite value at "
                f"index {position}."
            )
        values.append(number)

    return values


def _validate_passage(result: object, index: int) -> Passage:
    """Check one search result and keep only the fields the app needs."""
    if not isinstance(result, Mapping):
        raise InvalidRetrievalResultError(
            f"Search result at index {index} is not a mapping."
        )

    document_id = result.get("document_id")
    filename = result.get("filename")
    page_number = result.get("page_number")
    similarity = result.get("similarity")
    text = result.get("text")
    section = result.get("section")

    # An empty document_id is allowed for chunks stored before the registry.
    # A missing or non-text value is not valid.
    if not isinstance(document_id, str):
        raise InvalidRetrievalResultError(
            f"Search result at index {index} has an invalid document_id."
        )
    if not isinstance(filename, str) or not filename.strip():
        raise InvalidRetrievalResultError(
            f"Search result at index {index} has an invalid filename."
        )
    if (
        isinstance(page_number, bool)
        or not isinstance(page_number, int)
        or page_number <= 0
    ):
        raise InvalidRetrievalResultError(
            f"Search result at index {index} has an invalid page_number."
        )
    if not isinstance(text, str) or not text.strip():
        raise InvalidRetrievalResultError(
            f"Search result at index {index} has empty text."
        )
    if isinstance(similarity, bool) or not isinstance(similarity, Real):
        raise InvalidRetrievalResultError(
            f"Search result at index {index} has an invalid similarity."
        )

    score = float(similarity)
    if not math.isfinite(score) or not -1.0 <= score <= 1.0:
        raise InvalidRetrievalResultError(
            f"Search result at index {index} has a similarity outside -1..1."
        )

    return Passage(
        document_id=document_id,
        filename=filename,
        page_number=page_number,
        section=section if isinstance(section, str) else "",
        similarity=score,
        # Keep the text exactly as stored. It is evidence, not a command.
        text=text,
    )


class RetrievalService:
    """Embed a question, search ChromaDB and filter by similarity."""

    def __init__(
        self,
        vector_store: VectorStore | None = None,
        embedder: Embedder | None = None,
        top_k: int | None = None,
        min_similarity: float | None = None,
    ):
        """Create the service.

        Args:
            vector_store: Store to search. Default: ``backend/chroma_db``.
            embedder: Embedding function. Default:
                ``generate_embeddings``. Tests inject a fake here.
            top_k: Default number of results. Default from settings.
            min_similarity: Default cosine threshold in -1..1. Default from
                settings. Tune it against real HR PDFs.
        """
        self.vector_store = vector_store or VectorStore(
            persist_dir=settings.chroma_dir,
            collection_name=settings.chroma_collection,
        )
        self._embedder: Embedder = embedder or generate_embeddings
        self.top_k = validate_top_k(
            settings.top_k if top_k is None else top_k
        )
        self.min_similarity = validate_min_similarity(
            settings.min_similarity
            if min_similarity is None
            else min_similarity
        )

    def retrieve(
        self,
        question: str,
        top_k: int | None = None,
        min_similarity: float | None = None,
        allowed_document_ids: Iterable[str] | None = None,
    ) -> RetrievalResponse:
        """Return the relevant passages for one question.

        Args:
            question: The user's question. Must not be empty.
            top_k: Override the default result limit.
            min_similarity: Override the default cosine threshold.
            allowed_document_ids: Optional server-computed document IDs. When
                given, ChromaDB filters before top-k and results are checked
                again after retrieval. An empty list returns no results.

        Returns:
            The original question, the passages above the threshold, the
            effective settings and a status: ``"ok"``, or ``"no_results"``
            when no passage is relevant. A question with no relevant text
            is not an error.

        Raises:
            InvalidQuestionError: The question is empty or not a string.
            InvalidRetrievalOptionError: top_k, min_similarity, or the document
                filter is invalid.
            QueryEmbeddingError: The embedding step failed or gave a bad
                vector.
            RetrievalSearchError: The vector store failed.
            InvalidRetrievalResultError: The store returned malformed data
                when no document filter is active.
        """
        checked_question = validate_question(question)
        checked_top_k = validate_top_k(
            self.top_k if top_k is None else top_k
        )
        threshold = validate_min_similarity(
            self.min_similarity if min_similarity is None else min_similarity
        )
        allowed_ids = validate_allowed_document_ids(allowed_document_ids)
        if allowed_ids is not None and not allowed_ids:
            logger.info(
                "No allowed documents for this user; search is skipped."
            )
            return RetrievalResponse(
                question=question,
                passages=[],
                status=STATUS_NO_RESULTS,
                top_k=checked_top_k,
                min_similarity=threshold,
            )

        # 1. Embed the question.
        try:
            vectors = self._embedder([checked_question])
        except (EmbeddingModelError, EmbeddingEncodingError) as exc:
            raise QueryEmbeddingError(
                f"Could not embed the question: {exc}"
            ) from exc
        except Exception as exc:
            raise QueryEmbeddingError(
                f"The embedding step failed: {exc}"
            ) from exc

        if isinstance(vectors, (str, bytes)) or not isinstance(
            vectors, Sequence
        ):
            raise QueryEmbeddingError(
                "The embedder must return one vector per question."
            )
        if len(vectors) != 1:
            raise QueryEmbeddingError(
                f"The embedder returned {len(vectors)} vectors for one question."
            )

        query_embedding = _validate_query_embedding(vectors[0])

        # 2. Search. The store sorts from nearest to farthest.
        try:
            if allowed_ids is None:
                results = self.vector_store.search_chunks(
                    query_embedding, checked_top_k
                )
            else:
                results = self.vector_store.search_chunks(
                    query_embedding,
                    checked_top_k,
                    allowed_document_ids=allowed_ids,
                )
        except Exception as exc:
            raise RetrievalSearchError(
                f"Could not search the document store: {exc}"
            ) from exc

        if isinstance(results, (str, bytes)) or not isinstance(
            results, Sequence
        ):
            raise InvalidRetrievalResultError(
                "The search must return a sequence of results."
            )

        # 3. Check each result, then keep only the relevant ones.
        passages: list[Passage] = []
        for index, result in enumerate(results):
            if allowed_ids is not None:
                # Defense in depth: discard malformed or unauthorized rows
                # even if the vector store ignored the query filter.
                if not isinstance(result, Mapping):
                    logger.warning(
                        "Discarding malformed search result at index %s.",
                        index,
                    )
                    continue
                document_id = result.get("document_id")
                if not isinstance(document_id, str) or not document_id.strip():
                    logger.warning(
                        "Discarding search result without a document ID."
                    )
                    continue
                if document_id.strip() not in allowed_ids:
                    logger.warning(
                        "Discarding unauthorized search result for document '%s'.",
                        document_id.strip(),
                    )
                    continue
                try:
                    passage = _validate_passage(result, index)
                except InvalidRetrievalResultError:
                    logger.warning(
                        "Discarding malformed search result at index %s.",
                        index,
                    )
                    continue
            else:
                passage = _validate_passage(result, index)
            if passage["similarity"] >= threshold:
                passages.append(passage)

        status = STATUS_OK if passages else STATUS_NO_RESULTS
        if status == STATUS_NO_RESULTS:
            logger.info(
                "No passage met the similarity threshold %.3f for: %s",
                threshold,
                checked_question,
            )

        return RetrievalResponse(
            question=question,
            passages=passages,
            status=status,
            top_k=checked_top_k,
            min_similarity=threshold,
        )


# Default service for the app. Tests create their own with fakes.
retrieval_service = RetrievalService()


def retrieve(
    question: str,
    top_k: int | None = None,
    min_similarity: float | None = None,
) -> RetrievalResponse:
    """Retrieve passages for one question with the default service."""
    return retrieval_service.retrieve(question, top_k, min_similarity)
