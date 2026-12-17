"""End-to-end check with synthetic PDFs, the real app, Chroma and Ollama.

Run from the backend folder, with Ollama running:

    ./venv/Scripts/python.exe sample_documents/run_e2e_check.py

The script refuses to run when the registry already holds documents, so it
cannot delete real data. It removes every document that it uploads.
Results are written to sample_documents/e2e_report.json.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.services.document_registry import DocumentRegistry
from app.services.retrieval_service import RetrievalService
from app.services.vector_store import VectorStore

HERE = Path(__file__).resolve().parent
REPORT_PATH = HERE / "e2e_report.json"
FALLBACK = "The requested information is not available in the provided HR documents."
CITATION = re.compile(r"\(([^()]+?\.pdf),\s*page\s+(\d+)\)", re.IGNORECASE)

QUESTIONS = [
    {
        "id": "annual_leave",
        "question": "What is the annual leave entitlement?",
        "relevant": [("synthetic_employee_handbook.pdf", 2), ("synthetic_leave_policy_update.pdf", 1)],
        "conflict": True,
        "values": ["20", "25"],
    },
    {
        "id": "working_hours",
        "question": "What are the standard working hours?",
        "relevant": [("synthetic_employee_handbook.pdf", 4)],
        "conflict": False,
    },
    {
        "id": "attendance",
        "question": "What is the attendance policy?",
        "relevant": [("synthetic_employee_handbook.pdf", 3)],
        "conflict": False,
    },
    {
        "id": "public_holidays",
        "question": "How many public holidays are provided?",
        "relevant": [("synthetic_employee_handbook.pdf", 5), ("synthetic_leave_policy_update.pdf", 2)],
        "conflict": True,
        "values": ["10", "12"],
    },
    {
        "id": "remote_work",
        "question": "What is the company's remote work policy?",
        "relevant": [("synthetic_employee_handbook.pdf", 6), ("synthetic_remote_work_guidelines.pdf", 1)],
        "conflict": True,
        "values": ["2", "3"],
    },
    {
        "id": "cafeteria",
        "question": "What time does the cafeteria open?",
        "relevant": [("synthetic_office_facilities.pdf", 1)],
        "conflict": False,
    },
    {
        "id": "unsupported_tuition",
        "question": "What is the tuition reimbursement amount?",
        "relevant": [],
        "conflict": False,
    },
    {
        "id": "unsupported_parental",
        "question": "What is the parental leave policy for adoptive parents?",
        "relevant": [],
        "conflict": False,
    },
]


def clean(text: str) -> str:
    return " ".join(text.split())


def ask(client: TestClient, question: str, top_k: int | None = None) -> dict:
    payload: dict[str, object] = {"question": question}
    if top_k is not None:
        payload["top_k"] = top_k
    response = client.post("/api/chat", json=payload)
    return {
        "http_status": response.status_code,
        "body": response.json(),
    }


def main() -> int:
    registry = DocumentRegistry(settings.registry_db_path)
    store = VectorStore(settings.chroma_dir, settings.chroma_collection)

    existing = registry.list_documents()
    if existing:
        print(
            f"Refusing to run: the registry already holds {len(existing)} "
            "document(s). Remove real data first.",
            file=sys.stderr,
        )
        return 2

    client = TestClient(app)
    report: dict[str, object] = {"uploads": [], "checks": {}, "questions": []}
    uploaded_ids: list[str] = []
    failures: list[str] = []

    pdf_paths = sorted(HERE.glob("synthetic_*.pdf"))
    try:
        # 1. Upload.
        for path in pdf_paths:
            response = client.post(
                "/api/documents/upload",
                files={"file": (path.name, path.read_bytes(), "application/pdf")},
            )
            body = response.json()
            entry = {
                "filename": path.name,
                "http_status": response.status_code,
                "body": body,
            }
            report["uploads"].append(entry)
            if response.status_code != 201:
                failures.append(f"Upload failed for {path.name}: {body}")
                continue
            uploaded_ids.append(body["document_id"])

        # 2. Listing and storage checks.
        listing = client.get("/api/documents")
        listed = listing.json()
        report["checks"]["list"] = {
            "http_status": listing.status_code,
            "total": listed.get("total"),
            "filenames": sorted(doc["filename"] for doc in listed.get("documents", [])),
        }
        if listing.status_code != 200 or listed.get("total") != len(pdf_paths):
            failures.append("Document listing does not match the uploads.")

        storage = {}
        for entry in report["uploads"]:
            if entry["http_status"] != 201:
                continue
            document_id = entry["body"]["document_id"]
            record = registry.get(document_id)
            stored = store.collection.get(
                where={"document_id": document_id},
                include=["metadatas", "documents"],
            )
            metadatas = stored.get("metadatas") or []
            pages = sorted({int(meta.get("page_number", 0)) for meta in metadatas})
            filenames = {meta.get("filename") for meta in metadatas}
            ids_ok = all(
                str(chunk_id).startswith(document_id)
                for chunk_id in stored.get("ids") or []
            )
            keys_ok = all(
                {"document_id", "filename", "page_number"} <= set(meta)
                for meta in metadatas
            )
            storage[entry["filename"]] = {
                "registry_status": record.status if record else None,
                "registry_pages": record.total_pages if record else None,
                "registry_chunks": record.total_chunks if record else None,
                "chroma_chunks": len(metadatas),
                "pages": pages,
                "metadata_keys_ok": keys_ok,
                "filenames_ok": filenames == {entry["filename"]},
                "chunk_ids_ok": ids_ok,
            }
            if record is None:
                failures.append(f"No registry row for {entry['filename']}.")
            if not metadatas:
                failures.append(f"No Chroma chunks for {entry['filename']}.")
            if not keys_ok or not entry["body"]["total_chunks"] == len(metadatas):
                failures.append(f"Chroma metadata mismatch for {entry['filename']}.")
            if pages != list(range(1, entry["body"]["total_pages"] + 1)):
                failures.append(f"Page numbers are wrong for {entry['filename']}.")
        report["checks"]["storage"] = storage

        # 3. Chat questions. More evidence is requested so that conflicting
        # documents can both reach the model.
        for item in QUESTIONS:
            result = ask(client, item["question"], top_k=6)
            result["id"] = item["id"]
            result["question"] = item["question"]
            result["expected_relevant"] = item["relevant"]
            result["expected_fallback"] = not item["relevant"]
            result["expected_values"] = item.get("values", [])
            body = result["body"]
            returned = {
                (source["filename"], source["page"])
                for source in body.get("sources", [])
            }
            if item["relevant"]:
                if body.get("status") != "answered":
                    failures.append(
                        f"{item['id']}: expected an answer, got "
                        f"{body.get('status')!r}."
                    )
                if not returned.intersection(item["relevant"]):
                    failures.append(
                        f"{item['id']}: no source matches the relevant pages."
                    )
                if item.get("values") and not all(
                    value in body.get("answer", "") for value in item["values"]
                ):
                    failures.append(
                        f"{item['id']}: the answer does not give both values "
                        f"{item['values']}: {body.get('answer', '')}"
                    )
            else:
                if body.get("answer") != FALLBACK:
                    failures.append(
                        f"{item['id']}: expected the exact fallback, got "
                        f"{body.get('answer')!r}."
                    )
                if body.get("status") != "no_evidence" or body.get("sources"):
                    failures.append(
                        f"{item['id']}: bad fallback status or sources."
                    )
            report["questions"].append(result)

        # 4. Source checks against Chroma.
        source_checks = []
        for entry in report["questions"]:
            body = entry["body"]
            answer = body.get("answer", "")
            checks = {"id": entry["id"], "citations": [], "sources": []}
            for source in body.get("sources", []):
                stored = store.collection.get(
                    where={"document_id": source["document_id"]},
                    include=["metadatas", "documents"],
                )
                texts = stored.get("documents") or []
                metas = stored.get("metadatas") or []
                match = any(
                    int(meta.get("page_number", 0)) == source["page"]
                    and meta.get("filename") == source["filename"]
                    and clean(text).startswith(clean(source["snippet"]).rstrip("…"))
                    for text, meta in zip(texts, metas)
                )
                checks["sources"].append({**source, "found_in_chroma": match})
                if not match:
                    failures.append(f"Source not found in Chroma: {source}")

            for filename, page in CITATION.findall(answer):
                exists = any(
                    source["filename"].lower() == filename.lower()
                    and source["page"] == int(page)
                    for source in body.get("sources", [])
                )
                checks["citations"].append(
                    {
                        "filename": filename,
                        "page": int(page),
                        "matches_a_source": exists,
                    }
                )
                if not exists:
                    failures.append(
                        f"Answer cites {filename} page {page}, which is not a "
                        "returned source."
                    )
            source_checks.append(checks)
        report["checks"]["citations"] = source_checks

        # 5. Conflict questions, with more evidence.
        conflict_results = []
        for item in QUESTIONS:
            if not item["conflict"]:
                continue
            result = ask(client, item["question"], top_k=6)
            answer = result["body"].get("answer", "")
            filenames = {
                source["filename"].lower()
                for source in result["body"].get("sources", [])
            }
            expected_files = {
                filename.lower() for filename, _page in item["relevant"]
            }
            conflict_phrase = answer.startswith("The documents conflict")
            cited_all = expected_files <= filenames
            conflict_results.append(
                {
                    "id": item["id"],
                    "status": result["body"].get("status"),
                    "http_status": result["http_status"],
                    "answer": answer,
                    "cited_files": sorted(filenames),
                    "cited_all_relevant_files": cited_all,
                    "starts_with_conflict_phrase": conflict_phrase,
                }
            )
            if not conflict_phrase:
                failures.append(
                    f"{item['id']}: the answer does not start with the "
                    "conflict phrase."
                )
            if not cited_all:
                failures.append(
                    f"{item['id']}: the sources do not include both "
                    "conflicting files."
                )
        report["checks"]["conflicts"] = conflict_results

        # 6. Threshold evaluation at 0.35 and at 0.40: every score, no
        # filtering by the service.
        retrieval = RetrievalService(top_k=10, min_similarity=-1.0)
        for threshold in (0.35, 0.40):
            threshold_lines = []
            for item in QUESTIONS:
                result = retrieval.retrieve(item["question"], top_k=10)
                scores = [
                    {
                        "filename": passage["filename"],
                        "page": passage["page_number"],
                        "similarity": round(passage["similarity"], 4),
                    }
                    for passage in result["passages"]
                ]
                above = [row for row in scores if row["similarity"] >= threshold]
                relevant = set(item["relevant"])
                relevant_hits = [
                    row for row in above if (row["filename"], row["page"]) in relevant
                ]
                false_positives = [
                    row for row in above if (row["filename"], row["page"]) not in relevant
                ]
                false_negatives = []
                for filename, page in item["relevant"]:
                    row = next(
                        (
                            row
                            for row in scores
                            if (row["filename"], row["page"]) == (filename, page)
                        ),
                        None,
                    )
                    if row is None or row["similarity"] < threshold:
                        false_negatives.append(
                            {
                                "filename": filename,
                                "page": page,
                                "similarity": row["similarity"] if row else None,
                            }
                        )
                threshold_lines.append(
                    {
                        "id": item["id"],
                        "above_threshold": above,
                        "true_positives": relevant_hits,
                        "false_positives": false_positives,
                        "false_negatives": false_negatives,
                    }
                )
            report["checks"][f"threshold_{threshold:.2f}"] = threshold_lines

        # 7. Deletion: the facilities file must stop influencing answers.
        facilities_id = next(
            entry["body"]["document_id"]
            for entry in report["uploads"]
            if entry["body"].get("filename") == "synthetic_office_facilities.pdf"
        )
        before = ask(client, "What time does the cafeteria open?")
        delete = client.delete(f"/api/documents/{facilities_id}")
        after = ask(client, "What time does the cafeteria open?")
        chunks_left = len(
            (
                store.collection.get(
                    where={"document_id": facilities_id}, include=[]
                ).get("ids")
                or []
            )
        )
        report["checks"]["deletion"] = {
            "delete_http_status": delete.status_code,
            "delete_body": delete.json(),
            "registry_row_after_delete": registry.get(facilities_id) is not None,
            "chunks_after_delete": chunks_left,
            "listed_after_delete": any(
                doc["document_id"] == facilities_id
                for doc in client.get("/api/documents").json()["documents"]
            ),
            "answer_before_delete": before,
            "answer_after_delete": after,
        }
        if chunks_left or registry.get(facilities_id) is not None:
            failures.append("Deleted document still has data.")
        if after["body"].get("answer") != FALLBACK:
            failures.append(
                "The deleted facilities PDF still influences the answer: "
                + after["body"].get("answer", "")
            )

    finally:
        # 8. Cleanup: remove only the documents uploaded by this script.
        for document_id in uploaded_ids:
            client.delete(f"/api/documents/{document_id}")
        report["checks"]["cleanup"] = {
            "registry_documents_left": len(registry.list_documents()),
            "chunks_left": store.get_collection_count(),
        }
        report["failures"] = failures
        REPORT_PATH.write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    print(f"Wrote {REPORT_PATH}")
    print(f"Uploads: {len(report['uploads'])}, ids: {len(uploaded_ids)}")
    print(f"Failures: {len(failures)}")
    for failure in failures:
        print(f"  FAIL: {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
