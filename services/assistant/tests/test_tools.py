"""Each tool against the fake engine: what it returns, what it refuses, and what it never sends."""

import json

import httpx
import pytest

from assistant import case_card
from assistant.engine_client import EngineClient
from assistant.identity import resolve
from assistant.tools import Runner, ToolContext, allowed, load_handlers

from .fakes import CASE, LAP_CASE, TOKEN

load_handlers()


async def make_runner(cfg, engine, *, token=TOKEN, case_id=CASE, message_id="m1"):
    http = httpx.AsyncClient(transport=httpx.MockTransport(engine.handler))
    p = await resolve(http, "http://engine.test", "/api/auth/session", token, 5)
    client = EngineClient(http, "http://engine.test", token, 5)
    case = (await client.get(f"/api/cases/{case_id}")).body
    card = await case_card.build(client, case, p.permissions, max_documents=30, max_label=60)
    return Runner(ToolContext(client, case, card, p, cfg), allowed(cfg, p), message_id)


async def call(runner, name, args, round_no=1):
    [c] = await runner.run_round(round_no, [("c", name, json.dumps(args))])
    return c.result


async def test_card_lists_documents_in_order_without_values(cfg, engine):
    r = await make_runner(cfg, engine)
    text = r.ctx.card.text
    assert "BBG-2026-000101 · Business banking" in text
    assert "D1  Financial statements" in text and "superseded" not in text
    assert "held for review" in text
    assert "current_assets" in text and "41000000" not in text and "4.10" not in text
    assert [d.document_id for d in r.ctx.card.documents][:2] == ["doc-fs25", "doc-fs26"]


async def test_card_says_assessment_not_open(cfg, engine):
    engine.status[f"/api/cases/{CASE}/spread"] = 409
    r = await make_runner(cfg, engine)
    assert "the assessment is not open yet" in r.ctx.card.text
    assert "Lines we hold" not in r.ctx.card.text


async def test_checklist_filters(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_document_checklist", {"status": ["missing"], "blocking_only": True})
    assert [i["item"] for i in out["items"]] == ["Income tax returns"]
    assert out["blocking_open"] == 1 and out["not_applicable"] == ["Partnership deed"]


async def test_financial_lines_by_key_or_label_and_missing(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_financial_lines", {"lines": ["Revenue from operations", "total_borrowings", "nonsense"],
                                                "years": ["FY2025", "FY2019"]})
    rev = out["lines"]["revenue_from_operations"]["FY2025"]
    assert rev["value"] == 45.0 and rev["unit"] == "cr" and rev["inr"] == 450_000_000
    assert any(m.startswith("total_borrowings FY2025: no value") for m in out["missing"])
    assert any("nonsense" in m for m in out["missing"]) and any("FY2019" in m for m in out["missing"])


