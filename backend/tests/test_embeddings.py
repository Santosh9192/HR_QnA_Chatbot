"""Tests for app.services.embedding_service.

Unit tests for validation do not load the model. Model tests download and use
the real ``all-MiniLM-L6-v2`` model. If the model is not available (for
example, no network and no cache), those tests are skipped, not passed.
"""

import math

import pytest

pytest.importorskip("sentence_transformers")

from app.services import embedding_service
from app.services.embedding_service import (
    EMBEDDING_DIMENSION,
    MODEL_NAME,
    generate_chunk_embeddings,
    generate_embeddings,
    get_embedding_model,
)


@pytest.fixture(scope="module")
def model_available():
    """Skip the test if the real model cannot be loaded."""
    try:
        get_embedding_model()
    except Exception as exc:  # network, missing cache, or broken install
        pytest.skip(f"Embedding model '{MODEL_NAME}' unavailable: {exc}")
    return True


@pytest.mark.usefixtures("model_available")
def test_model_is_loaded_only_once():
    first = get_embedding_model()
    second = get_embedding_model()

    assert first is second


def test_empty_input_returns_empty_list(monkeypatch):
    # The model must not be loaded for empty input.
    def fail_if_called():
        raise AssertionError("The model must not load for empty input.")

    monkeypatch.setattr(embedding_service, "get_embedding_model", fail_if_called)

    assert generate_embeddings([]) == []


@pytest.mark.usefixtures("model_available")
def test_single_text_embedding():
    embeddings = generate_embeddings(["Annual leave is 20 days."])

    assert len(embeddings) == 1
    assert isinstance(embeddings[0], list)
    assert all(isinstance(value, float) for value in embeddings[0])


@pytest.mark.usefixtures("model_available")
def test_multiple_text_embeddings():
    texts = ["Annual leave policy", "Sick leave rules", "Working hours"]

    embeddings = generate_embeddings(texts)

    assert len(embeddings) == len(texts)
    # Different texts should not give the same vector.
    assert embeddings[0] != embeddings[1]


@pytest.mark.usefixtures("model_available")
def test_vector_dimension_is_384():
    embeddings = generate_embeddings(["One text", "Another text"])

    assert all(len(vector) == 384 for vector in embeddings)
    assert EMBEDDING_DIMENSION == 384


@pytest.mark.usefixtures("model_available")
def test_vectors_are_normalized():
    embeddings = generate_embeddings(["Leave policy", "Payroll dates"])

    for vector in embeddings:
        squared_length = sum(value * value for value in vector)
        assert math.isclose(squared_length, 1.0, abs_tol=1e-5)


@pytest.mark.parametrize(
    "texts",
    [
        "not a list",
        None,
        42,
        ("a", "b"),
    ],
)
def test_non_list_input_raises_type_error(texts):
    with pytest.raises(TypeError):
        generate_embeddings(texts)


@pytest.mark.parametrize(
    "texts",
    [
        ["valid text", 123],
        ["valid text", None],
        [""],
        ["   "],
        ["valid text", ""],
    ],
)
def test_invalid_items_raise_value_error(texts):
    with pytest.raises(ValueError):
        generate_embeddings(texts)


@pytest.mark.parametrize("batch_size", [0, -1, "10", None, True, 1.5])
def test_invalid_batch_size_raises_value_error(batch_size):
    with pytest.raises(ValueError):
        generate_embeddings(["Some text"], batch_size=batch_size)


@pytest.mark.usefixtures("model_available")
def test_chunk_metadata_is_preserved():
    chunks = [
        {
            "chunk_id": "handbook.pdf::p1::c1",
            "filename": "handbook.pdf",
            "page_number": 1,
            "text": "Annual leave is 20 days.",
        },
        {
            "chunk_id": "handbook.pdf::p2::c1",
            "filename": "handbook.pdf",
            "page_number": 2,
            "text": "Sick leave needs a doctor note.",
        },
    ]

    embedded = generate_chunk_embeddings(chunks)

    assert len(embedded) == len(chunks)
    for source, result in zip(chunks, embedded):
        assert result["chunk_id"] == source["chunk_id"]
        assert result["filename"] == source["filename"]
        assert result["page_number"] == source["page_number"]
        assert result["text"] == source["text"]
        assert len(result["embedding"]) == EMBEDDING_DIMENSION


@pytest.mark.usefixtures("model_available")
def test_document_id_is_preserved():
    chunks = [
        {
            "chunk_id": "doc-1::p1::c1",
            "document_id": "doc-1",
            "filename": "handbook.pdf",
            "page_number": 1,
            "text": "Annual leave is 20 days.",
        }
    ]

    embedded = generate_chunk_embeddings(chunks)

    assert embedded[0]["document_id"] == "doc-1"
    assert embedded[0]["chunk_id"] == "doc-1::p1::c1"


def test_invalid_document_id_is_rejected():
    for document_id in ("", "   ", 7, True):
        with pytest.raises(ValueError):
            generate_chunk_embeddings(
                [
                    {
                        "chunk_id": "a::p1::c1",
                        "document_id": document_id,
                        "filename": "a.pdf",
                        "page_number": 1,
                        "text": "Some text.",
                    }
                ]
            )


def test_chunk_validation_rejects_bad_records():
    with pytest.raises(ValueError):
        generate_chunk_embeddings([{"text": "No metadata"}])

    with pytest.raises(ValueError):
        generate_chunk_embeddings(
            [
                {
                    "chunk_id": "a::p1::c1",
                    "filename": "a.pdf",
                    "page_number": 1,
                    "text": "",
                }
            ]
        )


def test_empty_chunks_return_empty_list():
    assert generate_chunk_embeddings([]) == []
