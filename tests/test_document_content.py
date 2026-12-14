"""Board task 5: one document's content, for the case assistant (GET /api/cases/{id}/documents/{document_id}/content).

Identified or not, the read says what the document is, gives its fields and figures with their pages and whether each
is confirmed, and its page text from the document service's page store, cut to the configured limits. Every name and
figure is invented."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from engine import db, document_content
from engine.ingest_client import IngestError
from tests.conftest import ANALYST, RM, make_case, sign_in
from tests.triangulation import add_doc

BALANCE_SHEET = [
    {"particulars": "Current assets", "current_period": None, "previous_period": None},
    {"particulars": "Inventories", "current_period": 21600000, "previous_period": 21000000},
    {"particulars": "Trade receivables", "current_period": 31900000, "previous_period": 30000000},
    {"particulars": "Cash and cash equivalents", "current_period": 11600000, "previous_period": 9000000},
    {"particulars": "Current liabilities", "current_period": None, "previous_period": None},
    {"particulars": "Trade payables", "current_period": 32100000, "previous_period": 30100000},
]

# The page text of a statement nobody identified: printed in lakhs, with a note number before the two years.
UNIDENTIFIED_PAGES = [
    {"page": 1, "text": "Harbourline Traders\nBalance Sheet as at 31 March 2026\n(Rs. in lakhs)\n"
                        "Current assets\nInventories 4 216.00 210.00\nTrade receivables 5 319.00 300.00\n"
                        "Cash and cash equivalents 6 116.00 90.00\nTotal current assets 651.00 600.00\n"
                        "Current liabilities\nTrade payables 7 321.00 301.00\nTotal current liabilities 321.00 301.00"},
    {"page": 2, "text": "Statement of Profit and Loss\nRevenue from operations 2,416.00 2,198.56"},
]


class FakeService:
    """The document service's page store, as the engine asks it."""

    def __init__(self, pages: list[dict] | None = None, down: bool = False):
        self.pages, self.down, self.asked = pages or [], down, []

    def page_text(self, case_ref: str, sha256: str, first: int, last: int) -> list[dict]:
        self.asked.append((case_ref, sha256, first, last))
        if self.down:
            raise IngestError("ingest service unavailable")
        return [p for p in self.pages if first <= p["page"] <= last]


@pytest.fixture()
def service(monkeypatch: pytest.MonkeyPatch) -> FakeService:
    fake = FakeService()
    monkeypatch.setattr(document_content, "get_client", lambda: fake)
    return fake


def _unidentified(root: Path, case_id: str, pages: int = 2) -> str:
    conn = db.connect(root)
    try:
        conn.execute("""INSERT INTO files (id, case_id, sha256, original_name, content_type, size_bytes, channel, uploaded_by,
                        uploaded_at, status, processed_at) VALUES ('F-loose', ?, 'sha-loose', 'scan_0412.pdf', 'application/pdf',
                        1, 'upload', 'test', '2026-09-29T00:00:00Z', 'registered', '2026-09-29T00:00:00Z')""", (case_id,))
        classification = {"types": [], "confidence": 0.0, "exit_tier": "none", "signals": [], "candidates": []}
        conn.execute("""INSERT INTO documents (id, case_id, file_id, page_from, page_to, pages, grade, classification, status,
                        created_at) VALUES ('DOC-loose', ?, 'F-loose', 1, ?, ?, 'A', ?, 'unclassified', '2026-09-29T00:00:00Z')""",
                     (case_id, pages, json.dumps([{"n": n, "grade": "A"} for n in range(1, pages + 1)]),
                      json.dumps(classification)))
        conn.commit()
    finally:
        conn.close()
    return "DOC-loose"


