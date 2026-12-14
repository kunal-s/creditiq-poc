"""How a chosen document's figures moved: laid out and worked out by code (copilot/trend.py), never by the model."""

from pathlib import Path

import httpx
import pytest

from copilot import trend
from copilot.config import ConfigError, load_dir
from copilot.identity import Principal
from copilot.tools import ToolCaller

CONFIG = Path(__file__).resolve().parent.parent / "config"
CFG = load_dir(CONFIG)
TOOL = CFG.tool("get_document_trend")
P = Principal("u1", "analyst", frozenset({"data.read"}), "tok")


def month(label, credits, debits, closing, *, returned=None, status="confirmed", page=3, n=(12, 30)):
    """One month of a bank statement as the engine's document read gives it (rupees)."""
    return {"month": label, "label": label, "credits": credits, "credit_count": n[0], "debits": debits, "debit_count": n[1],
            "closing_balance": closing, "closing_date": "2025-04-30" if closing is not None else None, "closing_page": page,
            "first_page": 2, "last_page": page, "returned_cheques": returned, "status": status}


STATEMENT = {"figures": {"source": "none", "columns": [], "rows": []}, "months": {"source": "transactions", "rows": [
    month("Apr 2025", 1_235_000, 1_120_000, 456_000, returned=0),
    month("May 2025", 1_310_000, 1_200_000, 566_000, returned=2, page=5),
    month("Jun 2025", 1_105_000, 1_190_000, 481_000, returned=0, status="not confirmed", page=7),
]}}


def figures(*lines, columns=("FY 2024-25", "FY 2025-26")):
    return {"months": {"source": "none", "rows": []}, "figures": {
        "source": "statement", "columns": [{"key": c, "label": c} for c in columns],
        "rows": [{"key": k, "label": k.replace("_", " ").capitalize(),
                  "cells": [{"period": c, "value": v, "page": 3, "status": st} for c, v in zip(columns, vs)]}
                 for k, vs, st in lines]}}


def test_a_bank_statement_is_laid_out_month_by_month_with_its_working_page_and_status():
    out = trend.run(TOOL.trend, STATEMENT)
    assert out["results"][0] == {
        "month": "Apr 2025", "credits": "12.35 lakh", "debits": "11.20 lakh", "closing_balance": "4.56 lakh",
        "returned_cheques": "0", "page": "3", "status": "confirmed",
        "working": "12 credits and 30 debits added up; closing balance as printed on 2025-04-30",
    }
    assert [r["status"] for r in out["results"]] == ["confirmed", "confirmed", "not confirmed"]
    assert [r["page"] for r in out["results"]] == ["3", "5", "7"]


def test_the_months_key_figures_are_worked_out_on_the_amounts_as_shown():
    s = trend.run(TOOL.trend, STATEMENT)["summary"]
    assert s["span"] == "3 months, Apr 2025 to Jun 2025"
    assert (s["credits_total"], s["credits_average"]) == ("36.50 lakh", "12.17 lakh")     # 12.35 + 13.10 + 11.05
    assert (s["credits_highest"], s["credits_lowest"]) == ("May 2025: 13.10 lakh", "Jun 2025: 11.05 lakh")
    assert s["debits_total"] == "35.10 lakh"
    # A closing balance does not add up over months: it moves from the first month to the last.
    assert s["closing_balance_change"] == "Apr 2025: 4.56 lakh to Jun 2025: 4.81 lakh, +0.25 lakh (+5.5%)"
    assert "closing_balance_total" not in s
    assert (s["returned_cheques_total"], s["returned_cheques_periods"]) == ("2", ["May 2025: 2"])
    assert s["unconfirmed"] == ["Jun 2025"]     # named by code, so the answer says it whatever the sentence does


