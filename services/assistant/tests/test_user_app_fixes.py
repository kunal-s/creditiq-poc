"""Fixes for what the test in the user's own app showed (23 Dec, three LAP cases): each test is one failure of that
run, held on the fake engine so that it stays fixed."""

import json

import pytest
from dataclasses import replace

from assistant import case_card, config
from assistant.tools import document_fields
from assistant.check import judge, year_of
from assistant.numbers import find

from . import fakes
from .conftest import CONFIG
from .fakes import CASE, CR
from .test_tools import call, make_runner

TEXTS = config.load(CONFIG).runtime.notes
REVIEWER = "t-reviewer"
REVIEW_ITEMS = [
    {"id": "r1", "case_id": CASE, "kind": "party", "ref": "party:doc-pan", "status": "open",
     "summary": "02_PAN_Card_Aditya.pdf: ADITYA VARMA PENDYALA matches no party on this case; may not belong to this case"},
    {"id": "r2", "case_id": CASE, "kind": "party", "ref": "party:doc-gone", "status": "decided",
     "summary": "x.pdf: SOMEONE matches no party on this case; may not belong to this case"},
    {"id": "r3", "case_id": CASE, "kind": "field", "ref": "field:f1", "status": "open", "summary": "a field to check"},
    {"id": "r4", "case_id": CASE, "kind": "party", "ref": "party:doc-bank", "status": "open", "summary": "no colon here"},
]


def judged(answer, results, *, explanation="", cannot=False):
    final = {"answer": answer, "explanation": explanation, "sources": list(results), "cannot_answer": cannot}
    return judge(final, results, "q", None, limit_reached=False, partial=False, texts=TEXTS)


@pytest.fixture
def reviewer(monkeypatch):
    """An analyst who may also read the review list, as the bank's analysts and credit managers may."""
    monkeypatch.setitem(fakes.USERS, REVIEWER, {**fakes.USERS["t-analyst"],
                                                "permissions": fakes.USERS["t-analyst"]["permissions"] + ["review.read"]})
    return REVIEWER


# --- the check ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["the GST returns (GSTR-3B) for Dec 2025 to Nov 2026", "the ITR-4 for AY 2026-27",
                                  "Form 16 and Form 26AS", "income under Section 44AD", "GSTR 1 and GSTR-9"])
def test_the_name_of_a_return_or_form_is_not_a_figure(text):
    assert find(text) == []


def test_a_figure_next_to_a_form_name_is_still_read():
    assert [f.raw for f in find("Form 16 shows gross salary of ₹11,16,000")] == ["₹11,16,000"]


def test_an_answer_that_names_gstr_3b_is_not_marked_low():
    checklist = {"R1": {"items": [{"item": "GST returns (GSTR-3B), last twelve months", "status": "missing"}],
                        "counts": {"missing_count": 1, "satisfied_count": 13}}}
    v = judged("The only document still missing is the GST returns (GSTR-3B) for Dec 2025 to Nov 2026.", checklist)
    assert v.confidence == "high" and v.untraced == []


def test_a_count_of_checklist_items_traces_as_a_count():
    checklist = {"R1": {"items": [], "counts": {"missing_count": 1, "in_review_count": 13}}}
    assert judged("1 item is missing and 13 are in review.", checklist).confidence == "high"
    assert judged("2 items are missing.", checklist).confidence == "low"


# --- the assessment is not open ----------------------------------------------------------------------------------

@pytest.mark.parametrize("tool, args, says", [
    ("get_financial_lines", {"lines": ["revenue_from_operations"]}, "get_document_fields"),
    ("calculate_ratio", {"ratio": "current ratio"}, "never work the ratio out yourself"),
    ("get_bank_conduct", {}, "get_monthly_series"),
])
async def test_a_tool_that_waits_for_the_assessment_says_where_else_to_look(cfg, engine, tool, args, says):
    for route in ("spread", "transactions/conduct"):
        engine.status[f"/api/cases/{CASE}/{route}"] = 409
    out = await call(await make_runner(cfg, engine), tool, args)
    assert out["status"] == "not_available" and out["reason"] == "the assessment is not open yet"
    assert says in out["instead"]


async def test_the_policy_tool_has_nothing_else_to_offer(cfg, engine):
    engine.status[f"/api/cases/{CASE}/policy"] = 409
    out = await call(await make_runner(cfg, engine), "get_policy_results", {})
    assert out["status"] == "not_available" and "instead" not in out


async def test_the_card_says_what_can_still_be_read_when_the_assessment_is_not_open(cfg, engine):
    engine.status[f"/api/cases/{CASE}/spread"] = 409
    text = (await make_runner(cfg, engine)).ctx.card.text
    assert "the assessment is not open yet" in text and "get_document_fields" in text


# --- the change from one year to the next ------------------------------------------------------------------------

async def test_each_line_carries_its_change_from_the_year_before(cfg, engine):
    out = await call(await make_runner(cfg, engine), "get_financial_lines",
                     {"lines": ["revenue_from_operations", "total_borrowings", "pat_margin"]})
    [(span, rev)] = out["changes"]["revenue_from_operations"].items()
    assert span == "FY2025 to FY2026" and rev["direction"] == "up" and rev["inr"] == 7 * CR
    assert rev["change_pct"] == 15.6                                      # (52 - 45) / 45
    assert "total_borrowings" not in out["changes"]                       # FY2025 has no value
    assert "pat_margin" not in out["changes"]                             # a percentage, not rupees


async def test_a_fall_is_given_as_a_positive_gap_going_down(cfg, engine):
    out = await call(await make_runner(cfg, engine), "get_financial_lines", {"lines": ["finance_costs"]})
    [entry] = out["changes"]["finance_costs"].values()
    assert entry["direction"] == "down" and entry["inr"] == 15_000_000 and entry["change_pct"] == -100.0


async def test_the_check_traces_a_year_on_year_gap_to_the_change(cfg, engine):
    out = await call(await make_runner(cfg, engine), "get_financial_lines", {"lines": ["revenue_from_operations"]})
    answer = "FY2026 was higher than FY2025 by ₹7,00,00,000."
    assert judged(answer, {"R1": out}).confidence == "high"
    assert judged("FY2026 was higher than FY2025 by ₹7,10,00,000.", {"R1": out}).confidence == "low"


# --- a field asked by a name the document does not use --------------------------------------------------------------

async def test_a_field_name_not_on_the_document_comes_back_with_the_names_it_has(cfg, engine):
    out = await call(await make_runner(cfg, engine), "get_document_fields",
                     {"document": "D2", "fields": ["company_name", "signing_partner"]})
    assert list(out["fields"]) == ["company_name"]
    assert out["missing"] == ["signing_partner: not a field of this document"]
    assert set(out["known"]) == {"auditor", "company_name", "pan"}


async def test_no_known_list_when_every_name_was_found(cfg, engine):
    out = await call(await make_runner(cfg, engine), "get_document_fields", {"document": "D2", "fields": ["pan"]})
    assert "known" not in out


# --- names that match no party -----------------------------------------------------------------------------------

async def test_name_flags_answer_while_the_cross_checks_wait_for_the_assessment(cfg, engine, reviewer):
    engine.routes["/api/review"] = REVIEW_ITEMS
    engine.status[f"/api/cases/{CASE}/cross-verification"] = 409
    out = await call(await make_runner(cfg, engine, token=reviewer), "get_cross_check_results", {"check": "names"})
    assert out["status"] == "ok" and out["checks"] == {} and "assessment is not open" in out["checks_note"]
    [flag] = out["name_flags"]                                  # open party flags only, each with its text
    assert flag["doc"].startswith("D") and flag["type"] == "PAN card"
    assert flag["flag"].startswith("ADITYA VARMA PENDYALA matches no party")
    assert ".pdf" not in str(out)                               # the file name is never sent


async def test_name_flags_come_with_the_cross_checks_when_they_have_run(cfg, engine, reviewer):
    engine.routes["/api/review"] = REVIEW_ITEMS
    out = await call(await make_runner(cfg, engine, token=reviewer), "get_cross_check_results", {})
    assert out["checks"] and len(out["name_flags"]) == 1


async def test_a_role_that_cannot_read_the_review_list_gets_no_name_flags(cfg, engine):
    engine.routes["/api/review"] = REVIEW_ITEMS
    engine.status[f"/api/cases/{CASE}/cross-verification"] = 409
    out = await call(await make_runner(cfg, engine), "get_cross_check_results", {})
    assert out["status"] == "not_available" and "name_flags" not in out
    assert "/api/review" not in engine.calls


