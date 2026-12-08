"""Loan against property: the indicative eligibility from declared values (docs/lap-functional-requirements.md
L-05, L-23). The calculator is pure arithmetic over the policy of config/lap_grids.yaml; the constraints it
runs are those that need only declared values. The first test reproduces the worked example of L-23 where
its constraints overlap with these (Requested, FOIR, LTV, Loan to income). Every name is fictional."""

from __future__ import annotations

import math

import pytest
import yaml
from fastapi.testclient import TestClient

from engine.lap import policy as policy_module
from engine.lap.eligibility import (
    Declared,
    DeclaredApplicant,
    DeclaredProperty,
    compute,
    emi_per_lakh,
)
from engine.lap.policy import PolicyError, authored_policy as load_policy
from tests import lap_support
from tests.conftest import ANALYST, RM, new_case, sign_in

LAKH = 100_000


def limit_of(result, limit_id: str):
    return next(lim for lim in result.limits if lim.id == limit_id)


def example(**changes) -> Declared:
    """L-23's worked example: BT 40 L and top-up 45 L asked, 180 months, combined income 2,03,333 a month,
    obligations 21,400, one residential property declared at 1.28 crore."""
    base = Declared(
        requested_inr=8_500_000, tenor_months=180,
        applicants=(DeclaredApplicant("applicant", "senp", 100_000, 21_400),
                    DeclaredApplicant("co_applicant", "salaried", 103_333, None)),
        properties=(DeclaredProperty("residential_flat", 12_800_000),),
    )
    return Declared(**{**base.__dict__, **changes})


def test_the_worked_example_of_the_functional_requirements():
    result = compute(load_policy(), example())
    assert result.emi_per_lakh_inr == 1_105
    assert result.foir_pct == 65
    assert round(limit_of(result, "requested").limit_inr / LAKH, 1) == 85.0
    assert round(limit_of(result, "foir").limit_inr / LAKH, 1) == 100.2
    assert limit_of(result, "ltv").limit_inr == 7_680_000  # 60% of 1.28 crore
    assert round(limit_of(result, "loan_to_income").limit_inr / LAKH, 1) == 122.0
    assert result.binding == "ltv" and result.eligible_inr == 7_680_000
    assert result.shortfall_inr == 820_000 and result.headroom_inr == 0  # shortfall 8.2 L
    assert result.complete and not result.below_product_minimum


def test_the_instalment_on_a_lakh_is_the_reducing_balance_one():
    assert emi_per_lakh(10.5, 180) == pytest.approx(1_105.4, abs=0.1)
    r = 0.105 / 12
    assert emi_per_lakh(10.5, 12) == pytest.approx(LAKH * r / (1 - (1 + r) ** -12))


def test_the_lowest_limit_is_the_eligible_loan_and_a_request_within_them_has_headroom():
    result = compute(load_policy(), example(requested_inr=5_000_000))
    assert result.binding == "requested" and result.eligible_inr == 5_000_000
    assert result.shortfall_inr == 0 and result.headroom_inr == 7_680_000 - 5_000_000


def test_the_foir_cap_follows_the_income_band():
    low = compute(load_policy(), example(applicants=(DeclaredApplicant("applicant", "salaried", 100_000, None),)))
    high = compute(load_policy(), example(applicants=(DeclaredApplicant("applicant", "salaried", 150_000, None),)))
    assert (low.foir_pct, high.foir_pct) == (55, 65)
    assert limit_of(low, "foir").detail["capacity_monthly_inr"] == 55_000


def test_obligations_come_off_the_capacity_and_a_capacity_below_nothing_allows_nothing():
    heavy = compute(load_policy(), example(applicants=(DeclaredApplicant("applicant", "salaried", 100_000, 90_000),)))
    assert limit_of(heavy, "foir").limit_inr == 0
    assert heavy.binding == "foir" and heavy.eligible_inr == 0 and heavy.below_product_minimum


def test_only_the_income_considered_applicants_count():
    declared = example(applicants=(
        DeclaredApplicant("applicant", "salaried", 100_000, 10_000),
        DeclaredApplicant("guarantor", "salaried", 500_000, None),  # a guarantor's income is not counted
        DeclaredApplicant("co_applicant", "non_earning", 400_000, 50_000),  # nor a non-earning profile's
    ))
    result = compute(load_policy(), declared)
    assert limit_of(result, "foir").detail["income_monthly_inr"] == 100_000
    assert limit_of(result, "foir").detail["obligations_monthly_inr"] == 10_000