def test_returned_cheques_not_given_leave_no_count_and_a_missing_key_leaves_the_working_empty():
    rows = [month("Apr 2025", 100_000, 50_000, None), month("May 2025", 200_000, 0, 10_000)]
    out = trend.run(TOOL.trend, {"months": {"rows": rows}})
    assert [r["returned_cheques"] for r in out["results"]] == ["", ""]
    assert "returned_cheques_total" not in out["summary"]
    assert out["results"][0]["working"] == "" and out["results"][0]["closing_balance"] == ""
    assert "closing_balance_change" not in out["summary"]   # one month has a balance: no move to give


def test_statements_compare_each_key_line_year_on_year_with_the_change_and_its_working():
    out = trend.run(TOOL.trend, figures(("revenue_from_operations", [219_856_000, 241_600_000], "confirmed"),
                                        ("total_borrowings", [31_800_000, 28_250_000], "not confirmed")))
    revenue, borrowings = out["results"]
    assert revenue == {"label": "Revenue from operations", "earlier": "FY 2024-25: 21.99 cr",
                       "later": "FY 2025-26: 24.16 cr", "change": "+2.17 cr", "change_percent": "+9.9%",
                       "working": "24,16,00,000 − 21,98,56,000 = +2,17,44,000; +2,17,44,000 ÷ 21,98,56,000 × 100 = +9.9%",
                       "page": "3", "status": "confirmed"}
    assert (borrowings["change"], borrowings["change_percent"], borrowings["status"]) == ("−0.35 cr", "−11.2%", "not confirmed")
    s = out["summary"]
    assert (s["span"], s["largest_rise"], s["largest_fall"]) == ("FY 2024-25 to FY 2025-26", "Revenue from operations +9.9%",
                                                                 "Total borrowings −11.2%")
    assert s["unconfirmed"] == ["Total borrowings"]


@pytest.mark.parametrize("values,change,pct,working", [
    ([16_200_000, 16_200_000], "unchanged", "0.0%", "1,62,00,000 − 1,62,00,000 = 0"),
    ([0, 50_000_000], "+5.00 cr", "", "5,00,00,000 − 0 = +5,00,00,000; no percentage: the earlier year is nil"),
    # A percentage of a loss would mislead (and its working would not add up): the change stands alone.
    ([-50_000_000, 20_000_000], "+7.00 cr", "", "2,00,00,000 − (−5,00,00,000) = +7,00,00,000; no percentage: the earlier year is negative"),
    # A difference too small for the unit is said as that, never as "unchanged"; its percentage is of the exact figures.
    ([16_200_000, 16_230_000], "under 0.01 cr", "+0.2%", "1,62,30,000 − 1,62,00,000 = +30,000; +30,000 ÷ 1,62,00,000 × 100 = +0.2%"),
])
def test_unchanged_nil_and_loss_years_are_worked_out_as_shown(values, change, pct, working):
    row = trend.run(TOOL.trend, figures(("profit_after_tax", values, "confirmed")))["results"][0]
    assert (row["change"], row["change_percent"], row["working"]) == (change, pct, working)


def test_one_year_only_has_nothing_to_compare_and_lines_not_listed_are_left_out():
    out = trend.run(TOOL.trend, figures(("net_worth", [None, 68_200_000], "confirmed"), ("other_income", [1, 2], "confirmed")))
    assert out["results"] == [{"label": "Net worth", "earlier": "", "later": "FY 2025-26: 6.82 cr", "change": "",
                               "change_percent": "", "page": "3", "status": "confirmed",
                               "working": "Only FY 2025-26 is given: there is no earlier year to compare it with"}]
    assert "span" not in out["summary"] and out["summary"]["lines_compared"] == "0 of 1"


