"""Financial statements as companies print them, not only as the first templates did (FRD F-15.3, F-15.3a to F-15.3d;
docs/financial_tables_fix.md).

Each test is marked with the phase of that plan that makes it pass. The marks are strict: a test that starts passing
fails the run until its mark is removed, so a phase is finished only when its tests are unmarked."""

from __future__ import annotations

from pathlib import Path

import pytest

from ingestion.config.loader import load_dir
from ingestion.stages.extract.run import extract_instance
from ingestion.stages.score import decide
from ingestion.stages.validate import table_checks, validate_instance

from . import pagekit

DOC = "audited_financial_statements"
CFG = load_dir(Path(__file__).resolve().parents[3] / "config" / "ingestion", version="dev")

PHASE3 = pytest.mark.xfail(strict=True, reason="phase 3: locate the statements; consolidated or standalone")

# A Note column between the label and the figures, as filed accounts print it.
NOTE_COLS = (380.0, 470.0, 560.0)


def _read(pages: list) -> dict:
    return extract_instance(CFG, DOC, pages, None)


def _row(table: dict, label: str) -> tuple:
    for r in table["rows"]:
        if label.lower() in str(r["cells"].get("particulars") or "").lower():
            return r["cells"]["current_period"], r["cells"]["previous_period"]
    raise AssertionError(f"no row {label!r} in {[r['cells'].get('particulars') for r in table['rows']]}")


def _checks(pages: list) -> dict[str, str]:
    out = _read(pages)
    return {c["id"]: c["outcome"] for c in validate_instance(CFG, DOC, pages, out["fields"], out["tables"])}


# --- A statement of profit and loss with a Note column, over two pages ---------------------------------------------


def _note_pl(pbt: str = "200.00") -> list:
    p1 = pagekit.page(1, [
        (30, "KESTREL FABRICATORS PRIVATE LIMITED"),
        (44, "Statement of Profit & Loss for the year ended 31st March 2026"),
        (58, "(All amounts in Rs. lakhs, unless otherwise stated)"),
        (80, "Particulars", "Note", "For the year ended", "For the year ended"),
        (91, None, None, "31 March 2026", "31 March 2025"),
        (110, "I. Revenue from operations", "22", "1,250.40", "1,100.20"),
        (124, "II. Other income", "23", "20.10", "15.30"),
        (138, "III. Total income (I + II)", None, "1,270.50", "1,115.50"),
        (152, "IV. Expenses"),
        (166, "Cost of materials consumed", "24", "800.00", "700.00"),
        (180, "Employee benefits expense", "25", "150.00", "140.00"),
    ], cols=NOTE_COLS)
    p2 = pagekit.page(2, [
        (110, "Finance costs", "26", "40.00", "35.00"),
        (124, "Depreciation and amortisation expense", "27", "30.00", "28.00"),
        (138, "Other expenses", "28", "50.50", "42.50"),
        (152, "Total expenses (IV)", None, "1,070.50", "945.50"),
        (166, "V. Profit before tax (III - IV)", None, pbt, "170.00"),
        (180, "VI. Tax expense"),
        (194, "(1) Current tax", None, "50.00", "42.50"),
        (208, "(2) Deferred tax", None, "2.00", "-"),
        (222, "Total tax expense", None, "52.00", "42.50"),
        (236, "VII. Profit for the year (V - VI)", None, "148.00", "127.50"),
        (260, "The accompanying notes form an integral part of the financial statements."),
        (280, "As per our report of even date"),
    ], cols=NOTE_COLS)
    return [p1, p2]


def test_a_profit_and_loss_headed_differently_and_running_over_two_pages_is_read_in_full():
    t = _read(_note_pl())["tables"]["profit_and_loss"]
    assert t["status"] == "found"
    assert (t["source"]["page_start"], t["source"]["page_end"]) == (1, 2)
    assert _row(t, "Revenue from operations") == (1250.40, 1100.20)
    assert _row(t, "Cost of materials consumed") == (800.00, 700.00)   # the note number is not read as a figure
    assert _row(t, "Profit before tax") == (200.00, 170.00)
    assert _row(t, "Deferred tax") == (2.00, 0)
    assert _row(t, "Profit for the year") == (148.00, 127.50)


# --- A balance sheet with a Note column, over two pages -------------------------------------------------------------


