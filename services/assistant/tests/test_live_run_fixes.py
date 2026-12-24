"""Fixes for what the first recorded run on the live model showed (23 Dec): each test is one failure of that run,
held on the fake engine so that it stays fixed."""

import pytest

from assistant import config
from assistant.check import judge

from .conftest import CONFIG
from .fakes import CASE, LAP_CASE
from .test_tools import call, make_runner

TEXTS = config.load(CONFIG).runtime.notes
SERIES = {"R1": {"months": {"2025-12": {"value": 0.38, "unit": "cr", "inr": 3_830_250},
                            "2026-10": {"value": 0.50, "unit": "cr", "inr": 5_000_000},
                            "2026-11": {"value": 0.37, "unit": "cr", "inr": 3_700_000}},
                 "change_pct": -3.3}}
TOP5 = {"R1": {"customers": [{"name": n, "share_pct": s} for n, s in
                             [("A", 20.6), ("B", 14.6), ("C", 13.0), ("D", 12.8), ("E", 11.8)]]}}


def judged(answer, results, *, cannot=False, card=None, explanation=""):
    final = {"answer": answer, "explanation": explanation, "sources": list(results), "cannot_answer": cannot}
    return judge(final, results, "q", None, limit_reached=False, partial=False, texts=TEXTS, card=card)


# --- the check -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, confidence", [
    ("The first month December 2025 at 0.38 crore and the last month November 2026 at 0.37 crore.", "high"),
    ("Credits started at 0.38 crore in December 2025 and peaked at 0.50 crore in October 2026.", "high"),
    ("December 2025 at 0.50 crore and the last month November 2026 at 0.37 crore.", "low"),    # wrong month
])
def test_a_period_joined_to_its_figure_by_a_link_word_is_its_period(text, confidence):
    assert judged(text, SERIES).confidence == confidence


@pytest.mark.parametrize("text, confidence", [
    ("Over the period credits show a slight decrease of 3.3%.", "high"),
    ("Credits fell by 3.3% over the period.", "high"),
    ("Credits grew by 3.3% over the period.", "low"),                 # the change was down, not up
])
def test_a_fall_in_words_matches_a_negative_change(text, confidence):
    assert judged(text, SERIES).confidence == confidence


def test_how_many_items_a_list_holds_traces_as_a_count():
    assert judged("These are the 5 largest customers, A at 20.6% first.", TOP5).confidence == "high"
    assert judged("These are the 6 largest customers.", TOP5).confidence == "low"


def test_a_count_on_the_case_card_traces_but_only_as_a_bare_number():
    card = "Documents: 35 on file, D1 to D30 listed"
    assert judged("D99 is not one of the 35 documents on this case.", {}, cannot=True, card=card).confidence == "high"
    assert judged("35% of the documents are read.", {}, cannot=True, card=card).confidence == "low"


def test_an_answer_on_missing_data_alone_is_not_high():
    missing = {"R1": {"status": "missing", "reason": "the bank's norms have not been assessed for this case"}}
    v = judged("No norms show a deviation.", missing)
    assert v.confidence == "medium" and TEXTS.no_data in v.notes
    assert judged("The norms have not been assessed, so this cannot be given.", missing, cannot=True).confidence == "high"


# --- the tools -------------------------------------------------------------------------------------------------

async def test_a_ratio_named_as_a_formula_is_worked_out_and_a_share_in_percent_is_times_100(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "calculate_ratio", {"ratio": "profit_after_tax/revenue_from_operations", "unit": "%"})
    year = out["years"]["FY2026"]
    assert year["method"] == "formula" and year["approved"] is False
    assert abs(year["exact"] - 3 / 52 * 100) < 1e-6 and year["unit"] == "%"


async def test_a_formula_that_already_has_100_in_it_is_not_scaled_twice(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "calculate_ratio", {"ratio": "PAT share", "formula": "profit_after_tax / revenue_from_operations * 100",
                                            "unit": "%"})
    assert abs(out["years"]["FY2026"]["exact"] - 3 / 52 * 100) < 1e-6


async def test_a_ratio_over_an_unknown_line_says_to_call_again_with_a_formula(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "calculate_ratio", {"ratio": "profit_after_tax/goodwill"})
    assert out["status"] == "not_listed" and out["reason"].startswith("call again with formula") and out["lines"]


async def test_a_ratio_with_no_value_in_any_year_is_missing(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "calculate_ratio", {"ratio": "PAT share", "formula": "profit_after_tax / total_borrowings",
                                            "years": ["FY2025"]})        # FY2025 is on file; borrowings are not
    assert out["status"] == "missing" and out["years"]["FY2025"]["value"] is None


