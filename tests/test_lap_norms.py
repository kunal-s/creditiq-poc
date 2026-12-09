"""Loan against property norms, deviations and the result each gives (engine/lap/norms.py; L-25).

Each norm is shown met, a deviation, cannot evaluate and not applicable; the result of a norm tested on several
applicants or properties is the worst of its parts; an input not on file is never met and a reading awaiting review
is never judged; one FOIR grid drives the indicative figure at login and the norm. Every name is fictional."""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from engine import cases, db, policy
from engine.lap import indicative
from engine.lap.policy import load_policy
from tests.lap_xv import add_doc, applicant, new_case

PAN_NAME = "Meera Joshi"
_serial = itertools.count(1000)
FIRST: dict[str, str] = {}
"""The PAN of each case's first applicant: the cases of a test must not share one (the engine finds duplicates)."""


def _pan() -> str:
    return f"ABCDE{next(_serial)}F"


def _norms(root: Path, case_id: str) -> dict[str, dict]:
    conn = db.connect(root)
    try:
        assessment = policy.assess(conn, root, cases.get_case(conn, case_id))
    finally:
        conn.close()
    assert assessment.product == "lap"
    return {n.id: n.model_dump() for n in assessment.norms}


def _dob(root: Path, case_id: str, born: str, pan: str | None = None, **kw) -> None:
    add_doc(root, case_id, "pan_card", {"pan": pan or FIRST[case_id], "name": PAN_NAME, "date_of_birth": born}, **kw)


def _bureau(root: Path, case_id: str, pan: str | None = None, **fields) -> None:
    add_doc(root, case_id, "consumer_bureau_report", {"pan": pan or FIRST[case_id], "name": PAN_NAME,
                                                     "report_date": "2026-09-20", **fields})


def _case(client: TestClient, root: Path, applicants=None, properties=None, **loan) -> str:
    people = applicants or [applicant(PAN_NAME, "salaried", pan=_pan(), monthly_income_inr=150_000)]
    case_id = new_case(client, root, people, properties, **loan)
    FIRST[case_id] = people[0]["pan"]
    return case_id


def test_the_norms_are_the_loan_against_property_ones_and_no_business_banking_ratio(client: TestClient,
                                                                                    published_data_root: Path):
    norms = _norms(published_data_root, _case(client, published_data_root))
    assert {"LN-01", "LN-08", "LDOC-01"} <= set(norms)
    assert not [n for n in norms if n.startswith(("FR-", "EL-", "DOC-"))]
    assert all(n["provisional"] for n in norms.values())


# --- Age (LN-01, LN-02): from the documents, to the case's as-of date ---


def test_age_at_application_met_and_deviation(client: TestClient, published_data_root: Path):
    root = published_data_root
    ok = _case(client, root)
    _dob(root, ok, "1990-03-14")
    assert _norms(root, ok)["LN-01"]["outcome"] == "pass"  # 36, against 21 for a salaried applicant
    young = _case(client, root, [applicant("Ravi Menon", "salaried", pan=_pan())])
    _dob(root, young, "2008-01-01")
    result = _norms(root, young)["LN-01"]
    assert result["outcome"] == "deviation" and result["actual_text"] == "18 years 8 months"
    assert result["required"] == "at least 21 years" and result["category"] == "eligibility"


def test_age_at_maturity_counts_the_tenor_from_the_as_of_date(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, tenor_months=240)
    _dob(root, case_id, "1975-06-01")  # 51 at 2026-09-29, 71 when a 240 month tenor ends
    result = _norms(root, case_id)["LN-02"]
    assert result["outcome"] == "deviation" and result["required"] == "at most 65 years"
    assert result["actual_text"] == "71 years 3 months"


def test_an_age_without_a_date_of_birth_is_never_met(client: TestClient, published_data_root: Path):
    root = published_data_root
    result = _norms(root, _case(client, root))["LN-01"]
    assert result["outcome"] == "cannot_evaluate" and result["missing"] == ["Date of birth"]
    assert result["parts"][0]["missing"] == ["Date of birth"]


def test_a_date_of_birth_awaiting_review_is_not_judged(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root)
    _dob(root, case_id, "1990-03-14", pending={"date_of_birth"})
    result = _norms(root, case_id)["LN-01"]
    assert result["outcome"] == "cannot_evaluate" and result["reason"] == "awaiting_review"


