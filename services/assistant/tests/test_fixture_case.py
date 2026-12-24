"""The card and the tools on a recorded engine: a generated loan-against-property test case (LAP-2026-000011 on the
test copy), its answers saved with every string masked and file names removed (tests/fixtures/lap-case)."""

import copy
import dataclasses
import json
import random
import re
from pathlib import Path

import httpx
import pytest

from assistant import case_card, masking
from assistant.engine_client import EngineClient
from assistant.identity import Principal
from assistant.tools import Runner, ToolContext, allowed, load_handlers

HERE = Path(__file__).parent / "fixtures" / "lap-case"
CASE = "LAP-2026-000011"
RECORDED = json.loads((HERE / "engine.json").read_text())
ANALYST = Principal("u1", "credit_analyst", frozenset({"case.read", "checklist.read", "output.read", "data.read", "finding.read"}), "t")
RM = Principal("u2", "relationship_manager", frozenset({"case.read", "checklist.read"}), "t")
load_handlers()


def engine_for(recorded, principal):
    needs = {"/spread": "output.read", "/policy": "finding.read", "/cross-verification": "finding.read",
             "/facts": "data.read", "/content": "data.read", "/transactions/conduct": "output.read"}

    def handler(request):
        path = request.url.path
        if path not in recorded:
            return httpx.Response(404, json={"detail": "not found"})
        if any(path.endswith(k) for k, p in needs.items() if not principal.can(p)):
            return httpx.Response(403, json={"detail": "forbidden"})
        return httpx.Response(recorded[path]["status"], json=copy.deepcopy(recorded[path]["body"]))
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def runner_for(cfg, recorded=RECORDED, principal=ANALYST, max_documents=30):
    http = engine_for(recorded, principal)
    eng = EngineClient(http, "http://engine.test", "t", 5)
    case = (await eng.get(f"/api/cases/{CASE}")).body
    card = await case_card.build(eng, case, principal.permissions, max_documents=max_documents, max_label=60)
    return Runner(ToolContext(eng, case, card, principal, cfg), allowed(cfg, principal), "m")


ENGINE_IDS = {"id", "document_id", "file_id", "case_id", "document_ids", "field_ids", "kyc_document_ids"}


def strings(value, skip_ids=False):
    """Every string in `value`; with skip_ids, not the engine's own ids (never sent: tools give D-numbers)."""
    if isinstance(value, dict):
        for k, v in value.items():
            if not (skip_ids and k in ENGINE_IDS):
                yield from strings(v, skip_ids)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v, skip_ids)
    elif isinstance(value, str):
        yield value


def test_fixtures_hold_no_identity_numbers_or_file_names():
    for s in strings(RECORDED, skip_ids=True):
        assert masking.sweep(s) == s, s[:40]
        assert not re.search(r"\.(?:pdf|jpe?g|png|xlsx?)\b", s, re.I), s[:40]


async def test_card_snapshot(cfg):
    r = await runner_for(cfg)
    snapshot = HERE / "card.txt"
    if not snapshot.exists():
        snapshot.write_text(r.ctx.card.text + "\n")
    assert r.ctx.card.text + "\n" == snapshot.read_text()
    assert len(r.ctx.card.text) / 4 < 800
    assert "Years:     FY2025 audited, FY2026 audited" in r.ctx.card.text
    case = RECORDED[f"/api/cases/{CASE}"]["body"]
    for key in ("borrower", "borrower_name", "pan", "gstin", "rm", "created_by"):
        if isinstance(case.get(key), str) and case[key]:
            assert case[key] not in r.ctx.card.text, key
    assert "3.39" not in r.ctx.card.text and "33910000" not in r.ctx.card.text     # no spread value


async def test_card_is_the_same_whatever_order_the_engine_lists(cfg):
    shuffled = copy.deepcopy(RECORDED)
    random.Random(7).shuffle(shuffled[f"/api/cases/{CASE}/documents"]["body"])
    a, b = await runner_for(cfg), await runner_for(cfg, shuffled)
    assert a.ctx.card.text == b.ctx.card.text