async def test_a_field_name_not_on_the_document_gives_the_whole_document(cfg, engine):
    r = await make_runner(cfg, engine)
    d = r.ctx.card.d_of("doc-fs26")
    out = await call(r, "get_document_fields", {"document": d, "fields": ["taxable_outward_supplies"]})
    assert out["status"] == "ok" and out["fields"] and "all its fields" in out["fields_note"]
    assert out["missing"] == [] and out["not_field_names"] == ["taxable_outward_supplies: not a field of this document"]


async def test_an_account_ending_not_on_the_case_lists_the_endings_there_are(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_bank_conduct", {"topics": ["returns"], "account": "0177"})
    assert out["status"] == "refused" and out["known"] == ["4321"] and "without account" in out["reason"]


async def test_a_person_on_both_lists_is_one_party_and_applicant_includes_co_applicants(cfg, engine):
    engine.routes[f"/api/cases/{LAP_CASE}/parties"] = [
        {"name": "Kavya  Rao", "role": "co_applicant", "pan": "ABCDE1234F", "din": None, "kyc_document_ids": []},
        {"name": "Arun Rao", "role": "applicant", "pan": None, "din": None, "kyc_document_ids": []}]
    r = await make_runner(cfg, engine, case_id=LAP_CASE)
    out = await call(r, "get_parties", {"role": "applicant"})
    names = [p["name"] for p in out["parties"]]
    assert sorted(names) == ["Arun Rao", "Kavya Rao"] and out["count"] == 2      # spacing is tidied
    kavya = next(p for p in out["parties"] if p["role"] == "co_applicant")
    assert kavya["shareholding_pct"] == 40 and kavya["pan"] != "ABCDE1234F"
    arun = next(p for p in out["parties"] if p["role"] == "applicant")
    assert arun["shareholding_note"] == "no shareholding is recorded on this case"


async def test_a_stretch_of_months_has_a_total_and_a_second_one_is_compared(cfg, engine):
    r = await make_runner(cfg, engine)
    d = r.ctx.card.d_of("doc-bank")
    out = await call(r, "get_monthly_series", {"source": "bank", "measure": "debits", "document": d,
                                               "from": "2026-01", "to": "2026-03",
                                               "compare_from": "2025-10", "compare_to": "2025-12"})
    assert out["total"]["inr"] == 32_000_000 and out["months_counted"] == 2
    assert out["compare"]["total"]["inr"] == 27_000_000 and out["compare"]["months_counted"] == 3
    assert out["change_from_compare_pct"] == 18.5


async def test_a_balance_is_averaged_and_a_month_with_no_figure_is_left_out_of_a_total(cfg, engine):
    r = await make_runner(cfg, engine)
    d = r.ctx.card.d_of("doc-bank")
    bal = await call(r, "get_monthly_series", {"source": "bank", "measure": "balance", "document": d, "from": "2026-02"})
    assert bal["average"]["inr"] == 5_000_000 and "total" not in bal
    cr = await call(r, "get_monthly_series", {"source": "bank", "measure": "credits", "document": d,
                                              "from": "2025-10", "to": "2025-12"})
    assert cr["total"]["inr"] == 22_000_000 and cr["months_counted"] == 2 and cr["summary_note"]


async def test_a_comparison_with_no_months_on_file_says_so(cfg, engine):
    r = await make_runner(cfg, engine)
    d = r.ctx.card.d_of("doc-bank")
    out = await call(r, "get_monthly_series", {"source": "bank", "measure": "debits", "document": d,
                                               "compare_from": "2024-01", "compare_to": "2024-03"})
    assert out["compare"]["status"] == "missing" and "change_from_compare_pct" not in out


# --- review of these fixes -------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, results", [
    ("Credits rose 3.3% while debits fell.", {"R1": {"debits": {"change_pct": -3.3}}}),     # "fell" is about debits
    ("Net worth is 12.5 cr, lower than last year.", {"R1": {"net_worth": {"value": -12.5, "unit": "cr"}}}),  # no change
])
def test_a_fall_word_flips_only_a_change_in_the_figures_own_clause(text, results):
    assert judged(text, results).confidence == "low"


def test_a_list_of_names_is_not_counted():
    assert judged("There are 3 such lines.", {"R1": {"known": ["a", "b", "c"]}}).confidence == "low"


