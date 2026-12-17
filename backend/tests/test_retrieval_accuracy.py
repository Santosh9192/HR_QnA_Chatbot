"""Regression tests for the six retrieval answers reported on the real handbook.

The text of each passage is copied from ``Employee_Handbook.pdf`` page text.
Retrieval and the LLM are fakes, so the test is deterministic and needs no
model or database. The tests check the chunker, the evidence selection and the
answer and citation that the RAG service builds.
"""

import json

import pytest

from app.prompts.system_prompt import FALLBACK_ANSWER
from app.services.rag_service import (
    STATUS_ANSWERED,
    STATUS_NO_EVIDENCE,
    STATUS_UNSUPPORTED,
    RAGService,
    build_evidence_message,
    select_evidence_text,
)
from app.services.text_chunker import chunk_pages

HANDBOOK = "Employee_Handbook.pdf"
DOC_ID = "doc-handbook"

# Real sentences from Employee_Handbook.pdf, with their real pages.
PROBATION_PAGE = 9
PROBATION_TEXT = (
    "Responsibilities. During the probationary period, the employee will be "
    "evaluated by the supervisor at 30, 90, and 180 days. An employee must "
    "complete the probationary period before being considered for other "
    "positions unless management waives that requirement. For employees "
    "working within the initial 180-day probationary period, HACAP reserves "
    "the right to terminate employment without the option of leave."
)

FULL_TIME_PAGE = 13
FULL_TIME_TEXT = (
    "Full-Time, Full Status. Employees are considered full-time/full-status "
    "if they are regularly scheduled to work 40 hours per week year round and "
    "have successfully completed their probationary period. Full-time "
    "employees are eligible to participate in HACAP’s benefits programs as "
    "long as all specific program requirements are met."
)

OVERTIME_PAGE = 15
OVERTIME_TEXT = (
    "Overtime All overtime work must receive the supervisor’s prior "
    "authorization. Overtime is paid to all non-exempt employees in "
    "accordance with federal and state wage and hour restrictions (hours "
    "worked over 40 hours in a week). Overtime pay is based on actual hours "
    "worked."
)

BEREAVEMENT_PAGE = 17
BEREAVEMENT_TEXT = (
    "HACAP’s intention is to provide paid bereavement leave to employees who "
    "experience the loss of a family member as follows; Absence due to death "
    "of family members shall be paid in full not to exceed three days for "
    "parent, stepparent, child, spouse, brother, sister or stepchild; One day "
    "shall be paid in full for son in law, daughter in law, mother in law, "
    "father in law, aunt, uncle, grandchildren, and grandparents."
)

PROBATION_PERIOD_PAGE = 8
PROBATION_PERIOD_TEXT = (
    "Probationary Period All new and rehired employees, or currently "
    "employed persons transferring into a position requiring a different "
    "classification description, must serve the first 180 calendar days of "
    "that position on a probationary basis."
)

PROBATION_STATUS_PAGE = 13
PROBATION_STATUS_TEXT = (
    "Probationary Status. All new employees shall be considered probationary "
    "for one hundred eighty (180) days during which time said employees may "
    "be discharged at the discretion of HACAP."
)

PAID_RELEASE_PAGE = 16
PAID_RELEASE_TEXT = (
    "Paid Release is available to all employees with the following status: "
    "probationary /full-status, full-time/full status, and regular "
    "part-time/full status employees. Upon termination of employment, "
    "employees will be paid for unused paid release time that has been earned "
    "through the last day of work."
)

REVIEW_PAGE = 26
REVIEW_TEXT = (
    "Generally, formal performance reviews are conducted annually. These "
    "reviews include a written performance appraisal and discussion between "
    "the employee and the supervisor about job performance and expectations "
    "for the coming year. Seniority is determined by the length of an "
    "employee’s continuous service."
)