def _note_bs() -> list:
    p1 = pagekit.page(1, [
        (30, "KESTREL FABRICATORS PRIVATE LIMITED"),
        (44, "Balance Sheet as at 31st March, 2026"),
        (58, "(All amounts in Rs. lakhs, unless otherwise stated)"),
        (80, "Particulars", "Note", "As at", "As at"),
        (91, None, None, "31 March 2026", "31 March 2025"),
        (110, "EQUITY AND LIABILITIES"),
        (124, "Shareholders' funds"),
        (138, "Share capital", "3", "100.00", "100.00"),
        (152, "Reserves and surplus", "4", "548.00", "400.00"),
        (166, "Non-current liabilities"),
        (180, "Long-term borrowings", "5", "300.00", "320.00"),
        (194, "Current liabilities"),
        (208, "Short-term borrowings", "6", "250.00", "230.00"),
        (222, "Trade payables", "7", "180.00", "150.00"),
        (236, "Other current liabilities", "8", "72.00", "60.00"),
        (250, "TOTAL", None, "1,450.00", "1,260.00"),
    ], cols=NOTE_COLS)
    p2 = pagekit.page(2, [
        (110, "ASSETS"),
        (124, "Non-current assets"),
        (138, "Property, plant and equipment", "9", "600.00", "560.00"),
        (152, "Current assets"),
        (166, "Inventories", "10", "350.00", "300.00"),
        (180, "Trade receivables", "11", "400.00", "320.00"),
        (194, "Cash and cash equivalents", "12", "100.00", "80.00"),
        (208, "TOTAL", None, "1,450.00", "1,260.00"),
        (230, "The accompanying notes form an integral part of the financial statements."),
        (250, "As per our report of even date"),
    ], cols=NOTE_COLS)
    return [p1, p2]


def test_a_balance_sheet_running_over_two_pages_is_read_in_full_and_balances():
    pages = _note_bs()
    t = _read(pages)["tables"]["balance_sheet"]
    assert t["status"] == "found"
    assert t["source"]["page_end"] == 2
    assert _row(t, "Share capital") == (100.00, 100.00)
    assert _row(t, "Cash and cash equivalents") == (100.00, 80.00)
    checks = _checks(pages)
    assert checks["balance_sheet_balances"] == "pass"
    assert checks["balance_sheet_balances_previous"] == "pass"


# --- The summary layout the first template used, when it runs onto a second page ----------------------------------

PL = [
    ("Revenue from operations", "1,250.40", "1,100.20"),
    ("Other income", "20.10", "15.30"),
    ("Total income", "1,270.50", "1,115.50"),
    ("Expenses",),
    ("Cost of materials consumed", "800.00", "700.00"),
    ("Employee benefits expense", "150.00", "140.00"),
    ("Finance costs", "40.00", "35.00"),
    ("Depreciation and amortisation expense", "30.00", "28.00"),
    ("Other expenses", "50.50", "42.50"),
    ("Total expenses", "1,070.50", "945.50"),
    ("Profit before tax", "200.00", "170.00"),
    ("Tax expense",),
    ("Current tax", "50.00", "42.50"),
    ("Deferred tax", "2.00", "-"),
    ("Total tax expense", "52.00", "42.50"),
    ("Profit for the year", "148.00", "127.50"),
]
EBITDA = ("EBITDA", "270.00", "233.00")
HEADING = "STATEMENT OF PROFIT AND LOSS FOR THE YEAR ENDED 31 MARCH 2026"


def _summary_pl(no: int, heading: str, body: list[tuple]) -> pagekit.Page:
    return pagekit.page(no, [
        (40, heading),
        (60, None, "Year ended 31", "Year ended 31"),
        (71, "Particulars", "March 2026", "March 2025"),
        (82, None, "Rs. lakhs", "Rs. lakhs"),
        *[(100 + 14 * i, *r) for i, r in enumerate(body)],
    ])


def _continued(no: int, body: list[tuple]) -> pagekit.Page:
    return pagekit.page(no, [(60 + 14 * i, *r) for i, r in enumerate(body)])


def test_rows_on_the_next_page_are_not_dropped():
    t = _read([_summary_pl(1, HEADING, PL[:9]), _continued(2, [*PL[9:], EBITDA])])["tables"]["profit_and_loss"]
    assert t["status"] == "found"
    assert t["source"]["page_end"] == 2
    assert _row(t, "Profit for the year") == (148.00, 127.50)
    assert not any("EBITDA" in str(r["cells"]["particulars"]) for r in t["rows"])


def test_a_table_whose_end_never_appears_is_incomplete_not_found():
    t = _read([_summary_pl(1, HEADING, PL[:9])])["tables"]["profit_and_loss"]
    assert t["status"] == "found_incomplete"
    assert _row(t, "Revenue from operations") == (1250.40, 1100.20)   # what was read is kept


def test_an_incomplete_table_goes_to_review():
    cls = {"type": DOC, "confidence": 1.0, "mixed_content": []}
    tables = {"profit_and_loss": {"status": "found_incomplete", "reason": None, "rows": []}}
    assert {"kind": "table_incomplete", "table": "profit_and_loss"} in decide(CFG, "A", cls, {}, [], tables)["reasons"]


# --- Accounting checks while the table is read ----------------------------------------------------------------------