async def test_card_lists_30_documents_then_counts_the_rest(cfg):
    r = await runner_for(cfg)
    assert "  and 5 more" in r.ctx.card.text and "D31" not in r.ctx.card.text
    assert r.ctx.card.by_d("D35") is not None


async def test_card_for_a_role_without_figures(cfg):
    r = await runner_for(cfg, principal=RM)
    assert "Years:" not in r.ctx.card.text and "Lines we hold" not in r.ctx.card.text
    assert set(r.specs) == {"get_document_checklist", "get_parties"}


async def test_card_with_no_documents_and_no_product(cfg):
    bare = copy.deepcopy(RECORDED)
    bare[f"/api/cases/{CASE}/documents"]["body"] = []
    bare[f"/api/cases/{CASE}"]["body"]["product"] = None
    r = await runner_for(cfg, bare)
    assert "none on file yet" in r.ctx.card.text and "product not set" in r.ctx.card.text


@pytest.mark.parametrize("name, args, status", [
    ("get_document_checklist", {}, "ok"),
    ("get_financial_lines", {"lines": ["revenue_from_operations"], "years": ["FY2026"]}, "ok"),
    ("calculate_ratio", {"ratio": "net profit margin"}, "ok"),
    ("calculate_ratio", {"ratio": "current ratio"}, "missing"),     # no year has current assets on this case
    ("get_policy_results", {}, "missing"),
    ("get_cross_check_results", {}, "ok"),
    ("get_bank_conduct", {"topics": ["returns", "cash"]}, "ok"),
    ("get_parties", {}, "ok"),
    ("get_monthly_series", {"source": "gst", "measure": "sales"}, "missing"),
])
async def test_each_tool_on_the_recorded_case(cfg, name, args, status):
    r = await runner_for(cfg)
    [c] = await r.run_round(1, [("a", name, json.dumps(args))])
    assert c.result["status"] == status, c.result
    assert all(masking.sweep(s) == s for s in strings(c.result))


async def test_document_tools_on_the_recorded_case(cfg):
    r = await runner_for(cfg)
    bank = next(d.d for d in r.ctx.card.documents if d.type == "bank_statement")
    fs = next(d.d for d in r.ctx.card.documents if d.type == "audited_financial_statements")
    batch = await r.run_round(1, [("a", "get_monthly_series", json.dumps({"source": "bank", "document": bank, "measure": "balance"})),
                                  ("b", "get_document_fields", json.dumps({"document": fs}))])
    series, fields = batch[0].result, batch[1].result
    assert series["status"] == "ok" and len(series["months"]) == 12 and series["lowest"] in series["months"]
    assert fields["status"] == "ok" and fields["fields"]
    assert len(json.dumps(fields, ensure_ascii=False, separators=(",", ":"))) <= cfg.runtime.limits.max_result_chars


async def test_net_profit_margin_matches_its_lines(cfg):
    r = await runner_for(cfg)
    [ratio, lines] = await r.run_round(1, [("a", "calculate_ratio", '{"ratio": "net profit margin"}'),
                                           ("b", "get_financial_lines", '{"lines": ["profit_after_tax", "revenue_from_operations"]}')])
    for year, entry in ratio.result["years"].items():
        pat = lines.result["lines"]["profit_after_tax"][year]["inr"]
        rev = lines.result["lines"]["revenue_from_operations"][year]["inr"]
        assert entry["value"] == round(pat / rev * 100, 1)


def _size(result) -> int:
    return len(json.dumps(result, ensure_ascii=False))


async def test_a_long_statement_keeps_every_plain_field_and_counts_the_rows_it_cut(cfg):
    r = await runner_for(cfg)
    [c] = await r.run_round(1, [("c", "get_document_fields", '{"document": "D17"}')])
    res = c.result
    plain = {k for k in res["fields"] if "[" not in k}
    assert {"account_number", "ifsc", "statement_period_start", "statement_period_end"} <= plain
    assert res["fields"]["account_number"]["value"].endswith("4418") and "112905004418" not in json.dumps(res)
    assert res["tables"]["transactions"]["rows"] == 449 and 0 < res["tables"]["transactions"]["sent"] < 449
    assert "name a table in fields" in res["note"] and "trimmed" not in res
    assert _size(res) <= cfg.runtime.limits.max_result_chars


