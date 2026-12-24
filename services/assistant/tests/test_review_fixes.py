"""Regression tests for the findings of the code review."""

import asyncio
import json

import httpx
import pytest

from assistant import masking, numbers
from assistant.check import judge
from assistant.identity import Principal
from assistant.model import ModelError
from assistant.model.azure import AzureChat
from assistant.model.recorder import deadline_in

from .fakes import CASE, completion, final
from .test_check import TEXTS


@pytest.mark.parametrize("raw", ["ABCDE\u200b1234F", "abcde\u00ad1234f", "\uff21\uff22\uff23\uff24\uff25\uff11\uff12\uff13\uff14\uff26",
                                 "2345\u200b6789\u200b0123", "2345.6789.0123", "2345/6789/0123", "1234.5678.9012.3456"])
def test_invisible_characters_and_other_separators_do_not_hide_identity_numbers(raw):
    out = masking.mask({"note": raw})["note"]
    plain = "".join(ch for ch in out if ch.isalnum()).upper()
    assert "ABCDE" not in plain and "234567890123" not in plain and "1234567890123456" not in plain, out


@pytest.mark.parametrize("name, masked", [("director_din", True), ("din_1", True), ("co_applicant_pan", True),
                                          ("pan_no", True), ("applicant_aadhaar_number", True), ("virtual_id", True),
                                          ("pan_card_status", False), ("company_name", False), ("dining", False)])
def test_identity_fields_are_known_by_name(name, masked):
    value = "01234567" if "din" in name else "ABCDE1234F" if "pan" in name else "234567890123"
    if name in ("pan_card_status", "company_name", "dining"):
        value = "satisfied"
    out = masking.mask({name: value})[name]
    assert (out != value) is masked


def test_identity_shaped_keys_are_masked():
    assert list(masking.mask({"ABCDE1234F": 1})) == ["XXXXX1234F"]


def test_a_grouped_four_digit_count_is_checked():
    assert [f.value for f in numbers.find("2,024 transactions in 2024")] == [2024]


def test_an_answer_with_no_data_behind_it_is_not_high():
    errored = {"R1": {"status": "error", "reason": "the case data could not be read just now"}}
    final_ = {"answer": "No cross-check failed.", "explanation": "", "sources": ["R1"], "cannot_answer": False}
    v = judge(final_, errored, "q", None, limit_reached=False, partial=False, texts=TEXTS)
    assert v.confidence == "medium" and v.notes == [TEXTS.no_data]
    assert judge(final_, {}, "q", None, limit_reached=False, partial=False, texts=TEXTS).confidence == "medium"
    fine = {"R1": {"status": "ok", "checks": {}}}
    assert judge(final_, fine, "q", None, limit_reached=False, partial=False, texts=TEXTS).confidence == "high"


def test_the_token_is_never_in_a_repr():
    assert "secret-token" not in repr(Principal("u", "r", frozenset(), "secret-token"))


async def test_a_cancelled_model_call_is_logged(cfg):
    async def hang(request):
        await asyncio.sleep(5)
        return httpx.Response(200, json=completion(text="late"))
    data = cfg.llm.model_dump()
    data["base_url"] = "https://unit-test.openai.azure.com/openai/v1"
    llm = type(cfg.llm)(**data)
    a = AzureChat(llm, httpx.AsyncClient(transport=httpx.MockTransport(hang)), "k")
    rows = []
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(a.send({}, deadline_in(30), rows.append), 0.1)
    assert rows and rows[-1]["kind"] == "cancelled"