def test_a_profit_and_loss_that_adds_up_passes_its_checks():
    checks = _checks(_note_pl())
    for c in ("pnl_pbt", "pnl_pbt_previous", "pnl_pat", "pnl_pat_previous"):
        assert checks[c] == "pass", c


def test_a_profit_before_tax_that_does_not_add_up_fails_its_check():
    checks = _checks(_note_pl(pbt="210.00"))
    assert checks["pnl_pbt"] == "fail"
    assert checks["pnl_pbt_previous"] == "pass"


def test_the_table_checks_alone_can_judge_a_reading_before_it_is_chosen():
    tables = _read(_note_pl(pbt="210.00"))["tables"]
    got = {c["id"]: c["outcome"] for c in table_checks(CFG, DOC, tables)}
    assert got["pnl_pbt"] == "fail" and got["pnl_pat"] == "fail" and got["pnl_pat_previous"] == "pass"
    assert "required_present" not in got   # a check on fields is not a table check


def test_a_statement_that_prints_no_totals_is_not_judged():
    pages = [_summary_pl(1, HEADING, [("Revenue from operations", "1,250.40", "1,100.20"), ("Profit before tax", "200.00", "170.00"), EBITDA])]
    assert not any(c.startswith("pnl_") for c in _checks(pages))


# --- Finding the statement, not the first page that mentions it ---------------------------------------------------


def _directors_report() -> pagekit.Page:
    return pagekit.page(1, [
        (40, "DIRECTORS' REPORT"),
        (60, "Your Directors present the annual report and the audited financial"),
        (71, "statements of the Company for the year ended 31 March 2026."),
        (90, "FINANCIAL RESULTS"),
        (105, "The summary of the Statement of Profit and Loss for the year"),
        (116, "ended 31 March 2026 is given below:"),
        (135, None, "Year ended 31", "Year ended 31"),
        (146, "Particulars", "March 2026", "March 2025"),
        (157, None, "Rs. lakhs", "Rs. lakhs"),
        (175, "Revenue from operations", "1,250", "1,100"),
        (189, "Profit before tax", "200", "170"),
        (203, "Profit for the year", "148", "128"),
        (225, "DIVIDEND"),
        (240, "Your Directors do not recommend a dividend for the year."),
    ])


@PHASE3
def test_a_summary_in_the_directors_report_is_not_taken_for_the_statement():
    t = _read([_directors_report(), _summary_pl(2, HEADING, [*PL, EBITDA])])["tables"]["profit_and_loss"]
    assert t["status"] == "found"
    assert t["source"]["page_start"] == 2
    assert _row(t, "Employee benefits expense") == (150.00, 140.00)


# --- Consolidated or standalone -------------------------------------------------------------------------------------

CONSOLIDATED = [
    ("Revenue from operations", "2,000.00", "1,800.00"),
    ("Other income", "30.00", "20.00"),
    ("Total income", "2,030.00", "1,820.00"),
    ("Expenses",),
    ("Cost of materials consumed", "1,300.00", "1,200.00"),
    ("Employee benefits expense", "200.00", "180.00"),
    ("Finance costs", "60.00", "50.00"),
    ("Depreciation and amortisation expense", "40.00", "35.00"),
    ("Other expenses", "80.00", "75.00"),
    ("Total expenses", "1,680.00", "1,540.00"),
    ("Share of profit of associates", "10.00", "5.00"),
    ("Profit before tax", "360.00", "285.00"),
    ("Tax expense",),
    ("Current tax", "90.00", "71.25"),
    ("Total tax expense", "90.00", "71.25"),
    ("Profit for the year", "270.00", "213.75"),
    ("Profit attributable to non-controlling interest", "20.00", "15.00"),
    ("EBITDA", "460.00", "370.00"),
]


@PHASE3
def test_with_both_sets_of_accounts_standalone_is_used_and_consolidated_kept():
    out = _read([
        _summary_pl(1, "CONSOLIDATED " + HEADING, CONSOLIDATED),
        _summary_pl(2, "STANDALONE " + HEADING, [*PL, EBITDA]),
    ])
    main, other = out["tables"]["profit_and_loss"], out["tables"]["profit_and_loss_other_basis"]
    assert out["fields"]["consolidation_basis"]["value"] == "standalone"
    assert (main["basis"], other["basis"]) == ("standalone", "consolidated")
    assert main["source"]["page_start"] == 2
    assert _row(main, "Revenue from operations") == (1250.40, 1100.20)
    assert _row(other, "Revenue from operations") == (2000.00, 1800.00)


@PHASE3
def test_accounts_that_do_not_say_are_standalone_not_stated():
    out = _read([_summary_pl(1, HEADING, [*PL, EBITDA])])
    assert out["fields"]["consolidation_basis"]["value"] == "standalone_not_stated"
    assert out["tables"]["profit_and_loss"]["basis"] == "standalone_not_stated"