async def test_financial_lines_all_unknown_is_refused_with_close_names(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_financial_lines", {"lines": ["goodwill"]})
    assert out["status"] == "refused" and "call again" in out["reason"] and out["known"]


async def test_a_line_named_short_is_read_as_its_one_longer_name(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_financial_lines", {"lines": ["revenue"]})
    assert out["read_as"] == {"revenue": "revenue_from_operations"} and out["lines"]["revenue_from_operations"]


@pytest.mark.parametrize("asked", ["revenue_from", "Revenue from", "revenue-from"])
async def test_a_short_name_in_words_or_with_underscores_is_read_as_its_longer_name(cfg, engine, asked):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_financial_lines", {"lines": [asked]})
    assert out["read_as"] == {asked: "revenue_from_operations"}


async def test_a_short_name_with_several_longer_names_is_not_guessed(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_financial_lines", {"lines": ["current"]})     # current_assets and current_liabilities
    assert out["status"] == "refused" and "read_as" not in out


async def test_document_fields_never_sends_page_text_and_masks(cfg, engine):
    r = await make_runner(cfg, engine)
    d = r.ctx.card.d_of("doc-fs26")
    out = await call(r, "get_document_fields", {"document": d})
    dumped = json.dumps(out)
    assert "PAGE TEXT" not in dumped and "ABCDE1234F" not in dumped
    assert "auditor#2" in out["fields"]
    out = await call(r, "get_document_fields", {"document": d, "fields": ["PAN", "colour"]}, 2)
    assert list(out["fields"]) == ["pan"] and out["missing"] == ["colour: not a field of this document"]


async def test_document_fields_refuses_unknown_and_unread(cfg, engine):
    r = await make_runner(cfg, engine)
    assert (await call(r, "get_document_fields", {"document": "D99"}))["status"] == "refused"
    pan = r.ctx.card.d_of("doc-pan")
    out = await call(r, "get_document_fields", {"document": pan}, 2)
    assert out["status"] == "not_available" and "held for review" in out["reason"]


async def test_monthly_bank_series_gaps_and_change(cfg, engine):
    r = await make_runner(cfg, engine)
    d = r.ctx.card.d_of("doc-bank")
    out = await call(r, "get_monthly_series", {"source": "bank", "document": d, "measure": "credits"})
    assert out["first"] == "2025-10" and out["last"] == "2026-03"
    assert out["change_pct"] == 100.0 and out["lowest"] == "2025-10" and out["highest"] == "2026-03"
    assert "2025-12: no figure" in out["missing_months"] and "2026-01: no figure" in out["missing_months"]
    assert out["notes"] == ["some months are not confirmed yet"]


async def test_monthly_series_ranges_and_refusals(cfg, engine):
    r = await make_runner(cfg, engine)
    d = r.ctx.card.d_of("doc-bank")
    out = await call(r, "get_monthly_series", {"source": "bank", "document": d, "measure": "balance",
                                               "from": "2025-01", "to": "2025-11"})
    assert list(out["months"]) == ["2025-10", "2025-11"] and any("cut to" in n for n in out["notes"])
    bad = await call(r, "get_monthly_series", {"source": "bank", "document": d, "measure": "credits",
                                               "from": "2026-03", "to": "2025-10"}, 2)
    assert bad["status"] == "refused"
    fs = r.ctx.card.d_of("doc-fs26")
    assert (await call(r, "get_monthly_series", {"source": "bank", "document": fs, "measure": "credits"}, 3))["status"] == "refused"
    # With no statement named, the only one is read (tests/test_user_app_fixes.py).
    assert (await call(r, "get_monthly_series", {"source": "gst", "measure": "credits"}, 5))["status"] == "refused"
    out = await call(r, "get_monthly_series", {"source": "bank", "document": d, "measure": "debits",
                                               "from": "2027-01", "to": "2027-03"}, 6)
    assert out["status"] == "missing"


async def test_gst_series_lists_unfiled_months(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_monthly_series", {"source": "gst", "measure": "sales"})
    assert "2025-05: no GST figure read" in out["missing_months"] and out["change_pct"] == 25.0
    assert out["notes"] == ["some months are awaiting review"]


async def test_zero_first_month_gives_no_change(cfg, engine):
    engine.routes[f"/api/cases/{CASE}/facts"]["months"][0]["gst"] = 0
    r = await make_runner(cfg, engine)
    out = await call(r, "get_monthly_series", {"source": "gst", "measure": "sales"})
    assert out["change_pct"] is None and out["change_note"] == "first month is zero"


async def test_ratio_from_the_spread(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "calculate_ratio", {"ratio": "Current Ratio"})
    fy26 = out["years"]["FY2026"]
    assert fy26["value"] == 1.34 and fy26["method"] == "engine" and fy26["approved"] is True
    assert fy26["figures"]["current_assets"]["value"] == 4.1


async def test_ratio_from_policy(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "calculate_ratio", {"ratio": "dscr"})
    assert out["years"]["FY2026"]["value"] is None and out["years"]["FY2026"]["missing"] == ["repayment schedule"]


@pytest.mark.parametrize("asked", ["net profit margin", "PAT margin", "profit margin", "pat_margin"])
async def test_a_derived_margin_is_the_engines_figure(cfg, engine, asked):
    r = await make_runner(cfg, engine)
    out = await call(r, "calculate_ratio", {"ratio": asked})
    assert out["ratio"] == "Net profit margin"
    assert out["years"]["FY2026"]["value"] == pytest.approx(5.8) and out["years"]["FY2026"]["method"] == "engine"
    assert out["years"]["FY2025"]["value"] == pytest.approx(-2.2)


async def test_listed_ratio_methods_negative_and_missing(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "calculate_ratio", {"ratio": "q", "formula": "profit_after_tax / revenue_from_operations * 100",
                                            "unit": "%"})
    assert out["years"]["FY2026"]["value"] == pytest.approx(5.8)
    assert "profit_after_tax is negative" in out["years"]["FY2025"]["notes"]
    out = await call(r, "calculate_ratio", {"ratio": "debt-to-ebitda"}, 2)
    assert out["years"]["FY2026"]["value"] == 2.0
    assert out["years"]["FY2025"]["value"] is None and out["years"]["FY2025"]["missing"]


async def test_unlisted_ratio_and_given_formula(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "calculate_ratio", {"ratio": "quick ratio"})
    assert out["status"] == "not_listed" and "current_assets" in out["lines"]
    out = await call(r, "calculate_ratio", {"ratio": "quick ratio", "formula": "current_assets / current_liabilities",
                                            "years": ["FY2026"]}, 2)
    assert out["years"]["FY2026"]["approved"] is False and out["note"] == "not a bank-approved method"
    out = await call(r, "calculate_ratio", {"ratio": "q", "formula": "ebitda / finance_costs"}, 3)
    assert out["years"]["FY2026"]["reason"] == "denominator is zero"
    out = await call(r, "calculate_ratio", {"ratio": "q", "formula": "secret_line / ebitda"}, 4)
    assert out["status"] == "refused"
    out = await call(r, "calculate_ratio", {"ratio": "q", "formula": "__import__('os')"}, 5)
    assert out["status"] == "refused"


async def test_policy_outcomes_in_engine_words(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_policy_results", {})
    assert out["norms"]["current-ratio"]["outcome"] == "meets"
    assert out["norms"]["dscr"]["outcome"] == "cannot_assess"
    out = await call(r, "get_policy_results", {"norms": ["Interest coverage", "made-up"]}, 2)
    assert list(out["norms"]) == ["interest-coverage"] and out["missing"]
    assert (await call(r, "get_policy_results", {"norms": ["made-up"]}, 3))["status"] == "refused"


async def test_cross_checks_keys_decisions_and_open_only(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_cross_check_results", {})
    assert set(out["checks"]) == {"gst-vs-revenue", "gst-vs-revenue#2", "bank-vs-revenue"}
    assert out["checks"]["gst-vs-revenue#2"]["decision"] == "accept"
    assert "someone" not in json.dumps(out)
    assert out["checks"]["gst-vs-revenue"]["sides"][1]["label"] == "Revenue" and ".pdf" not in json.dumps(out)
    out = await call(r, "get_cross_check_results", {"only_open": True}, 2)
    assert list(out["checks"]) == ["gst-vs-revenue"]
    out = await call(r, "get_cross_check_results", {"check": "bank credits"}, 3)
    assert list(out["checks"]) == ["bank-vs-revenue"]


async def test_bank_conduct_topics_account_and_names(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_bank_conduct", {"topics": ["returns", "concentration", "balances"], "account": "4321"})
    assert out["returns"]["count"] == 2 and out["returns"]["amount"]["value"] == 0.03
    assert len(out["concentration"]["customers"][0]["name"]) <= 60
    assert "account ending 4321" in out["balances"]
    assert (await call(r, "get_bank_conduct", {"account": "9999"}, 2))["status"] == "refused"
    engine.routes[f"/api/cases/{CASE}/transactions/conduct"] = {"months": [], "balances": []}
    fresh = await make_runner(cfg, engine)
    assert (await call(fresh, "get_bank_conduct", {"topics": ["cash"]}))["status"] == "not_available"


async def test_one_turn_reads_each_engine_path_once(cfg, engine):
    r = await make_runner(cfg, engine)
    await r.run_round(1, [("a", "get_policy_results", "{}"), ("b", "calculate_ratio", '{"ratio": "dscr"}')])
    assert engine.calls.count(f"/api/cases/{CASE}/policy") == 1


async def test_parties_mask_ids_and_lap_applicants(cfg, engine):
    r = await make_runner(cfg, engine)
    out = await call(r, "get_parties", {})
    first = out["parties"][0]
    assert first["pan"] == "XXXXX1234F" and first["din"] == "XXXX4567" and first["kyc"] == "documents on file"
    assert out["parties"][1]["kyc"] == "none on file"
    assert (await call(r, "get_parties", {"role": "partner"}, 2))["status"] == "missing"
    lap = await make_runner(cfg, engine, case_id=LAP_CASE)
    out = await call(lap, "get_parties", {"role": "co_applicant"})
    assert out["parties"][0]["shareholding_pct"] == 40


@pytest.mark.parametrize("path, how, tool, expected", [
    ("/policy", 409, "get_policy_results", "not_available"),
    ("/policy", 403, "get_policy_results", "not_permitted"),
    ("/checklist", 500, "get_document_checklist", "error"),
    ("/checklist", 404, "get_document_checklist", "refused"),
    ("/parties", "down", "get_parties", "error"),
])
async def test_engine_statuses_map_to_tool_statuses(cfg, engine, path, how, tool, expected):
    full = f"/api/cases/{CASE}{path}"
    if how == "down":
        engine.fail_transport.add(full)
    else:
        engine.status[full] = how
    r = await make_runner(cfg, engine)
    assert (await call(r, tool, {}))["status"] == expected


async def test_sign_out_during_a_turn_ends_the_turn(cfg, engine):
    from assistant.engine_client import NotSignedIn
    r = await make_runner(cfg, engine)
    engine.status[f"/api/cases/{CASE}/checklist"] = 401
    with pytest.raises(NotSignedIn):
        await call(r, "get_document_checklist", {})


async def test_role_without_permission_gets_no_tool(cfg, engine):
    r = await make_runner(cfg, engine, token="t-rm")
    assert set(r.specs) == {"get_document_checklist", "get_parties"}
    out = await call(r, "get_financial_lines", {"lines": ["ebitda"]})
    assert out["status"] == "refused" and engine.calls.count(f"/api/cases/{CASE}/spread") == 0


async def test_runner_repeats_bad_input_and_call_limit(cfg, engine):
    r = await make_runner(cfg, engine)
    batch = await r.run_round(1, [("a", "get_policy_results", "{}"), ("b", "get_policy_results", "{}"),
                                  ("c", "get_parties", "not json"), ("d", "get_parties", '{"role": "king"}')])
    assert [c.r_id for c in batch] == ["R1", "R1", "R2", "R3"]
    assert batch[1].repeat_of == "R1" and batch[2].result["status"] == "refused"
    assert batch[3].result["status"] == "refused"
    calls = [(f"x{i}", "get_financial_lines", json.dumps({"lines": ["ebitda"], "years": [f"FY20{10 + i}"]})) for i in range(9)]
    batch = await r.run_round(2, calls)
    assert r.limit_reached and batch[-1].result["reason"] == "call limit reached"
    assert len(r.rows()) == 13


async def test_large_results_are_trimmed(cfg, engine):
    engine.routes[f"/api/cases/{CASE}/checklist"]["items"] = [
        {"name": f"Item {i} " + "y" * 100, "status": "missing", "blocking": False} for i in range(200)]
    r = await make_runner(cfg, engine)
    out = await call(r, "get_document_checklist", {})
    assert out["trimmed"] is True and out["left_out"] > 0
    assert len(json.dumps(out, separators=(",", ":"), ensure_ascii=False)) <= cfg.runtime.limits.max_result_chars
    assert r.partial


async def test_card_and_tools_name_years_fy_and_end_year(cfg, engine):
    r = await make_runner(cfg, engine)
    assert "Years:     FY2026 audited, FY2025 audited" in r.ctx.card.text
    out = await call(r, "get_financial_lines", {"lines": ["ebitda"], "years": ["FY2025"]})
    assert list(out["lines"]["ebitda"]) == ["FY2025"]


async def test_no_norms_assessed_is_missing(cfg, engine):
    engine.routes[f"/api/cases/{CASE}/policy"] = {"period": None, "norms": []}
    r = await make_runner(cfg, engine)
    out = await call(r, "get_policy_results", {})
    assert out["status"] == "missing" and "not been assessed" in out["reason"]


async def test_no_open_cross_check_is_an_answer_not_a_gap(cfg, engine):
    engine.routes[f"/api/cases/{CASE}/cross-verification"]["items"] = [
        i for i in engine.routes[f"/api/cases/{CASE}/cross-verification"]["items"] if i["finding"]["outcome"] == "pass"]
    r = await make_runner(cfg, engine)
    out = await call(r, "get_cross_check_results", {"only_open": True})
    assert out["status"] == "ok" and out["checks"] == {} and out["note"] == "no cross-check is failed and still open"
