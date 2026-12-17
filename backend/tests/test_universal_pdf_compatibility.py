"""Generic multi-company PDF compatibility tests.

Three synthetic companies use different headings, page layouts, policy
terminology and table styles. PDFs are built in memory with PyMuPDF. A
small lexical embedder replaces the real model, so the tests are fast and
deterministic and never touch the real documents or Chroma database.
"""

from __future__ import annotations

import hashlib
import json
import math
import re

import pytest

pytest.importorskip("chromadb")
pytest.importorskip("pymupdf")

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - depends on the environment
    import fitz  # type: ignore[no-redef]

from app.prompts.system_prompt import FALLBACK_ANSWER
from app.services.document_service import DocumentService
from app.services.ocr_service import OCRService
from app.services.rag_service import (
    STATUS_ANSWERED,
    STATUS_NO_EVIDENCE,
    STATUS_UNSUPPORTED,
    RAGService,
)
from app.services.retrieval_service import RetrievalService
from app.services.text_chunker import chunk_pages
from app.services.vector_store import EMBEDDING_DIMENSION, VectorStore

ACME = "acme.pdf"
BLUEWAVE = "bluewave.pdf"
GREENLEAF = "greenleaf.pdf"

COMPANY_DOCUMENTS = {
    ACME: [
        (
            "ACME MANUFACTURING EMPLOYEE HANDBOOK\n\n"
            "Section 1: Annual Leave\n"
            "Full-time employees receive 22 days of annual leave each "
            "calendar year.\n\n"
            "Section 2: Sick Leave\n"
            "Employees receive 10 paid sick days per year; a doctor's note "
            "is required after 3 consecutive days.\n\n"
            "Table 1: Leave Summary\n"
            "Policy Area    Entitlement    Notes\n"
            "Annual Leave    22 days    Calendar year\n"
            "Sick Leave    10 days    Doctor note after 3 days"
        ),
        (
            "Section 3: Remote Work\n"
            "Acme allows remote work 2 days per week after manager approval."
        ),
    ],
    BLUEWAVE: [
        (
            "BLUEWAVE TECH\n"
            "Remote Work Policy\n"
            "Bluewave employees may work remotely 3 days per week with "
            "manager approval.\n\n"
            "2.1 Equipment Allowance\n"
            "Bluewave provides a $500 home office allowance.\n\n"
            "3. Bereavement Leave\n"
            "Employees receive 5 paid bereavement days for the death of a "
            "family member."
        )
    ],
    GREENLEAF: [
        (
            "GreenLeaf Clinic\n"
            "Benefits Guide\n\n"
            "MEDICAL INSURANCE\n"
            "Employees working 30 or more hours per week are eligible for "
            "medical insurance.\n\n"
            "PROFESSIONAL CONDUCT\n"
            "- Harassment and discrimination are prohibited.\n"
            "- Employees must protect confidential patient information."
        ),
        (
            "GreenLeaf Clinic\n"
            "Paid Time Off\n"
            "Employees accrue 18 days of paid time off (PTO) each year."
        ),
    ],
}

# A deterministic bag-of-words vocabulary, with no hash collisions.
VOCABULARY = sorted(
    {
        token
        for pages in COMPANY_DOCUMENTS.values()
        for page in pages
        for token in re.findall(r"[a-z0-9]+", page.lower())
        if len(token) >= 3 or token.isdigit()
    }
)
VOCAB_INDEX = {token: index for index, token in enumerate(VOCABULARY)}
UNKNOWN_INDEX = EMBEDDING_DIMENSION - 1
assert len(VOCAB_INDEX) < UNKNOWN_INDEX


TEST_STOPWORDS = {
    "the", "and", "for", "with", "are", "this", "that", "from",
    "have", "will", "each", "per", "also", "can", "may", "must",
    "not", "you", "your", "what", "how", "many", "does", "is",
    "in", "of", "to", "a", "an", "or", "on", "by", "at", "as",
}


def embed_texts(texts):
    """Return one normalized lexical vector per text."""
    vectors = []
    for text in texts:
        vector = [0.0] * EMBEDDING_DIMENSION
        for token in re.findall(r"[a-z0-9]+", text.lower()):
            if token in TEST_STOPWORDS:
                continue
            if len(token) < 3 and not token.isdigit():
                continue
            index = VOCAB_INDEX.get(token, UNKNOWN_INDEX)
            vector[index] += 1.0
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        vectors.append([value / norm for value in vector])
    return vectors