def test_ltv_is_summed_over_the_properties_each_at_its_own_cap():
    declared = example(properties=(DeclaredProperty("residential_flat", 10_000_000),
                                   DeclaredProperty("plot", 4_000_000),
                                   DeclaredProperty(None, 1_000_000)))  # no type: the default cap
    ltv = limit_of(compute(load_policy(), declared), "ltv")
    assert ltv.limit_inr == 6_000_000 + 2_000_000 + 600_000
    assert ltv.detail["properties"] == 3 and "cap_pct" not in ltv.detail  # the caps differ


def test_a_property_with_no_declared_value_is_named_and_left_out():
    declared = example(properties=(DeclaredProperty("residential_flat", 10_000_000), DeclaredProperty("plot", None)))
    result = compute(load_policy(), declared)
    ltv = limit_of(result, "ltv")
    assert ltv.limit_inr == 6_000_000 and ltv.missing == ("property_value",)
    assert not result.complete


def test_what_cannot_be_worked_out_is_named_and_the_rest_still_answers():
    result = compute(load_policy(), example(applicants=(DeclaredApplicant("applicant", "senp"),), properties=()))
    assert limit_of(result, "foir").limit_inr is None and limit_of(result, "foir").missing == ("income",)
    assert limit_of(result, "loan_to_income").missing == ("income",)
    assert limit_of(result, "ltv").missing == ("property_value",)
    assert result.binding == "requested" and result.eligible_inr == 8_500_000 and not result.complete


def test_the_product_maximum_limits_a_large_request_and_the_minimum_is_reported():
    big = compute(load_policy(), example(requested_inr=80_000_000, properties=(DeclaredProperty("plot", 900_000_000),),
                                         applicants=(DeclaredApplicant("applicant", "salaried", 9_000_000, None),)))
    assert big.binding == "product" and big.eligible_inr == 50_000_000
    small = compute(load_policy(), example(requested_inr=300_000))
    assert small.eligible_inr == 300_000 and small.below_product_minimum


def test_a_tie_is_called_by_the_order_the_limits_are_listed_in():
    result = compute(load_policy(), example(requested_inr=7_680_000))
    assert result.binding == "requested" and result.shortfall_inr == 0 and result.headroom_inr == 0


def test_the_default_tenor_is_used_when_the_form_gives_none():
    given = compute(load_policy(), example(tenor_months=60))
    default = compute(load_policy(), example(tenor_months=None))
    assert default.tenor_months == load_policy().tenor.default_months == 180
    assert given.emi_per_lakh_inr > default.emi_per_lakh_inr
    assert math.isclose(limit_of(given, "foir").limit_inr / limit_of(default, "foir").limit_inr,
                        emi_per_lakh(10.5, 180) / emi_per_lakh(10.5, 60), rel_tol=1e-3)


# --- The policy file ---


def test_every_policy_group_is_marked_provisional_in_the_file():
    raw = yaml.safe_load(policy_module.PATH.read_text(encoding="utf-8"))
    assert {k: v["status"] for k, v in raw.items()} == {k: "provisional" for k in raw}


@pytest.mark.parametrize("change, message", [
    (lambda r: r["foir"].update(bands=[{"from_income_inr": 5, "cap_pct": 50}]), "bands must start at 0"),
    (lambda r: r["ltv"]["by_property_type"].update(castle=50), "'castle' is not a property type"),
    (lambda r: r["income"].update(roles=["emperor"]), "'emperor' is not a role"),
    (lambda r: r["product"].update(min_inr=9_000_000_000), "min_inr is above"),
    (lambda r: r["roi"].update(annual_pct=0), "annual_pct"),
    (lambda r: r["roi"].pop("status"), "status"),
])
def test_a_policy_that_does_not_hold_together_stops_the_engine(change, message):
    raw = yaml.safe_load(policy_module.PATH.read_text(encoding="utf-8"))
    change(raw)
    with pytest.raises(PolicyError, match=message):
        policy_module.parse(raw)


