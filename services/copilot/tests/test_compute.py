from pathlib import Path

import httpx
import pytest

from copilot import compute
from copilot.config import ConfigError, load_dir
from copilot.identity import Principal
from copilot.tools import ToolCaller, _json_schema

CONFIG = Path(__file__).resolve().parent.parent / "config"
CFG = load_dir(CONFIG)
TOOL = CFG.tool("calculate_ratio")
P = Principal("u1", "analyst", frozenset({"output.read"}), "tok")


def spread(**lines):
    """A host answer shaped like the engine's spread: two audited years, one row per line (rupees)."""
    return {
        "columns": [{"fy": "FY 2024-25", "basis": "audited"}, {"fy": "FY 2025-26", "basis": "audited"}],
        "rows": [{"key": k, "label": k.replace("_", " ").capitalize(), "cells": [{"value": v} for v in vs]} for k, vs in lines.items()],
    }


QUICK = dict(current_assets=[63_800_000, 65_100_000], inventories=[21_600_000, 21_600_000], current_liabilities=[32_100_000, 32_100_000])


def test_quick_ratio_per_year_with_inputs_and_working():
    out = compute.run(TOOL.compute, "quick_ratio", spread(**QUICK))
    assert out["ratio"] == "Quick ratio" and out["formula"] == "(Current assets − Inventories) ÷ Current liabilities"
    assert out["results"][0] == {
        "period": "FY 2024-25 (audited)",
        "inputs": "Current assets 6.38 cr; Inventories 2.16 cr; Current liabilities 3.21 cr",
        "working": "(6,38,00,000 − 2,16,00,000) ÷ 3,21,00,000",
        "value": "1.31x",
    }
    assert out["results"][1]["value"] == "1.36x"


@pytest.mark.parametrize("ratio,lines,value", [
    ("debt_to_ebitda", dict(total_borrowings=[31_800_000], ebitda=[26_604_992]), "1.20x"),
    ("return_on_equity", dict(profit_after_tax=[1_000_000], net_worth=[8_000_000]), "12.5%"),
    ("receivable_days", dict(trade_receivables=[31_900_000], revenue_from_operations=[219_856_000]), "53 days"),
])
def test_each_configured_ratio(ratio, lines, value):
    assert compute.run(TOOL.compute, ratio, spread(**lines))["results"][0]["value"] == value


def test_a_missing_input_gives_no_number_and_names_it():
    lines = dict(QUICK, inventories=[None, 21_600_000])
    row = compute.run(TOOL.compute, "quick_ratio", spread(**lines))["results"][0]
    assert row["value"] == "" and row["working"] == "Not worked out: Inventories not on file"
    assert "Inventories" not in row["inputs"]


def test_a_line_the_host_does_not_list_is_missing():
    row = compute.run(TOOL.compute, "debt_to_ebitda", spread(total_borrowings=[1]))["results"][0]
    assert row["working"] == "Not worked out: Ebitda not on file"


def test_a_zero_divisor_gives_no_number_and_names_it():
    row = compute.run(TOOL.compute, "debt_to_ebitda", spread(total_borrowings=[1], ebitda=[0]))["results"][0]
    assert row["value"] == "" and row["working"] == "Not worked out: Ebitda is zero"


def test_negative_figures_keep_their_sign_in_the_working():
    row = compute.run(TOOL.compute, "return_on_equity", spread(profit_after_tax=[-1_000_000], net_worth=[8_000_000]))["results"][0]
    assert row["working"] == "(−10,00,000) ÷ 80,00,000 × 100" and row["value"] == "-12.5%"


@pytest.mark.parametrize("expr", ["__import__('os')", "a ** 2", "a.b", "a[0]", "f(a)", "a if b else c", "'x'", "True"])
def test_only_arithmetic_is_allowed(expr):
    with pytest.raises(compute.FormulaError):
        compute.parse(expr)


def test_inputs_follow_the_formula():
    assert compute.names("(current_assets - inventories) / current_liabilities") == ["current_assets", "inventories", "current_liabilities"]


def _broken(tmp_path, old, new):
    for f in CONFIG.rglob("*"):
        if f.is_file():
            (tmp_path / f.relative_to(CONFIG)).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / f.relative_to(CONFIG)).write_text(f.read_text())
    t = tmp_path / "tools.yaml"
    assert old in t.read_text()
    t.write_text(t.read_text().replace(old, new))
    return tmp_path


@pytest.mark.parametrize("old,new", [
    ("expression: total_borrowings / ebitda", "expression: total_borrowings ** ebitda"),
    ("enum: [quick_ratio, debt_to_ebitda, return_on_equity, receivable_days]", "enum: [quick_ratio, debt_to_ebitda]"),
])
def test_config_refuses_a_bad_formula_or_a_mismatched_choice(tmp_path, old, new):
    with pytest.raises(ConfigError):
        load_dir(_broken(tmp_path, old, new))