async def test_tables_share_the_space_and_a_small_one_passes_on_what_it_does_not_use(cfg):
    # D2 fits whole in the configured result size; held at the earlier, smaller size, its tables must share it.
    limits = cfg.runtime.limits.model_copy(update={"max_result_chars": 6000})
    r = await runner_for(dataclasses.replace(cfg, runtime=cfg.runtime.model_copy(update={"limits": limits})))
    [c] = await r.run_round(1, [("c", "get_document_fields", '{"document": "D2"}')])
    rows = [k for k in c.result["fields"] if "[" in k]
    assert any(k.startswith("balance_sheet[") for k in rows) and any(k.startswith("profit_and_loss[") for k in rows)
    assert "balance_sheet" not in c.result["tables"]                       # sent whole
    assert c.result["tables"]["profit_and_loss"]["sent"] == sum(k.startswith("profit_and_loss[") for k in rows)


@pytest.mark.parametrize("asked", ["profit_and_loss", "Profit and loss"])
async def test_a_table_asked_by_name_comes_whole_with_its_figures(cfg, asked):
    r = await runner_for(cfg)
    [c] = await r.run_round(1, [("c", "get_document_fields", json.dumps({"document": "D2", "fields": [asked, "pan"]}))])
    res = c.result
    assert all(k.startswith("profit_and_loss[") for k in res["fields"]) and len(res["fields"]) == 33
    assert "27,48,300" in json.dumps(res, ensure_ascii=False) and "tables" not in res
    assert res["missing"] == ["pan: not a field of this document"]


async def test_a_confirmed_field_does_not_repeat_its_status(cfg):
    r = await runner_for(cfg)
    [c] = await r.run_round(1, [("c", "get_document_fields", '{"document": "D4"}')])
    assert all(v.get("status") != "confirmed" for v in c.result["fields"].values())


def test_a_table_too_big_for_its_share_gets_what_the_others_leave():
    from assistant.tools.document_fields import _fit
    big = [("A[0]", {"value": "x" * 620})]
    small = [(f"B[{i}]", {"value": "y" * 70}) for i in range(3)]
    out, counts = _fit({}, {"A": big, "B": small}, 1000)
    assert "A[0]" in out and all(k in out for k, _ in small) and counts == {}
    out, counts = _fit({}, {"A": big, "B": small}, 500)                    # no room for A at all: counted, not sent
    assert "A[0]" not in out and counts == {"A": {"rows": 1, "sent": 0}}


async def test_a_table_asked_by_name_that_is_still_too_long_says_so(cfg):
    r = await runner_for(cfg)
    [c] = await r.run_round(1, [("c", "get_document_fields", '{"document": "D17", "fields": ["transactions"]}')])
    assert c.result["tables"]["transactions"]["sent"] < 449
    assert c.result["note"].endswith("get_bank_conduct") and "name a table" not in c.result["note"]


async def test_a_name_that_is_both_a_field_and_a_table_brings_both(cfg):
    recorded = copy.deepcopy(RECORDED)
    route = next(k for k, v in recorded.items() if k.endswith("/content") and
                 any(str(f.get("field", "")).startswith("profit_and_loss[") for f in v["body"].get("fields") or []))
    recorded[route]["body"]["fields"].append({"field": "profit_and_loss", "label": "Profit and loss", "value": "Note 21",
                                              "page": 3, "status": "extracted", "line": None, "table": None})
    r = await runner_for(cfg, recorded)
    doc = next(d.d for d in r.ctx.card.documents if route.split("/")[-2] == d.document_id)
    [c] = await r.run_round(1, [("c", "get_document_fields", json.dumps({"document": doc, "fields": ["profit_and_loss"]}))])
    assert c.result["fields"]["profit_and_loss"]["value"] == "Note 21"
    assert sum(k.startswith("profit_and_loss[") for k in c.result["fields"]) == 33
