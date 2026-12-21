"""The PD question note of a loan against property case (engine/pd_note.py): a finding is asked about the
applicant or the property it concerns (`{subject}`), under the income and property topics, and the rule's own
question is used. Every name is fictional."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from engine import cases, crosschecks, db, pd_note
from tests.lap_xv import PAN_A, add_doc, applicant, new_case

ADDRESS = "Flat 402, Wing C, Sunrise Towers, Kothrud, Pune 411038"


def _note(client: TestClient, root: Path, case_id: str) -> dict:
    conn = db.connect(root)
    try:
        case = cases.get_case(conn, case_id)
        crosschecks.run(conn, root, case)
        return pd_note.build(conn, root, case).model_dump()
    finally:
        conn.close()


def test_findings_are_asked_under_income_and_property_about_their_subject(client: TestClient,
                                                                          published_data_root: Path):
    root = published_data_root
    case_id = new_case(client, root, [applicant("Meera Joshi", "senp", pan=PAN_A, monthly_income_inr=100_000)])
    add_doc(root, case_id, "income_tax_return", {"pan": PAN_A, "assessment_year": "2026-27", "total_income": 600_000})
    add_doc(root, case_id, "property_tax_receipt", {"assessee_name": "Sunil Kondapalli", "property_address": ADDRESS})
    note = _note(client, root, case_id)
    topics = {t["area"]: t for t in note["topics"]}
    assert {"income", "property"} <= set(topics)
    assert [t["title"] for t in note["topics"] if t["area"] in ("income", "property")] == ["Income", "Property"]
    by_rule = {q["rule"]: q for q in note["questions"]}
    income, owner = by_rule["XL-23"], by_rule["XL-14"]
    assert income["area"] == "income" and "Meera Joshi" in income["question"]
    assert owner["area"] == "property" and "Property 1 (Pune 411038)" in owner["question"]
    assert "{" not in income["text"] and "{" not in owner["text"]


def test_the_topics_come_in_the_configured_order(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = new_case(client, root, [applicant("Meera Joshi", "senp", pan=PAN_A, monthly_income_inr=100_000)])
    add_doc(root, case_id, "income_tax_return", {"pan": PAN_A, "assessment_year": "2026-27", "total_income": 600_000})
    add_doc(root, case_id, "bank_statement", {"account_holder_name": "Unrelated Traders"})
    areas = [t["area"] for t in _note(client, root, case_id)["topics"]]
    assert areas.index("income") < areas.index("accounts")


def test_a_norm_deviation_is_asked_about_the_applicant_it_concerns(client: TestClient, published_data_root: Path):
    root = published_data_root
    case_id = new_case(client, root, [applicant("Ravi Menon", "salaried", pan=PAN_A, monthly_income_inr=100_000)])
    add_doc(root, case_id, "pan_card", {"pan": PAN_A, "name": "Ravi Menon", "date_of_birth": "2008-01-01"})
    note = _note(client, root, case_id)
    asked = {q["rule"]: q for q in note["questions"] if q["area"] == "policy"}
    assert "Ravi Menon" in asked["LN-01"]["text"] and "at least 21 years" in asked["LN-01"]["text"]
    assert "{" not in asked["LN-01"]["text"]
    # A norm that cannot be evaluated is asked in the general words, naming what is missing in its reason.
    assert asked["LN-03"]["source"] == "gap"