# --- The case ---


def lap_body(applicants: list[dict], properties: list[dict], **loan) -> dict:
    return {
        "loan": lap_support.loan({"case_type": "bt_top_up", "loan_amount_inr": 8_500_000, "bt_amount_inr": 4_000_000,
                                  "topup_amount_inr": 4_500_000, "tenor_months": 180, **loan}),
        "applicants": [{"key": f"a{n}", "values": lap_support.applicant(v)} for n, v in enumerate(applicants, start=1)],
        "properties": [{"key": f"p{n}", "values": lap_support.prop(v)} for n, v in enumerate(properties, start=1)],
    }


def create(client: TestClient, headers: dict, body: dict) -> str:
    response = client.post("/api/lap/cases", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_a_case_shows_the_indicative_eligibility_from_what_its_form_declared(client: TestClient):
    headers = sign_in(client, RM)
    case_id = create(client, headers, lap_body(
        [{"name": "Meera Joshi", "profile": "senp", "monthly_income_inr": 100_000, "monthly_obligations_inr": 21_400},
         {"name": "Anil Joshi", "role": "co_applicant", "profile": "salaried", "monthly_income_inr": 103_333,
          "relationship": "spouse"}],
        [{"city": "Pune", "property_type": "residential_flat", "declared_value_inr": 12_800_000}]))
    response = client.get(f"/api/lap/cases/{case_id}/indicative-eligibility", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["case_id"] == case_id and body["binding"] == "ltv"
    assert (body["requested_inr"], body["eligible_inr"], body["shortfall_inr"]) == (8_500_000, 7_680_000, 820_000)
    assert [lim["id"] for lim in body["limits"]] == ["requested", "foir", "ltv", "loan_to_income", "product"]
    assert body["roi_pct"] == 10.5 and body["tenor_months"] == 180 and body["complete"] is True
    assert not {"approved", "declined", "decision", "recommendation"} & set(body)


def test_a_case_with_nothing_declared_is_incomplete_and_says_what_is_missing(client: TestClient):
    headers = sign_in(client, RM)
    case_id = create(client, headers, lap_body([{"name": "Meera Joshi", "profile": "senp"}], [{"city": "Pune"}]))
    body = client.get(f"/api/lap/cases/{case_id}/indicative-eligibility", headers=headers).json()
    assert body["complete"] is False and body["binding"] == "requested"
    missing = {lim["id"]: lim["missing"] for lim in body["limits"] if lim["missing"]}
    assert missing == {"foir": ["income"], "ltv": ["property_value"], "loan_to_income": ["income"]}


def test_the_indicative_eligibility_is_only_for_a_case_the_user_may_see_and_a_lap_case(client: TestClient):
    rm, analyst = sign_in(client, RM), sign_in(client, ANALYST)
    lap_id = create(client, rm, lap_body([{"name": "Meera Joshi", "profile": "senp"}], [{"city": "Pune"}]))
    assert client.get(f"/api/lap/cases/{lap_id}/indicative-eligibility", headers=analyst).status_code == 200
    assert client.get(f"/api/lap/cases/{lap_id}/indicative-eligibility").status_code == 401
    bbg = client.post("/api/cases", json=new_case(), headers=rm).json()["id"]
    assert client.get(f"/api/lap/cases/{bbg}/indicative-eligibility", headers=rm).status_code == 404
    assert client.get("/api/lap/cases/NOPE/indicative-eligibility", headers=rm).status_code == 404


def test_the_income_fields_are_on_the_form_and_hidden_for_a_non_earning_applicant(client: TestClient):
    headers = sign_in(client, RM)
    form = client.get("/api/lap/form", headers=headers).json()
    fields = {f["id"]: f for f in next(s for s in form["sections"] if s["id"] == "applicants")["fields"]}
    for name in ("monthly_income_inr", "monthly_obligations_inr"):
        assert fields[name]["kind"] == "amount" and fields[name]["required"] is None
        assert "non_earning" not in fields[name]["show_when"]["profile"]
    refused = client.post("/api/lap/cases", json=lap_body(
        [{"name": "Meera Joshi", "profile": "non_earning", "monthly_income_inr": 50_000}], [{"city": "Pune"}]),
        headers=headers)
    assert refused.status_code == 422