async def test_a_reply_that_is_not_json_is_a_model_failure(cfg):
    data = cfg.llm.model_dump()
    data["base_url"] = "https://unit-test.openai.azure.com/openai/v1"
    llm = type(cfg.llm)(**data)
    a = AzureChat(llm, httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<html>"))), "k")
    rows = []
    with pytest.raises(ModelError) as e:
        await a.send({}, deadline_in(30), rows.append)
    assert e.value.kind == "bad_response" and rows[-1]["kind"] == "bad_response"


def test_names_formula_with_subtraction_in_the_denominator(harness):
    harness.script(completion(calls=[("calculate_ratio", {"ratio": "spread", "years": ["FY2026"],
                                                          "formula": "(ebitda - finance_costs) / (current_assets - current_liabilities) * 100",
                                                          "unit": "%"})]),
                   final("It cannot be given.", [], cannot=True))
    harness.ask("Work out my ratio")
    tool = json.loads([m for m in harness.model.bodies[1]["messages"] if m["role"] == "tool"][0]["content"])
    assert tool["status"] == "ok" and tool["years"]["FY2026"]["value"] is not None


def test_error_bodies_are_uniform(harness):
    auth = {"Authorization": "Bearer t-analyst"}
    r = harness.client.get(f"/chat/history?case_id={CASE}&limit=lots", headers=auth)
    assert r.status_code == 400 and r.json()["error"] == "bad_request"
    r = harness.client.post("/chat", content=b"x" * 70_000, headers={**auth, "Content-Type": "application/json"})
    assert r.status_code == 413 and r.json()["error"] == "request_too_large"


def test_the_answer_is_masked_after_the_check(harness):
    harness.script(completion(calls=[("get_parties", {})]),
                   final("The director's PAN is ABCDE1234F.", ["R1"]))
    body = harness.ask("Director PAN?").json()
    assert "ABCDE1234F" not in json.dumps(body)


def test_one_round_cannot_flood_the_conversation(harness, cfg):
    many = [("get_financial_lines", {"lines": ["ebitda"], "years": [f"FY20{i:02d}"]}) for i in range(40)]
    harness.script(completion(calls=many), final("EBITDA cannot be given.", [], cannot=True))
    harness.ask("EBITDA in every year?")
    tool_msgs = [m for m in harness.model.bodies[1]["messages"] if m["role"] == "tool"]
    assert len(tool_msgs) == 2 * cfg.runtime.limits.max_tool_calls


@pytest.mark.parametrize("name, raw, shown", [("pan", "ABCDE1234F", "XXXXX1234F"), ("gstin", "27ABCDE1234F1Z5", "27XXXXX1234F1Z5"),
                                              ("din", "01234567", "XXXX4567"), ("aadhaar", "2345 6789 0123", "XXXX XXXX 0123"),
                                              ("vid", "1234 5678 9012 3456", "XXXX XXXX XXXX 3456"), ("note", "PAN ABCDE1234F", "PAN XXXXX1234F")])
def test_masking_twice_gives_the_same_text(name, raw, shown):
    once = masking.mask({name: raw})
    assert once[name] == shown and masking.mask(once) == once


@pytest.mark.parametrize("name, raw, shown", [("account_number", "112905004418", "XXXXXX4418"), ("bank_account_no", "50100012345678", "XXXXXX5678"),
                                              ("account_type", "Current Account", "Current Account"), ("account_holder_name", "HIREMATH HARDWARE", "HIREMATH HARDWARE"),
                                              ("current_account", "yes", "yes")])
def test_bank_accounts_show_only_their_last_four_digits(name, raw, shown):
    assert masking.mask({name: raw})[name] == shown


def test_no_twelve_digit_value_survives_whatever_its_first_digit():
    out = masking.sweep("ref 112905004418 and 0123 4567 8901")
    assert "112905004418" not in out and "012345678901" not in out.replace(" ", "")


# --- Second review (23 Dec) ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["capital_account", "profit_and_loss_account", "current_account", "loan_account",
                                  "bank_account", "tax_ac", "account"])
@pytest.mark.parametrize("value", ["1,23,45,678.00", 12345678, 1234567.5])
def test_a_ledger_account_keeps_its_money(name, value):
    assert masking.mask({name: value}) == {name: value}


@pytest.mark.parametrize("name", ["account_number", "acc_no", "ac_no", "bank_account_no", "account_number_2",
                                  "loan_account_number", "account_id"])
def test_an_account_number_field_keeps_only_its_last_four(name):
    assert masking.mask({name: "50100123456"}) == {name: "XXXXXX3456"}


@pytest.mark.parametrize("text", ["years 2024 2025 2026", "FY 2024-2025-2026", "amount 123456789012.50",
                                  "rate 0.123456789012", "the 1,23,45,678.00 figure"])
def test_what_only_looks_like_a_twelve_digit_number_is_left(text):
    assert masking.sweep(text) == text


@pytest.mark.parametrize("text, masked", [("acct 50100123456789", "acct XXXXXX6789"),
                                          ("A/c No.50100123456789.", "A/c No.XXXXXX6789."),
                                          ("id 202520262027", "id XXXX XXXX 2027")])
def test_long_account_numbers_and_solid_runs_are_masked(text, masked):
    assert masking.sweep(text) == masked
    assert masking.sweep(masked) == masked


def test_a_financial_year_is_read_once():
    assert numbers.periods("FY 2024-25") == [(0, "FY2025")]
    assert [p for _, p in numbers.periods("FY 2024-25 and FY 2025-26")] == ["FY2025", "FY2026"]


@pytest.mark.parametrize("answer, traced", [("Revenue was 3.39 cr and 3.86 cr in FY 2024-25 and FY 2025-26.", True),
                                            ("Revenue was 3.86 cr and 3.39 cr in FY 2024-25 and FY 2025-26.", False)])
def test_years_written_in_full_pair_with_their_figures(answer, traced):
    results = {"R1": {"status": "ok", "lines": {"revenue_from_operations": {"FY2025": {"inr": 33910000},
                                                                            "FY2026": {"inr": 38640000}}}}}
    answer_json = {"answer": answer, "explanation": "", "sources": ["R1"], "cannot_answer": False, "reason": None}
    v = judge(answer_json, results, "revenue?", None, limit_reached=False, partial=False, texts=TEXTS)
    assert (v.untraced == []) is traced
    assert len(numbers.find(answer)) == 2