def test_an_identified_statement_reads_with_its_fields_figures_and_pages(client: TestClient, published_data_root: Path,
                                                                         service: FakeService):
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, published_data_root)
    doc = add_doc(published_data_root, case_id, "audited_financial_statements",
                  {"company_name": "Kestrel Tools", "financial_year": "2025-26", "balance_sheet": BALANCE_SHEET},
                  page=3, pending={"balance_sheet[5].current_period"})
    service.pages = [{"page": 3, "text": "Balance sheet as at 31 March 2026\nInventories 2,16,00,000"}]

    got = client.get(f"/api/cases/{case_id}/documents/{doc}/content", headers=headers)
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["identified"] is True and body["type_names"] == ["Audited financial statements"]
    assert body["document"].startswith("Audited financial statements (")
    name = next(f for f in body["fields"] if f["field"] == "company_name")
    assert (name["label"], name["value"], name["page"], name["status"]) == ("Company name", "Kestrel Tools", 3, "confirmed")
    inventories = next(f for f in body["fields"] if f["label"] == "Inventories")
    assert inventories["table"] == "Balance sheet" and "21600000" in inventories["value"] and inventories["page"] == 3
    payables = next(f for f in body["fields"] if f["label"] == "Trade payables")
    assert payables["status"] == "not_confirmed"  # one of its cells is still waiting for review
    # The figures are the statement's lines by year, shaped like the spread.
    figures = body["figures"]
    assert figures["source"] == "statement"
    assert [c["key"] for c in figures["columns"]] == ["previous_period", "current_period"]  # oldest first, as the spread
    assert [c["label"] for c in figures["columns"]] == ["FY 2024-25", "FY 2025-26"]
    rows = {r["key"]: r for r in figures["rows"]}
    assert rows["inventories"]["cells"][1]["value"] == 21600000 and rows["inventories"]["cells"][1]["page"] == 3
    assert rows["inventories"]["cells"][1]["status"] == "confirmed"
    assert [c["period"] for c in rows["inventories"]["cells"]] == ["FY 2024-25", "FY 2025-26"]  # each cell names its year
    assert rows["trade_payables"]["cells"][1]["status"] == "not_confirmed"
    assert rows["trade_payables"]["cells"][0]["status"] == "confirmed"
    assert body["pages"] == service.pages and body["page_text"] == "complete"
    assert len(service.asked) == 1 and service.asked[0][0] == case_id and service.asked[0][2:] == (3, 3)


def test_a_document_nobody_identified_reads_from_its_page_text_and_nothing_is_confirmed(
        client: TestClient, published_data_root: Path, service: FakeService):
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, published_data_root)
    doc = _unidentified(published_data_root, case_id)
    service.pages = UNIDENTIFIED_PAGES

    body = client.get(f"/api/cases/{case_id}/documents/{doc}/content", headers=headers).json()
    assert body["identified"] is False and body["types"] == [] and body["document"] == "Not identified (scan_0412.pdf)"
    assert body["fields"] == [] and body["page_text"] == "complete" and [p["page"] for p in body["pages"]] == [1, 2]
    assert service.asked == [(case_id, "sha-loose", 1, 2)]
    figures = body["figures"]
    assert figures["source"] == "page_text" and [c["label"] for c in figures["columns"]] == ["Previous year", "Current year"]
    rows = {r["key"]: r for r in figures["rows"]}
    # Lakhs to rupees; the note number before the two years is not a year.
    inventories = rows["inventories"]["cells"]
    assert inventories[1]["value"] == 21600000 and inventories[0]["value"] == 21000000
    assert (inventories[1]["printed"], inventories[1]["page"]) == ("216.00", 1)
    assert inventories[1]["line"] == "Inventories 4 216.00 210.00"
    assert rows["current_assets"]["cells"][1]["value"] == 65100000      # the printed total, not a sum
    assert rows["current_liabilities"]["cells"][0]["value"] == 30100000
    assert rows["revenue_from_operations"]["cells"][1]["page"] == 2
    assert {c["status"] for r in figures["rows"] for c in r["cells"]} == {"not_confirmed"}