INSURANCE_PAGE = 18
INSURANCE_TEXT = (
    "Medical, Dental, and Vision Insurance Employees working 30 hours or more "
    "are eligible for HACAP health and dental plans. This benefit is "
    "available the first of the month after 30 days of successful employment. "
    "Wellmark is the health insurance provider with three tiers of coverage."
)


def make_passage(text, page_number, document_id=DOC_ID, filename=HANDBOOK):
    return {
        "document_id": document_id,
        "filename": filename,
        "page_number": page_number,
        "similarity": 0.7,
        "text": text,
    }


def structured(claims):
    return json.dumps({"conflict": False, "claims": claims})


def claim(text, index):
    return {"text": text, "passages": [index]}


class FakeRetrieval:
    def __init__(self, passages):
        self.passages = passages
        self.calls = []

    def retrieve(self, question, top_k=None, allowed_document_ids=None):
        self.calls.append((question, top_k, allowed_document_ids))
        return {
            "question": question,
            "passages": self.passages,
            "status": "ok" if self.passages else "no_results",
            "top_k": top_k or 4,
            "min_similarity": 0.4,
        }


class FakeLLM:
    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def generate(self, messages, json_mode=False):
        self.calls.append(messages)
        return self.answer


def answer_question(question, passages, claims):
    llm = FakeLLM(structured(claims))
    service = RAGService(retrieval=FakeRetrieval(passages), llm=llm)
    return service.answer(question), llm


# ---------------------------------------------------------------------------
# The six reported questions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "question,text,page,claim_text,expected",
    [
        (
            "How frequently are employees evaluated during probation?",
            PROBATION_TEXT,
            PROBATION_PAGE,
            "Employees are evaluated by the supervisor at 30, 90, and 180 days.",
            "30, 90, and 180 days",
        ),
        (
            "How many hours per week is a full-time employee scheduled to work?",
            FULL_TIME_TEXT,
            FULL_TIME_PAGE,
            "Full-time employees are scheduled to work 40 hours per week year round.",
            "40 hours per week",
        ),
        (
            "Who must authorize overtime?",
            OVERTIME_TEXT,
            OVERTIME_PAGE,
            "All overtime work must receive the supervisor’s prior authorization.",
            "prior authorization",
        ),
        (
            "How many days of bereavement leave are provided for the death of a parent?",
            BEREAVEMENT_TEXT,
            BEREAVEMENT_PAGE,
            "Bereavement leave is paid in full for three days for the death of a parent.",
            "three days for the death of a parent",
        ),
        (
            "How often are formal performance reviews conducted?",
            REVIEW_TEXT,
            REVIEW_PAGE,
            "Formal performance reviews are conducted annually.",
            "conducted annually",
        ),
        (
            "When are health and dental insurance benefits available?",
            INSURANCE_TEXT,
            INSURANCE_PAGE,
            "Health and dental coverage is available the first of the month "
            "after 30 days of successful employment.",
            "the first of the month after 30 days",
        ),
    ],
)
def test_reported_question_is_answered_with_the_right_page(
    question, text, page, claim_text, expected
):
    response, _ = answer_question(
        question, [make_passage(text, page)], [claim(claim_text, 1)]
    )

    assert response["status"] == STATUS_ANSWERED
    assert expected in response["answer"]
    assert f"{HANDBOOK}, page {page}" in response["answer"]
    assert [(source["filename"], source["page"]) for source in response["sources"]] == [
        (HANDBOOK, page)
    ]


def test_probation_question_keeps_only_the_most_relevant_citation():
    passages = [
        make_passage(PROBATION_PERIOD_TEXT, PROBATION_PERIOD_PAGE),
        make_passage(PROBATION_STATUS_TEXT, PROBATION_STATUS_PAGE),
    ]
    claims = [
        claim("The probationary period is 180 calendar days.", 1),
        claim("New employees are considered probationary for 180 days.", 2),
    ]

    response, _ = answer_question(
        "How many days is the probationary period?", passages, claims
    )

    assert response["status"] == STATUS_ANSWERED
    assert "180" in response["answer"]
    assert [(source["filename"], source["page"]) for source in response["sources"]] == [
        (HANDBOOK, PROBATION_PERIOD_PAGE)
    ]
    assert f"page {PROBATION_STATUS_PAGE}" not in response["answer"]