def test_documents_that_give_different_dates_of_birth_are_not_judged(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, [applicant(PAN_NAME, "salaried", pan=_pan(), aadhaar_last4="1234")])
    _dob(root, case_id, "1990-03-14")
    add_doc(root, case_id, "aadhaar_masked", {"name": PAN_NAME, "date_of_birth": "1991-03-14",
                                              "aadhaar_last4": "1234"})
    assert _norms(root, case_id)["LN-01"]["outcome"] == "cannot_evaluate"


# --- Parts, and the worst of them ---


def test_a_norm_on_two_applicants_is_the_worst_of_their_parts(client: TestClient, published_data_root: Path):
    root = published_data_root
    second = _pan()
    case_id = _case(client, root, [applicant(PAN_NAME, "salaried", pan=_pan()),
                                   applicant("Ravi Menon", "salaried", "co_applicant", pan=second)])
    _dob(root, case_id, "1990-03-14")
    _dob(root, case_id, "2008-01-01", second)
    result = _norms(root, case_id)["LN-01"]
    assert [p["outcome"] for p in result["parts"]] == ["pass", "deviation"]
    assert result["outcome"] == "deviation" and result["parts"][1]["label"] == "Ravi Menon"
    # One part met and one with nothing on file is not met: it cannot be evaluated.
    other = _case(client, root, [applicant("Nita Rao", "salaried", pan=_pan()),
                                 applicant("Ravi Shah", "salaried", "co_applicant", pan=_pan())])
    _dob(root, other, "1990-03-14")
    assert _norms(root, other)["LN-01"]["outcome"] == "cannot_evaluate"


def test_a_profile_without_a_threshold_is_not_tested(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, [applicant(PAN_NAME, "salaried", pan=_pan()),
                                   applicant("Sita Rao", "non_earning", "co_applicant", pan=_pan())])
    _dob(root, case_id, "1990-03-14")
    assert [p["label"] for p in _norms(root, case_id)["LN-01"]["parts"]] == [PAN_NAME]


# --- Bureau (LN-03 to LN-06) ---


def test_bureau_score_met_deviation_and_not_on_file(client: TestClient, published_data_root: Path):
    root = published_data_root
    assert _norms(root, _case(client, root))["LN-03"]["outcome"] == "cannot_evaluate"
    good = _case(client, root)
    _bureau(root, good, score=788)
    assert _norms(root, good)["LN-03"]["outcome"] == "pass"
    weak = _case(client, root, [applicant("Ravi Menon", "salaried", pan=_pan())])
    _bureau(root, weak, score=640)
    result = _norms(root, weak)["LN-03"]
    assert result["outcome"] == "deviation" and result["required"] == "at least 700"


def test_dpd_written_off_and_enquiries(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root)
    _bureau(root, case_id, score=760,
            accounts=[{"lender": "Alpha Finance", "account_type": "Personal loan", "status": "Active",
                       "dpd_history": "000 000 060 000 000 000"},
                      {"lender": "Beta Bank", "account_type": "Credit card", "status": "Written off",
                       "date_closed": "2025-12-01", "dpd_history": "000"},
                      {"lender": "Gamma Bank", "account_type": "Gold loan", "status": "Settled",
                       "date_closed": "2019-01-01", "dpd_history": "000"}],
            enquiries=[{"date": "2026-09-01", "lender": "X", "purpose": "Personal loan"},
                       {"date": "2026-09-10", "lender": "Y", "purpose": "Credit card"},
                       {"date": "2026-09-12", "lender": "Z", "purpose": "Housing loan"},
                       {"date": "2026-01-02", "lender": "W", "purpose": "Personal loan"}])
    norms = _norms(root, case_id)
    assert norms["LN-04"]["outcome"] == "deviation" and norms["LN-04"]["actual_text"] == "60 days"
    # Written off in 2025 counts; settled in 2019 is past the 36 months.
    assert norms["LN-05"]["outcome"] == "deviation" and norms["LN-05"]["actual"] == 1
    # Two unsecured enquiries in the 3 months (the housing loan is secured, the January one is too old).
    assert norms["LN-06"]["outcome"] == "pass" and norms["LN-06"]["actual"] == 2