def test_a_line_with_no_amount_in_any_year_is_left_out_of_the_figures(client: TestClient, published_data_root: Path,
                                                                       service: FakeService):
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, published_data_root)
    sheet = BALANCE_SHEET + [{"particulars": "Short-term borrowings", "current_period": 5000000, "previous_period": None}]
    doc = add_doc(published_data_root, case_id, "audited_financial_statements",
                  {"company_name": "Kestrel Tools", "financial_year": "2025-26", "balance_sheet": sheet})

    rows = {r["key"]: r for r in client.get(f"/api/cases/{case_id}/documents/{doc}/content",
                                            headers=headers).json()["figures"]["rows"]}
    # Not printed in either year (configured to stand as nil): no row, so no line the document does not print is listed.
    assert "other_current_assets" not in rows and "current_investments" not in rows
    assert "other_current_financial_liabilities" not in rows and "current_tax_liabilities" not in rows
    # An amount in one year keeps the line; the other year has none.
    assert [c["value"] for c in rows["short_term_borrowings"]["cells"]] == [None, 5000000]
    assert all(any(c["value"] not in (None, 0) or c["printed"] for c in r["cells"]) for r in rows.values())


def test_a_section_total_the_document_does_not_print_is_added_from_its_parts_and_not_confirmed(
        client: TestClient, published_data_root: Path, service: FakeService):
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, published_data_root)
    sheet = BALANCE_SHEET + [{"particulars": "Other current liabilities", "current_period": 1900000,
                              "previous_period": 1800000}]
    doc = add_doc(published_data_root, case_id, "audited_financial_statements",
                  {"company_name": "Kestrel Tools", "financial_year": "2025-26", "balance_sheet": sheet})

    rows = {r["key"]: r for r in client.get(f"/api/cases/{case_id}/documents/{doc}/content",
                                            headers=headers).json()["figures"]["rows"]}
    # No total of current liabilities is printed and short-term borrowings and provisions are not read: the total is
    # the parts read, added up by the engine, said so and not confirmed.
    liabilities = rows["current_liabilities"]
    assert liabilities["label"] == "Current liabilities (added from its parts)"
    assert [c["value"] for c in liabilities["cells"]] == [30100000 + 1800000, 32100000 + 1900000]
    assert {c["status"] for c in liabilities["cells"]} == {"not_confirmed"}
    note = liabilities["cells"][1]["note"]
    assert "Trade payables, Other current liabilities" in note and "Short-term borrowings" in note
    assert liabilities["cells"][1]["page"] is None and liabilities["cells"][1]["printed"] is None
    # Current assets likewise (short-term loans and advances are not read); the parts themselves stay as read.
    assert [c["value"] for c in rows["current_assets"]["cells"]] == [60000000, 65100000]
    assert rows["current_assets"]["label"] == "Current assets (added from its parts)"
    assert rows["trade_payables"]["cells"][1]["status"] == "confirmed" and rows["trade_payables"]["cells"][1]["note"] is None


def test_a_printed_section_total_wins_over_its_parts(client: TestClient, published_data_root: Path,
                                                     service: FakeService):
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, published_data_root)
    sheet = BALANCE_SHEET + [{"particulars": "Total current liabilities", "current_period": 33000000,
                              "previous_period": 31000000}]
    doc = add_doc(published_data_root, case_id, "audited_financial_statements",
                  {"company_name": "Kestrel Tools", "financial_year": "2025-26", "balance_sheet": sheet}, page=4)

    rows = {r["key"]: r for r in client.get(f"/api/cases/{case_id}/documents/{doc}/content",
                                            headers=headers).json()["figures"]["rows"]}
    liabilities = rows["current_liabilities"]
    assert liabilities["label"] == "Current liabilities"
    assert [c["value"] for c in liabilities["cells"]] == [31000000, 33000000]     # as printed, not the parts' 3,21,00,000
    assert [(c["status"], c["page"], c["note"]) for c in liabilities["cells"]] == [("confirmed", 4, None)] * 2


def test_a_document_nobody_identified_adds_a_missing_section_total_from_its_parts(
        client: TestClient, published_data_root: Path, service: FakeService):
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, published_data_root)
    doc = _unidentified(published_data_root, case_id)
    service.pages = [{**UNIDENTIFIED_PAGES[0], "text": UNIDENTIFIED_PAGES[0]["text"].replace(
        "\nTotal current liabilities 321.00 301.00", "")}, UNIDENTIFIED_PAGES[1]]

    rows = {r["key"]: r for r in client.get(f"/api/cases/{case_id}/documents/{doc}/content",
                                            headers=headers).json()["figures"]["rows"]}
    liabilities = rows["current_liabilities"]
    assert liabilities["label"] == "Current liabilities (added from its parts)"
    assert [c["value"] for c in liabilities["cells"]] == [30100000, 32100000]
    assert all(c["note"] and c["status"] == "not_confirmed" for c in liabilities["cells"])
    assert rows["current_assets"]["cells"][1]["value"] == 65100000 and rows["current_assets"]["cells"][1]["note"] is None


