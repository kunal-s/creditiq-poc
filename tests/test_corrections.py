"""Story 7.2: a person's corrections on the Files tab. A document's pages are given one or more types, each read as a
document of its own over the same pages; a document's period is set where none was found."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from engine import db, pipeline
from engine.contracts import IngestResult
from engine.contracts.ingest import IngestFileResult
from engine.review_items import raise_item
from engine.store import case_files_dir
from tests.conftest import ANALYST, RM, make_case, sign_in
from tests.triangulation import add_doc

TEMPLATE = Path(__file__).parent / "fixtures" / "ingest" / "template"


def _template() -> IngestFileResult:
    path = next(p for p in TEMPLATE.parent.glob("670222eabe17f04cf7bc*.json"))
    return IngestFileResult.model_validate(json.loads(path.read_text()))


class Service:
    """Reads the requested pages of the file as the type asked, as one document, from a recorded result."""

    def __init__(self):
        self.requests = []

    def process(self, request, payloads):
        self.requests.append(request)
        f = request.files[0]
        canned = _template()
        pages = sorted(set(f.pages or [p.page for p in canned.pages]))
        one = canned.documents[0].model_copy(update={"document_type": f.assigned_type or canned.documents[0].document_type,
                                                     "page_from": pages[0], "page_to": pages[-1]})
        cls = canned.classification.model_copy(update={"type": f.assigned_type}) if f.assigned_type else canned.classification
        fr = canned.model_copy(update={"file_id": f.file_id, "name": f.original_name, "sha256": f.sha256, "classification": cls,
                                       "documents": [one], "pages": [p for p in canned.pages if p.page in pages]})
        return IngestResult.model_validate(
            {"contract_version": "2", "case_ref": request.case_ref, "config": {"version": request.config_version, "hash": "t"},
             "engine": {"version": "t", "ocr": "t", "model": "t"}, "files": [fr.model_dump(mode="json")]})


def _three_pages(root: Path, case_id: str) -> str:
    doc = add_doc(root, case_id, "income_tax_return", {"pan": "AAACK1234F", "assessment_year": "2025-26"})
    conn = db.connect(root)
    try:
        r = conn.execute("SELECT file_id FROM documents WHERE id = ?", (doc,)).fetchone()
        conn.execute("UPDATE documents SET page_from = 1, page_to = 3, pages = ? WHERE id = ?",
                     (json.dumps([{"n": n, "route": "text", "grade": "A"} for n in (1, 2, 3)]), doc))
        conn.execute("UPDATE files SET stored_name = 'f.pdf' WHERE id = ?", (r["file_id"],))
        conn.commit()
    finally:
        conn.close()
    folder = case_files_dir(case_id, root)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "f.pdf").write_bytes(b"%PDF-1.4")
    return doc


def _run(root: Path, case_id: str, job_id: str, service: "Service") -> list:
    conn = db.connect(root)
    try:
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        pipeline.retype_document(conn, root, job["id"], case_id, json.loads(job["payload"]), service)
        conn.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (job_id,))
        conn.commit()
        return conn.execute("SELECT id, assigned_types, page_from, page_to, status FROM documents WHERE case_id = ?"
                            " AND status <> 'superseded' ORDER BY id", (case_id,)).fetchall()
    finally:
        conn.close()


def _types(rows) -> list[str]:
    return sorted(t for r in rows for t in json.loads(r["assigned_types"] or "[]"))


def test_a_document_given_a_second_type_is_read_again_as_it_over_the_same_pages(client: TestClient,
                                                                               published_data_root: Path):
    root = published_data_root
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, root)
    doc = _three_pages(root, case_id)
    queued = client.put(f"/api/cases/{case_id}/documents/{doc}/types", headers=headers,
                        json={"type_ids": ["income_tax_return", "form_26as"], "reason": "The tax credit statement is bound in."})
    assert queued.status_code == 200, queued.text
    service = Service()
    rows = _run(root, case_id, queued.json()["job_id"], service)
    # Only the added type is read, and only from the document's own pages; the type it had is left as it was.
    assert [(r.files[0].pages, r.files[0].assigned_type) for r in service.requests] == [([1, 2, 3], "form_26as")]
    added = [r for r in rows if r["id"] != doc]
    assert len(added) == 1 and (added[0]["page_from"], added[0]["page_to"]) == (1, 3)
    assert json.loads(added[0]["assigned_types"]) == ["form_26as"]
    conn = db.connect(root)
    try:
        kept = conn.execute("SELECT COUNT(*) FROM field_values WHERE document_id = ?", (doc,)).fetchone()[0]
        logged = json.loads(conn.execute(
            "SELECT detail FROM decision_log WHERE action = 'document.types_changed'").fetchone()["detail"])
    finally:
        conn.close()
    assert kept > 0
    assert logged["from_types"] == ["income_tax_return"] and logged["to_types"] == ["income_tax_return", "form_26as"]
    assert logged["reason"] == "The tax credit statement is bound in."


def test_a_type_replaced_reads_the_document_again_without_what_was_read_or_entered_under_the_old_one(
        client: TestClient, published_data_root: Path):
    root = published_data_root
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, root)
    doc = _three_pages(root, case_id)
    conn = db.connect(root)
    try:
        conn.execute("""INSERT INTO field_values (id, case_id, document_id, field, value, method, status)
                        VALUES ('FV-manual', ?, ?, 'total_income', '100', 'manual', 'accepted')""", (case_id, doc))
        conn.commit()
    finally:
        conn.close()
    queued = client.put(f"/api/cases/{case_id}/documents/{doc}/types", headers=headers,
                        json={"type_ids": ["form_26as"], "reason": "It is the tax credit statement."})
    assert queued.status_code == 200, queued.text
    conn = db.connect(root)
    try:
        between = conn.execute("SELECT COUNT(*) FROM field_values WHERE document_id = ?", (doc,)).fetchone()[0]
        logged = json.loads(conn.execute(
            "SELECT detail FROM decision_log WHERE action = 'document.types_changed'").fetchone()["detail"])
    finally:
        conn.close()
    assert between == 0
    assert any(v["method"] == "manual" for v in logged["cleared"][doc])
    service = Service()
    rows = _run(root, case_id, queued.json()["job_id"], service)
    assert [(r.files[0].pages, r.files[0].assigned_type) for r in service.requests] == [([1, 2, 3], "form_26as")]
    assert [r["id"] for r in rows] == [doc] and _types(rows) == ["form_26as"]


def test_a_type_taken_off_sets_its_document_aside_and_leaves_the_other(client: TestClient, published_data_root: Path):
    root = published_data_root
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, root)
    doc = _three_pages(root, case_id)
    url = f"/api/cases/{case_id}/documents/{doc}/types"
    first = client.put(url, headers=headers, json={"type_ids": ["income_tax_return", "form_26as"], "reason": "Both."})
    _run(root, case_id, first.json()["job_id"], Service())
    second = client.put(url, headers=headers, json={"type_ids": ["form_26as"], "reason": "Not a return."})
    assert second.status_code == 200, second.text
    service = Service()
    rows = _run(root, case_id, second.json()["job_id"], service)
    assert service.requests == []
    assert _types(rows) == ["form_26as"] and doc not in [r["id"] for r in rows]


def test_a_type_assigned_from_the_review_queue_reads_only_that_documents_pages(client: TestClient,
                                                                             published_data_root: Path):
    root = published_data_root
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, root)
    doc = _three_pages(root, case_id)
    conn = db.connect(root)
    try:
        # The file's first page could not be placed; pages 2-3 are the return.
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc,)).fetchone()
        conn.execute("UPDATE documents SET page_from = 2, pages = ? WHERE id = ?",
                     (json.dumps([{"n": n, "route": "text", "grade": "A"} for n in (2, 3)]), doc))
        conn.execute("""INSERT INTO documents (id, case_id, file_id, page_from, page_to, pages, grade, status, created_at)
                        VALUES ('DOC-loose', ?, ?, 1, 1, ?, 'A', 'unclassified', '2026-09-29T00:00:00Z')""",
                     (case_id, row["file_id"], json.dumps([{"n": 1, "route": "text", "grade": "A"}])))
        item = raise_item(conn, case_id=case_id, kind="type", ref="document:DOC-loose", summary="type not recognised",
                          detail={"document_id": "DOC-loose", "candidates": []})
        conn.commit()
    finally:
        conn.close()
    decided = client.post(f"/api/review/{item}/decision", headers=headers,
                          json={"decision": "assign", "value": "form_26as", "reason": None})
    assert decided.status_code == 200, decided.text
    conn = db.connect(root)
    try:
        job = conn.execute("SELECT id FROM jobs WHERE kind = 'retype_document'").fetchone()
        status = conn.execute("SELECT status, decision FROM review_items WHERE id = ?", (item,)).fetchone()
    finally:
        conn.close()
    assert tuple(status) == ("decided", "assign")
    service = Service()
    rows = _run(root, case_id, job["id"], service)
    assert [(r.files[0].pages, r.files[0].assigned_type) for r in service.requests] == [([1], "form_26as")]
    assert _types(rows) == ["form_26as"] and len(rows) == 2


def test_a_document_says_while_its_pages_are_read_again_and_when_they_could_not_be(client: TestClient,
                                                                                  published_data_root: Path):
    root = published_data_root
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, root)
    doc = _three_pages(root, case_id)
    queued = client.put(f"/api/cases/{case_id}/documents/{doc}/types", headers=headers,
                        json={"type_ids": ["income_tax_return", "form_26as"], "reason": "Both."})
    job_id = queued.json()["job_id"]

    def change():
        docs = client.get(f"/api/cases/{case_id}/documents", headers=headers).json()
        return next(d for d in docs if d["id"] == doc)["type_change"]

    assert change() == {"state": "reading", "types": ["income_tax_return", "form_26as"], "job_id": job_id}
    conn = db.connect(root)
    try:
        conn.execute("UPDATE jobs SET status = 'failed' WHERE id = ?", (job_id,))
        conn.commit()
    finally:
        conn.close()
    assert change()["state"] == "failed"
    _run(root, case_id, job_id, Service())
    assert change() is None


def test_a_document_type_needs_known_types_a_change_and_the_right_role(client: TestClient, published_data_root: Path):
    root = published_data_root
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, root)
    doc = _three_pages(root, case_id)
    url = f"/api/cases/{case_id}/documents/{doc}/types"
    assert client.put(url, headers=headers, json={"type_ids": ["nope"], "reason": "x"}).status_code == 422
    assert client.put(url, headers=headers, json={"type_ids": [], "reason": "x"}).status_code == 422
    assert client.put(url, headers=headers, json={"type_ids": ["income_tax_return"], "reason": "x"}).status_code == 422
    rm = sign_in(client, RM)
    assert client.put(url, headers=rm, json={"type_ids": ["form_26as"], "reason": "x"}).status_code == 403


def test_a_change_waits_for_the_one_before_it_and_a_type_is_never_read_twice(client: TestClient,
                                                                            published_data_root: Path):
    root = published_data_root
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, root)
    doc = _three_pages(root, case_id)
    url = f"/api/cases/{case_id}/documents/{doc}/types"
    body = {"type_ids": ["income_tax_return", "form_26as"], "reason": "Both."}
    first = client.put(url, headers=headers, json=body)
    assert client.put(url, headers=headers, json=body).status_code == 409
    service = Service()
    _run(root, case_id, first.json()["job_id"], service)
    rows = _run(root, case_id, first.json()["job_id"], service)
    assert len(service.requests) == 1 and _types(rows) == ["form_26as"]


def test_a_period_set_by_a_person_is_the_one_the_checks_read(client: TestClient, published_data_root: Path):
    root = published_data_root
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, root)
    doc = add_doc(root, case_id, "audited_financial_statements", {"company_name": "Kestrel Tools"})
    set_ = client.put(f"/api/cases/{case_id}/documents/{doc}/period", headers=headers,
                      json={"start": "2024-04-01", "end": "2025-03-31", "reason": "Year printed on the auditor's report."})
    assert set_.status_code == 200, set_.text
    conn = db.connect(root)
    try:
        row = conn.execute("SELECT period, instance_key FROM documents WHERE id = ?", (doc,)).fetchone()
        logged = conn.execute("SELECT detail FROM decision_log WHERE action = 'document.period_set'").fetchone()
        from engine import facts, statements
        d = next(x for x in facts.load_documents(conn, root, case_id) if x.id == doc)
    finally:
        conn.close()
    assert row["instance_key"] == "2025-03-31" and json.loads(row["period"])["source"] == "person"
    assert str(statements.period_end(d)) == "2025-03-31"
    assert json.loads(logged["detail"])["to"] == {"start": "2024-04-01", "end": "2025-03-31"}
    bad = client.put(f"/api/cases/{case_id}/documents/{doc}/period", headers=headers,
                     json={"start": "2025-04-01", "end": "2025-03-31", "reason": "x"})
    assert bad.status_code == 422