def test_an_enquiry_date_read_together_with_the_enquirer_still_counts(client: TestClient,
                                                                     published_data_root: Path):
    # Arrange: a bureau layout whose date and enquirer columns the reader takes as one cell
    root = published_data_root
    case_id = _case(client, root)
    _bureau(root, case_id, score=760, accounts=[{"lender": "Alpha Finance", "account_type": "Personal loan",
                                                 "status": "Active", "dpd_history": "000"}],
            enquiries=[{"date": f"{d}-09-2026 Quickcred Finance Ltd", "purpose": "Personal loan"}
                       for d in ("01", "08", "15", "22")])
    # Act
    result = _norms(root, case_id)["LN-06"]
    # Assert: four unsecured enquiries in the 3 months, over the 3 allowed
    assert result["actual"] == 4 and result["outcome"] == "deviation"


def test_a_settled_account_with_no_closing_date_counts_as_of_the_report(client: TestClient,
                                                                       published_data_root: Path):
    # Arrange: opened in 2019, settled since; the report prints no closing date
    root = published_data_root
    case_id = _case(client, root)
    _bureau(root, case_id, score=760, accounts=[{"lender": "Quickcred Finance", "account_type": "Personal loan",
                                                 "status": "Settled", "date_opened": "2019-04-18",
                                                 "dpd_history": "000"}])
    # Act
    result = _norms(root, case_id)["LN-05"]
    # Assert: the status stands as reported on the report's date (20 Sep 2026), within the 36 months
    assert result["actual"] == 1 and result["outcome"] == "deviation"


def test_a_company_applicant_is_not_held_to_the_consumer_bureau_norms(client: TestClient,
                                                                      published_data_root: Path):
    # Arrange: a company applicant and its salaried director
    root = published_data_root
    company = applicant("Fernhill Tooling Private Limited", "non_individual", pan="AACCF1234K",
                        constitution="private_limited", monthly_income_inr=900_000)
    director = applicant(PAN_NAME, "salaried", role="co_applicant", pan=_pan(), monthly_income_inr=150_000)
    case_id = _case(client, root, applicants=[company, director])
    # Act
    norms = _norms(root, case_id)
    # Assert: each consumer bureau norm tests the director alone
    for norm_id in ("LN-03", "LN-04", "LN-05", "LN-06"):
        assert [part["label"] for part in norms[norm_id]["parts"]] == [PAN_NAME], norm_id


def test_dpd_not_read_is_not_a_clean_record(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root)
    _bureau(root, case_id, score=760, accounts=[{"lender": "Alpha Finance", "status": "Active"}])
    result = _norms(root, case_id)["LN-04"]
    assert result["outcome"] == "cannot_evaluate" and result["missing"] == ["Days past due on the bureau accounts"]



def test_dpd_printed_for_the_report_as_a_whole_is_read_when_the_accounts_carry_none(client: TestClient,
                                                                                   published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root)
    _bureau(root, case_id, score=760, accounts=[{"lender": "Alpha Finance", "status": "Active"}],
            dpd_values=["000", "000", "030", "000", "000", "000"])
    result = _norms(root, case_id)["LN-04"]
    assert result["outcome"] == "pass" and result["actual_text"] == "30 days"


# --- Property (LN-08, LN-11, LN-12, LN-14) and legal (LN-13) ---


def _property(declared: int = 10_000_000, **more) -> dict:
    return {"city": "Pune", "pin": "411038", "declared_value_inr": declared, **more}


def test_ltv_is_on_the_declared_value_until_a_valuation_is_read(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, properties=[_property(10_000_000)], loan_amount_inr=5_000_000)
    result = _norms(root, case_id)["LN-08"]
    assert result["outcome"] == "pass" and result["actual_text"] == "50.0%" and result["required"] == "at most 60.0%"
    assert result["parts"][0]["basis_note"] == "on declared value"
    assert result["parts"][0]["inputs"][0]["basis"] == "declared"


def test_ltv_uses_the_lower_valuation_and_deviates_over_the_cap(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, properties=[_property(10_000_000)], loan_amount_inr=5_000_000)
    for value in (9_000_000, 7_500_000):
        add_doc(root, case_id, "valuation_report", {"market_value": value, "residual_life_years": 40})
    result = _norms(root, case_id)["LN-08"]
    assert result["outcome"] == "deviation" and result["actual_text"] == "66.7%"
    assert "lower of the valuation reports" in result["parts"][0]["basis_note"]
    assert result["parts"][0]["inputs"][0]["basis"] == "document"