def embed_chunks(chunks):
    vectors = embed_texts([str(chunk["text"]) for chunk in chunks])
    return [
        {**chunk, "embedding": vector}
        for chunk, vector in zip(chunks, vectors)
    ]


def make_pdf(pages):
    document = fitz.open()
    try:
        for text in pages:
            page = document.new_page()
            page.insert_textbox(
                fitz.Rect(50, 50, 550, 760), text, fontsize=10
            )
        return document.tobytes()
    finally:
        document.close()


def structured(claims, conflict=False):
    return json.dumps({"conflict": conflict, "claims": claims})


def passage_blocks(message):
    """Return (passage number, block text) pairs from the user message."""
    blocks = re.findall(
        r"\[Passage (\d+)\]\n(.*?)(?=\n\n\[Passage \d+\]|\n\nText between|\Z)",
        message,
        flags=re.S,
    )
    return [(int(number), block) for number, block in blocks]


class MessageAwareLLM:
    """Return a claim only when the expected fact is in the sent evidence."""

    def __init__(self, needle, claim_text):
        self.needle = needle
        self.claim_text = claim_text
        self.calls = []

    def generate(self, messages, json_mode=False):
        self.calls.append(messages)
        message = messages[-1]["content"]
        for number, block in passage_blocks(message):
            if self.needle.lower() in block.lower():
                return structured(
                    [{"text": self.claim_text, "passages": [number]}]
                )
        return structured([])


class ConflictLLM:
    """Return one claim for each conflicting value."""

    def __init__(self, first, second):
        self.first = first
        self.second = second
        self.calls = []

    def generate(self, messages, json_mode=False):
        self.calls.append(messages)
        message = messages[-1]["content"]
        claims = []
        for needle, claim_text in (self.first, self.second):
            for number, block in passage_blocks(message):
                if needle.lower() in block.lower():
                    claims.append(
                        {"text": claim_text, "passages": [number]}
                    )
                    break
        return structured(claims, conflict=len(claims) == 2)


class FixedLLM:
    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def generate(self, messages, json_mode=False):
        self.calls.append(messages)
        return self.answer


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    root = tmp_path_factory.mktemp("universal_pdfs")
    store = VectorStore(
        persist_dir=root / "chroma", collection_name="universal_hr_test"
    )
    service = DocumentService(
        documents_dir=root / "documents",
        vector_store=store,
        embedder=embed_chunks,
        ocr=OCRService(enabled=False),
        chunk_size=300,
        overlap=50,
    )
    document_ids = {}
    for filename, pages in COMPANY_DOCUMENTS.items():
        result = service.ingest_pdf(make_pdf(pages), filename)
        assert result["status"] == "completed"
        document_ids[filename] = result["document_id"]

    chunks = []
    for document_id in document_ids.values():
        stored = store.collection.get(
            where={"document_id": document_id},
            include=["documents", "metadatas"],
        )
        for text, metadata in zip(stored["documents"], stored["metadatas"]):
            chunks.append({"text": text, "metadata": metadata})

    retrieval = RetrievalService(
        vector_store=store,
        embedder=embed_texts,
        top_k=6,
        min_similarity=0.05,
    )
    return {
        "store": store,
        "retrieval": retrieval,
        "document_ids": document_ids,
        "all_ids": list(document_ids.values()),
        "chunks": chunks,
    }


# ---------------------------------------------------------------------------
# Ingestion and metadata
# ---------------------------------------------------------------------------


def test_chunk_metadata_keeps_company_section_and_page_information(library):
    chunks = library["chunks"]

    assert all(chunk["metadata"]["document_id"] for chunk in chunks)
    assert all(chunk["metadata"]["filename"] for chunk in chunks)
    assert all(chunk["metadata"]["page_number"] >= 1 for chunk in chunks)
    assert all(isinstance(chunk["metadata"].get("section"), str) for chunk in chunks)

    acme_sections = {
        chunk["metadata"].get("section")
        for chunk in chunks
        if chunk["metadata"]["filename"] == ACME
    }
    assert "Section 1: Annual Leave" in acme_sections
    assert "Table 1: Leave Summary" in acme_sections

    bluewave_sections = {
        chunk["metadata"].get("section")
        for chunk in chunks
        if chunk["metadata"]["filename"] == BLUEWAVE
    }
    assert "3. Bereavement Leave" in bluewave_sections

    greenleaf_sections = {
        chunk["metadata"].get("section")
        for chunk in chunks
        if chunk["metadata"]["filename"] == GREENLEAF
    }
    assert "MEDICAL INSURANCE" in greenleaf_sections
    assert "PROFESSIONAL CONDUCT" in greenleaf_sections