def test_probation_single_claim_with_two_pages_keeps_one_citation():
    passages = [
        make_passage(PROBATION_PERIOD_TEXT, PROBATION_PERIOD_PAGE),
        make_passage(PROBATION_STATUS_TEXT, PROBATION_STATUS_PAGE),
    ]

    response, _ = answer_question(
        "How many days is the probationary period?",
        passages,
        [
            {
                "text": "The probationary period is 180 calendar days.",
                "passages": [1, 2],
            }
        ],
    )

    assert response["status"] == STATUS_ANSWERED
    assert [(source["filename"], source["page"]) for source in response["sources"]] == [
        (HANDBOOK, PROBATION_PERIOD_PAGE)
    ]
    assert f"page {PROBATION_STATUS_PAGE}" not in response["answer"]


def test_bereavement_question_drops_unrelated_paid_release_citation():
    passages = [
        make_passage(BEREAVEMENT_TEXT, BEREAVEMENT_PAGE),
        make_passage(PAID_RELEASE_TEXT, PAID_RELEASE_PAGE),
    ]
    claims = [
        claim(
            "Bereavement leave is paid in full for three days for the death "
            "of a parent.",
            1,
        ),
        claim(
            "Employees will be paid for unused paid release time that has "
            "been earned through the last day of work.",
            2,
        ),
    ]

    response, _ = answer_question(
        "How many paid bereavement leave days are provided for the death of a parent?",
        passages,
        claims,
    )

    assert response["status"] == STATUS_ANSWERED
    assert "three days" in response["answer"]
    assert "unused paid release" not in response["answer"]
    assert [(source["filename"], source["page"]) for source in response["sources"]] == [
        (HANDBOOK, BEREAVEMENT_PAGE)
    ]


def test_remote_work_sentence_from_the_prompt_example_is_not_accepted():
    # The local model copied this sentence from the old prompt example. It is
    # not in the handbook, so it must never become an answer or a citation.
    probation_offense = make_passage(
        "2. Second Offense – Employment will be terminated. 3. Employees who "
        "are in their probationary period will have their employment "
        "terminated at the first offense.",
        21,
    )
    response, _ = answer_question(
        "How frequently are employees evaluated during probation?",
        [probation_offense],
        [claim("Employees may work remotely 3 days per week.", 1)],
    )

    assert response["answer"] == FALLBACK_ANSWER
    assert response["sources"] == []
    assert response["status"] == STATUS_UNSUPPORTED


def test_evidence_message_holds_no_concrete_policy_example():
    message = build_evidence_message(
        "How frequently are employees evaluated during probation?",
        [make_passage(PROBATION_TEXT, PROBATION_PAGE)],
    )

    # A small model copies an example with real policy values. The message
    # must describe the JSON shape only.
    assert "work remotely" not in message
    assert "days per week" not in message
    assert '"conflict": false' in message


# ---------------------------------------------------------------------------
# Evidence selection
# ---------------------------------------------------------------------------


def test_evidence_selection_keeps_the_probation_evaluation_sentence():
    selected = select_evidence_text(
        "How frequently are employees evaluated during probation?",
        PROBATION_TEXT + " " + PROBATION_TEXT,
    )

    assert "evaluated by the supervisor at 30, 90, and 180 days" in selected
    assert len(selected) < len(PROBATION_TEXT) * 2


def test_evidence_selection_keeps_the_parent_value_not_the_in_law_value():
    selected = select_evidence_text(
        "How many days of bereavement leave are provided for the death of a parent?",
        BEREAVEMENT_TEXT,
    )

    assert "three days for parent" in selected
    assert "son in law" not in selected


def test_short_passage_is_sent_unchanged():
    text = "Employees get 20 days of leave."

    assert select_evidence_text("How many leave days?", text) == text


