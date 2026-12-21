"""Loan against property income by program (engine/lap/income.py; FRD L-20).

Each program on fictional figures: salaried pay with variable pay at its share; self-employed income averaged over
two returns, and the audited statements only where no return is read; the banking surrogate on credits and on the
average balance; rent as the lower of the agreement and the credits, at its share; agricultural income held to its
cap. A program whose documents are not all on file names what is missing; the analyst's choice is kept in the
decision log and applied; the same income is never counted twice. Every name and figure is fictional."""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from engine import cases, db
from engine.configstore import writer
from engine.lap import income
from engine.lap.income_config import PATH as PROGRAMS_PATH
from tests.conftest import ANALYST, RM, open_assessment, sign_in
from tests.lap_xv import add_doc, applicant, bank, months, new_case

_serial = itertools.count(2000)


def _pan() -> str:
    return f"KLMNO{next(_serial)}P"


def _case(client: TestClient, root: Path, *people: dict) -> str:
    return new_case(client, root, list(people) or [applicant("Meera Joshi", "salaried", pan=_pan())])


def _assess(root: Path, case_id: str) -> dict:
    conn = db.connect(root)
    try:
        return income.assess(conn, root, cases.get_case(conn, case_id)).model_dump()
    finally:
        conn.close()


def _program(found: dict, program: str, who: int = 0) -> dict:
    return next(p for p in found["applicants"][who]["programs"] if p["id"] == program)


def _line(found: dict, line: str, who: int = 0) -> dict:
    return next(x for x in found["applicants"][who]["other_income"] if x["program"]["id"] == line)


def _slip(root: Path, case_id: str, pan: str, month: str, *, gross: int, net: int, incentive: int = 0) -> None:
    earnings = [{"component": "Basic", "amount": gross - incentive - 20_000}, {"component": "HRA", "amount": 20_000}]
    if incentive:
        earnings.append({"component": "Performance incentive", "amount": incentive})
    add_doc(root, case_id, "salary_slip", {
        "employee_pan": pan, "employee_name": "Meera Joshi", "pay_month": month, "gross_salary": gross,
        "net_pay": net, "earnings": earnings,
        "deductions": [{"component": "Provident Fund", "amount": 7_200}, {"component": "Professional Tax", "amount": 200},
                       {"component": "TDS", "amount": 12_600}]}, page=2)


def _itr(root: Path, case_id: str, pan: str, year: str, *, profit: int, tax: int, depreciation: int | None = None,
         extra: list[dict] | None = None, name: str = "Ravi Hegde") -> None:
    rows = [{"particulars": "Profits and gains of business or profession", "amount": profit}]
    if depreciation is not None:
        rows.append({"particulars": "Add: Depreciation as per books", "amount": depreciation})
    rows += extra or []
    rows.append({"particulars": "Gross Total Income", "amount": profit})
    add_doc(root, case_id, "income_tax_return", {"pan": pan, "taxpayer_name": name, "assessment_year": year,
                                                 "tax_payable": tax, "income_computation": rows}, page=3)


# --- Salaried ---


def test_salaried_income_is_fixed_pay_less_statutory_deductions_plus_a_share_of_variable_pay(
        client: TestClient, published_data_root: Path):
    root, pan = published_data_root, _pan()
    case_id = _case(client, root, applicant("Meera Joshi", "salaried", pan=pan))
    for month in ("AUGUST 2026", "SEPTEMBER 2026"):
        _slip(root, case_id, pan, month, gross=120_000, net=100_000, incentive=12_000)

    program = _program(_assess(root, case_id), "salaried")

    # Fixed pay 1,08,000 less statutory 20,000 = 88,000; variable 24,000 over 12 months = 2,000, half counted.
    assert program["status"] == "computed" and program["monthly"] == 89_000
    gross = next(f for f in program["figures"] if f["label"] == "Gross pay, Aug 2026")
    assert gross["value"] == 120_000 and gross["evidence"][0]["page"] == 2 and gross["document"]
    share = next(f for f in program["factors"] if f["key"].endswith("variable_pay_share_pct"))
    assert share == {"key": "lap_income_programs.programs.salaried.variable_pay_share_pct",
                     "label": "Share of variable pay counted", "value": 50.0, "text": "50%", "provisional": True}
    assert [s["label"] for s in program["steps"]][-1] == "Eligible monthly income"