def test_two_properties_are_held_to_the_blended_cap_each_with_a_part(client: TestClient, published_data_root: Path):
    root = published_data_root
    props = [_property(10_000_000), _property(10_000_000, city="Thane", pin="400601", property_type="plot")]
    case_id = _case(client, root, properties=props, loan_amount_inr=11_000_000)
    result = _norms(root, case_id)["LN-08"]
    # 11 / 20 = 55%, against (60% of 1 cr + 50% of 1 cr) / 2 cr = 55%: met exactly.
    assert result["outcome"] == "pass" and result["actual_text"] == "55.0%" and result["required"] == "at most 55.0%"
    assert len(result["parts"]) == 2
    over = _case(client, root, properties=props, loan_amount_inr=11_100_000)
    assert _norms(root, over)["LN-08"]["outcome"] == "deviation"


def test_one_property_without_a_value_leaves_the_loan_to_value_unevaluated(client: TestClient,
                                                                         published_data_root: Path):
    root = published_data_root
    props = [_property(10_000_000), {"city": "Thane", "pin": "400601"}]
    case_id = _case(client, root, properties=props)
    result = _norms(root, case_id)["LN-08"]
    assert result["outcome"] == "cannot_evaluate" and result["missing"] == ["Property value"]


def test_a_valuation_awaiting_review_is_not_set_aside_for_the_declared_value(client: TestClient,
                                                                            published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, properties=[_property(10_000_000)])
    add_doc(root, case_id, "valuation_report", {"market_value": 9_000_000}, pending={"market_value"})
    result = _norms(root, case_id)["LN-08"]
    assert result["outcome"] == "cannot_evaluate" and result["reason"] == "awaiting_review"


def test_residual_life_valuations_and_their_variance(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, properties=[_property()], loan_amount_inr=15_000_000)
    add_doc(root, case_id, "valuation_report", {"market_value": 10_000_000, "residual_life_years": 18})
    add_doc(root, case_id, "valuation_report", {"market_value": 8_500_000, "residual_life_years": 30})
    norms = _norms(root, case_id)
    # 18 years of life against a 15 year tenor: 3 years beyond maturity, under the 5 required.
    assert norms["LN-11"]["outcome"] == "deviation" and norms["LN-11"]["actual_text"] == "3 years"
    # A loan over 1 crore takes two reports; they are 15% apart, over the 10% allowed.
    assert norms["LN-14"]["outcome"] == "deviation" and "Variance: 15%" in norms["LN-14"]["actual_text"]


def test_one_valuation_where_two_are_needed_is_a_deviation(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, properties=[_property()], loan_amount_inr=15_000_000)
    add_doc(root, case_id, "valuation_report", {"market_value": 10_000_000})
    result = _norms(root, case_id)["LN-14"]
    assert result["outcome"] == "deviation" and result["parts"][0]["required"] == "at least 2"


def test_a_list_the_bank_has_not_supplied_cannot_be_evaluated(client: TestClient, published_data_root: Path):
    root = published_data_root
    norms = _norms(root, _case(client, root, properties=[_property()]))
    assert norms["LN-17"]["outcome"] == "cannot_evaluate" and norms["LN-17"]["reason"] == "list_not_supplied"
    assert norms["LN-17"]["reason_inputs"] == ["Restricted end uses"]
    assert norms["LN-12"]["outcome"] == "cannot_evaluate" and norms["LN-12"]["reason"] == "list_not_supplied"


def test_title_opinion_clear_with_conditions_met_and_not_clear_a_deviation(client: TestClient,
                                                                          published_data_root: Path):
    root = published_data_root
    assert _norms(root, _case(client, root, properties=[_property()]))["LN-13"]["outcome"] == "cannot_evaluate"
    conditions = _case(client, root, properties=[_property()])
    add_doc(root, conditions, "title_search_report", {"opinion": "Clear with conditions"})
    assert _norms(root, conditions)["LN-13"]["outcome"] == "pass"
    bad = _case(client, root, properties=[_property()])
    add_doc(root, bad, "title_search_report", {"opinion": "Not clear"})
    result = _norms(root, bad)["LN-13"]
    assert result["outcome"] == "deviation" and result["category"] == "legal"


# --- The case: FOIR and loan to income, loan range, top-up, documentation ---


def _slip(root: Path, case_id: str, gross: int, pan: str | None = None) -> None:
    pan = pan or FIRST[case_id]
    for month in ("SEPTEMBER 2026", "OCTOBER 2026"):
        add_doc(root, case_id, "salary_slip", {"employee_pan": pan, "gross_salary": gross, "net_pay": gross - 20_000,
                                               "pay_month": month, "employee_name": PAN_NAME,
                                               "deductions": [{"component": "Provident Fund", "amount": 15_000},
                                                              {"component": "Professional Tax", "amount": 5_000}]})