def test_a_small_firms_amounts_are_shown_in_lakh_one_unit_for_the_whole_table():
    small = figures(("profit_after_tax", [3_062_800, 3_369_600], "confirmed"), ("current_liabilities", [51_604, 57_293], "confirmed"))
    rows = trend.run(TOOL.trend, small)["results"]
    assert (rows[0]["earlier"], rows[0]["later"], rows[0]["change"], rows[0]["change_percent"]) == (
        "FY 2024-25: 30.63 lakh", "FY 2025-26: 33.70 lakh", "+3.07 lakh", "+10.0%")
    # In crore both years of this line read 0.01 and the move was lost. The percentage is of the exact figures.
    assert (rows[1]["change"], rows[1]["change_percent"]) == ("+0.06 lakh", "+11.0%")
    # One amount of a crore or more keeps the whole table in crore.
    mixed = figures(("revenue_from_operations", [33_910_000, 38_640_000], "confirmed"), ("profit_after_tax", [2_441_900, 2_748_300], "confirmed"))
    assert [r["later"] for r in trend.run(TOOL.trend, mixed)["results"]] == ["FY 2025-26: 3.86 cr", "FY 2025-26: 0.27 cr"]


def test_the_months_are_drawn_as_columns_and_a_line_from_the_amounts_as_shown():
    flows, balance = trend.run(TOOL.trend, STATEMENT)["charts"]
    assert flows == {"id": "flows", "kind": "columns", "categories": ["Apr 2025", "May 2025", "Jun 2025"], "unit": " lakh", "decimals": 2,
                     "series": [{"key": "credits", "values": [12.35, 13.1, 11.05]}, {"key": "debits", "values": [11.2, 12.0, 11.9]}]}
    assert (balance["id"], balance["kind"], balance["series"]) == ("balance", "line", [{"key": "closing_balance", "values": [4.56, 5.66, 4.81]}])
    # One month alone is a figure, not a picture.
    one = {"months": {"rows": [month("Apr 2025", 1, 1, 1)]}}
    assert trend.run(TOOL.trend, one)["charts"] == []


def test_the_lines_that_moved_by_a_percentage_are_drawn_and_the_rest_are_left_to_the_table():
    out = trend.run(TOOL.trend, figures(
        ("revenue_from_operations", [219_900_000, 241_600_000], "confirmed"),
        ("profit_after_tax", [-50_000_000, 20_000_000], "confirmed"),   # from a loss: no percentage, so no bar
        ("net_worth", [None, 682_000_000], "confirmed"),                # one year: no bar
        ("total_borrowings", [31_800_000, 28_250_000], "confirmed")))
    (chart,) = out["charts"]
    assert (chart["id"], chart["kind"], chart["unit"]) == ("change", "change", "%")
    assert chart["items"] == [
        {"label": "Revenue from operations", "value": 9.9, "text": "+9.9%", "detail": "FY 2024-25: 21.99 cr to FY 2025-26: 24.16 cr"},
        {"label": "Total borrowings", "value": -11.2, "text": "−11.2%", "detail": "FY 2024-25: 3.18 cr to FY 2025-26: 2.83 cr"}]
    assert "Profit after tax" not in " ".join(out["summary"].get("rose", []))
    # One line with a percentage compares nothing.
    assert trend.run(TOOL.trend, figures(("revenue_from_operations", [219_900_000, 241_600_000], "confirmed")))["charts"] == []


async def test_the_pictures_go_to_the_screen_and_never_to_the_model():
    caller = ToolCaller(CFG, httpx.AsyncClient(base_url=CFG.host.base_url, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=STATEMENT))))
    res = await caller.call(TOOL, P, {"case_id": "C-1", "document_id": "D-9"}, {})
    assert [c["id"] for c in res.charts] == ["flows", "balance"]
    assert "charts" not in res.data and "charts" not in res.for_model()["data"]


def test_a_document_with_neither_months_nor_figures_gives_no_rows():
    assert trend.run(TOOL.trend, {"months": {"rows": []}, "figures": {"columns": [], "rows": []}}) == {"results": [], "summary": {}, "charts": []}


