"""Every request to the document service names the case's product (IngestRequest.product), so the service classifies a
case's files only among its product's document types (config/ingestion/document_types.json `products`): a business
banking case's files never meet a loan against property type. Every name is fictional."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from engine import db, jobs, pipeline
from engine.ingest_client import StubIngestClient
from tests.conftest import ANALYST, RM, fixture_file, make_case, sign_in, upload
from tests.test_corrections import Service, _run, _three_pages
from tests.test_lap_assign import create_lap_case


class Recording(StubIngestClient):
    def __init__(self) -> None:
        super().__init__()
        self.products: list[str | None] = []

    def process(self, request, payloads):
        self.products.append(request.product)
        return super().process(request, payloads)


def product_of(root: Path, case_id: str) -> str | None:
    conn = db.connect(root)
    try:
        return pipeline.case_product(conn, case_id)
    finally:
        conn.close()


def test_a_business_banking_cases_files_are_sent_as_bbg(client: TestClient, published_data_root: Path):
    rm = sign_in(client, RM)
    case_id = make_case(client, rm, published_data_root, borrower="Heronbay Polymers Pvt Ltd")
    names = ["bank statement apr-mar.pdf", "Tarun Velankar PAN.pdf"]
    assert upload(client, rm, case_id, [(n, fixture_file(n)) for n in names]).status_code == 202
    service = Recording()
    assert jobs.run_pending(published_data_root, client=service) == 1
    assert service.products == ["bbg", "bbg"]


def test_a_business_banking_documents_pages_read_again_are_sent_as_bbg(client: TestClient, published_data_root: Path):
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, published_data_root)
    doc = _three_pages(published_data_root, case_id)
    queued = client.put(f"/api/cases/{case_id}/documents/{doc}/types", headers=headers,
                        json={"type_ids": ["income_tax_return", "form_26as"], "reason": "Bound in."})
    assert queued.status_code == 200, queued.text
    service = Service()
    _run(published_data_root, case_id, queued.json()["job_id"], service)
    assert [r.product for r in service.requests] == ["bbg"]


def test_the_product_is_the_cases_and_the_default_for_a_case_recorded_without_one(client: TestClient,
                                                                                  published_data_root: Path):
    rm = sign_in(client, RM)
    bbg = make_case(client, rm, published_data_root, borrower="Heronbay Polymers Pvt Ltd")
    _, lap = create_lap_case(client, published_data_root)
    assert (product_of(published_data_root, bbg), product_of(published_data_root, lap)) == ("bbg", "lap")
    conn = db.connect(published_data_root)
    try:
        conn.execute("UPDATE cases SET product = NULL WHERE id = ?", (bbg,))
        conn.commit()
    finally:
        conn.close()
    assert product_of(published_data_root, bbg) == "bbg"


def test_a_document_type_naming_a_product_the_app_does_not_define_is_refused_at_publish():
    import copy

    from engine.config import option_ids
    from engine.configstore import writer
    from engine.configstore.schema import cross_check

    sections, ingestion = writer.load_authored_sections(), writer.load_ingestion_sections()
    assert not any("unknown product" in p for p in cross_check(sections, ingestion, products=option_ids("products")))
    types = copy.deepcopy(ingestion["document_types"])
    next(d for d in types["documents"] if d["document_type"] == "salary_slip")["products"] = ["home_loan"]
    problems = cross_check(sections, {**ingestion, "document_types": types}, products=option_ids("products"))
    assert "ingestion document_types.salary_slip: unknown product 'home_loan'" in problems