def test_table_rows_keep_values_together_in_a_generic_pdf(library):
    rows = [
        chunk["text"]
        for chunk in library["chunks"]
        if chunk["metadata"]["filename"] == ACME
        and "Leave Summary" in chunk["text"]
    ]
    assert rows
    text = " ".join(rows)
    assert "Annual Leave    22 days    Calendar year" in text
    assert "Sick Leave    10 days    Doctor note after 3 days" in text


def test_semicolon_clauses_stay_separate_when_they_do_not_fit_together():
    text = (
        "Employees receive twenty days of annual leave each calendar year; "
        "employees receive ten days of sick leave each calendar year."
    )
    chunks = chunk_pages(
        [{"filename": "policy.pdf", "page_number": 1, "text": text}],
        chunk_size=80,
        overlap=0,
    )

    assert len(chunks) == 2
    assert "annual leave" in chunks[0]["text"]
    assert "sick leave" not in chunks[0]["text"]
    assert "sick leave" in chunks[1]["text"]
    assert "annual leave" not in chunks[1]["text"]


# ---------------------------------------------------------------------------
# Accuracy across three different companies
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "question,filename,needle,claim_text,expected_value,page",
    [
        (
            "How many annual leave days does Acme provide?",
            ACME,
            "Full-time employees receive 22 days",
            "Full-time employees receive 22 days of annual leave each "
            "calendar year.",
            "22 days",
            1,
        ),
        (
            "How many paid bereavement days does Bluewave provide?",
            BLUEWAVE,
            "5 paid bereavement days",
            "Employees receive 5 paid bereavement days for the death of a "
            "family member.",
            "5 paid bereavement days",
            1,
        ),
        (
            "When are employees eligible for medical insurance at GreenLeaf?",
            GREENLEAF,
            "30 or more hours per week",
            "Employees working 30 or more hours per week are eligible for "
            "medical insurance.",
            "30 or more hours per week",
            1,
        ),
        (
            "How many PTO days does GreenLeaf offer?",
            GREENLEAF,
            "18 days of paid time off",
            "Employees accrue 18 days of paid time off (PTO) each year.",
            "18 days",
            2,
        ),
        (
            "According to the leave summary table, how many sick leave days "
            "are listed for Acme?",
            ACME,
            "Sick Leave    10 days",
            "Sick Leave 10 days Doctor note after 3 days.",
            "10 days",
            1,
        ),
    ],
    ids=[
        "acme-annual-leave",
        "bluewave-bereavement",
        "greenleaf-insurance",
        "greenleaf-pto",
        "acme-table",
    ],
)
def test_each_company_answer_uses_its_own_pdf_and_page(
    library,
    question,
    filename,
    needle,
    claim_text,
    expected_value,
    page,
):
    llm = MessageAwareLLM(needle, claim_text)
    rag = RAGService(retrieval=library["retrieval"], llm=llm)

    response = rag.answer(question, allowed_document_ids=library["all_ids"])

    assert response["status"] == STATUS_ANSWERED
    assert expected_value in response["answer"]
    assert f"{filename}, page {page}" in response["answer"]
    assert [
        (source["filename"], source["page"]) for source in response["sources"]
    ] == [(filename, page)]


def test_conflicting_company_values_name_both_sources(library):
    llm = ConflictLLM(
        (
            "Acme allows remote work 2 days per week",
            "Acme allows remote work 2 days per week after manager approval.",
        ),
        (
            "Bluewave employees may work remotely 3 days per week",
            "Bluewave employees may work remotely 3 days per week with "
            "manager approval.",
        ),
    )
    rag = RAGService(retrieval=library["retrieval"], llm=llm)

    response = rag.answer(
        "How many days per week may employees work remotely?",
        allowed_document_ids=library["all_ids"],
    )

    assert response["status"] == STATUS_ANSWERED
    assert response["answer"].startswith("The documents conflict:")
    assert f"{ACME}, page 2" in response["answer"]
    assert f"{BLUEWAVE}, page 1" in response["answer"]
    assert {
        (source["filename"], source["page"]) for source in response["sources"]
    } == {(ACME, 2), (BLUEWAVE, 1)}


