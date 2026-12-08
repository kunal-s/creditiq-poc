"""Approving authority of a loan against property case (FRD L-25.3; F-21): matched by its product, banded by the loan
amount, raised by the categories of its own deviations. Provisional until the bank gives its matrix."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from engine import approval, cases, db
from engine.configstore import schema, writer
from tests.conftest import ANALYST, sign_in
from tests.test_lap_norms import _case

LAKH, CR = 100_000, 10_000_000


@pytest.fixture(scope="module")
def sections():
    return writer.load_authored_sections()


def _lap(sections, amount, deviations=(), unevaluated=()):
    lap = sections["policy"].lap
    grouped: dict[str, list[tuple[str, str]]] = {}
    for norm_id, category in deviations:
        grouped.setdefault(category, []).append((norm_id, norm_id))
    return approval.lookup(sections["approval_matrix"], [c.key for c in lap.deviation_categories],
                           {c.key: c.label for c in lap.deviation_categories}, [], amount, grouped,
                           [(n, n, c) for n, c in unevaluated], case_product="lap")


@pytest.mark.parametrize("amount,key", [(50 * LAKH, "credit_officer"), (50 * LAKH + 1, "regional_credit_head"),
                                        (1 * CR, "regional_credit_head"), (2 * CR + 50 * LAKH, "zonal_credit_committee"),
                                        (5 * CR, "head_office_credit_committee"),
                                        (5 * CR + 1, "management_credit_committee")])
def test_the_amount_band_of_the_loan_against_property_product(sections, amount, key):
    result = _lap(sections, amount)
    assert result.outcome == "determined" and result.required.key == key
    assert result.products == ["lap"] and result.product_labels == ["Loan against property"]
    assert result.steps[0].rule.startswith("bands.lap[") and result.provisional


@pytest.mark.parametrize("category,amount,key", [
    ("eligibility", 30 * LAKH, "regional_credit_head"),   # one level above, and at least Regional
    ("income", 30 * LAKH, "regional_credit_head"),
    ("property", 30 * LAKH, "zonal_credit_committee"),     # at least Zonal
    ("legal", 30 * LAKH, "zonal_credit_committee"),
    ("documentation", 80 * LAKH, "zonal_credit_committee"),
    ("property", 8 * CR, "management_credit_committee"),   # capped at the highest
])
def test_a_deviation_raises_the_authority_by_its_category(sections, category, amount, key):
    result = _lap(sections, amount, [("LN-X", category)])
    assert result.required.key == key
    governing = next(s for s in result.steps if s.governs)
    assert governing.rule in (f"deviations.{category}", result.steps[0].rule)


def test_norms_not_assessed_make_the_authority_a_lower_bound(sections):
    result = _lap(sections, 30 * LAKH, unevaluated=[("LN-13", "legal")])
    assert result.lower_bound and result.required.key == "credit_officer"
    assert result.could_rise_to.key == "zonal_credit_committee"


def test_business_banking_lookups_are_unchanged_by_the_loan_against_property_product(sections):
    matrix, policy = sections["approval_matrix"], sections["policy"]
    order, labels = [c.key for c in policy.deviation_categories], {c.key: c.label for c in policy.deviation_categories}
    got = approval.lookup(matrix, order, labels, ["cash_credit", "term_loan"], 65_000_000,
                          {"financial": [("FR-05", "FR-05")]})
    assert got.required.key == "head_office_credit_committee" and got.products == ["working_capital", "term"]
    # A loan against property category is no business banking category, and a business banking case has no LAP rule.
    other = approval.lookup(matrix, order, labels, ["cash_credit"], 1 * CR, {"income": [("X", "X")]})
    assert [s.kind for s in other.steps] == ["amount"]


def test_a_loan_against_property_case_has_its_authority_from_the_lap_band(client: TestClient,
                                                                         published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, loan_amount_inr=5_500_000)
    conn = db.connect(root)
    try:
        result = approval.required(conn, root, cases.get_case(conn, case_id))
    finally:
        conn.close()
    assert result.outcome == "determined" and result.products == ["lap"]
    amount = next(s for s in result.steps if s.kind == "amount")
    assert amount.rule == "bands.lap[1]" and amount.authority.key == "regional_credit_head"
    assert result.lower_bound  # norms with nothing on file could not be assessed
    endpoint = client.get(f"/api/cases/{case_id}/approving-authority", headers=sign_in(client, ANALYST))
    assert endpoint.status_code == 200 and endpoint.json()["required"]["key"] == result.required.key


# --- The publish checks ---


def test_the_authored_loan_against_property_configuration_is_consistent(sections):
    assert schema.cross_check(sections) == []


def test_a_matrix_without_a_rule_for_a_lap_category_is_refused(sections):
    matrix = sections["approval_matrix"]
    fewer = matrix.model_copy(update={"deviations": [d for d in matrix.deviations
                                                     if not (d.case_product == "lap" and d.category == "legal")]})
    problems = schema.cross_check({**sections, "approval_matrix": fewer})
    assert any("category 'legal' has no rule for lap" in p for p in problems)


def test_a_lap_norm_with_an_unknown_input_or_category_is_refused(sections):
    policy = sections["policy"]
    bad = policy.lap.norms[0].model_copy(update={"category": "nonsense", "id": "LN-99"})
    test = bad.tests[0].model_copy(update={"input": "nonsense"})
    bad = bad.model_copy(update={"tests": [test]})
    lap = policy.lap.model_copy(update={"norms": [*policy.lap.norms, bad]})
    problems = schema.cross_check({**sections, "policy": policy.model_copy(update={"lap": lap})})
    assert any("LN-99: unknown deviation category" in p for p in problems)
    assert any("LN-99: unknown input" in p for p in problems)


def test_a_threshold_is_given_one_way(sections):
    lap = sections["policy"].lap
    norm = lap.norms[0].model_copy(update={"id": "LN-98"})
    test = next(n for n in lap.norms if n.id == "LN-03").tests[0].model_copy(update={"by_profile": {"salaried": 1}})
    problems = schema.lap_problems(lap.model_copy(update={"norms": [norm.model_copy(update={"tests": [test]})]}),
                                   profiles={"salaried"}, roles={"applicant"}, case_types=set(), property_types=set(),
                                   end_uses=set())
    assert any("exactly one of threshold, by_profile, threshold_from" in p for p in problems)