def test_a_program_without_its_documents_names_what_is_missing(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, applicant("Meera Joshi", "salaried", pan=_pan()),
                    applicant("Ravi Hegde", "senp", "co_applicant", pan=_pan()))

    found = _assess(root, case_id)

    assert _program(found, "salaried")["missing"] == ["Salary slips"]
    assert _program(found, "self_employed", 1)["missing"] == [
        "Income tax returns with computation, or audited financial statements"]
    assert _program(found, "banking", 1)["missing"] == ["Bank statements of the business account"]
    assert found["applicants"][0]["applied"] is None and found["combined_monthly"] is None
    assert "Meera Joshi: an income program with its documents on file" in found["missing"]


# --- Self-employed ---


def test_self_employed_income_averages_the_latest_two_returns(client: TestClient, published_data_root: Path):
    root, pan = published_data_root, _pan()
    case_id = _case(client, root, applicant("Ravi Hegde", "senp", pan=pan))
    _itr(root, case_id, pan, "2025-26", profit=1_200_000, tax=150_000, depreciation=100_000)
    _itr(root, case_id, pan, "2026-27", profit=1_400_000, tax=200_000, depreciation=120_000)
    _itr(root, case_id, pan, "2024-25", profit=200_000, tax=0)  # older than the two latest: not averaged

    found = _assess(root, case_id)
    program = _program(found, "self_employed")

    # (12,00,000 - 1,50,000 + 1,00,000 + 14,00,000 - 2,00,000 + 1,20,000) / 2 / 12
    assert program["status"] == "computed" and program["monthly"] == pytest.approx(102_916.67, abs=0.01)
    assert "Profits and gains of business or profession, AY 2026-27" in [f["label"] for f in program["figures"]]
    assert not any("AY 2024-25" in f["label"] for f in program["figures"])
    assert found["applicants"][0]["proposed"] == "self_employed" == found["applicants"][0]["applied"]
    assert found["combined_monthly"] == program["monthly"]


def test_one_return_where_two_are_averaged_says_which_year_is_read(client: TestClient, published_data_root: Path):
    root, pan = published_data_root, _pan()
    case_id = _case(client, root, applicant("Ravi Hegde", "senp", pan=pan))
    _itr(root, case_id, pan, "2026-27", profit=1_400_000, tax=200_000)

    program = _program(_assess(root, case_id), "self_employed")

    assert program["status"] == "incomplete"
    assert program["missing"] == ["Income tax return with computation for 2 assessment years (AY 2026-27 read)"]


def test_the_audited_statements_are_used_only_where_no_return_is_read(client: TestClient,
                                                                     published_data_root: Path):
    from tests.triangulation import audited

    root, pan = published_data_root, _pan()
    case_id = _case(client, root, applicant("Kestrel Tools Pvt Ltd", "non_individual", pan=pan))
    audited(root, case_id, "2026-03-31", pan=pan)
    add_doc(root, case_id, "income_tax_return", {"pan": pan, "assessment_year": "2026-27", "tax_payable": 10})

    program = _program(_assess(root, case_id), "self_employed")

    assert program["status"] == "computed" and program["monthly"] > 0
    labels = [f["label"] for f in program["figures"]]
    assert "Profit after tax, FY 2025-26" in labels and "Profit after tax, FY 2024-25" in labels
    assert any("audited statements are used" in n for n in program["notes"])


# --- Banking surrogate ---