async def test_a_merged_party_keeps_the_applicants_shareholding_with_its_note(cfg, engine):
    engine.routes[f"/api/cases/{LAP_CASE}/parties"] = [
        {"name": "Kavya Rao", "role": "co_applicant", "pan": None, "din": None, "kyc_document_ids": []}]
    r = await make_runner(cfg, engine, case_id=LAP_CASE)
    [kavya] = (await call(r, "get_parties", {}))["parties"]
    assert kavya["shareholding_pct"] == 40 and kavya["shareholding_note"] is None


@pytest.mark.parametrize("asked, read_as", [("borrowings", "total_borrowings"), ("tax", None), ("current", None)])
async def test_a_short_line_name_is_read_only_as_a_longer_name_that_starts_with_it_or_its_total(cfg, engine, asked,
                                                                                                read_as):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_financial_lines", {"lines": [asked]})
    assert out.get("read_as", {}).get(asked) == read_as


async def test_a_hundred_written_with_decimals_is_not_scaled_again(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "calculate_ratio", {"ratio": "PAT share", "formula": "profit_after_tax / revenue_from_operations * 100.0",
                                            "unit": "%"})
    assert abs(out["years"]["FY2026"]["exact"] - 3 / 52 * 100) < 1e-6


async def test_a_ratio_name_with_a_hyphen_is_a_name_not_a_subtraction(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "calculate_ratio", {"ratio": "profit_after_tax-finance_costs"})
    assert out["status"] == "not_listed"


# --- second recorded run ---------------------------------------------------------------------------------------

def test_a_cannot_answer_with_a_null_answer_uses_its_explanation():
    from assistant.agent import parse_final
    text = ('{"answer": null, "explanation": "The current ratio cannot be calculated: current assets are missing.", '
            '"sources": ["R1"], "cannot_answer": true, "reason": "missing current assets"}')
    final = parse_final(text)
    assert final["answer"].startswith("The current ratio cannot be calculated") and final["explanation"] == ""
    assert final["cannot_answer"] is True and final["sources"] == ["R1"]
    assert parse_final(text.replace('"cannot_answer": true', '"cannot_answer": false')) is None   # an answer needs one
    assert parse_final('{"answer": null, "explanation": "", "cannot_answer": true}') is None


async def test_a_line_with_no_value_names_the_statement_to_read(cfg, engine):
    r = await make_runner(cfg, engine)
    d = r.ctx.card.d_of("doc-fs25")
    out = await call(r, "get_financial_lines", {"lines": ["total_borrowings"], "years": ["FY2025"]})
    assert out["missing"] == [f"total_borrowings FY2025: no value; read {d} with get_document_fields"]


@pytest.mark.parametrize("inr, text", [
    (2504979, "₹25,04,979"), (2504979.0, "₹25,04,979"), (999, "₹999"), (1000, "₹1,000"), (100000, "₹1,00,000"),
    (12345678901, "₹12,34,56,78,901"), (-300000, "-₹3,00,000"), (1250.5, "₹1,250.50"), (0, "₹0"), (None, None),
    (99.999, "₹100"),
])
def test_an_amount_is_also_written_in_rupees_the_indian_way(inr, text):
    from assistant.numbers import rupees_text
    assert rupees_text(inr) == text