async def test_the_tool_lays_out_the_trend_after_the_status_words_and_says_when_there_is_nothing():
    asked = []

    def host(body):
        def handler(r: httpx.Request) -> httpx.Response:
            asked.append(r.url.path)
            return httpx.Response(200, json=body)
        return ToolCaller(CFG, httpx.AsyncClient(base_url=CFG.host.base_url, transport=httpx.MockTransport(handler)))

    statement = {"months": {"rows": [month("Apr 2025", 1, 1, 1, status="not_confirmed")]}}
    res = await host(statement).call(TOOL, P, {"case_id": "C-1", "document_id": "D-9"}, {})
    assert res.ok and res.data["results"][0]["status"] == "not confirmed"
    assert asked == ["/api/cases/C-1/documents/D-9/content"]
    empty = await host({"months": {"rows": []}, "figures": {"rows": []}}).call(TOOL, P, {"case_id": "C-1", "document_id": "D"}, {})
    # Nothing to lay out: the tool's configured reason is both the message and the reply the user is given.
    assert not empty.ok and empty.error == "NOT_FOUND" and empty.reply == TOOL.trend.none_found == empty.message
    assert "no trend to show" in empty.reply


def test_a_trend_must_be_a_read_tool_and_rows_from_needs_a_tool_that_lays_out_rows(tmp_path):
    import shutil

    import yaml

    shutil.copytree(CONFIG, tmp_path / "c")
    tools = yaml.safe_load((tmp_path / "c" / "tools.yaml").read_text())
    reg = yaml.safe_load((tmp_path / "c" / "registry.yaml").read_text())
    uc = next(u for u in reg["use_cases"] if u["id"] == "document_trend")
    uc["tools"] = ["get_document_content"]
    (tmp_path / "c" / "registry.yaml").write_text(yaml.safe_dump(reg))
    with pytest.raises(ConfigError, match="rows_from needs a tool that lays out rows"):
        load_dir(tmp_path / "c")
    spec = next(t for t in tools["tools"] if t["name"] == "get_document_trend")
    spec["kind"] = "act"
    (tmp_path / "c" / "tools.yaml").write_text(yaml.safe_dump(tools))
    with pytest.raises(ConfigError, match="only a read tool without compute can lay out a trend"):
        load_dir(tmp_path / "c")


def test_a_change_and_its_percentage_are_of_the_exact_figures_not_of_the_rounded_ones():
    # 0.31 cr to 0.39 cr rounded would give +25.8%; the document's own figures give +24.7%.
    row = trend.run(TOOL.trend, figures(("revenue_from_operations", [41_850_000, 49_383_000], "confirmed"),
                                        ("profit_after_tax", [3_120_000, 3_890_000], "confirmed")))["results"][1]
    assert (row["earlier"], row["later"], row["change"], row["change_percent"]) == (
        "FY 2024-25: 0.31 cr", "FY 2025-26: 0.39 cr", "+0.08 cr", "+24.7%")
    assert row["working"] == "38,90,000 − 31,20,000 = +7,70,000; +7,70,000 ÷ 31,20,000 × 100 = +24.7%"


def test_counts_the_host_did_not_give_are_said_as_missing_and_never_as_none():
    rows = [month("Apr 2025", 1_235_000, 1_120_000, 456_000), month("May 2025", 1_100_000, 1_300_000, 256_000)]
    s = trend.run(TOOL.trend, {"months": {"rows": rows}})["summary"]
    assert "returned_cheques_total" not in s and s["returned_cheques_missing"].startswith("not counted here")
    counted = trend.run(TOOL.trend, STATEMENT)["summary"]
    assert counted["returned_cheques_total"] == "2" and "returned_cheques_missing" not in counted


def test_the_months_that_took_out_more_than_came_in_are_listed():
    assert trend.run(TOOL.trend, STATEMENT)["summary"]["debits_over_credits"] == ["Jun 2025: 11.90 lakh against 11.05 lakh"]
    one = {"months": {"rows": [month("Apr 2025", 1_235_000, 1_120_000, 456_000), month("May 2025", 1_310_000, 1_200_000, 566_000)]}}
    assert trend.run(TOOL.trend, one)["summary"]["debits_over_credits"] == "no month"