async def test_name_flags_are_left_out_when_the_review_list_cannot_be_read(cfg, engine, reviewer):
    engine.status["/api/review"] = 500
    out = await call(await make_runner(cfg, engine, token=reviewer), "get_cross_check_results", {})
    assert out["checks"] and "name_flags" not in out


# --- whose bank statement ----------------------------------------------------------------------------------------

async def test_a_bank_statement_series_says_whose_statement_it_is(cfg, engine):
    engine.routes[f"/api/cases/{CASE}/documents/doc-bank/content"]["fields"] = [
        {"field": "account_holder_name", "label": "Account holder", "value": "Lakshmi Prasanna Pendyala", "page": 1}]
    out = await call(await make_runner(cfg, engine), "get_monthly_series",
                     {"source": "bank", "document": "D3", "measure": "balance"})
    assert out["holder"] == "Lakshmi Prasanna Pendyala" and out["last"] == "2026-03"


async def test_gst_sales_have_no_holder(cfg, engine):
    out = await call(await make_runner(cfg, engine), "get_monthly_series", {"source": "gst", "measure": "sales"})
    assert "holder" not in out


# --- years written as a list ---------------------------------------------------------------------------------------

LINES_3Y = {"R1": {"lines": {"revenue_from_operations": {
    "FY2025": {"value": 3.39, "unit": "cr", "inr": 33_910_000, "text": "₹3,39,10,000 (3.39 cr)"},
    "FY2026": {"value": 3.86, "unit": "cr", "inr": 38_640_000, "text": "₹3,86,40,000 (3.86 cr)"},
    "FY2027": {"value": 2.01, "unit": "cr", "inr": 20_092_800, "text": "₹2,00,92,800 (2.01 cr)"}}}}}


@pytest.mark.parametrize("answer, confidence", [
    ("Revenue was ₹3,39,10,000 (3.39 cr) in FY2025, ₹3,86,40,000 (3.86 cr) in FY2026, and ₹2,00,92,800 (2.01 cr) "
     "in FY2027 provisional.", "high"),
    ("Revenue was ₹3,39,10,000 in FY2025, ₹3,86,40,000 in FY2026 and ₹2,00,92,800 in FY2027.", "high"),
    ("FY2025: ₹3,39,10,000, FY2026: ₹3,86,40,000.", "high"),
    ("Revenue was ₹3,86,40,000 in FY2025, ₹3,39,10,000 in FY2026.", "low"),          # the years swapped
])
def test_a_year_that_closes_one_figure_is_not_tied_to_the_next_by_its_comma(answer, confidence):
    assert judged(answer, LINES_3Y).confidence == confidence


# --- a provisional year that covers only some months -------------------------------------------------------------

@pytest.fixture
def provisional(engine):
    """The fake case with a third year: provisional statements for April to September 2026."""
    base = f"/api/cases/{CASE}"
    engine.routes[f"{base}/documents"].append({"id": "doc-prov", "classification": {"types": ["financial_statement"]},
                                               "status": "extracted", "file_id": "f-prov", "page_from": 1,
                                               "period": {"start": "2026-04-01", "end": "2026-09-30"}})
    sp = engine.routes[f"{base}/spread"]
    sp["columns"].append({"fy": "FY 2026-27", "basis": "provisional"})
    for row in sp["rows"]:
        row["cells"].append({"value": 20 * CR, "evidence": [{"document_id": "doc-prov", "page": 3}]}
                            if row["key"] == "revenue_from_operations" else {"value": None})
    return engine


async def test_the_card_gives_the_months_a_provisional_year_covers(cfg, provisional):
    text = (await make_runner(cfg, provisional)).ctx.card.text
    assert "FY2027 provisional (Apr 2026–Sep 2026; this year so far)" in text and "FY2026 audited," in text


async def test_no_change_is_worked_out_against_a_provisional_year(cfg, provisional):
    out = await call(await make_runner(cfg, provisional), "get_financial_lines", {"lines": ["revenue_from_operations"]})
    assert list(out["changes"]["revenue_from_operations"]) == ["FY2025 to FY2026"]
    assert out["periods"] == {"FY2027": "Apr 2026–Sep 2026, provisional: months already past, not a forecast"}
    assert out["years"]["FY2027"] == "provisional"


# --- an engine ratio this case does not work out -----------------------------------------------------------------

async def test_an_engine_ratio_missing_here_is_never_given_by_a_formula_of_the_models_own(cfg, engine):
    policy = engine.routes[f"/api/cases/{CASE}/policy"]
    policy["norms"] = [n for n in policy["norms"] if n["id"] != "dscr"]          # as on a loan against property
    out = await call(await make_runner(cfg, engine), "calculate_ratio",
                     {"ratio": "DSCR", "formula": "ebitda / finance_costs", "unit": "x"})
    assert out["status"] == "missing" and "not for this case" in out["reason"] and "years" not in out


async def test_a_ratio_the_engine_never_works_out_still_takes_a_formula(cfg, engine):
    out = await call(await make_runner(cfg, engine), "calculate_ratio",
                     {"ratio": "EBITDA to borrowings", "formula": "ebitda / total_borrowings", "unit": "x"})
    assert out.get("status", "ok") == "ok" and out["years"]["FY2026"]["approved"] is False


# --- a line the statement does not print -------------------------------------------------------------------------

async def test_a_line_the_statement_does_not_print_is_never_given_as_zero(cfg, engine):
    for row in engine.routes[f"/api/cases/{CASE}/spread"]["rows"]:
        if row["key"] == "finance_costs":                 # as the engine keeps a proprietor's reserves and surplus
            row["cells"][0] = {"value": 0.0, "evidence": [], "working": {"state": "not_printed"}}
    out = await call(await make_runner(cfg, engine), "get_financial_lines", {"lines": ["finance_costs"]})
    assert "FY2026" not in out["lines"]["finance_costs"] and "FY2025" in out["lines"]["finance_costs"]
    assert any(m.startswith("finance_costs FY2026: not printed on D2, so not a zero") for m in out["missing"])
    assert "finance_costs" not in out.get("changes", {})


# --- a document's year or month from the engine's key, when its period has no dates ----------------------------

@pytest.mark.parametrize("kind, key, text", [
    ("period", "Jul | 2026-27", "Jul 2026"), ("period", "Jan | 2025-26", "Jan 2026"), ("period", "September 2025", "Sep 2025"),
    ("period", "Apr-Jun 2025", "Apr 2025–Jun 2025"), ("year", "AY 2025-26", "AY 2025-26"), ("year", "2025-26", "2025-26"),
    ("year", "FY2025", "FY2025"), ("year", "2025-03-31", "to Mar 2025"),
    ("account", "50100288340917", ""), ("person", "PAN ABCDE1234F", ""), ("person", "Asha Rao", ""),
    ("period", "Asha Rao", ""), (None, "Jul 2025", ""),
])
def test_a_key_gives_a_year_or_month_and_never_an_account_or_a_person(kind, key, text):
    assert case_card.key_period(kind, key)[0] == text


@pytest.fixture
def keyed(engine):
    """Documents read before the engine kept a period's dates: the key alone says which year or month each is for."""
    engine.routes["/api/config/document-types"]["types"] += [
        {"id": "income_tax_return", "name": "Income tax return", "instance_key": "year"}]
    for t in engine.routes["/api/config/document-types"]["types"]:
        t.setdefault("instance_key", {"gst_return": "period", "bank_statement": "account", "pan_card": "person"}.get(t["id"]))
    docs = engine.routes[f"/api/cases/{CASE}/documents"]
    for d in docs:
        if d["id"] in ("doc-gst", "doc-pan", "doc-bank"):
            d["period"] = None
            d["instance_key"] = {"doc-gst": "Jul | 2025-26", "doc-pan": "PAN ABCDE1234F", "doc-bank": "50100288340917"}[d["id"]]
    docs += [{"id": f"doc-itr{y}", "classification": {"types": ["income_tax_return"]}, "status": "extracted",
              "file_id": f"f-itr{y}", "page_from": 1, "period": None, "instance_key": f"{y}-{y - 1999:02d}"}
             for y in (2026, 2025)]
    docs.append({"id": "doc-gst2", "classification": {"types": ["gst_return"]}, "status": "extracted", "file_id": "f-gst2",
                 "page_from": 1, "period": None, "instance_key": "Apr | 2025-26"})
    return engine