STATEMENT = [
    {"date": "2025-04-03", "description": "NEFT CR ORCHID TRADERS", "credit": 700_000, "balance": 1_200_000},
    {"date": "2025-04-07", "description": "CHQ RET 004412 INSUFFICIENT FUNDS", "debit": 25_000, "balance": 1_175_000},
    {"date": "2025-04-28", "description": "NEFT DR SALARY", "debit": 120_000, "balance": 1_055_000},
    {"date": "2025-04-28", "description": "NEFT CR AMBER STORES", "credit": 45_000, "balance": 1_100_000},
    {"date": None, "description": "BROUGHT FORWARD", "credit": 10},
    {"date": "2025-05-06", "description": "NEFT CR ORCHID TRADERS", "credit": 820_000, "balance": 1_920_000},
    {"date": "2025-05-20", "description": "NEFT DR TIDEWATER EMI", "debit": 92_000, "balance": 1_828_000},
]


def test_an_identified_document_that_is_not_a_statement_has_no_figures_from_its_page_text(
        client: TestClient, published_data_root: Path, service: FakeService):
    # Arrange: a return's acknowledgement, whose page prints a "Total" that is no balance sheet's
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, published_data_root, borrower="Kestrel Tools Pvt Ltd")
    doc = add_doc(published_data_root, case_id, "income_tax_return", {"assessment_year": "2026-27", "total_income": 2_614_550})
    service.pages = [{"page": 1, "text": "Acknowledgement\nGross total income 27,89,550\nTotal 27,89,550\nTotal income 26,14,550"}]
    # Act
    body = client.get(f"/api/cases/{case_id}/documents/{doc}/content", headers=headers).json()
    # Assert: its fields are read, and no line of its text is taken for a statement's
    assert body["identified"] is True and body["page_text"] == "complete"
    assert body["figures"] == {"source": "none", "columns": [], "rows": []}