def _business_statement(root: Path, case_id: str, holder: str, *, credit: int, rent: int = 0,
                        balance: int = 0) -> None:
    rows = []
    for ym in months((2025, 10), 12):
        rows.append({"date": f"{ym}-03", "description": "NEFT FROM LOTUS PRINTERS", "credit": credit,
                     "balance": balance or None})
        if rent:
            rows.append({"date": f"{ym}-07", "description": "RENT FROM TENANT", "credit": rent})
    bank(root, case_id, [{k: v for k, v in r.items() if v is not None} for r in rows], start="2025-10-01",
         end="2026-09-30", holder=holder)


def test_banking_surrogate_counts_credits_at_the_margin_without_the_rent_counted_as_rental(
        client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = _case(client, root, applicant("Ravi Hegde", "senp", pan=_pan(), other_income=["rental"]))
    _business_statement(root, case_id, "Ravi Hegde", credit=500_000, rent=30_000)

    found = _assess(root, case_id)
    program = _program(found, "banking")

    # 12 months of 5,30,000 credited, less the 30,000 of rent each month counted as rental income; 10% of 5,00,000.
    assert program["status"] == "computed" and program["monthly"] == pytest.approx(50_000)
    assert any(s["label"].startswith("Less credits counted as other income") for s in program["steps"])
    assert len([f for f in program["figures"] if f["label"].startswith("Credits after exclusions")]) == 12


def test_banking_surrogate_on_the_average_balance_is_an_instalment_capacity(client: TestClient,
                                                                            published_data_root: Path,
                                                                            tmp_path: Path):
    raw = yaml.safe_load(PROGRAMS_PATH.read_text(encoding="utf-8"))
    raw["programs"]["banking"]["variant"] = "average_balance"
    private = tmp_path / "private"
    private.mkdir()
    (private / "lap_income_programs.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    root = published_data_root
    writer.publish(data_root=root, author="test", note="average balance", private_dir=private)
    case_id = _case(client, root, applicant("Ravi Hegde", "senp", pan=_pan()))
    _business_statement(root, case_id, "Ravi Hegde", credit=500_000, balance=110_000)

    found = _assess(root, case_id)
    program = _program(found, "banking")

    assert program["measure"] == "instalment_capacity" and program["monthly"] == pytest.approx(88_000)
    assert found["applicants"][0]["proposed"] is None  # a capacity is not an income to compare


# --- Other income ---


def test_rent_is_the_lower_of_the_agreement_and_the_credits_at_the_share_counted(client: TestClient,
                                                                                published_data_root: Path):
    root, pan = published_data_root, _pan()
    case_id = _case(client, root, applicant("Meera Joshi", "salaried", pan=pan, other_income=["rental"]))
    _slip(root, case_id, pan, "SEPTEMBER 2026", gross=120_000, net=100_000)
    add_doc(root, case_id, "rent_agreement", {"landlord_name": "Meera Joshi", "tenant_name": "Sunil Patil",
                                              "monthly_rent": 40_000, "end_date": "31 March 2028"})
    bank(root, case_id, [{"date": f"{ym}-05", "description": "RENT SUNIL PATIL", "credit": 35_000}
                         for ym in months((2026, 3), 6)], start="2026-03-01", end="2026-08-31", holder="Meera Joshi")

    found = _assess(root, case_id)
    line = _line(found, "rental")

    assert line["program"]["monthly"] == pytest.approx(21_000)  # 35,000 credited (below 40,000 agreed) x 60%
    assert line["declared"] and line["included"] and line["proposed"]
    assert found["applicants"][0]["monthly"] == pytest.approx(100_000 + 21_000)


def test_an_agreement_with_too_little_term_left_is_not_counted(client: TestClient, published_data_root: Path):
    root, pan = published_data_root, _pan()
    case_id = _case(client, root, applicant("Meera Joshi", "salaried", pan=pan, other_income=["rental"]))
    add_doc(root, case_id, "rent_agreement", {"landlord_name": "Meera Joshi", "tenant_name": "Sunil Patil",
                                              "monthly_rent": 40_000,
                                              "end_date": "31 January 2027"})
    bank(root, case_id, [{"date": "2026-08-05", "description": "RENT", "credit": 40_000}], start="2026-08-01",
         end="2026-08-31", holder="Meera Joshi")

    line = _line(_assess(root, case_id), "rental")

    assert line["program"]["monthly"] == 0 and not line["included"]
    assert any("less than 12" in n for n in line["program"]["notes"])


def test_agricultural_income_is_held_to_its_share_of_the_total(client: TestClient, published_data_root: Path):
    root, pan = published_data_root, _pan()
    case_id = _case(client, root, applicant("Meera Joshi", "salaried", pan=pan, other_income=["agricultural"]))
    _slip(root, case_id, pan, "SEPTEMBER 2026", gross=60_000, net=40_000)
    add_doc(root, case_id, "land_record", {"holder_names": ["Meera Joshi"], "agricultural_income": 600_000})
    _itr(root, case_id, pan, "2026-27", profit=0, tax=0, name="Meera Joshi",
         extra=[{"particulars": "Agricultural income (exempt, Schedule EI, not included above)", "amount": 500_000}])

    found = _assess(root, case_id)
    line = _line(found, "agricultural")

    # Lower of 6,00,000 and 5,00,000, half counted, a twelfth: 20,833; at most 25% of the total, 40,000 x 25/75.
    assert line["program"]["monthly"] == pytest.approx(20_833.33, abs=0.01)
    assert line["counted"] == pytest.approx(13_333.33, abs=0.01)
    assert found["applicants"][0]["monthly"] == pytest.approx(53_333.33, abs=0.01)


def test_commission_is_the_credited_average_at_the_share_counted(client: TestClient, published_data_root: Path):
    root, pan = published_data_root, _pan()
    case_id = _case(client, root, applicant("Meera Joshi", "salaried", pan=pan, other_income=["commission"]))
    add_doc(root, case_id, "commission_certificate", {"employee_name": "Meera Joshi"})
    bank(root, case_id, [{"date": f"{ym}-12", "description": "COMMISSION ORCHID INSURANCE", "credit": 20_000}
                         for ym in months((2025, 10), 12)], start="2025-10-01", end="2026-09-30", holder="Meera Joshi")

    line = _line(_assess(root, case_id), "commission")

    assert line["program"]["monthly"] == pytest.approx(12_000)  # 20,000 a month, 60% counted
    assert any("not read for figures" in n for n in line["program"]["notes"])


# --- The analyst's choice ---


def _opened(client: TestClient, root: Path, *people: dict) -> str:
    case_id = _case(client, root, *people)
    open_assessment(root, case_id)
    return case_id


def test_a_choice_of_program_is_kept_in_the_decision_log_and_applied(client: TestClient,
                                                                     published_data_root: Path):
    root, pan = published_data_root, _pan()
    case_id = _opened(client, root, applicant("Ravi Hegde", "senp", pan=pan))
    _itr(root, case_id, pan, "2025-26", profit=1_200_000, tax=150_000)
    _itr(root, case_id, pan, "2026-27", profit=1_400_000, tax=200_000)
    _business_statement(root, case_id, "Ravi Hegde", credit=2_000_000)
    analyst = sign_in(client, ANALYST)
    before = client.get(f"/api/cases/{case_id}/checklist", headers=analyst).json()
    url = f"/api/lap/cases/{case_id}/income/a1"
    proposed = client.get(f"/api/lap/cases/{case_id}/income", headers=analyst).json()["applicants"][0]
    assert proposed["proposed"] == "banking" and not proposed["chosen"]  # 2,00,000 a month against 93,750

    body = {"target": "program", "program": "self_employed", "reason": "Returns filed on time; banking is seasonal."}
    assert client.put(url, json=body, headers=sign_in(client, RM)).status_code == 403
    response = client.put(url, json=body, headers=analyst)

    assert response.status_code == 200, response.text
    chosen = response.json()["applicants"][0]
    assert chosen["applied"] == "self_employed" and chosen["chosen"] and chosen["proposed"] == "banking"
    assert chosen["choice"]["by"] == "Ananya Krishnan" and chosen["choice"]["reason"] == body["reason"]
    assert response.json()["combined_monthly"] == pytest.approx(93_750)
    conn = db.connect(root)
    try:
        row = conn.execute("SELECT actor, detail FROM decision_log WHERE case_id = ? AND action = ?",
                           (case_id, income.PROGRAM_CHOSEN)).fetchone()
    finally:
        conn.close()
    assert row["actor"] == "ananya-krishnan" and json.loads(row["detail"])["program"] == "self_employed"
    # The checklist is derived from the form, not from the program applied: it is the same after the choice.
    assert client.get(f"/api/cases/{case_id}/checklist", headers=analyst).json()["items"] == before["items"]


def test_income_not_considered_and_a_program_not_worked_out_cannot_be_applied(client: TestClient,
                                                                              published_data_root: Path):
    root, pan = published_data_root, _pan()
    case_id = _opened(client, root, applicant("Meera Joshi", "salaried", pan=pan),
                      applicant("Ravi Hegde", "senp", "co_applicant", pan=_pan()))
    _slip(root, case_id, pan, "SEPTEMBER 2026", gross=120_000, net=100_000)
    analyst = sign_in(client, ANALYST)

    refused = client.put(f"/api/lap/cases/{case_id}/income/a2", headers=analyst,
                         json={"target": "program", "program": "self_employed", "reason": "Business income"})
    aside = client.put(f"/api/lap/cases/{case_id}/income/a2", headers=analyst,
                       json={"target": "program", "program": "not_considered", "reason": "Income not documented"})

    assert refused.status_code == 409 and "cannot be applied" in refused.json()["detail"]
    assert aside.status_code == 200
    found = aside.json()
    assert found["applicants"][1]["monthly"] == 0 and found["combined_monthly"] == pytest.approx(100_000)


def test_an_other_income_line_left_out_with_a_reason_is_not_counted(client: TestClient,
                                                                   published_data_root: Path):
    root, pan = published_data_root, _pan()
    case_id = _opened(client, root, applicant("Meera Joshi", "salaried", pan=pan, other_income=["rental"]))
    _slip(root, case_id, pan, "SEPTEMBER 2026", gross=120_000, net=100_000)
    add_doc(root, case_id, "rent_agreement", {"landlord_name": "Meera Joshi", "tenant_name": "Sunil Patil",
                                              "monthly_rent": 40_000,
                                              "end_date": "31 March 2028"})
    bank(root, case_id, [{"date": "2026-08-05", "description": "RENT SUNIL PATIL", "credit": 40_000}],
         start="2026-08-01", end="2026-08-31", holder="Meera Joshi")

    response = client.put(f"/api/lap/cases/{case_id}/income/a1", headers=sign_in(client, ANALYST),
                          json={"target": "other_income", "program": "rental", "included": False,
                                "reason": "Tenant leaving in March"})

    assert response.status_code == 200, response.text
    line = _line(response.json(), "rental")
    assert not line["included"] and line["choice"]["choice"] == "excluded" and line["counted"] is None
    assert response.json()["combined_monthly"] == pytest.approx(100_000)


# --- Never counted twice ---


def test_a_firm_adds_back_its_partners_pay_only_when_no_partner_counts_it_on_the_case(client: TestClient,
                                                                                     published_data_root: Path):
    root = published_data_root
    pay = [{"particulars": "Remuneration to partners", "amount": 600_000}]

    def firm_case(*others: dict) -> dict:
        pan = _pan()
        case_id = _case(client, root, applicant("Lotus Printers", "non_individual", pan=pan), *others)
        for year in ("2025-26", "2026-27"):
            _itr(root, case_id, pan, year, profit=1_200_000, tax=0, extra=pay, name="Lotus Printers")
        return _program(_assess(root, case_id), "self_employed")

    alone = firm_case()
    with_partner = firm_case(applicant("Ravi Hegde", "senp", "co_applicant", pan=_pan()))

    assert alone["monthly"] == pytest.approx((1_200_000 + 600_000) / 12)
    assert with_partner["monthly"] == pytest.approx(1_200_000 / 12)
    assert any("not added" in n for n in with_partner["notes"])
