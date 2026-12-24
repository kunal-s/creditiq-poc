"""Part B scenarios (review doc §5.2, "Scenarios"), each named by its number, on cases built from known
field values (tests/triangulation.py). Every name is fictional."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from engine import db, pipeline, reads
from engine.configstore.schema import TxnClassificationSection
from engine.txn_intel import Context, Txn, classify
from tests.conftest import ANALYST, make_case, sign_in
from tests.triangulation import add_doc, audited, bank, gstr, months

ROOT = Path(__file__).resolve().parent.parent
TXN = TxnClassificationSection.model_validate(yaml.safe_load((ROOT / "config" / "txn_classification.yaml").read_text()))
FY26 = months((2025, 4), 12)
MONTH_NAMES = ["April", "May", "June", "July", "August", "September", "October", "November", "December",
               "January", "February", "March"]


def _refresh(root: Path, case_id: str) -> None:
    conn = db.connect(root)
    try:
        pipeline.refresh_case(conn, root, case_id)
    finally:
        conn.close()


def _findings(root: Path, case_id: str, rule_id: str):
    conn = db.connect(root)
    try:
        return [f for f in reads.findings(conn, case_id) if f.rule_id == rule_id]
    finally:
        conn.close()


def _facts(client: TestClient, headers: dict, case_id: str) -> dict:
    response = client.get(f"/api/cases/{case_id}/facts", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _label(narrations: list[tuple[str, float, float]]) -> dict[str, str]:
    txns = [Txn(f"t{i}", "A", date(2025, 6, 1 + i), n, debit=dr, credit=cr) for i, (n, dr, cr) in enumerate(narrations)]
    return {t.narration: lab.category for t, lab in zip(txns, classify(TXN, txns, Context()))}


# --- Phase 1: bank turnover and the bank band ---


def test_b3_promoter_funding_and_a_tax_refund_are_not_business_credits(client: TestClient, published_data_root: Path):
    analyst = sign_in(client, ANALYST)
    case_id = make_case(client, analyst, published_data_root, borrower="Kestrel Tools Pvt Ltd")
    add_doc(published_data_root, case_id, "director_kyc", {"person_name": "Ravi Kumar", "din": "01234567"})
    bank(published_data_root, case_id, [
        {"date": "2025-04-05", "description": "NEFT CR ORCHID TRADERS INV 22", "credit": 400_000},
        {"date": "2025-04-07", "description": "NEFT RAVI KUMAR CAPITAL INTRODUCED", "credit": 1_000_000},
        {"date": "2025-04-09", "description": "CBDT REFUND AY 2024-25", "credit": 60_000},
        {"date": "2025-04-30", "description": "INT CR SB", "credit": 2_000},
    ])
    credits = next(c for c in _facts(client, analyst, case_id)["credits"] if c["account"].endswith("1234"))
    assert credits["net"] == 400_000
    assert sorted(e["rule"] for e in credits["exclusions"]) == ["interest", "promoter_funding", "tax_refund"]


def test_b7_returned_cheques_and_mandates_are_returns_and_their_charges_are_charges():
    labels = _label([("I/W CHQ RTN 000123", 40_000, 0), ("ECS RTN", 18_000, 0), ("NACH RTN CHGS", 590, 0),
                     ("ACH RTN LOTUSCREST", 0, 18_000)])
    assert labels == {"I/W CHQ RTN 000123": "cheque_return", "ECS RTN": "cheque_return",
                      "NACH RTN CHGS": "bank_charges", "ACH RTN LOTUSCREST": "failed_debit_reversal"}


def _turnover_case(client: TestClient, root: Path, bank_above: float) -> str:
    """Audited turnover of 11.8 crore, the GST returns agreeing, and business credits `bank_above` over it."""
    analyst = sign_in(client, ANALYST)
    case_id = make_case(client, analyst, root, borrower="Kestrel Tools Pvt Ltd")
    audited(root, case_id)
    monthly = 118_000_000 / 12
    for name, ym in zip(MONTH_NAMES, FY26):
        gstr(root, case_id, f"{name} {ym[:4]}", round(monthly))
    bank(root, case_id, [{"date": f"{ym}-10", "description": f"NEFT CR ORCHID TRADERS INV {i}",
                          "credit": round(monthly * (1 + bank_above))} for i, ym in enumerate(FY26)])
    _refresh(root, case_id)
    return case_id


@pytest.mark.parametrize(("above", "outcome"), [(0.15, "pass"), (0.30, "fail")])
def test_b9_business_credits_are_held_to_the_bank_band_not_to_one_percent(client: TestClient, published_data_root: Path,
                                                                           above: float, outcome: str):
    case_id = _turnover_case(client, published_data_root, above)
    [year] = [f for f in _findings(published_data_root, case_id, "VF-05") if f.scope == "2025-26"]
    bank_side = next(s for s in year.sides if "bank" in (s.label or "").lower())
    assert bank_side.differs is (outcome == "fail")


# --- Phase 2: classification and accounts ---


def test_b5_an_instalment_names_its_lender_on_either_side_of_the_cue(client: TestClient, published_data_root: Path):
    analyst = sign_in(client, ANALYST)
    case_id = make_case(client, analyst, published_data_root, borrower="Kestrel Tools Pvt Ltd")
    rows = []
    for ym in FY26[:4]:
        rows += [{"date": f"{ym}-05", "description": "EMI 12/36 HDFC BANK", "debit": 25_000},
                 {"date": f"{ym}-07", "description": "ACH D- BAJAJFIN-XXXX", "debit": 18_000}]
    bank(published_data_root, case_id, rows)
    lenders = sorted(o["lender"] for o in _facts(client, analyst, case_id)["obligations"])
    assert lenders == ["BAJAJFIN", "HDFC BANK"]


def test_b6_a_bare_rtgs_between_the_borrowers_two_accounts_is_an_own_transfer(client: TestClient,
                                                                              published_data_root: Path):
    analyst = sign_in(client, ANALYST)
    case_id = make_case(client, analyst, published_data_root, borrower="Kestrel Tools Pvt Ltd")
    bank(published_data_root, case_id, [{"date": "2025-06-01", "description": "RTGS UTR123456789", "debit": 500_000}])
    bank(published_data_root, case_id, [{"date": "2025-06-01", "description": "RTGS UTR123456789", "credit": 500_000},
                                        {"date": "2025-06-03", "description": "NEFT CR ORCHID TRADERS", "credit": 90_000}],
         last4="5678", bank_name="Harbourline Bank")
    credits = next(c for c in _facts(client, analyst, case_id)["credits"] if c["account"].endswith("5678"))
    assert credits["net"] == 90_000
    assert [e["rule"] for e in credits["exclusions"]] == ["own_account_transfer"]


def test_b13_an_account_number_in_a_neft_narration_is_the_counterpartys(client: TestClient, published_data_root: Path):
    analyst = sign_in(client, ANALYST)
    case_id = make_case(client, analyst, published_data_root, borrower="Kestrel Tools Pvt Ltd")
    bank(published_data_root, case_id, [
        {"date": "2025-06-03", "description": "NEFT CR ORCHID TRADERS A/C XXXX4521", "credit": 90_000},
        {"date": "2025-06-09", "description": "NEFT DR AMBER OILS A/C XXXX4521", "debit": 40_000},
    ])
    facts = _facts(client, analyst, case_id)
    assert "4521" not in {a["last4"] for a in facts["accounts"]}
    assert next(c for c in facts["credits"] if c["account"].endswith("1234"))["net"] == 90_000


# --- Phase 3: contained errors, decisions reopened on new evidence ---


def test_b1_a_check_that_cannot_run_records_its_error_and_every_other_check_runs(
        client: TestClient, published_data_root: Path, monkeypatch: pytest.MonkeyPatch):
    from engine import xv_sets

    case_id = _turnover_case(client, published_data_root, 0.05)
    before = {f.rule_id for f in _all_findings(published_data_root, case_id)}
    real = xv_sets.evaluate_set

    def evaluate_set(vf, *args, **kwargs):
        if vf.id == "VF-10":
            raise KeyError("account_number")
        return real(vf, *args, **kwargs)

    monkeypatch.setattr(xv_sets, "evaluate_set", evaluate_set)
    _refresh(published_data_root, case_id)
    after = _all_findings(published_data_root, case_id)
    [vf10] = [f for f in after if f.rule_id == "VF-10"]
    assert vf10.outcome == "error" and "KeyError" in vf10.explanation
    assert {f.rule_id for f in after} == before | {"VF-10"}          # every other check still ran
    assert any(f.rule_id == "VF-05" and f.outcome == "pass" for f in after)


def _vf05_item(client: TestClient, headers: dict, case_id: str) -> dict:
    board = client.get(f"/api/cases/{case_id}/cross-verification", headers=headers).json()
    [item] = [i for i in board["items"] if i["finding"]["rule_id"] == "VF-05" and i["finding"]["scope"] == "2025-26"]
    return item


def _reopenings(root: Path, case_id: str) -> list[dict]:
    conn = db.connect(root)
    try:
        return [json.loads(r["detail"]) for r in conn.execute(
            "SELECT detail FROM decision_log WHERE case_id = ? AND action = 'finding.reopened'", (case_id,))]
    finally:
        conn.close()


def test_b19_a_decided_finding_reopens_when_its_figures_change_and_keeps_its_decision_when_they_do_not(
        client: TestClient, published_data_root: Path):
    root = published_data_root
    analyst = sign_in(client, ANALYST)
    case_id = _turnover_case(client, root, 0.30)
    item = _vf05_item(client, analyst, case_id)
    assert item["finding"]["outcome"] == "fail"
    comment = "Credits include GST and a large advance; explained by the borrower"
    response = client.post(f"/api/cases/{case_id}/cross-verification/findings/{item['finding']['id']}/decision",
                           json={"decision": "accept", "comment": comment}, headers=analyst)
    assert response.status_code == 200, response.text

    # Run again on the same documents: the decision stands.
    _refresh(root, case_id)
    assert _vf05_item(client, analyst, case_id)["decision"]["decision"] == "accept"
    assert _reopenings(root, case_id) == []

    # A further statement adds credits: the bank figure changes, so the decision is open again.
    bank(root, case_id, [{"date": "2025-09-12", "description": "NEFT CR ORCHID TRADERS INV 99", "credit": 2_500_000}],
         last4="5678", bank_name="Harbourline Bank")
    _refresh(root, case_id)
    item = _vf05_item(client, analyst, case_id)
    assert item["decision"] is None and not item["adjudicated"]
    reopened = item["reopened"]
    assert (reopened["previous"]["decision"], reopened["previous"]["comment"]) == ("accept", comment)
    assert reopened["changed"] and all(c["was"] != c["now"] for c in reopened["changed"])
    [logged] = _reopenings(root, case_id)
    assert logged["previous"]["decision"] == "confirm" and logged["previous"]["comment"] == comment
    assert logged["changed"] == reopened["changed"]

    # Decided again, it stays decided while the figures stay the same.
    response = client.post(f"/api/cases/{case_id}/cross-verification/findings/{item['finding']['id']}/decision",
                           json={"decision": "dismiss", "comment": "The second account is a collection account"},
                           headers=analyst)
    assert response.status_code == 200, response.text
    _refresh(root, case_id)
    item = _vf05_item(client, analyst, case_id)
    assert item["decision"]["decision"] == "dismiss" and item["reopened"] is None
    assert len(_reopenings(root, case_id)) == 1


def _all_findings(root: Path, case_id: str):
    conn = db.connect(root)
    try:
        return reads.findings(conn, case_id)
    finally:
        conn.close()


# --- Phase 4: the bureau's overdues and conduct ---


def test_b25_an_overdue_or_an_adverse_classification_on_the_bureau_is_reported(client: TestClient,
                                                                              published_data_root: Path):
    root = published_data_root
    analyst = sign_in(client, ANALYST)
    case_id = make_case(client, analyst, root, borrower="Kestrel Tools Pvt Ltd")
    add_doc(root, case_id, "existing_facilities_declaration", {"facilities": [
        {"lender": "Tidewater Finance", "sanctioned_amount": 5_000_000},
        {"lender": "Harbourline Bank", "sanctioned_amount": 2_000_000}]})
    add_doc(root, case_id, "commercial_bureau_report", {
        "company_name": "Kestrel Tools Private Limited", "dpd_asset_class": "SMA-1",
        "suit_filed_wilful_default": "No suit filed", "credit_facilities": [
            {"lender": "Tidewater Finance", "sanctioned_amount": 5_000_000, "overdue": "1,20,000", "status": "Standard"},
            {"lender": "Harbourline Bank", "sanctioned_amount": 2_000_000, "overdue": "0", "status": "Standard"},
            # A closed facility's old overdue is not reported.
            {"lender": "Harbourline Bank", "sanctioned_amount": 900_000, "overdue": "40,000", "status": "Closed"}]})
    _refresh(root, case_id)
    overdue = {f.scope: f for f in _findings(root, case_id, "VF-11") if (f.scope or "").endswith("Overdue")}
    tidewater = next(f for s, f in overdue.items() if s.upper().startswith("TIDEWATER"))
    harbourline = next(f for s, f in overdue.items() if s.upper().startswith("HARBOURLINE"))
    assert tidewater.outcome == "fail" and "INR 120,000" in tidewater.explanation
    assert harbourline.outcome == "pass" and harbourline.explanation == "Nothing adverse is stated."
    [conduct] = _findings(root, case_id, "VF-13")
    assert conduct.outcome == "fail"
    assert [s.label for s in conduct.sides if s.differs] == ["Asset classification"]
    assert '"SMA-1"' in conduct.explanation and "Suit filed" not in conduct.explanation


# --- Every configured source on the board: reference values and required sources that state nothing ---


def _itr(root: Path, case_id: str, *, profit: int | None, gross_total_income: int | None) -> str:
    rows = [] if profit is None else [{"particulars": "Net Profit Before Tax as per P & L a/c", "amount": profit}]
    fields: dict = {"pan": "AAACK1234F", "assessment_year": "2026-27", "income_computation": rows}
    if gross_total_income is not None:
        fields["gross_total_income"] = gross_total_income
    return add_doc(root, case_id, "income_tax_return", fields)


def test_a_reference_source_is_shown_beside_the_compared_ones_and_never_judged(client: TestClient,
                                                                               published_data_root: Path):
    analyst = sign_in(client, ANALYST)
    case_id = make_case(client, analyst, published_data_root, borrower="Kestrel Tools Pvt Ltd")
    audited(published_data_root, case_id)
    # Gross total income far from the profit: shown for reference, so the check still agrees.
    _itr(published_data_root, case_id, profit=7_500_000, gross_total_income=9_900_000)
    _refresh(published_data_root, case_id)
    [year] = [f for f in _findings(published_data_root, case_id, "VF-07") if f.scope == "2025-26"]
    assert year.outcome == "pass"
    reference = next(s for s in year.sides if s.role == "reference")
    assert (reference.label, reference.value, reference.differs) == ("ITR gross total income", 9_900_000, False)
    assert [s.role for s in year.sides].count("judged") == 2
    column = next(c for c in year.columns if c.label == "ITR gross total income")
    assert column.role == "reference" and column.value == 9_900_000 and column.evidence
    assert all("gross total income" not in g.label.lower() for g in year.gaps)


def test_a_required_source_that_states_nothing_for_a_year_is_shown_empty_with_why(client: TestClient,
                                                                                 published_data_root: Path):
    case_id = _turnover_case(client, published_data_root, 0.0)
    [year] = [f for f in _findings(published_data_root, case_id, "VF-05") if f.scope == "2025-26"]
    assert year.outcome == "pass"
    itr = next(s for s in year.sides if s.label == "Income tax return")
    assert (itr.role, itr.value) == ("unstated", None)
    assert next(c for c in year.columns if c.label == "Income tax return").coverage == "Not on file"

    # On file, but without a turnover line: it does not state it.
    _itr(published_data_root, case_id, profit=7_500_000, gross_total_income=None)
    _refresh(published_data_root, case_id)
    [year] = [f for f in _findings(published_data_root, case_id, "VF-05") if f.scope == "2025-26"]
    assert year.outcome == "pass"
    assert next(c for c in year.columns if c.label == "Income tax return").coverage == "Does not state it"


def test_a_reference_source_of_a_compared_sources_type_is_named_by_its_field():
    from engine.xv_combine import CombinedValue
    from engine.xv_config import VerificationField
    from engine.xv_evaluate import WindowResult
    from engine.xv_runner import _Expected, _shown_beside
    from engine.contracts import FindingSide

    vf = VerificationField.model_validate({
        "id": "VF-90", "title": "Profit", "area": "turnover",
        "windows": {"completed_years": {"count": 1, "compare": {"method": "amount", "limit": {"percent": 10}}}},
        "sources": [{"from": "income_tax_return.line:profit_before_tax", "grain": "year", "combine": "as_is"},
                    {"from": "income_tax_return.gross_total_income", "grain": "year", "combine": "as_is",
                     "role": "reference"}]})
    value = CombinedValue(source_index=1, doc_type="income_tax_return", period_key="2026-03-31", value=5.0,
                          grain="year", role="reference")
    wr = WindowResult(scope="2025-26", period_key="2026-03-31", result=None, values=[value])  # type: ignore[arg-type]
    names = {"income_tax_return": "Income tax return"}
    judged = [FindingSide(label="Income tax return", value=4.0, sources=["income_tax_return"])]
    [side], values, _ = _shown_beside(vf, wr, judged, names, _Expected(set(), set(), names))
    assert side.label == "Income tax return · gross total income" and side.role == "reference"
    assert values[0].label == side.label


def test_a_changed_reference_value_alone_does_not_change_a_decisions_evidence():
    from engine.contracts import Finding, FindingSide
    from engine.crosschecks import evidence_of

    def finding(reference: float) -> Finding:
        return Finding(id="f", case_id="c", rule_id="VF-07", title="t", area="turnover", outcome="fail",
                       severity="moderate", blocking=False, explanation="", config_version="v", sides=[
                           FindingSide(label="Audited financial statements", value=1.0),
                           FindingSide(label="ITR gross total income", value=reference, role="reference")])

    assert evidence_of(finding(5.0)) == evidence_of(finding(9.0))