async def test_every_amount_a_tool_gives_carries_its_rupee_text(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_financial_lines", {"lines": ["revenue_from_operations"], "years": ["FY2025"]})
    assert out["lines"]["revenue_from_operations"]["FY2025"]["text"] == "₹45,00,00,000 (45.00 cr)"


async def test_cash_comes_with_its_share_of_all_credits(cfg, engine):
    r = await make_runner(cfg, engine)
    cash = (await call(r, "get_bank_conduct", {"topics": ["cash"]}))["cash"]
    assert cash["deposits"]["inr"] == 1_000_000 and cash["credits"]["inr"] == 10_000_000
    assert cash["share_pct"] == 10.0                 # 10 lakh of 1 crore over both months (12.5% and 0% by month)


async def test_a_ratio_for_years_not_on_file_gives_the_years_on_file_and_says_so(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "calculate_ratio", {"ratio": "net profit margin", "years": ["FY2024"]})
    assert set(out["years"]) == {"FY2025", "FY2026"} and out.get("status", "ok") == "ok"
    assert len(out["missing"]) == 1 and out["missing"][0].startswith("FY2024: not on file; on file: FY")
    assert out["missing"][0].endswith("; those are given")
    one = await call(r, "calculate_ratio", {"ratio": "net profit margin", "years": ["FY2024", "FY2026"]})
    assert set(one["years"]) == {"FY2026"}                 # one year asked is on file: only that one


def test_an_answer_with_no_case_data_from_any_tool_is_a_cannot_answer():
    missing = {"R1": {"status": "missing", "reason": "the bank's norms have not been assessed for this case"},
               "R2": {"status": "refused", "reason": "call again with a name from known"}}
    v = judged("The current ratio cannot be given: current assets are missing.", missing)
    assert v.no_data is True and v.confidence == "high" and v.notes == []     # a cannot, as when marked so
    some = {**missing, "R3": {"lines": {}, "missing": []}}         # one result with data (status ok by default)
    assert judged("Net profit margin is shown; the rest is missing.", some).no_data is False
    assert judged("Hello, ask me about this case.", {}).no_data is False      # no tool called: not decided here


DEBITS = {"R1": {"months": {"2025-12": {"inr": 3_883_393, "value": 0.39, "unit": "cr"},
                            "2026-01": {"inr": 3_828_463, "value": 0.38, "unit": "cr"},
                            "2026-02": {"inr": 4_699_669, "value": 0.47, "unit": "cr"},
                            "2026-03": {"inr": 4_702_298, "value": 0.47, "unit": "cr"}}}}


def test_months_listed_before_a_year_share_it():
    from assistant.numbers import periods
    assert [p for _, p in periods("in January, February, and March 2026 respectively")] == ["2026-01", "2026-02", "2026-03"]
    assert [p for _, p in periods("November and December 2025")] == ["2025-11", "2025-12"]
    assert [p for _, p in periods("from January to March 2026")] == ["2026-03"]          # a range, not a list


@pytest.mark.parametrize("text, confidence", [
    ("Debits were ₹38,83,393 in December 2025 and ₹38,28,463, ₹46,99,669, and ₹47,02,298 in January, February, "
     "and March 2026 respectively.", "high"),
    ("Debits were ₹38,28,463, ₹46,99,669 and ₹99,99,999 in January, February and March 2026 respectively.", "low"),
    ("Debits were ₹38,28,463, ₹46,99,669 and ₹38,83,393 in January, February and March 2026 respectively.", "low"),
])
def test_figures_before_a_list_of_months_match_one_of_those_months(text, confidence):
    assert judged(text, DEBITS).confidence == confidence


def test_a_list_of_months_is_counted():
    months = {"R1": {"months_covered": [f"2026-{m:02d}" for m in range(1, 13)], "returns": {"count": 0}}}
    assert judged("No cheques were returned in the 12 months covered.", months).confidence == "high"
    assert judged("No cheques were returned in the 13 months covered.", months).confidence == "low"


def test_a_count_in_brackets_on_the_card_is_not_negative():
    card = "Case: X\nDocuments (35):\n  D1 Audited statement"
    assert judged("D99 is not on this case: it lists 35 documents.", {}, cannot=True, card=card).confidence == "high"
    assert judged("D99 is not on this case: it lists 36 documents.", {}, cannot=True, card=card).confidence == "low"


async def test_a_plural_check_name_finds_its_title(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_cross_check_results", {"check": "bank credits revenues"})
    assert list(out["checks"]) == ["bank-vs-revenue"]


async def test_open_only_on_named_checks_that_passed_gives_them_with_a_note(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_cross_check_results", {"check": "bank credits", "only_open": True})
    assert list(out["checks"]) == ["bank-vs-revenue"] and out["checks"]["bank-vs-revenue"]["outcome"] == "pass"
    assert out["note"].startswith("none of these is failed and still open")
    out = await call(r, "get_cross_check_results", {"check": "gst sales", "only_open": True}, 2)
    assert list(out["checks"]) == ["gst-vs-revenue"] and "note" not in out       # the open one only, as before


async def test_a_check_name_matching_no_title_lists_every_check_in_short(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_cross_check_results", {"check": "applicant names match"})
    assert out.get("status", "ok") == "ok" and out["checks_note"].startswith("call again with check set to a title")
    assert set(out["checks"]) == {"gst-vs-revenue", "gst-vs-revenue#2", "bank-vs-revenue"}
    assert all(set(e) == {"title", "area", "outcome", "decision"} for e in out["checks"].values())
    assert out["checks"]["gst-vs-revenue#2"]["decision"] == "accept"


async def test_a_named_check_on_a_case_with_none_is_missing(cfg, engine):
    engine.routes[f"/api/cases/{CASE}/cross-verification"]["items"] = []
    r = await make_runner(cfg, engine)
    out = await call(r, "get_cross_check_results", {"check": "income"})
    assert out["status"] == "missing" and out["reason"] == "no cross-checks on this case"
    assert (await call(r, "get_cross_check_results", {}, 2))["note"] == "no cross-checks on this case"