# ---------------------------------------------------------------------------
# Fallback and citation rules
# ---------------------------------------------------------------------------


def test_unrelated_question_keeps_the_fallback():
    response, llm = answer_question(
        "What is the capital of France?",
        [make_passage(PROBATION_TEXT, PROBATION_PAGE)],
        [],
    )

    assert response["answer"] == FALLBACK_ANSWER
    assert response["sources"] == []
    assert response["status"] == STATUS_NO_EVIDENCE


def test_unsupported_hr_question_keeps_the_fallback():
    response, _ = answer_question(
        "What is the company policy on pet insurance?",
        [make_passage(INSURANCE_TEXT, INSURANCE_PAGE)],
        [claim("Pet insurance is free for all employees.", 1)],
    )

    assert response["answer"] == FALLBACK_ANSWER
    assert response["sources"] == []
    assert response["status"] == STATUS_UNSUPPORTED


def test_citation_uses_the_stored_page_not_the_text():
    response, _ = answer_question(
        "When are health and dental insurance benefits available?",
        [make_passage(INSURANCE_TEXT, INSURANCE_PAGE)],
        [claim("Health and dental coverage is available after 30 days.", 1)],
    )

    assert f"{HANDBOOK}, page {INSURANCE_PAGE}" in response["answer"]
    assert response["sources"][0]["page"] == INSURANCE_PAGE
    assert response["sources"][0]["filename"] == HANDBOOK
    assert response["sources"][0]["document_id"] == DOC_ID


def test_unauthorized_passage_never_reaches_the_llm():
    allowed = make_passage(OVERTIME_TEXT, OVERTIME_PAGE, document_id="doc-allowed")
    denied = make_passage(
        "The cafeteria opens at 08:00 in the other building.",
        4,
        document_id="doc-denied",
        filename="other.pdf",
    )
    llm = FakeLLM(structured([claim("All overtime work must receive the supervisor’s prior authorization.", 1)]))
    service = RAGService(retrieval=FakeRetrieval([allowed, denied]), llm=llm)

    response = service.answer(
        "Who must authorize overtime?", allowed_document_ids=["doc-allowed"]
    )

    sent = llm.calls[0][1]["content"]
    assert "cafeteria" not in sent
    assert "other.pdf" not in sent
    assert "doc-denied" not in sent
    assert response["status"] == STATUS_ANSWERED
    assert {source["document_id"] for source in response["sources"]} == {"doc-allowed"}


def test_no_allowed_documents_skips_the_llm():
    llm = FakeLLM(structured([]))
    service = RAGService(retrieval=FakeRetrieval([]), llm=llm)

    response = service.answer("Who must authorize overtime?", allowed_document_ids=[])

    assert response["answer"] == FALLBACK_ANSWER
    assert response["status"] == STATUS_NO_EVIDENCE
    assert llm.calls == []


# ---------------------------------------------------------------------------
# Chunker: sentence and heading aware
# ---------------------------------------------------------------------------


def test_chunker_removes_page_header_and_keeps_the_value_together():
    page_text = (
        " \n \n07/2020 \n \npg. 13 \n \n"
        "Full-Time, Full Status. Employees are considered full-time/full-status "
        "if they are regularly scheduled to work 40 hours per week year round "
        "and have successfully completed their probationary period. "
        "Regular Part-Time, Full Status. Employees are considered part-time if "
        "they are regularly scheduled to work at least 20 hours per week."
    )

    chunks = chunk_pages(
        [{"filename": HANDBOOK, "page_number": 13, "text": page_text}],
        chunk_size=800,
        overlap=100,
    )

    texts = [chunk["text"] for chunk in chunks]
    assert len(texts) == 2
    assert all("07/2020" not in text and "pg. 13" not in text for text in texts)
    assert texts[0].startswith("Full-Time, Full Status.")
    assert "40 hours per week" in texts[0]
    assert texts[1].startswith("Regular Part-Time, Full Status.")
    assert all(chunk["page_number"] == 13 for chunk in chunks)