def test_the_model_sees_the_choices_but_not_the_case():
    schema = _json_schema(TOOL)
    assert set(schema["properties"]) == {"ratio"}
    assert schema["properties"]["ratio"]["enum"] == ["quick_ratio", "debt_to_ebitda", "return_on_equity", "receivable_days"]


def caller(handler):
    return ToolCaller(CFG, httpx.AsyncClient(base_url=CFG.host.base_url, transport=httpx.MockTransport(handler)), now=lambda: "T")


async def test_the_tool_reads_the_spread_with_the_users_token_and_does_the_math():
    seen = {}

    def h(req):
        seen.update(path=req.url.path, q=dict(req.url.params), auth=req.headers["authorization"])
        return httpx.Response(200, json=spread(**QUICK))

    r = await caller(h).call(TOOL, P, {"case_id": "1042"}, {"ratio": "quick_ratio"})
    assert r.ok and r.data["results"][0]["value"] == "1.31x"
    assert seen == {"path": "/api/cases/1042/spread", "q": {}, "auth": "Bearer tok"}  # the choice is not sent to the host


async def test_a_ratio_not_offered_is_refused_without_a_call():
    calls = []
    r = await caller(lambda req: calls.append(req) or httpx.Response(200, json={})).call(TOOL, P, {"case_id": "1042"}, {"ratio": "current_ratio"})
    assert not r.ok and r.error == "NEEDS_INPUT" and "quick_ratio" in r.message and calls == []


async def test_no_statements_on_file_is_not_found():
    r = await caller(lambda req: httpx.Response(200, json={"columns": [], "rows": []})).call(TOOL, P, {"case_id": "1042"}, {"ratio": "quick_ratio"})
    assert not r.ok and r.error == "NOT_FOUND"


def test_the_summary_reports_the_trend_and_what_drove_it():
    s = compute.run(TOOL.compute, "quick_ratio", spread(**QUICK))["summary"]
    assert s == {
        "names": ["quick ratio", "acid-test ratio", "acid test ratio"],
        "years_worked_out": "2 of 2",
        "from": "FY 2024-25 (audited): 1.31x",
        "to": "FY 2025-26 (audited): 1.36x",
        "direction": "up",
        "change": "+0.05x",
        "change_percent": "+3.1%",
        "input_changes": ["Current assets +2.0%", "Inventories unchanged", "Current liabilities unchanged"],
    }


def test_a_percentage_ratio_changes_in_points():
    s = compute.run(TOOL.compute, "return_on_equity", spread(profit_after_tax=[14_600_000, 16_200_000], net_worth=[52_000_000, 68_200_000]))["summary"]
    assert s["change"] == "-4.3 pts" and s["direction"] == "down"
    assert s["input_changes"] == ["Profit after tax +11.0%", "Net worth +31.2%"]


def test_no_trend_from_a_single_year():
    lines = dict(QUICK, inventories=[None, 21_600_000])
    s = compute.run(TOOL.compute, "quick_ratio", spread(**lines))["summary"]
    assert s == {"names": ["quick ratio", "acid-test ratio", "acid test ratio"], "years_worked_out": "1 of 2"}


DOC = CFG.tool("calculate_document_ratio")


def figures(statuses=("confirmed", "confirmed"), **lines):
    """A host answer shaped like one document's content: its figures as statement lines by year, each with a status."""
    return {"document": "Not identified (scan.pdf)", "figures": {
        "source": "page_text", "columns": [{"key": "current", "label": "Current year"}, {"key": "previous", "label": "Previous year"}],
        "rows": [{"key": k, "label": k.replace("_", " ").capitalize(),
                  "cells": [{"value": v, "status": st} for v, st in zip(vs, statuses)]} for k, vs in lines.items()]}}


def test_a_ratio_from_one_documents_figures_reads_them_by_their_dotted_path_and_carries_their_status():
    out = compute.run(DOC.compute, "current_ratio", figures(("confirmed", "not confirmed"), current_assets=[65_100_000, 60_000_000],
                                                           current_liabilities=[32_100_000, 30_100_000]))
    assert out["ratio"] == "Current ratio" and out["formula"] == "Current assets ÷ Current liabilities"
    assert out["results"][0] == {"period": "Current year", "inputs": "Current assets 6.51 cr; Current liabilities 3.21 cr",
                                 "status": "confirmed", "working": "6,51,00,000 ÷ 3,21,00,000", "value": "2.03x"}
    assert out["results"][1]["status"] == "not confirmed" and out["results"][1]["value"] == "1.99x"
    # The year resting on a figure that is not confirmed is named in the summary, for the line under the reply.
    assert out["summary"]["unconfirmed"] == ["Previous year"]


def test_a_year_not_worked_out_has_no_status_beside_it():
    out = compute.run(DOC.compute, "current_ratio", figures(current_assets=[65_100_000, None], current_liabilities=[None, None]))
    assert [(r["value"], r["status"]) for r in out["results"]] == [("", ""), ("", "")]
    assert out["results"][0]["working"] == "Not worked out: Current liabilities not on file"


