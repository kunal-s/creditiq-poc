"""Loan against property income checks (XL-04 to XL-07, XL-09, XL-23): salary slips, Form 16, the employer, the
return's turnover and rent, each against the bank or each other, per applicant."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from tests.lap_xv import PAN_A, PAN_B, add_doc, applicant, bank, months, new_case, run

SCOPE = "Meera Joshi"
EMPLOYER = "Nimbus Systems Pvt Ltd"


def _salaried(client: TestClient, root: Path, pan: str = PAN_A) -> str:
    return new_case(client, root, [applicant(SCOPE, "salaried", pan=pan)])


def _slip(root: Path, case_id: str, month: str = "2026-07", net: int = 80_000, **extra) -> str:
    return add_doc(root, case_id, "salary_slip", {
        "employee_name": SCOPE, "pay_month": month, "net_pay": net, "gross_salary": 100_000,
        "employer_name": EMPLOYER, **extra})


def _salary_credit(root: Path, case_id: str, amount: int, date: str = "2026-07-31") -> str:
    return bank(root, case_id, [{"date": date, "description": "SALARY NIMBUS SYSTEMS", "credit": amount}],
                start="2026-07-01", end="2026-07-31", holder=SCOPE)


def test_salary_credit_within_the_tolerance_passes(client, published_data_root):
    root = published_data_root
    case_id = _salaried(client, root)
    _slip(root, case_id)
    _salary_credit(root, case_id, 79_000)
    found = run(root, case_id)[("XL-04", SCOPE)]
    assert found["outcome"] == "pass" and found["detail"]["rows"][0]["label"] == "Jul 2026"


def test_salary_credit_far_from_the_slip_fails_with_the_month_and_both_figures(client, published_data_root):
    root = published_data_root
    case_id = _salaried(client, root)
    _slip(root, case_id)
    _salary_credit(root, case_id, 60_000)
    found = run(root, case_id)[("XL-04", SCOPE)]
    assert found["outcome"] == "fail" and "Jul 2026" in found["explanation"] and "80,000" in found["explanation"]
    assert found["query"] and found["detail"]["rows"][0]["flagged"]


def test_a_month_without_a_salary_credit_fails_and_an_uncovered_month_is_incomplete(client, published_data_root):
    root = published_data_root
    case_id = _salaried(client, root)
    _slip(root, case_id)
    bank(root, case_id, [{"date": "2026-07-12", "description": "UPI CR FRIEND", "credit": 5_000}],
         start="2026-07-01", end="2026-07-31", holder=SCOPE)
    found = run(root, case_id)[("XL-04", SCOPE)]
    assert found["outcome"] == "fail" and "no salary credit" in found["explanation"]
    other = _salaried(client, root, PAN_B)
    _slip(root, other, month="2026-03")
    _salary_credit(root, other, 80_000)
    assert run(root, other)[("XL-04", SCOPE)]["outcome"] == "incomplete"


def test_salary_check_is_incomplete_without_a_statement_or_while_the_net_pay_waits_for_review(client, published_data_root):
    root = published_data_root
    case_id = _salaried(client, root)
    _slip(root, case_id)
    found = run(root, case_id)[("XL-04", SCOPE)]
    assert found["outcome"] == "incomplete" and found["missing"]
    _salary_credit(root, case_id, 79_000)
    pending = _salaried(client, root, PAN_B)
    add_doc(root, pending, "salary_slip", {"employee_name": SCOPE, "pay_month": "2026-07", "net_pay": 80_000},
            pending={"net_pay"})
    _salary_credit(root, pending, 79_000)
    assert run(root, pending)[("XL-04", SCOPE)]["outcome"] == "incomplete"


def test_form_16_gross_against_twelve_months_of_slips(client, published_data_root):
    root = published_data_root
    case_id = _salaried(client, root)
    _slip(root, case_id)
    add_doc(root, case_id, "form_16", {"employee_pan": PAN_A, "employee_name": SCOPE, "assessment_year": "2026-27",
                                      "gross_salary": 1_250_000, "employer_name": EMPLOYER})
    assert run(root, case_id)[("XL-05", SCOPE)]["outcome"] == "pass"
    other = _salaried(client, root, PAN_B)
    _slip(root, other)
    add_doc(root, other, "form_16", {"employee_pan": PAN_B, "employee_name": SCOPE, "assessment_year": "2026-27",
                                    "gross_salary": 2_400_000})
    found = run(root, other)[("XL-05", SCOPE)]
    assert found["outcome"] == "fail"


def test_form_16_check_is_incomplete_without_slips(client, published_data_root):
    root = published_data_root
    case_id = _salaried(client, root)
    add_doc(root, case_id, "form_16", {"employee_pan": PAN_A, "employee_name": SCOPE, "gross_salary": 1_200_000})
    assert run(root, case_id)[("XL-05", SCOPE)]["outcome"] == "incomplete"


def test_employer_agrees_in_variants_and_fails_for_another(client, published_data_root):
    root = published_data_root
    case_id = _salaried(client, root)
    _slip(root, case_id)
    add_doc(root, case_id, "form_16", {"employee_pan": PAN_A, "employee_name": SCOPE,
                                      "employer_name": "NIMBUS SYSTEMS PRIVATE LIMITED"})
    assert run(root, case_id)[("XL-06", SCOPE)]["outcome"] == "pass"
    add_doc(root, case_id, "salary_certificate", {"employee_name": SCOPE, "employer_name": "Orchid Textiles Ltd",
                                                  "net_monthly_salary": 80_000})
    found = run(root, case_id)[("XL-06", SCOPE)]
    assert found["outcome"] == "fail" and "Orchid Textiles" in found["explanation"]


def test_a_bureau_employment_that_is_not_an_organisation_is_not_compared(client, published_data_root):
    root = published_data_root
    case_id = _salaried(client, root)
    _slip(root, case_id)
    add_doc(root, case_id, "form_16", {"employee_pan": PAN_A, "employee_name": SCOPE, "employer_name": EMPLOYER})
    add_doc(root, case_id, "consumer_bureau_report", {"pan": PAN_A, "name": SCOPE, "employment": "Salaried"})
    assert run(root, case_id)[("XL-06", SCOPE)]["outcome"] == "pass"


def test_declared_income_against_the_return(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [applicant(SCOPE, "senp", pan=PAN_A, monthly_income_inr=100_000)])
    add_doc(root, case_id, "income_tax_return", {"pan": PAN_A, "assessment_year": "2026-27", "total_income": 600_000})
    assert run(root, case_id)[("XL-23", SCOPE)]["outcome"] == "fail"


FY25 = months((2025, 4), 12)


def _return(root: Path, case_id: str, turnover: int = 6_000_000, pan: str = PAN_A, **extra) -> str:
    return add_doc(root, case_id, "income_tax_return", {
        "pan": pan, "assessment_year": "2026-27", "total_income": 600_000,
        "income_computation": [{"particulars": "Gross receipts", "amount": turnover}], **extra})


def _credits(root: Path, case_id: str, monthly: int, count: int = 12) -> str:
    return bank(root, case_id, [{"date": f"{ym}-15", "description": "NEFT CR CUSTOMER RECEIPT", "credit": monthly}
                                for ym in FY25[:count]], start="2025-04-01", end=f"{FY25[count - 1]}-28", holder=SCOPE)


def _business(client: TestClient, root: Path, pan: str = PAN_A) -> str:
    return new_case(client, root, [applicant(SCOPE, "senp", pan=pan, monthly_income_inr=50_000)])


def test_return_turnover_against_a_full_year_of_bank_credits(client, published_data_root):
    root = published_data_root
    case_id = _business(client, root)
    _return(root, case_id)
    _credits(root, case_id, 500_000)
    assert run(root, case_id)[("XL-07", SCOPE)]["outcome"] == "pass"
    other = _business(client, root, PAN_B)
    _return(root, other, pan=PAN_B)
    _credits(root, other, 300_000)
    found = run(root, other)[("XL-07", SCOPE)]
    assert found["outcome"] == "fail" and "FY 2025-26" in found["explanation"] and found["amount"] == 2_400_000


def test_return_turnover_is_incomplete_unless_the_statements_cover_the_whole_year(client, published_data_root):
    root = published_data_root
    case_id = _business(client, root)
    _return(root, case_id)
    _credits(root, case_id, 500_000, count=7)
    found = run(root, case_id)[("XL-07", SCOPE)]
    assert found["outcome"] == "incomplete" and "7 of 12 months" in found["explanation"]


def test_rent_credited_against_the_agreement(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [applicant(SCOPE, "senp", pan=PAN_A)])
    add_doc(root, case_id, "rent_agreement", {"monthly_rent": 25_000, "tenant_name": "Orchid Textiles"})
    bank(root, case_id, [{"date": f"{ym}-05", "description": "NEFT CR RENT ORCHID", "credit": 25_000}
                         for ym in months((2026, 1), 3)], start="2026-01-01", end="2026-03-31", holder=SCOPE)
    assert run(root, case_id)[("XL-09", SCOPE)]["outcome"] == "pass"
    other = new_case(client, root, [applicant(SCOPE, "senp", pan=PAN_B)])
    add_doc(root, other, "rent_agreement", {"monthly_rent": 25_000, "tenant_name": "Orchid Textiles"})
    bank(root, other, [{"date": "2026-01-05", "description": "UPI CR FRIEND", "credit": 3_000}],
         start="2026-01-01", end="2026-03-31", holder=SCOPE)
    assert run(root, other)[("XL-09", SCOPE)]["outcome"] == "fail"


def test_rent_is_absent_without_an_agreement(client, published_data_root):
    root = published_data_root
    case_id = _business(client, root)
    assert ("XL-09", SCOPE) not in run(root, case_id)


def test_a_return_that_prints_no_turnover_line_says_which_line_is_missing(client, published_data_root):
    root = published_data_root
    case_id = _business(client, root)
    add_doc(root, case_id, "income_tax_return", {
        "pan": PAN_A, "assessment_year": "2026-27", "total_income": 600_000,
        "income_computation": [{"particulars": "1 Gross total income", "amount": 700_000}]})
    _credits(root, case_id, 500_000)
    found = run(root, case_id)[("XL-07", SCOPE)]
    assert found["outcome"] == "incomplete" and "prints no turnover line" in found["explanation"]


def test_presumptive_gross_receipts_are_the_returns_turnover(client, published_data_root):
    """A professional's return states gross receipts u/s 44ADA outside its computation table; with the whole year
    of statements they are held against the bank's credits, with a part of it the check names the months."""
    root = published_data_root
    case_id = _business(client, root)
    add_doc(root, case_id, "income_tax_return", {
        "pan": PAN_A, "assessment_year": "2026-27", "total_income": 3_600_000, "presumptive_receipts": 6_000_000})
    _credits(root, case_id, 500_000)
    assert run(root, case_id)[("XL-07", SCOPE)]["outcome"] == "pass"
    other = _business(client, root, PAN_B)
    add_doc(root, other, "income_tax_return", {
        "pan": PAN_B, "assessment_year": "2026-27", "total_income": 3_600_000, "presumptive_receipts": 6_000_000})
    _credits(root, other, 500_000, count=4)
    found = run(root, other)[("XL-07", SCOPE)]
    assert found["outcome"] == "incomplete" and "4 of 12 months" in found["explanation"]
    assert "no turnover line" not in found["explanation"]
