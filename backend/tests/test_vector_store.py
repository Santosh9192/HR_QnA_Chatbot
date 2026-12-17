"""Tests for app.services.vector_store.

Every test uses its own ChromaDB folder inside pytest's tmp_path, so the real
backend/chroma_db data is never touched.
"""

import pytest

pytest.importorskip("chromadb")

from app.services.vector_store import (  # noqa: E402
    EMBEDDING_DIMENSION,
    InvalidVectorInputError,
    VectorStore,
)


@pytest.fixture()
def store(tmp_path):
    """A fresh store in a temporary folder."""
    return VectorStore(
        persist_dir=tmp_path / "chroma",
        collection_name="test_hr_documents",
    )


def make_embedding(position=0):
    """Make a 384-dimension unit vector with 1.0 at one position."""
    vector = [0.0] * EMBEDDING_DIMENSION
    vector[position] = 1.0
    return vector


def make_chunk(
    chunk_id="handbook.pdf::p1::c1",
    filename="handbook.pdf",
    page_number=1,
    text="Annual leave is 20 days.",
    embedding=None,
):
    return {
        "chunk_id": chunk_id,
        "filename": filename,
        "page_number": page_number,
        "text": text,
        "embedding": make_embedding() if embedding is None else embedding,
    }


def test_collection_initialization(store):
    assert store.collection.name == "test_hr_documents"
    assert store.collection.configuration["hnsw"]["space"] == "cosine"
    assert store.get_collection_count() == 0


def test_add_one_chunk(store):
    added = store.add_chunks([make_chunk()])

    assert added == 1
    assert store.get_collection_count() == 1


def test_add_multiple_chunks(store):
    chunks = [
        make_chunk(chunk_id=f"a.pdf::p1::c{number}", text=f"Text {number}", embedding=make_embedding(number))
        for number in range(3)
    ]

    added = store.add_chunks(chunks)

    assert added == 3
    assert store.get_collection_count() == 3


def test_duplicate_chunk_ids_are_updated_not_duplicated(store):
    original = make_chunk(text="Old text", embedding=make_embedding(0))
    store.add_chunks([original])

    updated = make_chunk(text="Updated text", embedding=make_embedding(1))
    store.add_chunks([updated])

    assert store.get_collection_count() == 1
    result = store.search_chunks(make_embedding(1), top_k=1)[0]
    assert result["chunk_id"] == original["chunk_id"]
    assert result["text"] == "Updated text"
    assert result["filename"] == "handbook.pdf"
    assert result["page_number"] == 1


def test_search_finds_relevant_chunks(store):
    store.add_chunks(
        [
            make_chunk(
                chunk_id="leave.pdf::p1::c1",
                filename="leave.pdf",
                text="Annual leave policy",
                embedding=make_embedding(0),
            ),
            make_chunk(
                chunk_id="pay.pdf::p1::c1",
                filename="pay.pdf",
                text="Payroll dates",
                embedding=make_embedding(1),
            ),
        ]
    )

    results = store.search_chunks(make_embedding(0), top_k=2)

    assert len(results) == 2
    assert results[0]["chunk_id"] == "leave.pdf::p1::c1"
    assert results[0]["text"] == "Annual leave policy"
    assert results[0]["distance"] == pytest.approx(0.0, abs=1e-6)
    assert results[0]["similarity"] == pytest.approx(1.0, abs=1e-6)
    assert results[0]["distance"] <= results[1]["distance"]


def test_metadata_is_preserved(store):
    store.add_chunks(
        [make_chunk(chunk_id="policy.pdf::p7::c2", filename="policy.pdf", page_number=7)]
    )

    result = store.search_chunks(make_embedding(0), top_k=1)[0]

    assert result["chunk_id"] == "policy.pdf::p7::c2"
    assert result["filename"] == "policy.pdf"
    assert result["page_number"] == 7
    # The embedding must not be stored in metadata.
    stored = store.collection.get(ids=["policy.pdf::p7::c2"])
    assert stored["metadatas"][0] == {"filename": "policy.pdf", "page_number": 7}


def test_empty_collection_returns_empty_results(store):
    assert store.search_chunks(make_embedding(0), top_k=5) == []


def test_clear_collection_returns_empty_results(store):
    store.add_chunks([make_chunk()])
    store.clear_collection()

    assert store.get_collection_count() == 0
    assert store.search_chunks(make_embedding(0)) == []