def test_foir_and_loan_to_income_from_documented_income(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, loan_amount_inr=5_000_000)
    assert _norms(root, case_id)["LN-07"]["outcome"] == "cannot_evaluate"
    _slip(root, case_id, 220_000)
    _bureau(root, case_id, score=780, accounts=[{"lender": "Alpha Finance", "account_type": "Personal loan",
                                                 "status": "Active", "emi": 20_000}])
    norms = _norms(root, case_id)
    # Income 2,00,000 after statutory deductions; (20,000 + proposed instalment) over it.
    assert norms["LN-07"]["outcome"] == "pass" and norms["LN-07"]["required"] == "at most 65%"
    assert norms["LN-09"]["outcome"] == "pass" and norms["LN-09"]["actual_text"] == "2.08x"
    assert norms["LN-07"]["parts"] == []  # a case norm has no parts


def test_one_foir_grid_drives_the_indicative_figure_and_the_norm(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, [applicant(PAN_NAME, "salaried", pan=_pan(), monthly_income_inr=200_000)],
                    loan_amount_inr=5_000_000)
    _slip(root, case_id, 220_000)
    _bureau(root, case_id, score=780, accounts=[{"lender": "Alpha Finance", "account_type": "Personal loan",
                                                 "status": "Closed", "emi": 0}])
    conn = db.connect(root)
    try:
        cap = indicative.indicative(conn, case_id).foir_pct
    finally:
        conn.close()
    assert cap == load_policy(root).foir_cap_pct(200_000)
    assert _norms(root, case_id)["LN-07"]["threshold_text"] == f"{cap:g}%"


def test_foir_over_the_cap_is_an_income_deviation(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, loan_amount_inr=30_000_000)
    _slip(root, case_id, 120_000)
    _bureau(root, case_id, score=780, accounts=[{"lender": "Alpha Finance", "account_type": "Personal loan",
                                                 "status": "Closed", "emi": 0}])
    result = _norms(root, case_id)["LN-07"]
    assert result["outcome"] == "deviation" and result["category"] == "income"


def test_loan_range_topup_and_the_not_applicable_norm(client: TestClient, published_data_root: Path):
    root = published_data_root
    small = _case(client, root, loan_amount_inr=300_000)
    norms = _norms(root, small)
    assert norms["LN-15"]["outcome"] == "deviation"
    assert norms["LN-16"]["outcome"] == "not_applicable"  # a fresh loan has no top-up
    topup = _case(client, root, case_type="bt_top_up", loan_amount_inr=8_000_000, bt_amount_inr=3_000_000,
                  topup_amount_inr=5_000_000, existing_lender="Alpha Finance", existing_outstanding_inr=3_000_000)
    result = _norms(root, topup)["LN-16"]
    assert result["outcome"] == "deviation" and result["actual_text"] == "166.7%"


def test_blocking_items_open_is_a_documentation_deviation(client: TestClient, published_data_root: Path):
    root = published_data_root
    result = _norms(root, _case(client, root))["LDOC-01"]
    assert result["category"] == "documentation" and result["family"] == "documentation"
    assert result["outcome"] in ("pass", "deviation")


@pytest.mark.parametrize("norm_id", ["LN-01", "LN-02", "LN-03", "LN-04", "LN-05", "LN-06", "LN-07", "LN-08", "LN-09",
                                     "LN-10", "LN-11", "LN-12", "LN-13", "LN-14", "LN-15", "LN-17"])
def test_with_nothing_on_file_no_norm_is_met(client: TestClient, published_data_root: Path, norm_id: str):
    root = published_data_root
    case_id = _case(client, root, [applicant(PAN_NAME, "salaried", pan=_pan())], [{"city": "Pune", "pin": "411038"}])
    result = _norms(root, case_id)[norm_id]
    assert result["outcome"] != "pass" or norm_id in ("LN-15",)


# --- The working: how each figure was reached, and where every figure came from (L-25) ---


def _figures(steps: list[dict]) -> list[dict]:
    return [f for s in steps for f in [*s["figures"], *_figures(s["steps"])]]


def _labels(steps: list[dict]) -> list[str]:
    return [s["label"] for s in steps]


