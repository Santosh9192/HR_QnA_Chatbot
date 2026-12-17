"""Persistent ChromaDB storage for embedded HR document chunks.

The database lives in ``backend/chroma_db`` by default and keeps data across
restarts. The client and collection are created once and reused. Vectors use
cosine space, so identical directions give distance 0.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterable, Mapping, Sequence
from numbers import Real
from pathlib import Path
from typing import Any, TypedDict

import chromadb
from chromadb.config import Settings as ChromaSettings

logger = logging.getLogger(__name__)

DEFAULT_COLLECTION_NAME = "hr_documents"
EMBEDDING_DIMENSION = 384
# backend/app/services/vector_store.py -> backend/chroma_db
DEFAULT_PERSIST_DIR = Path(__file__).resolve().parents[2] / "chroma_db"


class VectorStoreError(Exception):
    """Base error for vector store operations."""


class InvalidVectorInputError(VectorStoreError, ValueError):
    """Input data is missing or has the wrong type, size or value."""


class VectorStoreOperationError(VectorStoreError, RuntimeError):
    """ChromaDB failed during an operation."""


class SearchResult(TypedDict):
    """One matching chunk."""

    chunk_id: str
    text: str
    filename: str
    page_number: int
    document_id: str
    section: str
    distance: float
    similarity: float


def _validate_embedding(embedding: object, label: str) -> list[float]:
    """Check one embedding and return it as a list of Python floats."""
    if isinstance(embedding, (str, bytes)) or not isinstance(embedding, Sequence):
        raise InvalidVectorInputError(f"{label} must be a sequence of numbers.")

    if len(embedding) != EMBEDDING_DIMENSION:
        raise InvalidVectorInputError(
            f"{label} has {len(embedding)} dimensions, expected {EMBEDDING_DIMENSION}."
        )

    values: list[float] = []
    for position, value in enumerate(embedding):
        if isinstance(value, bool) or not isinstance(value, Real):
            raise InvalidVectorInputError(
                f"{label} has a non-numeric value at index {position}."
            )
        values.append(float(value))

    return values


def _validate_top_k(top_k: object) -> None:
    """Check that top_k is a positive integer."""
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k <= 0:
        raise InvalidVectorInputError("top_k must be a positive integer.")


def _normalize_allowed_document_ids(
    allowed_document_ids: object,
) -> list[str] | None:
    """Return sorted unique document IDs, or None for no filter."""
    if allowed_document_ids is None:
        return None
    if isinstance(allowed_document_ids, (str, bytes)) or not isinstance(
        allowed_document_ids, Iterable
    ):
        raise InvalidVectorInputError(
            "allowed_document_ids must be a sequence of document IDs."
        )
    ids: set[str] = set()
    for item in allowed_document_ids:
        if not isinstance(item, str) or not item.strip():
            raise InvalidVectorInputError(
                "allowed_document_ids must contain non-empty document IDs."
            )
        ids.add(item.strip())
    return sorted(ids)


class VectorStore:
    """One persistent ChromaDB client and one collection, reused per instance."""

    def __init__(
        self,
        persist_dir: str | Path = DEFAULT_PERSIST_DIR,
        collection_name: str = DEFAULT_COLLECTION_NAME,
    ):
        if not collection_name or not collection_name.strip():
            raise InvalidVectorInputError("collection_name must not be empty.")

        self.persist_dir = Path(persist_dir)
        self.collection_name = collection_name
        self._client: chromadb.ClientAPI | None = None
        self._collection: Any = None
        self._lock = threading.RLock()

    @property
    def client(self) -> chromadb.ClientAPI:
        """Return the persistent client, and create it on first use."""
        with self._lock:
            if self._client is None:
                logger.info("Opening ChromaDB at '%s'.", self.persist_dir)
                try:
                    self.persist_dir.mkdir(parents=True, exist_ok=True)
                    self._client = chromadb.PersistentClient(
                        path=str(self.persist_dir),
                        settings=ChromaSettings(anonymized_telemetry=False),
                    )
                except Exception as exc:
                    raise VectorStoreOperationError(
                        f"Could not open ChromaDB at '{self.persist_dir}': {exc}"
                    ) from exc
            return self._client

    @property
    def collection(self) -> Any:
        """Return the collection, and create it on first use."""
        with self._lock:
            if self._collection is None:
                logger.info("Using collection '%s'.", self.collection_name)
                try:
                    # Cosine space is set in the collection configuration.
                    # The metadata copy keeps compatibility with older ChromaDB.
                    self._collection = self.client.get_or_create_collection(
                        name=self.collection_name,
                        configuration={"hnsw": {"space": "cosine"}},
                        metadata={"hnsw:space": "cosine"},
                    )
                except Exception as exc:
                    raise VectorStoreOperationError(
                        f"Could not create or open collection "
                        f"'{self.collection_name}': {exc}"
                    ) from exc
            return self._collection

    def add_chunks(self, embedded_chunks: Sequence[Mapping[str, object]]) -> int:
        """Store embedded chunks. Existing chunk IDs are updated (upsert).

        Args:
            embedded_chunks: Records with ``chunk_id``, ``filename``,
                ``page_number``, ``text`` and ``embedding``.

        Returns:
            Number of stored records.

        Raises:
            InvalidVectorInputError: A record is malformed or an embedding
                is not a 384-number sequence.
            VectorStoreOperationError: ChromaDB fails to store the data.
        """
        if isinstance(embedded_chunks, (str, bytes)) or not isinstance(
            embedded_chunks, Sequence
        ):
            raise InvalidVectorInputError(
                "embedded_chunks must be a sequence of chunk records."
            )

        if not embedded_chunks:
            logger.debug("add_chunks got no records; nothing to store.")
            return 0

        ids: list[str] = []
        documents: list[str] = []
        embeddings: list[list[float]] = []
        metadatas: list[dict[str, Any]] = []

        for index, chunk in enumerate(embedded_chunks):
            if not isinstance(chunk, Mapping):
                raise InvalidVectorInputError(
                    f"Chunk at index {index} is not a mapping."
                )

            chunk_id = chunk.get("chunk_id")
            if not isinstance(chunk_id, str) or not chunk_id.strip():
                raise InvalidVectorInputError(
                    f"Chunk at index {index} has a missing or empty chunk_id."
                )

            filename = chunk.get("filename")
            if not isinstance(filename, str) or not filename.strip():
                raise InvalidVectorInputError(
                    f"Chunk at index {index} has a missing or empty filename."
                )

            page_number = chunk.get("page_number")
            if (
                isinstance(page_number, bool)
                or not isinstance(page_number, int)
                or page_number <= 0
            ):
                raise InvalidVectorInputError(
                    f"Chunk at index {index} has an invalid page_number "
                    f"({page_number!r})."
                )

            text = chunk.get("text")
            if not isinstance(text, str) or not text.strip():
                raise InvalidVectorInputError(
                    f"Chunk at index {index} has a missing or empty text."
                )

            # document_id is optional, so older records keep working. When it
            # is given, it must be a non-empty string.
            document_id = chunk.get("document_id")
            if document_id is not None and (
                not isinstance(document_id, str) or not document_id.strip()
            ):
                raise InvalidVectorInputError(
                    f"Chunk at index {index} has an invalid document_id "
                    f"({document_id!r})."
                )

            section = chunk.get("section")
            if section is not None and not isinstance(section, str):
                raise InvalidVectorInputError(
                    f"Chunk at index {index} has an invalid section ({section!r})."
                )

            embedding = _validate_embedding(
                chunk.get("embedding"), f"Chunk at index {index} embedding"
            )

            ids.append(chunk_id)
            documents.append(text)
            embeddings.append(embedding)
            # Embedding vectors stay out of metadata.
            metadata: dict[str, Any] = {
                "filename": filename,
                "page_number": page_number,
            }
            if document_id is not None:
                metadata["document_id"] = document_id
            if section is not None and section.strip():
                metadata["section"] = section.strip()
            metadatas.append(metadata)

        try:
            self.collection.upsert(
                ids=ids,
                documents=documents,
                embeddings=embeddings,
                metadatas=metadatas,
            )
        except Exception as exc:
            raise VectorStoreOperationError(
                f"Could not store {len(ids)} chunk(s): {exc}"
            ) from exc

        logger.info("Stored %s chunk(s) in '%s'.", len(ids), self.collection_name)
        return len(ids)

    def search_chunks(
        self,
        query_embedding: Sequence[Real],
        top_k: int = 5,
        allowed_document_ids: Iterable[str] | None = None,
    ) -> list[SearchResult]:
        """Find the nearest chunks for a query embedding.

        Args:
            query_embedding: A 384-number vector, normally normalized.
            top_k: Maximum number of results. Must be a positive integer.
            allowed_document_ids: Optional server-computed document IDs. When
                given, ChromaDB filters with ``document_id $in`` before top-k.
                An empty list returns no results without querying ChromaDB.

        Returns:
            Results from nearest to farthest. Each result gives the text,
            filename, page number, chunk ID, cosine distance and similarity.
            An empty collection or no match gives an empty list.

        Raises:
            InvalidVectorInputError: The embedding, top_k, or document filter
                is invalid.
            VectorStoreOperationError: ChromaDB fails during the search.
        """
        query = _validate_embedding(query_embedding, "query_embedding")
        _validate_top_k(top_k)
        allowed_ids = _normalize_allowed_document_ids(allowed_document_ids)
        if allowed_ids is not None and not allowed_ids:
            logger.debug("Search skipped: no allowed document IDs.")
            return []

        try:
            query_options: dict[str, Any] = {
                "query_embeddings": [query],
                "n_results": top_k,
                "include": ["documents", "metadatas", "distances"],
            }
            if allowed_ids is not None:
                query_options["where"] = {
                    "document_id": {"$in": allowed_ids}
                }
            result = self.collection.query(**query_options)
        except Exception as exc:
            raise VectorStoreOperationError(f"Could not search chunks: {exc}") from exc

        # ChromaDB returns one inner list per query embedding. We sent one.
        ids = ((result.get("ids") or [[]]) or [[]])[0] or []
        texts = ((result.get("documents") or [[]]) or [[]])[0] or []
        metadatas = ((result.get("metadatas") or [[]]) or [[]])[0] or []
        distances = ((result.get("distances") or [[]]) or [[]])[0] or []

        matches: list[SearchResult] = []
        for chunk_id, text, metadata, distance in zip(
            ids, texts, metadatas, distances
        ):
            metadata = metadata or {}
            distance_value = float(distance)
            matches.append(
                SearchResult(
                    chunk_id=str(chunk_id),
                    text=str(text or ""),
                    filename=str(metadata.get("filename", "")),
                    page_number=int(metadata.get("page_number", 0)),
                    # Older records have no document_id; give an empty string.
                    document_id=str(metadata.get("document_id", "")),
                    section=str(metadata.get("section", "") or ""),
                    distance=distance_value,
                    # Cosine distance is 1 - cosine similarity.
                    similarity=1.0 - distance_value,
                )
            )

        logger.debug("Search returned %s chunk(s).", len(matches))
        return matches

    def delete_document(self, filename: str) -> int:
        """Delete every chunk of one PDF file.

        Args:
            filename: The stored PDF filename, for example ``handbook.pdf``.

        Returns:
            Number of deleted chunks. Zero means no match.

        Raises:
            InvalidVectorInputError: The filename is empty or not a string.
            VectorStoreOperationError: ChromaDB fails to delete.
        """
        if not isinstance(filename, str) or not filename.strip():
            raise InvalidVectorInputError("filename must be a non-empty string.")

        try:
            stored = self.collection.get(
                where={"filename": filename}, include=[]
            )
            ids = stored.get("ids") or []
            if not ids:
                logger.info("No chunks found for '%s'.", filename)
                return 0

            self.collection.delete(ids=ids)
        except Exception as exc:
            raise VectorStoreOperationError(
                f"Could not delete document '{filename}': {exc}"
            ) from exc

        logger.info("Deleted %s chunk(s) for '%s'.", len(ids), filename)
        return len(ids)

    def delete_document_by_id(self, document_id: str) -> int:
        """Delete every chunk of one uploaded document, by its document ID.

        This is safe when two files have the same filename: only the chunks
        with this exact ``document_id`` are removed.

        Args:
            document_id: The UUID string given at ingestion time.

        Returns:
            Number of deleted chunks. Zero means no match.

        Raises:
            InvalidVectorInputError: The ID is empty or not a string.
            VectorStoreOperationError: ChromaDB fails to delete.
        """
        if not isinstance(document_id, str) or not document_id.strip():
            raise InvalidVectorInputError(
                "document_id must be a non-empty string."
            )

        try:
            stored = self.collection.get(
                where={"document_id": document_id}, include=[]
            )
            ids = stored.get("ids") or []
            if not ids:
                logger.info("No chunks found for document '%s'.", document_id)
                return 0

            self.collection.delete(ids=ids)
        except Exception as exc:
            raise VectorStoreOperationError(
                f"Could not delete document '{document_id}': {exc}"
            ) from exc

        logger.info("Deleted %s chunk(s) for document '%s'.", len(ids), document_id)
        return len(ids)

    def get_collection_count(self) -> int:
        """Return the number of stored chunks.

        Raises:
            VectorStoreOperationError: ChromaDB fails to count.
        """
        try:
            return int(self.collection.count())
        except Exception as exc:
            raise VectorStoreOperationError(
                f"Could not count chunks: {exc}"
            ) from exc

    def clear_collection(self) -> None:
        """Delete all records by recreating the collection.

        This works even when the collection is only on disk and has not been
        loaded into memory yet, for example after an application restart.
        The count comes from the client, not from ``self._collection``.

        Raises:
            VectorStoreOperationError: ChromaDB fails to clear.
        """
        with self._lock:
            try:
                # Ask the client, so a collection on disk is also found.
                collection_names = {
                    entry.name if hasattr(entry, "name") else str(entry)
                    for entry in self.client.list_collections()
                }

                if self.collection_name in collection_names:
                    self.client.delete_collection(self.collection_name)
                    logger.debug(
                        "Deleted collection '%s'.", self.collection_name
                    )
                else:
                    logger.debug(
                        "Collection '%s' does not exist; nothing to delete.",
                        self.collection_name,
                    )

                # Drop the cached handle. The old object is not valid now.
                self._collection = None

                # Recreate an empty collection right away, so it is ready to use.
                _ = self.collection
            except Exception as exc:
                raise VectorStoreOperationError(
                    f"Could not clear collection '{self.collection_name}': {exc}"
                ) from exc

        logger.info("Cleared collection '%s'.", self.collection_name)


# Default store for the app. Tests create their own VectorStore with tmp paths.
_default_store = VectorStore()


def add_chunks(embedded_chunks: Sequence[Mapping[str, object]]) -> int:
    """Store embedded chunks in the default database (backend/chroma_db)."""
    return _default_store.add_chunks(embedded_chunks)


def search_chunks(
    query_embedding: Sequence[Real],
    top_k: int = 5,
    allowed_document_ids: Iterable[str] | None = None,
) -> list[SearchResult]:
    """Search the default database for the nearest chunks."""
    return _default_store.search_chunks(
        query_embedding,
        top_k,
        allowed_document_ids=allowed_document_ids,
    )


def delete_document(filename: str) -> int:
    """Delete one PDF's chunks from the default database."""
    return _default_store.delete_document(filename)


def delete_document_by_id(document_id: str) -> int:
    """Delete one document's chunks from the default database."""
    return _default_store.delete_document_by_id(document_id)


def get_collection_count() -> int:
    """Return the chunk count of the default database."""
    return _default_store.get_collection_count()


def clear_collection() -> None:
    """Clear the default database."""
    _default_store.clear_collection()