def test_delete_document(store):
    store.add_chunks(
        [
            make_chunk(chunk_id="a.pdf::p1::c1", filename="a.pdf"),
            make_chunk(chunk_id="a.pdf::p2::c1", filename="a.pdf", page_number=2),
            make_chunk(chunk_id="b.pdf::p1::c1", filename="b.pdf"),
        ]
    )

    deleted = store.delete_document("a.pdf")

    assert deleted == 2
    assert store.get_collection_count() == 1
    remaining = store.search_chunks(make_embedding(0), top_k=10)
    assert [result["filename"] for result in remaining] == ["b.pdf"]
    assert store.delete_document("missing.pdf") == 0


def test_clear_collection(store):
    store.add_chunks([make_chunk(chunk_id=f"a.pdf::p1::c{n}") for n in range(3)])
    assert store.get_collection_count() == 3

    store.clear_collection()

    assert store.get_collection_count() == 0
    # The collection must still be usable after clearing.
    assert store.add_chunks([make_chunk()]) == 1
    assert store.get_collection_count() == 1


def test_clear_collection_after_restart_without_loading(tmp_path):
    # A collection can exist on disk while a new store instance has not
    # loaded it into memory yet. This is the state after an app restart.
    persist_dir = tmp_path / "chroma"
    first = VectorStore(persist_dir=persist_dir, collection_name="restart_docs")
    first.add_chunks([make_chunk(chunk_id=f"a.pdf::p1::c{n}") for n in range(3)])
    assert first.get_collection_count() == 3

    second = VectorStore(persist_dir=persist_dir, collection_name="restart_docs")
    assert second._collection is None  # The collection is not loaded yet.

    second.clear_collection()

    assert second.get_collection_count() == 0
    # The collection exists again and accepts new records.
    assert second.add_chunks([make_chunk()]) == 1
    assert second.get_collection_count() == 1


def test_invalid_embedding_dimensions_on_add(store):
    with pytest.raises(InvalidVectorInputError):
        store.add_chunks([make_chunk(embedding=[0.1, 0.2, 0.3])])

    with pytest.raises(InvalidVectorInputError):
        store.add_chunks([make_chunk(embedding=[0.1] * 383)])


def test_invalid_embedding_dimensions_on_search(store):
    store.add_chunks([make_chunk()])

    with pytest.raises(InvalidVectorInputError):
        store.search_chunks([0.0] * 10)

    with pytest.raises(InvalidVectorInputError):
        store.search_chunks("not a vector")


@pytest.mark.parametrize("top_k", [0, -1, "5", None, True, 2.5])
def test_invalid_top_k(store, top_k):
    store.add_chunks([make_chunk()])

    with pytest.raises(InvalidVectorInputError):
        store.search_chunks(make_embedding(0), top_k=top_k)


def test_invalid_chunk_metadata(store):
    with pytest.raises(InvalidVectorInputError):
        store.add_chunks(
            [
                {
                    "chunk_id": "",
                    "filename": "a.pdf",
                    "page_number": 1,
                    "text": "Text",
                    "embedding": make_embedding(0),
                }
            ]
        )

    with pytest.raises(InvalidVectorInputError):
        store.add_chunks(
            [
                {
                    "chunk_id": "a.pdf::p1::c1",
                    "filename": "a.pdf",
                    "page_number": 0,
                    "text": "Text",
                    "embedding": make_embedding(0),
                }
            ]
        )


@pytest.mark.parametrize("document_id", ["", "   ", 7, True])
def test_invalid_document_id_is_rejected(store, document_id):
    chunk = make_chunk()
    chunk["document_id"] = document_id

    with pytest.raises(InvalidVectorInputError):
        store.add_chunks([chunk])


def test_search_result_includes_document_id(store):
    chunk = make_chunk()
    chunk["document_id"] = "doc-1234"
    store.add_chunks([chunk])

    result = store.search_chunks(make_embedding(0), top_k=1)[0]

    assert result["document_id"] == "doc-1234"
    # The citation data is still there.
    assert result["filename"] == "handbook.pdf"
    assert result["page_number"] == 1


def test_search_result_without_document_id_gives_empty_string(store):
    store.add_chunks([make_chunk()])

    result = store.search_chunks(make_embedding(0), top_k=1)[0]

    assert result["document_id"] == ""
