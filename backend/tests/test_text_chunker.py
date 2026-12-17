"""Tests for app.services.text_chunker."""

import pytest

from app.services.text_chunker import TextChunker, chunk_pages


def make_page(text, filename="handbook.pdf", page_number=1):
    """Build a page record like extract_text_from_pdf() returns."""
    return {
        "filename": filename,
        "page_number": page_number,
        "text": text,
        "needs_ocr": not text.strip(),
        "warning": None,
    }


def test_short_page_gives_one_chunk():
    text = "Short HR page about leave policy."

    chunks = chunk_pages([make_page(text)], chunk_size=700, overlap=100)

    assert len(chunks) == 1
    assert chunks[0]["text"] == text
    assert all(chunk["text"] != "" for chunk in chunks)


def test_long_page_gives_multiple_chunks():
    text = "0123456789" * 300  # 3000 characters

    chunks = chunk_pages([make_page(text)], chunk_size=700, overlap=100)

    assert len(chunks) == 5
    assert [len(chunk["text"]) for chunk in chunks] == [700, 700, 700, 700, 600]
    assert all(len(chunk["text"]) <= 700 for chunk in chunks)
    # Confirm the chunks rebuild the page in order.
    assert chunks[0]["text"] == text[:700]
    assert chunks[1]["text"] == text[600:1300]
    assert chunks[4]["text"] == text[2400:]


def test_consecutive_chunks_overlap_correctly():
    text = "".join(str(i % 10) for i in range(2000))

    chunks = chunk_pages([make_page(text)], chunk_size=700, overlap=100)

    assert len(chunks) >= 3
    for current, following in zip(chunks, chunks[1:]):
        assert current["text"][-100:] == following["text"][:100]


def test_filename_and_page_number_are_preserved():
    pages = [
        make_page("Page one text. " * 100, filename="policy.pdf", page_number=1),
        make_page("Page two text.", filename="policy.pdf", page_number=2),
    ]

    chunks = chunk_pages(pages, chunk_size=700, overlap=100)

    assert all(chunk["filename"] == "policy.pdf" for chunk in chunks)
    assert {chunk["page_number"] for chunk in chunks} == {1, 2}
    assert len({chunk["chunk_id"] for chunk in chunks}) == len(chunks)
    assert chunks[0]["chunk_id"].startswith("policy.pdf::p1::c")


def test_multiple_pages_stay_separate():
    page_one = "A" * 700
    page_two = "B" * 700

    chunks = chunk_pages(
        [
            make_page(page_one, filename="a.pdf", page_number=1),
            make_page(page_two, filename="a.pdf", page_number=2),
        ],
        chunk_size=700,
        overlap=100,
    )

    assert len(chunks) == 2
    for chunk in chunks:
        # A chunk must contain text from one page only.
        assert set(chunk["text"]) in ({"A"}, {"B"})
    assert chunks[0]["page_number"] == 1
    assert chunks[1]["page_number"] == 2


def test_inserted_page_numbers_stay_with_their_text():
    chunks = chunk_pages(
        [
            make_page("First page ", filename="a.pdf", page_number=3),
            make_page("Second page", filename="a.pdf", page_number=4),
        ]
    )

    # Page text is normalized: a trailing space is dropped, the page number
    # still stays with its own text.
    assert [(chunk["page_number"], chunk["text"]) for chunk in chunks] == [
        (3, "First page"),
        (4, "Second page"),
    ]


def test_empty_pages_are_ignored():
    pages = [
        make_page("   \n\t  ", filename="a.pdf", page_number=1),
        make_page("", filename="a.pdf", page_number=2),
        make_page("Real text", filename="a.pdf", page_number=3),
    ]

    chunks = chunk_pages(pages)

    assert len(chunks) == 1
    assert chunks[0]["page_number"] == 3
    assert chunks[0]["text"] == "Real text"


def test_no_pages_returns_empty_list():
    assert chunk_pages([]) == []


@pytest.mark.parametrize(
    ("chunk_size", "overlap"),
    [
        (0, 0),
        (-10, 0),
        (700, -1),
        (700, 700),
        (700, 800),
        (100, 200),
    ],
)
def test_invalid_options_raise_value_error(chunk_size, overlap):
    with pytest.raises(ValueError):
        chunk_pages([make_page("Some text")], chunk_size=chunk_size, overlap=overlap)


def test_missing_filename_raises_value_error():
    page = {"page_number": 1, "text": "Some text"}

    with pytest.raises(ValueError, match="missing or empty filename"):
        chunk_pages([page])


@pytest.mark.parametrize("filename", ["", "   "])
def test_empty_filename_raises_value_error(filename):
    page = {"filename": filename, "page_number": 1, "text": "Some text"}

    with pytest.raises(ValueError, match="missing or empty filename"):
        chunk_pages([page])


def test_missing_page_number_raises_value_error():
    page = {"filename": "a.pdf", "text": "Some text"}

    with pytest.raises(ValueError, match="invalid page_number"):
        chunk_pages([page])


def test_zero_page_number_raises_value_error():
    page = {"filename": "a.pdf", "page_number": 0, "text": "Some text"}

    with pytest.raises(ValueError, match="invalid page_number"):
        chunk_pages([page])


@pytest.mark.parametrize("page_number", [-1, "2", True, False, 2.5, None])
def test_invalid_page_number_raises_value_error(page_number):
    page = {"filename": "a.pdf", "page_number": page_number, "text": "Text"}

    with pytest.raises(ValueError, match="invalid page_number"):
        chunk_pages([page])


def test_metadata_is_checked_even_for_an_empty_page():
    page = {"filename": "", "page_number": 1, "text": "   "}

    with pytest.raises(ValueError, match="filename"):
        chunk_pages([page])


def test_text_chunker_class_uses_its_options():
    chunker = TextChunker(chunk_size=50, overlap=10)

    chunks = chunker.chunk_pages([make_page("X" * 120)])

    assert [len(chunk["text"]) for chunk in chunks] == [50, 50, 40]
    assert chunker.split("short text") == ["short text"]
