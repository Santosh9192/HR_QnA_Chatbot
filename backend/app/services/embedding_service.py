"""Generate normalized text embeddings with Sentence Transformers.

The model ``sentence-transformers/all-MiniLM-L6-v2`` is loaded once and reused
for every call. Embeddings are normalized so cosine similarity is a dot
product. No API keys and no paid services are used.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Mapping, Sequence
from typing import NotRequired, TypedDict

from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIMENSION = 384
DEFAULT_BATCH_SIZE = 32


class EmbeddingModelError(RuntimeError):
    """The model could not be loaded."""


class EmbeddingEncodingError(RuntimeError):
    """The model could not encode the texts."""


class EmbeddedChunk(TypedDict):
    """A chunk record plus its embedding vector."""

    chunk_id: str
    filename: str
    page_number: int
    text: str
    embedding: list[float]
    # Set for chunks that belong to a registered upload.
    document_id: NotRequired[str]
    # Set for chunks that belong to a named section.
    section: NotRequired[str]


# The model is cached here. A lock stops two threads from loading it twice.
_model: SentenceTransformer | None = None
_model_lock = threading.Lock()


def get_embedding_model() -> SentenceTransformer:
    """Return the shared model, and load it on first use.

    Raises:
        EmbeddingModelError: The model cannot be loaded (for example, no
            network and no local cache).
    """
    global _model

    if _model is not None:
        return _model

    with _model_lock:
        # Check again: another thread may have loaded the model while we waited.
        if _model is None:
            logger.info("Loading embedding model '%s'.", MODEL_NAME)
            try:
                _model = SentenceTransformer(MODEL_NAME)
            except Exception as exc:
                raise EmbeddingModelError(
                    f"Could not load embedding model '{MODEL_NAME}': {exc}"
                ) from exc
            logger.info(
                "Embedding model '%s' loaded on device '%s'.",
                MODEL_NAME,
                _model.device,
            )

    return _model


def _validate_texts(texts: list[str]) -> None:
    """Check that the input is a non-empty list of non-empty strings.

    An empty list is valid and means "nothing to embed".

    Raises:
        TypeError: ``texts`` is not a list.
        ValueError: An item is not a string or is empty.
    """
    if not isinstance(texts, list):
        raise TypeError("texts must be a list of strings.")

    for index, text in enumerate(texts):
        if not isinstance(text, str):
            raise ValueError(
                f"Item at index {index} is not a string (got {type(text).__name__})."
            )
        if not text.strip():
            raise ValueError(f"Item at index {index} is an empty string.")


def generate_embeddings(
    texts: list[str], batch_size: int = DEFAULT_BATCH_SIZE
) -> list[list[float]]:
    """Create one normalized embedding per text.

    Args:
        texts: Texts to embed. An empty list returns an empty list, and the
            model is not loaded in that case.
        batch_size: Number of texts the model encodes at the same time.

    Returns:
        A list of 384-dimensional vectors, in the same order as ``texts``.

    Raises:
        TypeError: ``texts`` is not a list.
        ValueError: ``texts`` holds a non-string or empty item, or
            ``batch_size`` is not a positive integer.
        EmbeddingModelError: The model cannot be loaded.
        EmbeddingEncodingError: Encoding fails, or a vector has the wrong
            dimension.
    """
    _validate_texts(texts)

    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size <= 0:
        raise ValueError("batch_size must be a positive integer.")

    if not texts:
        return []

    model = get_embedding_model()

    try:
        vectors = model.encode(
            texts,
            batch_size=batch_size,
            normalize_embeddings=True,  # cosine similarity becomes a dot product
            convert_to_numpy=True,
            show_progress_bar=False,
        )
    except Exception as exc:
        raise EmbeddingEncodingError(
            f"Failed to encode {len(texts)} text(s) with '{MODEL_NAME}': {exc}"
        ) from exc

    embeddings = [[float(value) for value in vector] for vector in vectors]

    # Guard against a model or cache change that returns another size.
    for index, vector in enumerate(embeddings):
        if len(vector) != EMBEDDING_DIMENSION:
            raise EmbeddingEncodingError(
                f"Embedding at index {index} has dimension {len(vector)}, "
                f"expected {EMBEDDING_DIMENSION}."
            )

    logger.debug("Generated %s embedding(s) in batches of %s.", len(embeddings), batch_size)
    return embeddings


def generate_chunk_embeddings(
    chunks: Sequence[Mapping[str, object]], batch_size: int = DEFAULT_BATCH_SIZE
) -> list[EmbeddedChunk]:
    """Embed chunk records and keep their citation metadata.

    Args:
        chunks: Chunk records with ``chunk_id``, ``filename``, ``page_number``
            and ``text``, as returned by ``chunk_pages()``.
        batch_size: Passed to :func:`generate_embeddings`.

    Returns:
        New records in the same order, with an ``embedding`` field added.

    Raises:
        TypeError: ``chunks`` is not a sequence.
        ValueError: A chunk is missing valid metadata or text.
        EmbeddingModelError: The model cannot be loaded.
        EmbeddingEncodingError: Encoding fails.
    """
    if isinstance(chunks, (str, bytes)) or not isinstance(chunks, Sequence):
        raise TypeError("chunks must be a sequence of chunk records.")

    texts: list[str] = []
    for index, chunk in enumerate(chunks):
        if not isinstance(chunk, Mapping):
            raise ValueError(f"Chunk at index {index} is not a mapping.")

        text = chunk.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"Chunk at index {index} has a missing or empty text.")

        for key in ("chunk_id", "filename"):
            value = chunk.get(key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Chunk at index {index} has a missing or empty {key}.")

        page_number = chunk.get("page_number")
        if isinstance(page_number, bool) or not isinstance(page_number, int) or page_number <= 0:
            raise ValueError(
                f"Chunk at index {index} has an invalid page_number ({page_number!r})."
            )

        # document_id is optional, but it must stay valid when it is given.
        document_id = chunk.get("document_id")
        if document_id is not None and (
            not isinstance(document_id, str) or not document_id.strip()
        ):
            raise ValueError(
                f"Chunk at index {index} has an invalid document_id "
                f"({document_id!r})."
            )

        section = chunk.get("section")
        if section is not None and not isinstance(section, str):
            raise ValueError(
                f"Chunk at index {index} has an invalid section ({section!r})."
            )

        texts.append(text)

    embeddings = generate_embeddings(texts, batch_size=batch_size)

    result: list[EmbeddedChunk] = []
    for chunk, embedding in zip(chunks, embeddings):
        record = EmbeddedChunk(
            chunk_id=str(chunk["chunk_id"]),
            filename=str(chunk["filename"]),
            page_number=int(chunk["page_number"]),
            text=str(chunk["text"]),
            embedding=embedding,
        )
        document_id = chunk.get("document_id")
        if document_id is not None:
            record["document_id"] = str(document_id)
        section = chunk.get("section")
        if section is not None:
            record["section"] = str(section)
        result.append(record)

    return result