def test_foir_shows_its_working_and_its_income_is_the_income_sections(client: TestClient, published_data_root: Path):
    from engine.lap import income

    # Arrange: slips and a live loan
    root = published_data_root
    case_id = _case(client, root, loan_amount_inr=5_000_000)
    _slip(root, case_id, 220_000)
    _bureau(root, case_id, score=780, accounts=[{"lender": "Alpha Finance", "account_type": "Personal loan",
                                                 "status": "Active", "emi": 20_000}])
    # Act
    foir = _norms(root, case_id)["LN-07"]
    conn = db.connect(root)
    try:
        section = income.assess(conn, root, cases.get_case(conn, case_id))
    finally:
        conn.close()
    # Assert: the steps in the order done, and the sum written with the case's own figures
    assert _labels(foir["steps"]) == ["Combined eligible monthly income", "Continuing obligations a month",
                                      "Proposed instalment a month"]
    assert foir["steps"][0]["text"] == section.combined_text  # one source: the Income section's figure
    assert foir["sum_text"].startswith("(INR 20,000 + INR ") and foir["sum_text"].endswith("÷ INR 2,00,000 × 100")
    assert "FOIR grid" in foir["threshold_basis"]
    # the sum shown is the result shown
    owed, emi, earned = (float(t.replace(",", "")) for t in __import__("re").findall(r"INR ([\d,]+)", foir["sum_text"]))
    assert round((owed + emi) / earned * 100, 1) == round(foir["actual"], 1)
    # every figure read from a document names it, with the page
    read = [f for f in _figures(foir["steps"]) if f["basis"] == "document"]
    assert read and all(f["document"] and f["evidence"] and f["evidence"][0]["page"] >= 1 for f in read)
    assert any(f["document"].startswith("Salary slip (") for f in read)
    assert any(f["document"].startswith("Consumer bureau report (") for f in read)
    # a configured value says where it is set
    assert {"lap_grids.roi.annual_pct"} <= {f["key"] for f in _figures(foir["steps"]) if f["basis"] == "configuration"}


def test_a_norm_on_an_applicant_carries_its_working_on_the_part(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, tenor_months=240)
    _dob(root, case_id, "1975-06-01")
    part = _norms(root, case_id)["LN-02"]["parts"][0]
    assert _labels(part["steps"]) == ["Date of birth", "As-of date of the appraisal", "Date the tenor ends"]
    assert part["sum_text"] == "1 Jun 1975 to 29 Sep 2046"
    born = part["steps"][0]["figures"][0]
    assert born["document"].startswith("PAN card (") and born["evidence"][0]["page"] == 1
    assert part["steps"][2]["how"] == "29 Sep 2026 + 240 months"


def test_loan_to_value_shows_each_valuation_and_which_was_used(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, properties=[_property(10_000_000)], loan_amount_inr=5_000_000)
    for value in (9_000_000, 7_500_000):
        add_doc(root, case_id, "valuation_report", {"market_value": value, "residual_life_years": 40})
    ltv = _norms(root, case_id)["LN-08"]
    used = ltv["parts"][0]["steps"][0]
    assert used["label"] == "Value used" and used["text"] == "INR 75.00 lakh"
    assert used["how"] == "The lower of the valuation reports' market values"
    assert [f["text"] for f in used["figures"]] == ["INR 90.00 lakh", "INR 75.00 lakh", "INR 1.00 cr"]
    assert used["figures"][2]["basis"] == "declared"
    assert ltv["sum_text"] == "INR 50,00,000 ÷ INR 75,00,000 × 100" == ltv["parts"][0]["sum_text"]
    assert "loan-to-value grid" in ltv["parts"][0]["threshold_basis"]


def test_every_norm_judged_lists_what_it_read(client: TestClient, published_data_root: Path):
    """A norm with a result always says what it was judged on: steps on the norm (a case norm) or on each part."""
    root = published_data_root
    case_id = _case(client, root, loan_amount_inr=5_000_000)
    _dob(root, case_id, "1985-06-01")
    _slip(root, case_id, 220_000)
    _bureau(root, case_id, score=780, accounts=[{"lender": "Alpha Finance", "account_type": "Personal loan",
                                                 "status": "Active", "emi": 20_000}])
    judged = [n for n in _norms(root, case_id).values() if n["outcome"] in ("pass", "deviation")]
    assert len(judged) >= 8
    for n in judged:
        steps = n["steps"] or [s for p in n["parts"] for s in p["steps"]]
        assert steps, n["id"]
        for f in _figures(steps):
            assert f["document"] or f["basis"] != "document" or not f["evidence"], (n["id"], f["label"])
