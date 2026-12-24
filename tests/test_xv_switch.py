"""The verification fields replace the rules in crosschecks.yaml unless legacy_rules runs them too."""

from __future__ import annotations

from pathlib import Path

from engine import cases, db, pipeline
from engine.configstore import reader
from engine.configstore.schema import cross_check
from tests.conftest import ANALYST, make_case, sign_in
from tests.triangulation import add_doc

PAN, OTHER = "AAACK1234F", "AAACK9876Q"
COMPANY = "Kestrel Tools Pvt Ltd"


def _refresh(root: Path, case_id: str) -> None:
    conn = db.connect(root)
    try:
        pipeline.refresh_case(conn, root, case_id)
    finally:
        conn.close()


def _board(client, headers: dict, case_id: str) -> dict:
    response = client.get(f"/api/cases/{case_id}/cross-verification", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _pan_case(client, root: Path, other: str) -> tuple[dict, str]:
    headers = sign_in(client, ANALYST)
    case_id = make_case(client, headers, root, borrower=COMPANY)
    add_doc(root, case_id, "company_pan", {"pan": PAN, "company_name": COMPANY})
    add_doc(root, case_id, "income_tax_return", {"pan": other, "taxpayer_name": COMPANY})
    _refresh(root, case_id)
    return headers, case_id


def test_by_default_only_the_verification_fields_run(client, published_data_root):
    headers, case_id = _pan_case(client, published_data_root, OTHER)
    board = _board(client, headers, case_id)
    rule_ids = {i["finding"]["rule_id"] for i in board["items"]}
    assert rule_ids and all(r.startswith("VF-") for r in rule_ids)
    [pan] = [i["finding"] for i in board["items"] if i["finding"]["rule_id"] == "VF-01"]
    assert pan["outcome"] == "fail" and pan["severity"] == "serious" and pan["blocking"]
    assert pan["ref"] == f"XV-{case_id.rsplit('-', 1)[1]}-01"
    fields = reader.load_verification_fields(published_data_root).enabled_fields
    assert board["run"]["rules"] == len(fields)
    assert [a["area"] for a in board["areas"]] == list(dict.fromkeys(f.area for f in fields))


def test_legacy_rules_run_beside_the_verification_fields(client, published_data_root, monkeypatch):
    published = reader.load_verification_fields
    monkeypatch.setattr(reader, "load_verification_fields",
                        lambda root: published(root).model_copy(update={"legacy_rules": True}))
    headers, case_id = _pan_case(client, published_data_root, OTHER)
    rule_ids = {i["finding"]["rule_id"] for i in _board(client, headers, case_id)["items"]}
    assert {"ID-01", "VF-01"} <= rule_ids


def test_an_identifier_the_verification_field_agrees_on_is_taken_onto_the_case(client, published_data_root):
    _, case_id = _pan_case(client, published_data_root, PAN)
    conn = db.connect(published_data_root)
    try:
        cases.record_identifier(conn, case_id, "pan", PAN, actor="analyst")
        assert conn.execute("SELECT pan FROM cases WHERE id = ?", (case_id,)).fetchone()["pan"] == PAN
    finally:
        conn.close()


def test_publish_rejects_a_field_naming_an_unknown_tolerance(published_data_root):
    sections = reader.published_sections(published_data_root)
    fields = sections["verification_fields"]
    vf04 = next(f for f in fields.verification_fields if f.id == "VF-04")
    vf04.compare.tolerance = "no_such_tolerance"
    assert "verification_fields.VF-04: unknown tolerance 'no_such_tolerance'" in cross_check(sections)