# ---------------------------------------------------------------------------
# Missing, irrelevant and fabricated answers
# ---------------------------------------------------------------------------


def test_missing_policy_returns_the_exact_fallback(library):
    llm = MessageAwareLLM("pet insurance coverage", "Pet insurance is free.")
    rag = RAGService(retrieval=library["retrieval"], llm=llm)

    response = rag.answer(
        "What is the company policy on pet insurance?",
        allowed_document_ids=library["all_ids"],
    )

    assert response["answer"] == FALLBACK_ANSWER
    assert response["sources"] == []
    assert response["status"] == STATUS_NO_EVIDENCE


def test_irrelevant_question_returns_fallback_without_llm_call(library):
    llm = MessageAwareLLM("Paris", "Paris is the capital of France.")
    rag = RAGService(retrieval=library["retrieval"], llm=llm)

    response = rag.answer(
        "What is the capital of France?",
        allowed_document_ids=library["all_ids"],
    )

    assert response["answer"] == FALLBACK_ANSWER
    assert response["sources"] == []
    assert response["status"] == STATUS_NO_EVIDENCE
    assert llm.calls == []


def test_incorrect_citation_value_returns_the_exact_fallback(library):
    llm = FixedLLM(
        structured(
            [
                {
                    "text": "Employees receive 45 days of annual leave each "
                    "calendar year.",
                    "passages": [1],
                }
            ]
        )
    )
    rag = RAGService(retrieval=library["retrieval"], llm=llm)

    response = rag.answer(
        "How many annual leave days does Acme provide?",
        allowed_document_ids=library["all_ids"],
    )

    assert response["answer"] == FALLBACK_ANSWER
    assert response["sources"] == []
    assert response["status"] == STATUS_UNSUPPORTED
    assert "45 days" not in response["answer"]


def test_fabricated_passage_number_is_rejected(library):
    llm = FixedLLM(
        structured(
            [
                {
                    "text": "Employees accrue 18 days of paid time off (PTO) "
                    "each year.",
                    "passages": [99],
                }
            ]
        )
    )
    rag = RAGService(retrieval=library["retrieval"], llm=llm)

    response = rag.answer(
        "How many PTO days does GreenLeaf offer?",
        allowed_document_ids=library["all_ids"],
    )

    assert response["answer"] == FALLBACK_ANSWER
    assert response["sources"] == []
    assert response["status"] == STATUS_UNSUPPORTED


# ---------------------------------------------------------------------------
# Unauthorized document filtering
# ---------------------------------------------------------------------------


def test_unauthorized_company_chunks_never_reach_the_llm(library):
    llm = MessageAwareLLM(
        "Acme allows remote work 2 days per week",
        "Acme allows remote work 2 days per week after manager approval.",
    )
    rag = RAGService(retrieval=library["retrieval"], llm=llm)
    allowed = [library["document_ids"][ACME]]

    response = rag.answer(
        "How many days per week may employees work remotely?",
        allowed_document_ids=allowed,
    )

    assert response["status"] == STATUS_ANSWERED
    assert [source["filename"] for source in response["sources"]] == [ACME]
    sent = "\n".join(str(message["content"]) for message in llm.calls[0])
    assert "Bluewave" not in sent
    assert "3 days per week" not in sent
    assert "GreenLeaf" not in sent


def test_question_without_allowed_document_returns_fallback(library):
    llm = MessageAwareLLM(
        "5 paid bereavement days",
        "Employees receive 5 paid bereavement days for the death of a family "
        "member.",
    )
    rag = RAGService(retrieval=library["retrieval"], llm=llm)

    response = rag.answer(
        "What bereavement support does Bluewave give?",
        allowed_document_ids=[library["document_ids"][ACME]],
    )

    assert response["answer"] == FALLBACK_ANSWER
    assert response["sources"] == []
    assert llm.calls == []