def _statement(root: Path, case_id: str, rows: list[dict], *, pending: set[str] | None = None) -> str:
    """A bank statement whose entries are printed two to a page, from page 2."""
    from tests.triangulation import add_doc as add

    doc = add(root, case_id, "bank_statement", {
        "account_holder_name": "Kestrel Tools Pvt Ltd", "account_number": "901000001234", "bank_name": "Lotuscrest Bank",
        "statement_period_start": "2025-04-01", "statement_period_end": "2025-05-31", "transactions": rows}, pending=pending)
    conn = db.connect(root)
    try:
        for i in range(len(rows)):
            conn.execute("UPDATE field_values SET evidence = ? WHERE document_id = ? AND field LIKE ?",
                         (json.dumps({"document_id": doc, "page": 2 + i // 2}), doc, f"transactions[{i}].%"))
        conn.commit()
    finally:
        conn.close()
    return doc


def test_a_bank_statement_reads_month_by_month_with_its_closing_balance_returns_and_pages(
        client: TestClient, published_data_root: Path, service: FakeService):
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, published_data_root, borrower="Kestrel Tools Pvt Ltd")
    doc = _statement(published_data_root, case_id, STATEMENT, pending={"transactions[6].debit"})
    other = add_doc(published_data_root, case_id, "audited_financial_statements", {"company_name": "Kestrel Tools"})

    body = client.get(f"/api/cases/{case_id}/documents/{doc}/content", headers=headers).json()
    months = body["months"]
    assert months["source"] == "transactions" and months["undated"] == 1   # the undated entry is in no month
    april, may = months["rows"]
    assert (april["month"], april["label"], may["label"]) == ("2025-04", "Apr 2025", "May 2025")
    assert (april["credits"], april["credit_count"], april["debits"], april["debit_count"]) == (745_000, 2, 145_000, 2)
    # The balance on the month's last entry: of two entries on 28 April, the one printed last.
    assert (april["closing_balance"], april["closing_date"], april["closing_page"]) == (1_100_000, "2025-04-28", 3)
    assert (april["first_page"], april["last_page"]) == (2, 3)
    assert april["returned_cheques"] == 1 and may["returned_cheques"] == 0
    assert april["status"] == "confirmed" and may["status"] == "not_confirmed"   # a cell of May is waiting for review
    assert (may["credits"], may["debits"], may["closing_balance"], may["closing_page"]) == (820_000, 92_000, 1_828_000, 5)
    assert client.get(f"/api/cases/{case_id}/documents/{other}/content",
                      headers=headers).json()["months"] == {"source": "none", "rows": [], "undated": 0}


def test_returned_cheques_follow_the_conduct_analysis_gate_and_a_newest_first_statement_closes_on_its_first_line(
        client: TestClient, published_data_root: Path, service: FakeService):
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, published_data_root, borrower="Kestrel Tools Pvt Ltd", assessment_open=False)
    doc = _statement(published_data_root, case_id, [r for r in reversed(STATEMENT) if r["date"]])

    months = client.get(f"/api/cases/{case_id}/documents/{doc}/content", headers=headers).json()["months"]
    assert [m["returned_cheques"] for m in months["rows"]] == [None, None]   # the analysis is behind the gate
    april = months["rows"][0]
    # Printed newest first: of the two entries on 28 April, the one printed first is the day's last.
    assert (april["credits"], april["closing_balance"], april["closing_page"]) == (745_000, 1_100_000, 3)


def test_reading_a_documents_content_needs_the_field_list_permission(client: TestClient, published_data_root: Path,
                                                                    service: FakeService):
    headers = sign_in(client, RM)
    case_id = make_case(client, headers, published_data_root)
    doc = _unidentified(published_data_root, case_id)
    assert client.get(f"/api/cases/{case_id}/documents/{doc}/content", headers=headers).status_code == 403
    assert service.asked == []


def test_another_cases_document_is_not_found(client: TestClient, published_data_root: Path, service: FakeService):
    headers = sign_in(client, ANALYST)
    mine = make_case(client, headers, published_data_root)
    other = make_case(client, headers, published_data_root, borrower="Harbourline Traders Pvt Ltd")
    doc = _unidentified(published_data_root, other)
    assert client.get(f"/api/cases/{mine}/documents/{doc}/content", headers=headers).status_code == 404
    assert client.get(f"/api/cases/{mine}/documents/DOC-none/content", headers=headers).status_code == 404
    assert service.asked == []


def test_page_text_is_cut_to_the_configured_pages_and_characters(client: TestClient, published_data_root: Path,
                                                                 service: FakeService, features_on: dict,
                                                                 monkeypatch: pytest.MonkeyPatch):
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, published_data_root)
    doc = _unidentified(published_data_root, case_id, pages=3)
    service.pages = [{"page": n, "text": "x" * 40} for n in (1, 2, 3)]
    monkeypatch.setattr(document_content, "limits", lambda: (2, 60))

    body = client.get(f"/api/cases/{case_id}/documents/{doc}/content", headers=headers).json()
    assert service.asked == [(case_id, "sha-loose", 1, 2)]          # never more pages than allowed
    assert [len(p["text"]) for p in body["pages"]] == [40, 20] and body["page_text"] == "cut"

    service.down = True
    body = client.get(f"/api/cases/{case_id}/documents/{doc}/content", headers=headers).json()
    assert body["pages"] == [] and body["page_text"] == "unavailable" and body["figures"]["source"] == "none"


def test_the_limits_come_from_the_application_configuration(monkeypatch: pytest.MonkeyPatch):
    from engine import config

    monkeypatch.setattr(config, "load_app_config", lambda: {"document_content": {"max_pages": 4, "max_chars": 900}})
    assert document_content.limits() == (4, 900)
    monkeypatch.setattr(config, "load_app_config", lambda: {})
    assert document_content.limits() == (document_content.DEFAULT_MAX_PAGES, document_content.DEFAULT_MAX_CHARS)