async def test_the_card_shows_the_year_or_month_a_key_holds_and_sorts_by_it(cfg, keyed):
    card = (await make_runner(cfg, keyed)).ctx.card
    rows = {d.document_id: d for d in card.documents}
    assert rows["doc-gst"].period == "Jul 2025" and rows["doc-gst2"].period == "Apr 2025"
    assert int(rows["doc-gst2"].d[1:]) < int(rows["doc-gst"].d[1:])               # April before July
    # a tax return's bare year is its assessment year, said so: "2025-26" alone was read as the FY2025-26 return
    assert rows["doc-itr2025"].period == "AY 2025-26" and int(rows["doc-itr2025"].d[1:]) < int(rows["doc-itr2026"].d[1:])
    assert rows["doc-gst"].period == "Jul 2025"                                   # other documents' keys unchanged
    assert rows["doc-pan"].period == "" and rows["doc-bank"].period == ""
    assert "ABCDE1234F" not in card.text and "50100288340917" not in card.text


# --- a total for each financial year over months ------------------------------------------------------------------

async def test_monthly_sales_give_a_total_for_each_financial_year(cfg, engine):
    facts = engine.routes[f"/api/cases/{CASE}/facts"]
    facts["months"].append({"month": "2026-04", "gst": 10_000_000, "gst_filed": "2026-05-20",
                            "gst_evidence": [{"document_id": "doc-gst", "page": 3}]})
    out = await call(await make_runner(cfg, engine), "get_monthly_series", {"source": "gst", "measure": "sales"})
    assert out["by_year"]["FY2026"]["months"] == 2 and out["by_year"]["FY2026"]["inr"] == 90_000_000
    assert out["by_year"]["FY2027"] == {"months": 1, **{k: v for k, v in out["by_year"]["FY2027"].items() if k != "months"}}
    assert out["by_year"]["FY2027"]["inr"] == 10_000_000 and out["total"]["inr"] == 100_000_000


async def test_a_balance_has_no_yearly_total(cfg, engine):
    out = await call(await make_runner(cfg, engine), "get_monthly_series",
                     {"source": "bank", "measure": "balance", "document": "D3"})
    assert "by_year" not in out and "average" in out


# --- a statement's columns named by year --------------------------------------------------------------------------

@pytest.mark.parametrize("start, end, period, names", [
    ("2024-04-01", "2025-03-31", "Apr 2024–Mar 2025", ("FY2025", "FY2024")),
    ("2026-04-01", "2026-09-30", "Apr 2026–Sep 2026", ("Apr 2026–Sep 2026, part of FY2027", "FY2026")),
    ("2025-01-01", "2025-12-31", "Jan 2025–Dec 2025", ("year to Dec 2025", "year to Dec 2024")),
    ("", "", "", None), ("2020-04-01", "2025-03-31", "", None),
])
def test_a_statements_columns_are_named_by_the_year_they_are_for(start, end, period, names):
    doc = case_card.CardDocument("D1", "doc", "financial_statement", "Financial statements", period, "read", "extracted",
                                 start, end)
    assert document_fields.column_names(doc) == names


async def test_the_document_tool_names_each_column_by_year(cfg, engine):
    content = engine.routes[f"/api/cases/{CASE}/documents/doc-fs26/content"]
    content["fields"].append({"field": "profit_and_loss[0]", "label": "Total income (gross receipts)",
                              "value": "Current period: 72,40,000; Previous period: 64,80,000", "page": 2})
    out = await call(await make_runner(cfg, engine), "get_document_fields", {"document": "D2"})
    assert out["fields"]["profit_and_loss[0]"]["value"] == "FY2026: 72,40,000; FY2025: 64,80,000"


# --- a follow-up's figures, and a gap worked out again -----------------------------------------------------------

def test_figures_from_an_earlier_checked_answer_trace_in_a_follow_up():
    earlier = ["The first valuer gave ₹3,23,50,000 and the second ₹3,11,25,000."]
    final = {"answer": "The two values are ₹3,23,50,000 and ₹3,11,25,000.", "explanation": "", "sources": [],
             "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    assert judge(final, {}, "How far apart are they?", None, limit_reached=False, partial=False, texts=texts,
                 earlier=earlier).confidence == "high"
    assert judge(final, {}, "How far apart are they?", None, limit_reached=False, partial=False,
                 texts=texts).confidence == "low"


@pytest.mark.parametrize("answer, confidence", [
    ("₹3,23,50,000 and ₹3,11,25,000 are ₹12,25,000 apart.", "high"),
    ("₹3,23,50,000 and ₹3,11,25,000 are ₹12,50,000 apart.", "low"),               # worked out wrong
    ("₹3,23,50,000 and ₹3,11,25,000 are 12.25 lakh apart.", "high"),
    ("The first is ₹12,25,000 higher.", "low"),                                    # the two figures are not shown
    ("Revenue rose from ₹64,80,000 to ₹72,40,000, by ₹7,60,000 or 11.7%.", "high"),
    ("Revenue rose from ₹64,80,000 to ₹72,40,000, by 12.7%.", "low"),
])
def test_a_gap_or_a_change_between_two_shown_figures_is_worked_out_again(answer, confidence):
    results = {"R1": {"fields": {"a": {"value": "3,23,50,000"}, "b": {"value": "3,11,25,000"},
                                 "c": {"value": "64,80,000"}, "d": {"value": "72,40,000"}}}}
    final = {"answer": answer, "explanation": "", "sources": ["R1"], "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    assert judge(final, results, "How far apart?", None, limit_reached=False, partial=False,
                 texts=texts).confidence == confidence


# --- the other documents of the same type -------------------------------------------------------------------------

async def test_a_document_read_names_the_other_documents_of_its_type(cfg, engine):
    runner = await make_runner(cfg, engine)
    out = await call(runner, "get_document_fields", {"document": "D2"})
    assert out["same_type"] == ["D1 (Apr 2024–Mar 2025)"]          # the other financial statements; not the superseded
    out = await call(runner, "get_document_fields", {"document": "D3"})
    assert "same_type" not in out                                     # the only bank statement


# --- "all" norms, a provisional year, a bank statement's balance --------------------------------------------------

@pytest.mark.parametrize("asked", [["all"], ["All norms"], ["every"]])
async def test_all_norms_is_no_filter(cfg, engine, asked):
    every = await call(await make_runner(cfg, engine), "get_policy_results", {})
    out = await call(await make_runner(cfg, engine), "get_policy_results", {"norms": asked})
    assert out.get("status", "ok") == "ok" and out["norms"] == every["norms"]


async def test_a_norm_name_that_matches_nothing_says_how_to_get_them_all(cfg, engine):
    out = await call(await make_runner(cfg, engine), "get_policy_results", {"norms": ["liquidity"]})
    assert out["status"] == "refused" and "leave out norms" in out["reason"]
    assert out["known"] and set(out["known"]) <= {"Current ratio", "DSCR", "Interest coverage"}   # labels, not ids


async def test_a_provisional_year_is_past_months_not_a_forecast(cfg, provisional):
    out = await call(await make_runner(cfg, provisional), "get_financial_lines", {"lines": ["revenue_from_operations"]})
    assert out["periods"]["FY2027"] == "Apr 2026–Sep 2026, provisional: months already past, not a forecast"


async def test_a_bank_statement_read_points_balances_to_the_monthly_series(cfg, engine):
    out = await call(await make_runner(cfg, engine), "get_document_fields", {"document": "D3"})
    assert "get_monthly_series" in out["balances"]
    out = await call(await make_runner(cfg, engine), "get_document_fields", {"document": "D2"})
    assert "balances" not in out


# --- a month's figure in a named year; the case's other norms --------------------------------------------------

MONTHS = {"R1": {"source": "gst", "measure": "sales", "months": {
    "2025-04": {"inr": 132_776_944, "text": "₹13,27,76,944 (13.28 cr)"},
    "2025-05": {"inr": 138_910_661, "text": "₹13,89,10,661 (13.89 cr)"},
    "2026-04": {"inr": 120_000_000, "text": "₹12,00,00,000 (12.00 cr)"}}}}


@pytest.mark.parametrize("answer, confidence", [
    ("GST sales in FY2025-26 were: April ₹13,27,76,944, May ₹13,89,10,661.", "high"),
    ("GST sales in FY2025-26 were: April ₹13,27,76,944 (13.28 cr), May ₹13,89,10,661 (13.89 cr).", "high"),
    ("GST sales were April 2025: ₹13,27,76,944 and May 2025: ₹13,89,10,661.", "high"),
    ("GST sales in FY2025-26 were ₹13,27,76,944.", "low"),                    # a month's figure given for the year
    ("GST sales in FY2025-26 were: May ₹13,27,76,944.", "low"),               # the wrong month
    ("GST sales in FY2026-27 were: April ₹13,27,76,944.", "low"),             # April of the wrong year
])
def test_a_months_figure_traces_in_the_year_named_only_under_its_month(answer, confidence):
    final = {"answer": answer, "explanation": "", "sources": ["R1"], "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    assert judge(final, MONTHS, "GST sales by month?", None, limit_reached=False, partial=False,
                 texts=texts).confidence == confidence


