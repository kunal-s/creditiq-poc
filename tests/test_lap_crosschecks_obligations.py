"""Loan against property obligation checks (XL-10 to XL-12): the bureau's live loans, the instalments paid from the
bank and the instalments declared, per applicant; and the outstanding of the loan a balance transfer takes over."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from tests.lap_xv import PAN_A, PAN_B, add_doc, applicant, emi_months, new_case, run

SCOPE = "Meera Joshi"
TIDEWATER = "NACH DR TIDEWATER FIN EMI 000123"
SEABRIGHT = "NACH DR SEABRIGHT BANK EMI 000456"


def _loan(lender: str, emi: int, **extra) -> dict:
    return {"lender": lender, "account_type": "Personal loan", "ownership": "Individual", "emi": emi,
            "current_balance": 400_000, "status": "Active", "date_opened": "2023-01-10", **extra}


def _bureau(root: Path, case_id: str, *accounts: dict, pan: str = PAN_A) -> str:
    return add_doc(root, case_id, "consumer_bureau_report", {"pan": pan, "name": SCOPE, "accounts": list(accounts)})


def _case(client: TestClient, root: Path, **values) -> str:
    return new_case(client, root, [applicant(SCOPE, "salaried", pan=PAN_A, **values)])


def test_a_live_loan_paid_by_instalment_passes_both_ways(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _bureau(root, case_id, _loan("Tidewater Finance Limited", 25_000))
    emi_months(root, case_id, TIDEWATER, 25_000)
    assert run(root, case_id)[("XL-10", SCOPE)]["outcome"] == "pass"


def test_a_bureau_loan_no_instalment_pays_and_an_instalment_the_bureau_lacks_each_fail(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _bureau(root, case_id, _loan("Tidewater Finance Limited", 25_000), _loan("Westfield Housing", 12_000))
    emi_months(root, case_id, TIDEWATER, 25_000)
    found = run(root, case_id)[("XL-10", SCOPE)]
    assert found["outcome"] == "fail" and "Westfield Housing" in found["explanation"]


def test_an_instalment_the_bureau_does_not_list_fails(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _bureau(root, case_id, _loan("Tidewater Finance Limited", 25_000))
    emi_months(root, case_id, TIDEWATER, 25_000)
    emi_months(root, case_id, SEABRIGHT, 21_900, last4="5678")
    found = run(root, case_id)[("XL-10", SCOPE)]
    assert found["outcome"] == "fail" and "Seabright" in found["explanation"].title()


def test_closed_and_revolving_accounts_are_not_loans_to_find(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    _bureau(root, case_id, _loan("Tidewater Finance Limited", 25_000),
            _loan("Old Lender", 9_000, status="Closed"), _loan("Cardco Bank", 3_000, account_type="Credit card"))
    emi_months(root, case_id, TIDEWATER, 25_000)
    assert run(root, case_id)[("XL-10", SCOPE)]["outcome"] == "pass"


def test_unread_bureau_accounts_make_the_check_incomplete(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    add_doc(root, case_id, "consumer_bureau_report", {"pan": PAN_A, "name": SCOPE, "score": 750})
    emi_months(root, case_id, TIDEWATER, 25_000)
    assert run(root, case_id)[("XL-10", SCOPE)]["outcome"] == "incomplete"


def test_the_loan_a_balance_transfer_takes_over_is_explained(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [applicant(SCOPE, "salaried", pan=PAN_A)], case_type="balance_transfer",
                       existing_lender="Tidewater Finance", existing_outstanding_inr=1_000_000)
    _bureau(root, case_id, _loan("Tidewater Finance Limited", 25_000))
    emi_months(root, case_id, SEABRIGHT, 21_900, last4="5678")
    found = run(root, case_id)[("XL-10", SCOPE)]
    assert found["outcome"] == "fail" and "Tidewater" not in found["explanation"]


def test_declared_instalments_below_what_is_evidenced_fail_naming_the_lender(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root, monthly_obligations_inr=24_300)
    _bureau(root, case_id, _loan("Tidewater Finance Limited", 24_300))
    emi_months(root, case_id, TIDEWATER, 24_300)
    emi_months(root, case_id, SEABRIGHT, 21_900, last4="5678")
    found = run(root, case_id)[("XL-11", SCOPE)]
    assert found["outcome"] == "fail" and "Seabright" in found["explanation"].title()
    assert "46,200" in found["explanation"] and found["query"] and found["severity"] == "serious"


def test_declared_instalments_that_cover_what_is_evidenced_pass(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root, monthly_obligations_inr=25_000)
    _bureau(root, case_id, _loan("Tidewater Finance Limited", 25_000))
    emi_months(root, case_id, TIDEWATER, 25_000)
    assert run(root, case_id)[("XL-11", SCOPE)]["outcome"] == "pass"


def test_a_loan_declared_under_another_applicant_reconciles_at_the_case_level(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [applicant(SCOPE, "salaried", pan=PAN_A, monthly_obligations_inr=0),
                                      applicant("Anil Joshi", "salaried", "co_applicant", pan=PAN_B,
                                                monthly_obligations_inr=25_000)])
    _bureau(root, case_id, _loan("Tidewater Finance Limited", 25_000))
    found = run(root, case_id)
    assert found[("XL-11", SCOPE)]["outcome"] == "pass"


def test_an_applicant_who_declared_nothing_has_no_declared_check(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    assert ("XL-11", SCOPE) not in run(root, case_id)


def test_outstanding_of_the_loan_taken_over_across_the_sources(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [applicant(SCOPE, "salaried", pan=PAN_A)], case_type="balance_transfer",
                       existing_lender="Tidewater Finance", existing_outstanding_inr=1_000_000)
    add_doc(root, case_id, "loan_statement", {"lender": "Tidewater Finance Limited", "outstanding": 1_020_000})
    assert run(root, case_id)[("XL-12", None)]["outcome"] == "pass"
    other = new_case(client, root, [applicant("Anil Joshi", "salaried", pan=PAN_B)], case_type="balance_transfer",
                     existing_lender="Tidewater Finance", existing_outstanding_inr=1_000_000)
    add_doc(root, other, "loan_statement", {"lender": "Tidewater Finance Limited", "outstanding": 1_400_000})
    found = run(root, other)[("XL-12", None)]
    assert found["outcome"] == "fail" and found["amount"] == 400_000


def test_outstanding_is_incomplete_while_the_statement_is_unread_and_not_applicable_for_a_fresh_case(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [applicant(SCOPE, "salaried", pan=PAN_A)], case_type="balance_transfer",
                       existing_lender="Tidewater Finance", existing_outstanding_inr=1_000_000)
    assert run(root, case_id)[("XL-12", None)]["outcome"] == "incomplete"
    fresh = new_case(client, root, [applicant("Anil Joshi", "salaried", pan=PAN_B)])
    assert run(root, fresh)[("XL-12", None)]["outcome"] == "not_applicable"


def test_a_bureau_loan_that_prints_no_instalment_is_accounted_for_by_the_bank_instalment(client, published_data_root):
    root = published_data_root
    case_id = _case(client, root)
    no_emi = _loan("Tidewater Finance Limited", 0)
    no_emi.pop("emi")
    _bureau(root, case_id, no_emi)
    assert run(root, case_id)[("XL-10", SCOPE)]["outcome"] == "incomplete"
    emi_months(root, case_id, "NACH DR-TIDEWATER FIN LTD-COMMERCIAL VE XX3307", 25_000)
    found = run(root, case_id)[("XL-10", SCOPE)]
    assert found["outcome"] == "pass", found["explanation"]
