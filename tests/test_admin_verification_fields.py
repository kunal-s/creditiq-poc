"""Verification fields on the Administration screen: what a field may be built from, a draft's problems,
a draft tried on a case, and a field added or edited whole and published. Every name is fictional."""

import difflib
import typing

import pytest
import yaml
from fastapi.testclient import TestClient

from engine import cli, xv_config
from engine.config import REPO_ROOT
from engine.configstore import reader
from tests.conftest import ANALYST, make_case, sign_in
from tests.triangulation import gstr

ADMIN = "nikhil.sawant@rblbank.com"
LEGAL_NAME = {"id": "VF-12", "title": "Legal name", "area": "identity",
              "compare": {"method": "name", "tolerance": "name_match"},
              "sources": [{"from": "gstr_3b.legal_name"}, {"from": "commercial_bureau_report.company_name"}]}


@pytest.fixture()
def admin(client: TestClient) -> dict:
    return sign_in(client, ADMIN)


def _catalogue(client: TestClient, headers: dict) -> dict:
    response = client.get("/api/admin/verification-fields", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _check(client: TestClient, headers: dict, field: dict, **more) -> list[str]:
    response = client.post("/api/admin/verification-fields/check", headers=headers, json={"field": field, **more})
    assert response.status_code == 200, response.text
    return response.json()["problems"]


def test_the_catalogue_has_every_field_and_everything_a_field_may_name(client, admin, published_data_root):
    cat = _catalogue(client, admin)
    published = reader.load_verification_fields(published_data_root)
    assert [f["id"] for f in cat["fields"]] == [f.id for f in published.verification_fields]
    # Sources keep the name the configuration file gives them.
    assert cat["fields"][0]["sources"][0]["from"] == published.verification_fields[0].sources[0].from_
    types = {d["id"]: d for d in cat["document_types"]}
    assert {"name": "pan", "kind": "identifier"} in types["gstr_3b"]["fields"] or \
        {"name": "gstin", "kind": "identifier"} in types["gstr_3b"]["fields"]
    bureau = {t["name"]: t for t in types["commercial_bureau_report"]["tables"]}
    assert {"name": "relationship", "kind": "text"} in bureau["related_parties"]["columns"]
    assert types["audited_financial_statements"]["line_families"] == ["statement"]
    assert types["income_tax_return"]["line_families"] == ["itr"]
    lines = {line["id"]: line for line in cat["lines"]}
    assert lines["revenue_from_operations"]["family"] == "statement"
    assert lines["revenue_from_operations"]["label"] != "particulars"
    assert [s["key"] for s in cat["row_selectors"]] == ["gst_outward"]
    assert {d["name"] for d in cat["derives"]} == set(xv_config.DERIVES)
    assert {t["key"] for t in cat["tolerances"]} >= {"turnover_variance", "name_match"}
    assert cat["filters"] and cat["keys"] and cat["legacy_rules"] is False


def test_the_choices_are_the_ones_the_engine_accepts(client, admin):
    options = _catalogue(client, admin)["options"]
    assert options["methods"] == list(typing.get_args(xv_config.CompareMethod))
    assert options["grains"] == list(typing.get_args(xv_config.Grain))
    assert options["areas"] == list(typing.get_args(xv_config.CheckArea))
    assert options["severities"] == ["serious", "moderate", "mild"]
    assert options["method_kinds"]["name"] == ["name"]


def test_every_choice_has_words_on_the_screen():
    """Each value the engine accepts is named in the terminology file: the screen shows words, not codes."""
    terms = yaml.safe_load((REPO_ROOT / "terminology" / "rbl.yaml").read_text())
    option = terms["admin"]["settings"]["fields"]["option"]
    from engine.admin_xv import options as engine_options
    for name, values in engine_options().model_dump().items():
        if name == "method_kinds":
            continue
        if name == "areas":
            assert all(terms["crossVerification"]["area"].get(v, {}).get("title") for v in values), values
            continue
        assert name in option, name
        missing = [v for v in values if v not in option[name]]
        assert not missing, (name, missing)
    kinds = {k for ks in xv_config.METHOD_KINDS.values() for k in ks}
    assert not kinds - set(option["value_kinds"])
    assert not set(xv_config.DERIVES) - set(option["derives"])


def test_a_clean_draft_has_no_problems(client, admin):
    assert _check(client, admin, LEGAL_NAME) == []


@pytest.mark.parametrize("change, words", [
    ({"sources": [{"from": "gstr_3b.legal_nme"}, {"from": "commercial_bureau_report.company_name"}]},
     "GSTR-3B is not read for 'legal_nme'"),
    ({"compare": {"method": "exact"}}, "a 'exact' comparison does not suit"),
    ({"sources": [{"from": "gstr_3b.legal_name", "optinal": True}, {"from": "commercial_bureau_report.company_name"}]},
     "Source 1 · optinal: Extra inputs are not permitted"),
    ({"compare": {"method": "name", "tolerance": "name_match", "base": "gstr_9"}}, "base"),
    ({"id": "VF 12"}, "give an id of letters, digits and hyphens"),
])
def test_a_draft_that_cannot_be_published_says_why(client, admin, change, words):
    field = {**LEGAL_NAME, **change}
    problems = (_check(client, admin, field) if change.get("id") is None else
                client.post("/api/admin/verification-fields/check", headers=admin,
                            json={"field": field}).json()["problems"])
    assert any(words in p for p in problems), problems


def test_a_row_filter_edited_with_its_field_is_checked_with_it(client, admin):
    field = {**LEGAL_NAME, "sources": [{"from": "commercial_bureau_report.related_parties.name", "only": "lenders"},
                                       {"from": "director_kyc.person_name"}]}
    assert any("names no filter" in p for p in _check(client, admin, field))
    lenders = {"column": "relationship", "values": ["lender"]}
    assert _check(client, admin, field, filters={"lenders": lenders}) == []
    bad = {"column": "designation", "values": ["lender"]}
    assert any("designation" in p for p in _check(client, admin, field, filters={"lenders": bad}))


def test_only_those_who_publish_check_a_draft(client):
    from tests.conftest import RM
    response = client.post("/api/admin/verification-fields/check", headers=sign_in(client, RM),
                           json={"field": LEGAL_NAME})
    assert response.status_code == 403


def test_an_edited_field_lists_each_part_that_changed(client, admin):
    vf05 = next(f for f in _catalogue(client, admin)["fields"] if f["id"] == "VF-05")
    vf05["sources"][1]["tolerance"] = "profit_variance"
    response = client.post("/api/admin/settings/preview", headers=admin,
                           json={"verification_fields": {"VF-05": vf05, "VF-12": LEGAL_NAME}})
    preview = response.json()
    assert preview["problems"] == []
    assert [(c["section"], c["item"], c["field"], c["before"], c["after"]) for c in preview["changes"]] == [
        ("verification_fields", "VF-05", "sources[1].tolerance", None, "profit_variance"),
        ("verification_fields", "VF-12", "added", None, "Legal name"),
    ]


def test_an_added_field_is_published_and_runs_on_the_cases(client, admin, published_data_root):
    analyst = sign_in(client, ANALYST)
    case_id = make_case(client, analyst, published_data_root, borrower="Kestrel Tools Pvt Ltd")
    gstr(published_data_root, case_id, "April 2025", 1_000_000)
    response = client.post("/api/admin/settings/publish", headers=admin, json={
        "note": "Legal name across returns and the bureau report",
        "changes": {"verification_fields": {"VF-12": LEGAL_NAME}}})
    assert response.status_code == 200, response.text
    assert reader.load_verification_fields(published_data_root).by_id("VF-12").title == "Legal name"
    board = client.get(f"/api/cases/{case_id}/cross-verification", headers=analyst).json()
    assert any(i["finding"]["rule_id"] == "VF-12" for i in board["items"])


def test_a_field_is_switched_off_not_removed(client, admin, published_data_root):
    vf04 = next(f for f in _catalogue(client, admin)["fields"] if f["id"] == "VF-04")
    response = client.post("/api/admin/settings/preview", headers=admin,
                           json={"verification_fields": {"VF-04": {**vf04, "enabled": False}}})
    assert [(c["item"], c["field"], c["after"]) for c in response.json()["changes"]] == [("VF-04", "enabled", False)]
    # Leaving a field out of the changes leaves it as published: there is nothing that removes one.
    assert "VF-04" in {f.id for f in reader.load_verification_fields(published_data_root).verification_fields}


def test_no_field_is_edited_here_while_the_older_rules_run(legacy_rules, client, admin):
    assert any("legacy_rules" in p for p in _check(client, admin, LEGAL_NAME))


def test_a_draft_tried_on_a_case_shows_what_it_read_and_records_nothing(client, admin, published_data_root,
                                                                         administration_access):
    administration_access["access"] = "everyone"
    analyst = sign_in(client, ANALYST)
    case_id = make_case(client, analyst, published_data_root, borrower="Kestrel Tools Pvt Ltd")
    gstr(published_data_root, case_id, "April 2025", 1_000_000)
    gstr(published_data_root, case_id, "May 2025", 1_000_000)
    before = client.get(f"/api/cases/{case_id}/cross-verification", headers=analyst).json()
    response = client.post("/api/admin/verification-fields/try", headers=analyst,
                           json={"case_id": case_id, "field": LEGAL_NAME})
    assert response.status_code == 200, response.text
    trial = response.json()
    assert trial["problems"] == []
    (step,) = trial["steps"]
    assert {(v["source"], v["value"]) for v in step["collected"]} == {
        ("GSTR-3B", "Kestrel Tools Private Limited")}
    assert all(v["document_name"] for v in step["collected"])
    assert [f["title"] for f in trial["findings"]] == ["Legal name"]
    assert client.get(f"/api/cases/{case_id}/cross-verification", headers=analyst).json() == before


def test_a_draft_is_tried_only_on_a_case_its_user_may_read(client, admin, published_data_root):
    analyst = sign_in(client, ANALYST)
    case_id = make_case(client, analyst, published_data_root, borrower="Kestrel Tools Pvt Ltd")
    # The Administrator publishes settings but does not read cases.
    response = client.post("/api/admin/verification-fields/try", headers=admin,
                           json={"case_id": case_id, "field": LEGAL_NAME})
    assert response.status_code == 403


def test_a_rule_states_its_own_limit(client, admin, published_data_root):
    own = {**LEGAL_NAME, "compare": {"method": "name", "limit": {"similarity": 0.9}}}
    assert _check(client, admin, own) == []
    wrong = {**LEGAL_NAME, "compare": {"method": "name", "limit": {"percent": 1}}}
    assert any("how alike" in p for p in _check(client, admin, wrong))
    # The shared limits say what they allow, so the screen can show them.
    shared = {t["key"]: t for t in _catalogue(client, admin)["tolerances"]}
    assert shared["turnover_variance"]["percent"] == 1

    vf05 = next(f for f in _catalogue(client, admin)["fields"] if f["id"] == "VF-05")
    years = vf05["windows"]["completed_years"]["compare"]
    years.update(tolerance=None, limit={"percent": 2, "amount": 100000, "pass_when": "both"})
    vf05["sources"][1]["limit"] = {"amount": 50000}
    preview = client.post("/api/admin/settings/preview", headers=admin,
                          json={"verification_fields": {"VF-05": vf05}}).json()
    assert preview["problems"] == []
    assert sorted((c["field"], c["before"], c["after"]) for c in preview["changes"]) == [
        ("sources[1].limit.amount", None, 50000.0),
        ("windows.completed_years.compare.limit.amount", None, 100000.0),
        ("windows.completed_years.compare.limit.pass_when", None, "both"),
        ("windows.completed_years.compare.limit.percent", None, 2.0),
        ("windows.completed_years.compare.tolerance", "turnover_variance", None),
    ]
    response = client.post("/api/admin/settings/publish", headers=admin, json={
        "note": "Turnover held to 2% and INR 1,00,000", "changes": {"verification_fields": {"VF-05": vf05}}})
    assert response.status_code == 200, response.text
    published = reader.load_verification_fields(published_data_root).by_id("VF-05")
    assert published.windows.completed_years.compare.limit == xv_config.Limit(percent=2, amount=100000,
                                                                               pass_when="both")
    assert published.sources[1].limit == xv_config.Limit(amount=50000)


def test_a_published_field_is_written_into_the_rules_file(client, admin, published_data_root, authored_config):
    """config/verification_fields.yaml is the one source of the rules: a field added or edited on the
    screen is written into it as it is published, every other rule left as written, and a publish from
    the file then gives the same rules."""
    path = authored_config / "verification_fields.yaml"
    before = path.read_text(encoding="utf-8")
    vf07 = next(f for f in _catalogue(client, admin)["fields"] if f["id"] == "VF-07")
    vf07["windows"]["completed_years"]["compare"].update(tolerance=None, limit={"percent": 2})
    response = client.post("/api/admin/settings/publish", headers=admin, json={
        "note": "Profit before tax held to 2%", "changes": {"verification_fields": {"VF-07": vf07,
                                                                                    "VF-12": LEGAL_NAME}}})
    assert response.status_code == 200, response.text
    after = path.read_text(encoding="utf-8")
    removed = [line for line in difflib.ndiff(before.splitlines(), after.splitlines()) if line.startswith("- ")]
    assert removed == ["-       completed_years: {count: 2,",
                       "-                         compare: {method: amount, tolerance: profit_variance}}"]
    assert "      completed_years: {count: 2, compare: {method: amount, limit: {percent: 2}}}" in after
    assert after.rstrip().endswith("- {from: commercial_bureau_report.company_name}")
    assert "  - id: VF-12\n    title: Legal name\n    area: identity\n" in after
    published = reader.published_version(published_data_root)["section_hashes"]["verification_fields"]
    args = ["config", "publish", "--author", "test", "--no-rerun", "--data-root", str(published_data_root)]
    assert cli.main(args) == 0
    assert reader.published_version(published_data_root)["section_hashes"]["verification_fields"] == published