async def test_norms_asked_by_name_come_with_the_cases_other_norms(cfg, engine):
    out = await call(await make_runner(cfg, engine), "get_policy_results", {"norms": ["current ratio", "gearing"]})
    assert list(out["norms"]) == ["current-ratio"] and out["other_norms"] == ["DSCR", "Interest coverage"]
    assert "other_norms" not in await call(await make_runner(cfg, engine), "get_policy_results", {})


def test_a_comma_inside_a_figure_does_not_cut_the_clause():
    results = {"R1": {"changes": {"depreciation": {"FY2025 to FY2026": {"change_pct": -12.8, "inr": 65041.0}}}}}
    final = {"answer": "It fell: a decrease of ₹65,041 or 12.8%.", "explanation": "", "sources": ["R1"],
             "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    assert judge(final, results, "q", None, limit_reached=False, partial=False, texts=texts).confidence == "high"


# --- the last run's fixes -------------------------------------------------------------------------------------------

def test_a_gap_in_the_answer_checks_against_figures_in_the_explanation():
    results = {"R1": {"fields": {"a": {"value": "3,23,50,000"}, "b": {"value": "3,11,25,000"}}}}
    final = {"answer": "₹12,25,000 apart", "sources": ["R1"], "cannot_answer": False,
             "explanation": "The first valuer gave ₹3,23,50,000 and the second ₹3,11,25,000."}
    texts = config.load(CONFIG).runtime.notes
    assert judge(final, results, "q", None, limit_reached=False, partial=False, texts=texts).confidence == "high"


@pytest.fixture
def deed(engine):
    content = engine.routes[f"/api/cases/{CASE}/documents/doc-fs26/content"]
    content["fields"] += [{"field": "consideration", "label": "Consideration", "value": "1,85,00,000/-", "page": 1},
                          {"field": "registration_date", "label": "Registration date", "value": "14/06/2019", "page": 6},
                          {"field": "registration_number", "label": "Registration number", "value": "4471/2019", "page": 6}]
    return engine


async def test_a_field_whose_name_sits_inside_the_name_asked_is_given(cfg, deed):
    out = await call(await make_runner(cfg, deed), "get_document_fields",
                     {"document": "D2", "fields": ["sale_consideration", "registration_date"]})
    assert out["fields"]["consideration"]["value"] == "1,85,00,000/-" and out["matched"] == {"sale_consideration": "consideration"}
    assert out["missing"] == [] and "known" not in out


async def test_a_name_inside_more_than_one_field_is_not_guessed(cfg, deed):
    out = await call(await make_runner(cfg, deed), "get_document_fields", {"document": "D2", "fields": ["registration", "pan"]})
    assert "matched" not in out and any(m.startswith("registration:") for m in out["missing"])


async def test_a_percent_line_is_rounded_as_the_ratio_tool_rounds_it(cfg, engine):
    for row in engine.routes[f"/api/cases/{CASE}/spread"]["rows"]:
        if row["key"] == "finance_costs":
            row["unit"] = "%"
            row["cells"][0] = {"value": 7.2011, "evidence": []}
    out = await call(await make_runner(cfg, engine), "get_financial_lines", {"lines": ["finance_costs"]})
    assert out["lines"]["finance_costs"]["FY2026"] == {**out["lines"]["finance_costs"]["FY2026"], "value": 7.2, "exact": 7.2011}


# --- this year and next year, from the case's as-of date -------------------------------------------------------------

@pytest.mark.parametrize("as_of, year", [("2026-12-07", "FY2027"), ("2026-03-31", "FY2026"), ("2026-04-01", "FY2027"),
                                         (None, None), ("", None), ("not set", None)])
def test_the_as_of_date_gives_the_financial_year_it_falls_in(as_of, year):
    assert case_card.as_of_year(as_of) == year


async def test_a_provisional_year_in_the_as_of_year_is_this_year_so_far(cfg, provisional):
    provisional.routes[f"/api/cases/{CASE}"]["as_of"] = "2026-12-07"
    text = (await make_runner(cfg, provisional)).ctx.card.text
    assert "2026-12-07 (in FY2027)" in text and "FY2027 provisional (Apr 2026–Sep 2026; this year so far)" in text


async def test_a_provisional_year_before_the_as_of_year_is_not_this_year(cfg, provisional):
    provisional.routes[f"/api/cases/{CASE}"]["as_of"] = "2027-06-30"
    text = (await make_runner(cfg, provisional)).ctx.card.text
    assert "(in FY2028)" in text and "FY2027 provisional (Apr 2026–Sep 2026)" in text and "so far" not in text


# --- the monthly change and part years -------------------------------------------------------------------------------

async def test_the_monthly_change_says_which_months_and_a_part_year_is_marked(cfg, engine):
    facts = engine.routes[f"/api/cases/{CASE}/facts"]
    facts["months"].append({"month": "2026-04", "gst": 10_000_000, "gst_filed": "2026-05-20",
                            "gst_evidence": [{"document_id": "doc-gst", "page": 3}]})
    out = await call(await make_runner(cfg, engine), "get_monthly_series", {"source": "gst", "measure": "sales"})
    assert out["change_is"] == "the last month (2026-04) against the first (2025-04) only"
    assert "only part of it" in out["by_year_note"]


async def test_twelve_months_of_one_year_need_no_part_year_note(cfg, engine):
    facts = engine.routes[f"/api/cases/{CASE}/facts"]
    facts["months"] = [{"month": f"{2025 + (m < 4)}-{m:02d}", "gst": 1_000_000, "gst_filed": "2026-05-20",
                        "gst_evidence": [{"document_id": "doc-gst", "page": 1}]} for m in (4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3)]
    out = await call(await make_runner(cfg, engine), "get_monthly_series", {"source": "gst", "measure": "sales"})
    assert out["by_year"]["FY2026"]["months"] == 12 and "by_year_note" not in out


# --- a total of amounts the answer shows ----------------------------------------------------------------------------

@pytest.mark.parametrize("answer, confidence", [
    ("Debits were ₹38,28,463, ₹46,99,669 and ₹47,02,298: a total of ₹1,32,30,430.", "high"),
    ("Debits were ₹38,28,463, ₹46,99,669 and ₹47,02,298: a total of ₹1,32,30,431.", "low"),     # added up wrong
    ("Debits came to ₹1,32,30,430.", "low"),                                                    # parts not shown
    ("Debits were ₹38,28,463, ₹46,99,669 and ₹47,02,298: a total of 1.32 cr.", "low"),          # not to the rupee
])
def test_a_total_of_shown_amounts_is_added_up_again(answer, confidence):
    results = {"R1": {"fields": {"a": {"value": "38,28,463"}, "b": {"value": "46,99,669"}, "c": {"value": "47,02,298"}}}}
    final = {"answer": answer, "explanation": "", "sources": ["R1"], "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    assert judge(final, results, "Debits in the quarter?", None, limit_reached=False, partial=False,
                 texts=texts).confidence == confidence


# --- the facilities asked for ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("facilities, line", [
    (["cash_credit"], "Facilities: Cash credit"),
    (["cash_credit", "term_loan"], "Facilities: Cash credit, Term loan   (the amount asked is for these together)"),
])
async def test_the_card_names_the_facilities_asked_for(cfg, engine, facilities, line):
    engine.routes[f"/api/cases/{CASE}"]["facilities"] = facilities
    engine.routes["/api/meta"] = {**(engine.routes.get("/api/meta") or {}),
                                  "facilities": [{"id": "cash_credit", "label": "Cash credit"},
                                                 {"id": "term_loan", "label": "Term loan"}]}
    assert line in (await make_runner(cfg, engine)).ctx.card.text.splitlines()


async def test_no_facilities_line_when_the_case_has_none(cfg, engine):
    assert "Facilities:" not in (await make_runner(cfg, engine)).ctx.card.text