def test_a_ratio_worked_out_for_two_years_is_drawn_and_one_year_alone_is_not():
    out = compute.run(DOC.compute, "current_ratio", figures(current_assets=[65_100_000, 60_000_000], current_liabilities=[32_100_000, 30_100_000]))
    assert out["charts"] == [{"id": "ratio", "kind": "columns", "name": "Current ratio", "categories": ["Current year", "Previous year"],
                              "series": [{"key": "value", "values": [2.03, 1.99]}], "unit": "x", "decimals": 2}]
    one = compute.run(DOC.compute, "current_ratio", figures(current_assets=[65_100_000, 60_000_000], current_liabilities=[32_100_000, None]))
    assert one["charts"] == []


def test_a_small_firms_inputs_are_shown_in_lakh():
    out = compute.run(DOC.compute, "current_ratio", figures(current_assets=[9_075_705, 6_873_575], current_liabilities=[2_823_286, 2_100_000]))
    assert out["results"][0]["inputs"] == "Current assets 90.76 lakh; Current liabilities 28.23 lakh"
    assert (out["results"][0]["working"], out["results"][0]["value"]) == ("90,75,705 ÷ 28,23,286", "3.21x")


def test_debt_to_equity_is_total_borrowings_over_net_worth():
    out = compute.run(DOC.compute, "debt_to_equity", figures(total_borrowings=[28_250_000, 31_800_000], net_worth=[68_200_000, 52_000_000]))
    assert [r["value"] for r in out["results"]] == ["0.41x", "0.61x"] and out["summary"]["names"][0] == "debt to equity"


def test_the_document_ratio_tool_offers_the_eight_ratios_and_puts_statuses_in_words():
    assert sorted(DOC.compute.formulas) == sorted(["current_ratio", "quick_ratio", "debt_to_equity", "debt_to_ebitda",
                                                   "return_on_equity", "receivable_days", "net_profit_margin", "ebitda_margin"])
    assert sorted(TOOL.compute.formulas) == sorted(["quick_ratio", "debt_to_ebitda", "return_on_equity", "receivable_days"])
    assert DOC.value_words["status"] == {"confirmed": "confirmed", "not_confirmed": "not confirmed"}


async def test_the_document_ratio_tool_calls_the_documents_content_with_the_chosen_document():
    seen = []

    def h(req):
        seen.append(str(req.url))
        return httpx.Response(200, json=figures(("not_confirmed", "not_confirmed"), current_assets=[65_100_000, 60_000_000],
                                                 current_liabilities=[32_100_000, 30_100_000]))

    caller = ToolCaller(CFG, httpx.AsyncClient(base_url=CFG.host.base_url, transport=httpx.MockTransport(h)))
    res = await caller.call(DOC, P, {"case_id": "BBG-1", "document_id": "DOC 7"}, {"ratio": "current_ratio"})
    assert res.ok and seen == [f"{CFG.host.base_url}/api/cases/BBG-1/documents/DOC%207/content"]
    assert {r["status"] for r in res.data["results"]} == {"not confirmed"}


@pytest.mark.parametrize("figure,written", [(0, "0"), (999, "999"), (1000, "1,000"), (123456, "1,23,456"), (12345678, "1,23,45,678"),
                                            (625000000, "62,50,00,000"), (-9970000, "−99,70,000"), (1234.5, "1,234.50")])
def test_a_figure_is_written_the_indian_way(figure, written):
    assert compute.inr(figure) == written


def test_the_profit_margins_are_of_revenue_and_a_profit_ratio_is_the_net_profit_margin():
    out = compute.run(DOC.compute, "net_profit_margin", figures(profit_after_tax=[2_748_300, 2_441_900],
                                                                revenue_from_operations=[38_640_000, 33_910_000]))
    assert [r["value"] for r in out["results"]] == ["7.1%", "7.2%"]
    assert out["results"][0]["working"] == "27,48,300 ÷ 3,86,40,000 × 100"
    assert "profit ratio" in DOC.compute.formulas["net_profit_margin"].names
    ebitda = compute.run(DOC.compute, "ebitda_margin", figures(ebitda=[29_500_000], revenue_from_operations=[241_600_000]))
    assert ebitda["results"][0]["value"] == "12.2%"


async def test_a_document_with_no_statement_figures_is_told_in_the_configured_words():
    def h(req):
        return httpx.Response(200, json={"figures": {"source": "none", "columns": [], "rows": []}})

    caller = ToolCaller(CFG, httpx.AsyncClient(base_url=CFG.host.base_url, transport=httpx.MockTransport(h)))
    res = await caller.call(DOC, P, {"case_id": "BBG-1", "document_id": "DOC-1"}, {"ratio": "net_profit_margin"})
    assert not res.ok and res.error == "NOT_FOUND" and res.reply == DOC.compute.none_found
    assert "choose the pages that hold the statements" in res.reply