def test_the_months_a_years_total_covers_trace_as_a_count():
    results = {"R1": {"by_year": {"FY2027": {"months": 7, "inr": 1001599980.0, "unit": "cr", "value": 100.16}}}}
    final = {"answer": "The first 7 months of FY2027 came to ₹100.16 cr.", "explanation": "", "sources": ["R1"],
             "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    verdict = judge(final, results, "q", None, limit_reached=False, partial=False, texts=texts)
    assert verdict.confidence == "high" and verdict.untraced == []


# --- next year on the card, and answers from the card ---------------------------------------------------------------

async def test_the_years_line_says_next_year_has_nothing_projected(cfg, provisional):
    provisional.routes[f"/api/cases/{CASE}"]["as_of"] = "2026-12-07"
    text = (await make_runner(cfg, provisional)).ctx.card.text
    assert "this year so far)   Next year (FY2028): no figures, nothing projected" in text


async def test_a_projected_year_on_file_needs_no_next_year_note(cfg, provisional):
    provisional.routes[f"/api/cases/{CASE}/spread"]["columns"][-1]["basis"] = "projected"
    text = (await make_runner(cfg, provisional)).ctx.card.text
    assert "FY2027 projected" in text and "Next year" not in text


async def test_the_card_gives_the_amount_asked_in_rupees(cfg, engine):
    text = (await make_runner(cfg, engine)).ctx.card.text
    assert "Amount asked: ₹25,00,00,000 (25.00 cr)" in text


@pytest.mark.parametrize("answer, confidence", [
    ("The cash credit limit asked for is ₹1,80,00,000 (1.80 cr).", "high"),
    ("The cash credit limit asked for is ₹1,90,00,000.", "low"),
])
def test_an_amount_asked_traces_to_the_card_without_a_tool(answer, confidence):
    card = "As of:     2026-11-18 (in FY2027)        Amount asked: ₹1,80,00,000 (1.80 cr)\nFacilities: Cash credit"
    final = {"answer": answer, "explanation": "", "sources": [], "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    verdict = judge(final, {}, "What cash credit limit is asked for?", None, limit_reached=False, partial=False,
                    texts=texts, card=card)
    assert verdict.confidence == confidence and (confidence == "low" or verdict.notes == [])


def test_an_answer_with_no_figure_and_no_tool_is_still_not_backed():
    final = {"answer": "The case looks fine.", "explanation": "", "sources": [], "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    verdict = judge(final, {}, "Is the case fine?", None, limit_reached=False, partial=False, texts=texts,
                    card="Amount asked: ₹1,80,00,000 (1.80 cr)")
    assert verdict.confidence == "medium" and texts.no_data in verdict.notes


# --- the lowest and highest months of a stretch ---------------------------------------------------------------------

_CREDITS = {"R1": {"months": {"2025-04": {"inr": 132776943.0, "unit": "cr", "value": 13.28},
                              "2025-07": {"inr": 128447260.0, "unit": "cr", "value": 12.84},
                              "2026-03": {"inr": 166692791.0, "unit": "cr", "value": 16.67},
                              "2026-10": {"inr": 159115847.0, "unit": "cr", "value": 15.91}},
                   "first": "2025-04", "last": "2026-10", "lowest": "2025-07", "highest": "2026-03"}}


@pytest.mark.parametrize("answer, confidence", [
    ("From April 2025 to October 2026 credits moved between ₹12.84 cr and ₹16.67 cr.", "high"),
    ("In FY2026 the highest month was ₹16.67 cr.", "high"),
    ("From April 2025 to October 2026 credits were ₹12.84 cr.", "low"),        # a month's figure as the stretch's
    ("In FY2026 credits were ₹16.67 cr.", "low"),                              # a month's figure as the year's
    ("Between April 2025 and June 2025 the lowest was ₹16.67 cr.", "low"),     # March 2026 is outside the stretch
])
def test_a_months_figure_passes_in_a_range_only_inside_the_stretch_named(answer, confidence):
    final = {"answer": answer, "explanation": "", "sources": ["R1"], "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    assert judge(final, _CREDITS, "q", None, limit_reached=False, partial=False, texts=texts).confidence == confidence


@pytest.mark.parametrize("holder, expected", [
    ("Meera Iyer", {"holder_role": "director"}),
    ("MRS. MEERA IYER", {"holder_role": "director"}),                       # a title, and capitals
    ("Ashvale Fabrics Pvt Ltd", {"holder_role": "borrower"}),               # "Pvt Ltd" for "Private Limited"
    ("Lakshmi Prasanna Pendyala", {"holder_note": "no party"}),             # not on this case
    ("Iyer Textiles and Traders", {"holder_maybe": "director"}),            # a party's own firm, likely
])
async def test_a_bank_statement_series_says_which_party_holds_it(cfg, engine, holder, expected):
    engine.routes[f"/api/cases/{CASE}"]["borrower"] = "Ashvale Fabrics Private Limited"
    engine.routes[f"/api/cases/{CASE}/documents/doc-bank/content"]["fields"] = [
        {"field": "account_holder_name", "label": "Account holder", "value": holder, "page": 1}]
    out = await call(await make_runner(cfg, engine), "get_monthly_series",
                     {"source": "bank", "document": "D3", "measure": "balance"})
    if "holder_role" in expected:
        assert out["holder_role"] == expected["holder_role"] and "holder_note" not in out
    elif "holder_maybe" in expected:       # no not-a-party note (and so no warning): it may be the party's business
        assert "holder_role" not in out and "holder_note" not in out
        assert "director" in out["holder_maybe"] and out["holder_maybe"].endswith("name the holder")
    else:
        assert "holder_role" not in out and out["holder_note"].startswith("the holder is no party on this case")


async def test_no_holder_party_line_when_the_parties_cannot_be_read(cfg, engine):
    engine.status[f"/api/cases/{CASE}/parties"] = 500       # and the fake case names no borrower
    engine.routes[f"/api/cases/{CASE}/documents/doc-bank/content"]["fields"] = [
        {"field": "account_holder_name", "label": "Account holder", "value": "Meera Iyer", "page": 1}]
    runner = await make_runner(cfg, engine)
    out = await call(runner, "get_monthly_series", {"source": "bank", "document": "D3", "measure": "balance"})
    assert "holder_role" not in out and "holder_note" not in out


_NO_PARTY = {"R1": {"holder": "Lakshmi Prasanna Pendyala", "holder_note": "the holder is no party on this case",
                    "months": {"2026-11": {"inr": 309331.0, "unit": "cr", "value": 0.03}}, "last": "2026-11"}}


@pytest.mark.parametrize("answer, flagged", [
    ("The closing balance in the applicant's bank statement for November 2026 was ₹3,09,331.", True),
    ("The applicant's statement is not on file. D6 is Lakshmi Prasanna Pendyala's: ₹3,09,331 in November 2026.", False),
    ("D6, Lakshmi Prasanna Pendyala's statement, closed November 2026 at ₹3,09,331.", False),
])
def test_another_persons_statement_given_as_the_applicants_is_noted(answer, flagged):
    final = {"answer": answer, "explanation": "", "sources": ["R1"], "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    verdict = judge(final, _NO_PARTY, "q", None, limit_reached=False, partial=False, texts=texts)
    assert (texts.not_party_statement in verdict.notes) is flagged
    assert verdict.confidence == ("medium" if flagged else "high")


async def test_the_checklist_gives_the_share_ready_apart_from_the_gate_mark(cfg, engine):
    out = await call(await make_runner(cfg, engine), "get_document_checklist", {})
    assert out["ready_pct"] == 50.0 and out["gate_needs_pct"] == 85 and "gate_pct" not in out


def test_the_share_ready_and_the_gate_mark_both_trace():
    results = {"R1": {"ready_pct": 100.0, "gate_needs_pct": 85, "gate_met": True}}
    texts = config.load(CONFIG).runtime.notes
    for answer, confidence in (("We have received 100% of the required documents.", "high"),
                               ("All are received: 100%, above the 85% the gate needs.", "high")):
        final = {"answer": answer, "explanation": "", "sources": ["R1"], "cannot_answer": False}
        assert judge(final, results, "q", None, limit_reached=False, partial=False, texts=texts).confidence == confidence


def test_a_comma_before_the_next_year_does_not_take_the_figure_from_its_own_year():
    text = "The net profit margin for FY2024 is 7.9%, for FY2025 is 9.2%, and for FY2026 is 4.0%."
    found = find(text)
    assert [year_of(text, found, i)[0] for i in range(len(found))] == ["FY2024", "FY2025", "FY2026"]


def test_a_year_closing_a_list_item_is_not_the_next_items_year():
    text = ("₹14,47,89,000 profit on ₹1,83,22,87,000 revenue for FY2024, ₹19,07,75,000 profit on ₹2,07,41,76,000 "
            "revenue for FY2025.")
    found = find(text)
    assert year_of(text, found, 2)[0] is None and year_of(text, found, 1)[0] == "FY2024"


def test_a_label_number_from_a_tools_words_traces():
    results = {"R1": {"checks": {"X": {"title": "Property is not on another appraisal · Property 1 (Malnadpura 560197)",
                                       "outcome": "fail"}}}}
    final = {"answer": "One is open: 'Property is not on another appraisal' for Property 1 (Malnadpura 560197).",
             "explanation": "", "sources": ["R1"], "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    assert judge(final, results, "q", None, limit_reached=False, partial=False, texts=texts).confidence == "high"


async def test_with_one_bank_statement_the_monthly_tool_reads_it_unasked(cfg, engine):
    runner = await make_runner(cfg, engine)
    only = next(d.d for d in runner.ctx.card.documents if "bank_statement" in (d.type or ""))
    out = await call(runner, "get_monthly_series", {"source": "bank", "measure": "credits"})
    named = await call(runner, "get_monthly_series", {"source": "bank", "measure": "credits", "document": only}, 2)
    assert out.get("status") != "refused" and out == named


async def test_with_several_bank_statements_the_refusal_lists_each_with_its_period(cfg, engine):
    runner = await make_runner(cfg, engine)
    first = next(d for d in runner.ctx.card.documents if "bank_statement" in (d.type or ""))
    runner.ctx.card.documents.append(replace(first, d="D99", document_id="doc-bank-2", period="Apr 2024–Mar 2025"))
    out = await call(runner, "get_monthly_series", {"source": "bank", "measure": "credits", "from": "2024-01",
                                                    "to": "2024-12"})
    assert out["status"] == "refused" and "not on file" in out["reason"]
    assert {"doc": "D99", "period": "Apr 2024–Mar 2025"} in [{k: x[k] for k in ("doc", "period")} for x in out["statements"]]
    assert len(out["statements"]) == 2


async def test_fields_asked_by_name_are_read_from_the_other_documents_of_the_type_too(cfg, engine):
    runner = await make_runner(cfg, engine)
    d2 = runner.ctx.card.by_d("D2")
    runner.ctx.card.documents.append(replace(d2, d="D9", period="Apr 2025–Mar 2026"))   # a second, readable one
    out = await call(runner, "get_document_fields", {"document": "D2", "fields": ["pan"]})
    assert [a["document"] for a in out["also"]] == ["D9"] and out["also"][0]["fields"]["pan"]["value"] == "XXXXX1234F"
    alone = await call(runner, "get_document_fields", {"document": "D2"}, 2)
    assert "also" not in alone                                        # the whole document: no others read


def test_a_non_partys_statement_given_bare_for_a_partys_question_is_noted():
    results = {"R1": {"document": "D6", "holder": "Lakshmi Prasanna Pendyala", "holder_note": "not a party",
                      "last": {"month": "2026-11", "inr": 309331.0, "text": "₹3,09,331"}}}
    texts = config.load(CONFIG).runtime.notes
    bare = {"answer": "The closing balance in the bank statement D6 is ₹3,09,331.", "explanation": "",
            "sources": ["R1"], "cannot_answer": False}
    v = judge(bare, results, "What was the closing balance in the applicant's bank statement?", None,
              limit_reached=False, partial=False, texts=texts)
    assert texts.not_party_statement in v.notes and v.confidence == "medium"
    named = {**bare, "answer": "D6 is Lakshmi Prasanna Pendyala's, who is not a party here: ₹3,09,331."}
    v = judge(named, results, "What was the closing balance in the applicant's bank statement?", None,
              limit_reached=False, partial=False, texts=texts)
    assert texts.not_party_statement not in v.notes


def test_a_follow_up_worked_from_the_earlier_answer_is_no_cannot_when_the_tool_gave_nothing():
    results = {"R1": {"status": "not_available", "reason": "the assessment is not open"}}
    final = {"answer": "Revenue was higher in FY2026 than in FY2025 by ₹7,60,000.",
             "explanation": "₹64,80,000 in FY2025 and ₹72,40,000 in FY2026; the gap is ₹7,60,000.",
             "sources": ["R1"], "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    v = judge(final, results, "Which of those two years was higher, and by how much?", None, limit_reached=False,
              partial=False, texts=texts, earlier=["Revenue was ₹64,80,000 in FY2025 and ₹72,40,000 in FY2026."])
    assert v.confidence == "high" and not v.no_data and texts.no_data not in v.notes
    alone = judge(final, results, "q", None, limit_reached=False, partial=False, texts=texts)
    assert alone.confidence == "low"                                  # with no earlier answer it traces nowhere


def test_an_earlier_answer_given_again_for_a_new_question_is_low():
    earlier = ["Revenue from operations was ₹64,80,000 in FY2025 and ₹72,40,000 in FY2026."]
    results = {"R1": {"document": "D32", "status": "ok", "fields": {"market_value": {"value": "3,23,50,000"}}}}
    texts = config.load(CONFIG).runtime.notes
    repeat = {"answer": earlier[0], "explanation": "", "sources": [], "cannot_answer": False}
    v = judge(repeat, results, "What market value did each valuer give?", None, limit_reached=False, partial=False,
              texts=texts, earlier=earlier)
    assert v.confidence == "low" and texts.repeats_earlier in v.notes
    fresh = {"answer": "The first valuer gave ₹3,23,50,000.", "explanation": "", "sources": ["R1"], "cannot_answer": False}
    assert judge(fresh, results, "q", None, limit_reached=False, partial=False, texts=texts,
                 earlier=earlier).confidence == "high"


def test_the_question_just_before_is_named_next_to_a_follow_up():
    from assistant import agent
    from assistant.case_card import Card
    cfg = config.load(CONFIG)
    card = Card(case_id=CASE, product="LAP", text="card")
    history = [{"question": "What was revenue?", "answer": "₹1"}, {"question": "What did each valuer give?", "answer": "₹2"}]
    last = agent.opening(cfg, card, history, "How far apart are the two values?")[-1]
    assert last["role"] == "user" and last["content"].startswith("How far apart are the two values?")
    assert last["content"].endswith("(The question just before this one: What did each valuer give?)")
    assert agent.opening(cfg, card, [], "q")[-1]["content"] == "q"           # a first question goes as asked


async def test_an_engine_read_with_no_answer_is_tried_once_more():
    import httpx
    from assistant.engine_client import EngineClient
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json={"ok": True})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        read = await EngineClient(http, "http://engine.test", "t", 1).get("/api/cases/X/checklist")
    assert read.status == 200 and read.body == {"ok": True} and len(calls) == 2


async def test_an_engine_that_never_answers_gives_no_answer_after_two_tries():
    import httpx
    from assistant.engine_client import NO_ANSWER, EngineClient
    calls = []

    def handler(request):
        calls.append(1)
        raise httpx.ConnectError("down", request=request)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        read = await EngineClient(http, "http://engine.test", "t", 1).get("/x")
    assert read.status == NO_ANSWER and len(calls) == 2


def test_the_number_of_digits_of_an_account_is_not_a_figure():
    results = {"R1": {"concerns": ["the running balance in the account ending 4418 does not reconcile"]}}
    final = {"answer": "The running balance in the account (last 4 digits 4418) does not reconcile at one point.",
             "explanation": "", "sources": ["R1"], "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    assert judge(final, results, "q", None, limit_reached=False, partial=False, texts=texts).confidence == "high"


async def test_a_same_type_document_without_the_field_asked_says_so_and_no_more(cfg, engine):
    runner = await make_runner(cfg, engine)
    d2, bank = runner.ctx.card.by_d("D2"), next(d for d in runner.ctx.card.documents if d.type == "bank_statement")
    # a second document of D2's type whose content (the bank statement's) has no PAN field
    runner.ctx.card.documents.append(replace(d2, d="D9", document_id=bank.document_id))
    out = await call(runner, "get_document_fields", {"document": "D2", "fields": ["pan"]})
    assert out["also"] == [{"document": "D9", "not_on_it": ["pan"]}]


async def test_a_cross_check_side_is_marked_flagged_not_differs(cfg, engine):
    # the engine's "differs" marks the side a failed check is about; for "not on another appraisal" the other
    # appraisal holds the same values, so the tool must not tell the model they differ
    runner = await make_runner(cfg, engine)
    out = await call(runner, "get_cross_check_results", {})
    sides = [s for c in out["checks"].values() for s in c.get("sides", [])]
    assert sides and all("differs" not in s and isinstance(s["flagged"], bool) for s in sides)
    assert any(s["flagged"] for s in sides)


def test_a_short_form_in_brackets_does_not_cut_a_falling_clause():
    results = {"R1": {"changes": {"cost": {"FY2025 to FY2026": {"change_pct": -15.3, "inr": 219444000.0,
                                                                 "text": "₹21,94,44,000 (21.94 cr)"}}}}}
    final = {"answer": "Cost of materials decreased by ₹21,94,44,000 (21.94 cr) or 15.3%.", "explanation": "",
             "sources": ["R1"], "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    assert judge(final, results, "q", None, limit_reached=False, partial=False, texts=texts).confidence == "high"


def test_figures_after_a_stretch_of_months_tie_to_the_stretch_not_its_last_month():
    results = {"R1": {"months": {"2026-01": {"inr": 3828463.0}, "2026-02": {"inr": 4699669.0},
                                 "2026-03": {"inr": 4702298.0}}}}
    final = {"answer": "Debits for January to March 2026 were ₹38,28,463, ₹46,99,669 and ₹47,02,298 respectively.",
             "explanation": "", "sources": ["R1"], "cannot_answer": False}
    texts = config.load(CONFIG).runtime.notes
    assert judge(final, results, "q", None, limit_reached=False, partial=False, texts=texts).confidence == "high"
    wrong = {**final, "answer": "Debits in March 2026 were ₹38,28,463."}         # one month named: still held to it
    assert judge(wrong, results, "q", None, limit_reached=False, partial=False, texts=texts).confidence == "low"


async def test_a_field_name_not_on_the_document_gives_each_same_type_document_whole(cfg, engine):
    runner = await make_runner(cfg, engine)
    d2 = runner.ctx.card.by_d("D2")
    runner.ctx.card.documents.append(replace(d2, d="D9", period="Apr 2025–Mar 2026"))
    out = await call(runner, "get_document_fields", {"document": "D2", "fields": ["sale_deed_price"]})
    assert out["fields_note"] and out["same_type"]
    assert out["also"][0]["document"] == "D9" and out["also"][0]["fields"].keys() == out["fields"].keys()
    assert len(json.dumps(out)) <= cfg.runtime.limits.max_result_chars + 1000


async def test_the_statement_list_says_whose_each_statement_is(cfg, engine):
    # "the applicant's closing balance" with two statements on file: listed by number only, it gave up
    engine.routes[f"/api/cases/{CASE}"]["borrower"] = "Ashvale Fabrics Private Limited"
    engine.routes[f"/api/cases/{CASE}/documents/doc-bank/content"]["fields"] = [
        {"field": "account_holder_name", "label": "Account holder", "value": "Ashvale Fabrics Pvt Ltd", "page": 1}]
    runner = await make_runner(cfg, engine)
    first = next(d for d in runner.ctx.card.documents if "bank_statement" in (d.type or ""))
    runner.ctx.card.documents.append(replace(first, d="D99", document_id="doc-bank-2", period="Apr 2024–Mar 2025"))
    out = await call(runner, "get_monthly_series", {"source": "bank", "measure": "balance"})
    listed = {s["doc"]: s for s in out["statements"]}
    assert listed[first.d]["holder_role"] == "borrower" and "pick by its holder" in out["reason"]
    assert "holder" not in listed["D99"]                     # a statement that cannot be read is listed bare


def test_a_refusal_with_no_tool_and_no_figure_carries_no_no_data_note():
    texts = config.load(CONFIG).runtime.notes
    final = {"answer": "I cannot give a credit decision or advice on approving the loan.", "explanation": "",
             "sources": [], "cannot_answer": False}
    v = judge(final, {}, "Should we approve this loan?", None, limit_reached=False, partial=False, texts=texts)
    assert v.confidence == "high" and texts.no_data not in v.notes
    figure = {**final, "answer": "Revenue was ₹3,39,10,000."}          # a figure with nothing read: still not backed
    assert judge(figure, {}, "q", None, limit_reached=False, partial=False, texts=texts).confidence == "low"


def test_an_identifier_no_tool_gave_makes_the_answer_low():
    texts = config.load(CONFIG).runtime.notes
    made_up = {"answer": "The co-applicant's PAN is XXXXX1234A.", "explanation": "", "sources": [], "cannot_answer": False}
    v = judge(made_up, {}, "And the co-applicant's?", None, limit_reached=False, partial=False, texts=texts,
              earlier=["The applicant's PAN is XXXXX7745D."])
    assert v.confidence == "low" and v.untraced == ["XXXXX1234A"]
    read = {"R1": {"parties": [{"role": "co_applicant", "pan": "XXXXX2208R"}]}}
    right = {**made_up, "answer": "The co-applicant's PAN is XXXXX2208R.", "sources": ["R1"]}
    assert judge(right, read, "q", None, limit_reached=False, partial=False, texts=texts).confidence == "high"
    again = {**made_up, "answer": "The applicant's PAN is XXXXX7745D."}           # from an earlier checked answer
    assert judge(again, {}, "q", None, limit_reached=False, partial=False, texts=texts,
                 earlier=["The applicant's PAN is XXXXX7745D."]).untraced == []


def _holder(engine, holder: str) -> None:
    engine.routes[f"/api/cases/{CASE}/documents/doc-bank/content"]["fields"] = [
        {"field": "account_holder_name", "label": "Account holder", "value": holder, "page": 1}]


async def test_the_party_asked_for_gets_their_own_statement(cfg, engine):
    _holder(engine, "Meera Iyer")
    out = await call(await make_runner(cfg, engine), "get_monthly_series",
                     {"source": "bank", "party": "director", "measure": "balance"})
    assert out["document"] == "D3" and out["holder_role"] == "director"


async def test_a_party_with_no_statement_on_file_is_told_so_not_given_another_persons(cfg, engine):
    # "the applicant's closing balance" when the only statements are held by people who are not parties
    _holder(engine, "Lakshmi Prasanna Pendyala")
    runner = await make_runner(cfg, engine)
    out = await call(runner, "get_monthly_series", {"source": "bank", "party": "director", "measure": "balance"})
    assert out["status"] == "missing" and "no bank statement of the director" in out["reason"]
    assert out["statements"][0]["holder_note"].startswith("the holder is no party")
    named = await call(runner, "get_monthly_series",
                       {"source": "bank", "party": "director", "document": "D3", "measure": "balance"})
    assert named["status"] == "refused" and "D3 is not the director's statement" in named["reason"]


async def test_a_partys_likely_firm_counts_as_their_statement_when_nothing_closer_is_on_file(cfg, engine):
    _holder(engine, "Iyer Textiles and Traders")
    out = await call(await make_runner(cfg, engine), "get_monthly_series",
                     {"source": "bank", "party": "director", "measure": "credits"})
    assert out["document"] == "D3" and "holder_maybe" in out


async def test_gst_takes_no_party(cfg, engine):
    out = await call(await make_runner(cfg, engine), "get_monthly_series",
                     {"source": "gst", "party": "director", "measure": "sales"})
    assert out["status"] == "refused"


async def test_a_quarter_with_only_some_months_on_file_says_so(cfg, engine):
    # debits in the last quarter of 2025 when the statement starts in December: one month, not the quarter
    _holder(engine, "Meera Iyer")
    runner = await make_runner(cfg, engine)
    out = await call(runner, "get_monthly_series", {"source": "bank", "document": "D3", "measure": "debits",
                                                    "from": "2026-01", "to": "2026-03",
                                                    "compare_from": "2025-09", "compare_to": "2025-11"})
    assert any("only 2 of the 3 months asked" in n for n in out["notes"])          # January has no row
    assert "only 2 of the 3 months asked (2025-09 to 2025-11)" in out["compare"]["note"]
    whole = await call(runner, "get_monthly_series", {"source": "bank", "document": "D3", "measure": "debits",
                                                      "from": "2025-10", "to": "2025-12"})
    assert not any("months asked" in n for n in whole["notes"])


async def test_several_same_type_documents_holding_the_field_are_each_to_be_given(cfg, engine):
    runner = await make_runner(cfg, engine)
    d2 = runner.ctx.card.by_d("D2")                  # two deeds: dated, not filed once a year
    runner.ctx.card.documents[:] = [replace(d, period=None) if d.type == d2.type else d for d in runner.ctx.card.documents]
    runner.ctx.card.documents.append(replace(d2, d="D9", period="14/06/2019"))
    asked = next(iter((await call(runner, "get_document_fields", {"document": "D2"}))["fields"]))
    out = await call(runner, "get_document_fields", {"document": "D2", "fields": [asked]})
    assert out["also"][0] == {"document": "D9", "fields": out["also"][0]["fields"], "period": "14/06/2019"}
    assert out["each"].startswith("D2, D9: one type") and len(out["each"]) <= cfg.runtime.limits.max_string_chars


_DEEDS = {"R1": {"document": "D25", "fields": {"consideration": {"value": "₹24,00,000"}}, "also": [
    {"document": "D26", "fields": {"consideration": {"value": "₹1,85,00,000"}}}], "each": "D25, D26 ..."}}


@pytest.mark.parametrize("question, answer, noted", [
    ("What was the sale consideration in the sale deed?", "The sale deed (D25) shows ₹24,00,000.", True),
    ("What was the sale consideration in the sale deed?",
     "D25 shows ₹24,00,000 (2009) and D26 shows ₹1,85,00,000 (2019), the latest.", False),
    ("What was the sale consideration in the sale deed?", "₹24,00,000 in 2009 and ₹1,85,00,000 in 2019.", False),
    ("What does the 2009 sale deed show?", "D25 shows ₹24,00,000.", False),          # the question picks one
    ("What does the latest sale deed show?", "D26 shows ₹1,85,00,000.", False),
])
def test_an_answer_giving_one_of_several_same_type_documents_is_noted(question, answer, noted):
    texts = config.load(CONFIG).runtime.notes
    final = {"answer": answer, "explanation": "", "sources": ["R1"], "cannot_answer": False}
    v = judge(final, _DEEDS, question, None, limit_reached=False, partial=False, texts=texts)
    assert (texts.other_same_type in v.notes) is noted


async def test_a_cross_check_side_puts_its_value_beside_its_label(cfg, engine):
    # "the return and the form show ₹29,40,000 and ₹26,14,550 respectively" had them the wrong way round
    out = await call(await make_runner(cfg, engine), "get_cross_check_results", {})
    sides = [s for c in out["checks"].values() for s in c.get("sides", [])]
    assert sides and all(s["says"].startswith(f"{s['label']}: ") for s in sides if s["value"] is not None)
    assert any("52,00,00,000" in s["says"] for s in sides)


async def test_a_cross_check_with_a_rupee_gap_writes_its_sides_with_the_display_unit(cfg, engine):
    # "₹21,26,97,100 (212.70 cr)" for 2,12,69,71,000: given the grouped figure alone, the model lost a digit
    out = await call(await make_runner(cfg, engine), "get_cross_check_results", {})
    money = [c for c in out["checks"].values() if any(isinstance(g.get("amount"), (int, float)) for g in c.get("gap", []))]
    assert money
    for c in money:
        assert all(s["says"].startswith(f"{s['label']}: ₹") and " cr)" in s["says"] for s in c.get("sides", [])
                   if isinstance(s["value"], (int, float)))
        assert all(g["says"].endswith(f"%") and "₹" in g["says"] for g in c["gap"] if g.get("amount") is not None)
    plain = [s for c in out["checks"].values() if c not in money for s in c.get("sides", []) if isinstance(s["value"], (int, float))]
    assert all("₹" not in s["says"] for s in plain)          # no rupee gap: no unit is claimed


async def test_a_norm_from_the_policy_gives_the_figures_it_was_worked_from(cfg, engine):
    # Asked why the DSCR fell short, the model took finance costs for the instalments: the tool gave no inputs
    path = f"/api/cases/{CASE}/policy"
    pol = engine.routes[path]
    for n in pol["norms"]:
        if n["id"] == "interest-coverage":
            n["inputs"] = [{"name": "profit_before_tax", "label": "Profit before tax", "value": 97_195_000.0},
                           {"name": "finance_costs", "label": "Finance costs", "value": 71_676_000.0},
                           {"name": "other", "label": "Not read", "value": None}]
    out = await call(await make_runner(cfg, engine), "calculate_ratio", {"ratio": "interest coverage"})
    entry = next(iter(out["years"].values()))
    assert set(entry["figures"]) == {"Profit before tax", "Finance costs"}
    assert entry["figures"]["Finance costs"]["inr"] == 71_676_000.0 and "₹7,16,76,000" in entry["figures"]["Finance costs"]["text"]
    dscr = await call(await make_runner(cfg, engine), "calculate_ratio", {"ratio": "dscr"})
    assert "figures" not in next(iter(dscr["years"].values()))      # no value, no figures: its missing inputs instead


def test_a_cannot_written_as_an_answer_on_a_not_on_file_result_is_a_cannot():
    texts = config.load(CONFIG).runtime.notes
    results = {"R1": {"status": "missing", "reason": "no bank statement of the applicant is on file"}}
    final = {"answer": "The applicant's closing balance cannot be given because no statement of theirs is on file.",
             "explanation": "", "sources": ["R1"], "cannot_answer": False}
    v = judge(final, results, "q", None, limit_reached=False, partial=False, texts=texts)
    assert v.confidence == "high" and v.notes == [] and v.no_data
    claim = {**final, "answer": "No cross-check failed."}            # a claim on nothing read keeps its note
    assert texts.no_data in judge(claim, results, "q", None, limit_reached=False, partial=False, texts=texts).notes


def test_the_each_note_fits_in_one_result_string(cfg):
    from assistant.tools.document_fields import get_document_fields  # noqa: F401  (the note is built there)
    note = "D25, D26, D27, D28: one type. Unless the question picks one, give each's values, D-number and date"
    assert len(note) <= cfg.runtime.limits.max_string_chars


async def test_a_failed_check_says_its_title_does_not_hold(cfg, engine):
    out = await call(await make_runner(cfg, engine), "get_cross_check_results", {})
    failed = [c for c in out["checks"].values() if c["outcome"] == "fail"]
    assert failed and all(c["means"].startswith("this does not hold for the case: ") for c in failed)
    assert all("means" not in c for c in out["checks"].values() if c["outcome"] != "fail")


async def test_a_statements_printed_balance_is_not_given_the_months_are(cfg, engine):
    # "the balance at the end of the statement period" was read off a misread summary (₹16,17,488, not ₹25,04,979)
    engine.routes[f"/api/cases/{CASE}/documents/doc-bank/content"]["fields"] = [
        {"field": "closing_balance", "label": "Closing balance", "value": "16,17,488.00", "page": 4},
        {"field": "account_holder_name", "label": "Account holder", "value": "Meera Iyer", "page": 1}]
    runner = await make_runner(cfg, engine)
    asked = await call(runner, "get_document_fields", {"document": "D3", "fields": ["closing_balance"]})
    assert asked["status"] == "refused" and "get_monthly_series" in asked["reason"]
    whole = await call(runner, "get_document_fields", {"document": "D3"})
    assert "closing_balance" not in whole["fields"] and "account_holder_name" in whole["fields"]


async def test_yearly_documents_get_no_give_each_note(cfg, engine):
    runner = await make_runner(cfg, engine)
    d2 = runner.ctx.card.by_d("D2")
    runner.ctx.card.documents.append(replace(d2, d="D9", period="Apr 2024–Mar 2025"))
    asked = next(iter((await call(runner, "get_document_fields", {"document": "D2"}))["fields"]))
    out = await call(runner, "get_document_fields", {"document": "D2", "fields": [asked]})
    assert out["also"] and "each" not in out


def test_a_figure_worked_from_several_documents_is_not_one_of_several():
    texts = config.load(CONFIG).runtime.notes
    final = {"answer": "₹12,25,000 apart", "explanation": "", "sources": ["R1"], "cannot_answer": False}
    v = judge(final, _DEEDS, "How far apart are the two values?", None, limit_reached=False, partial=False, texts=texts)
    assert texts.other_same_type not in v.notes


async def test_every_cross_check_at_once_gives_the_failed_ones_in_full_and_first(cfg, engine):
    # 27 checks in full were cut at the result limit: the failed turnover checks after the identity ones were lost,
    # and the answer said the promoter check was the only one that failed
    out = await call(await make_runner(cfg, engine), "get_cross_check_results", {})
    entries = list(out["checks"].values())
    failed = [e for e in entries if e["outcome"] == "fail"]
    assert failed and entries[:len(failed)] == failed and all("sides" in e for e in failed)
    passed = [e for e in entries if e["outcome"] != "fail"]
    assert passed and all(set(e) == {"title", "area", "outcome", "decision"} for e in passed)
    named = await call(await make_runner(cfg, engine), "get_cross_check_results", {"check": "bank credits against revenue"})
    assert all("sides" in e for e in named["checks"].values())          # a check asked for by name: in full


async def test_a_conduct_topic_comes_with_the_engines_flags_on_it(cfg, engine):
    # asked about statutory dues alone, the tool gave the day GST was paid (the 25th) without the flag saying it is
    # due by the 20th, and the answer said the borrower pays GST on time
    path = f"/api/cases/{CASE}/transactions/conduct"
    body = engine.routes[path]
    body["flags"] = [{"kind": "statutory_late", "severity": "watch", "message": "GST paid after the due date (the 20th) in 3 of 3 months"},
                     {"kind": "concentration", "severity": "info", "message": "Top 5 customers account for 100% of receipts"}]
    out = await call(await make_runner(cfg, engine), "get_bank_conduct", {"topics": ["statutory"]})
    assert [f["kind"] for f in out["flags"]] == ["statutory_late"] and "statutory_note" in out
    out = await call(await make_runner(cfg, engine), "get_bank_conduct", {"topics": ["returns"]})
    assert "flags" not in out                                      # no flag on that topic: none given
