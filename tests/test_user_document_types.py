"""F-09.11 (FRD decision 13): every document type made on an appraisal is also saved, with no step of a person's, for
every appraisal of its product. The save publishes a new configuration version with only the user-defined types
changed, by the Files page, names no person (the decision log keeps who made it), and writes the whole section to the
types file; a name saved already for the product is not saved again; the classifier never sees the types; another
appraisal of the product uses one by making its own type from it, read as any case document type; a publish from the
files keeps them, and a save puts no screen edit at risk."""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from engine import db
from engine.configstore import reader, writer
from engine.configstore.schema import UserDocumentTypeDef, UserDocumentTypesSection, cross_check
from tests.conftest import ANALYST, RM, make_case, sign_in
from tests.test_case_types import _assign, _case, _fields, _unknown
from tests.test_lap_checklist import PAN_A, PAN_B, applicant, body, create

MADE = {"name": "Society share certificate", "description": "Share certificate the housing society issues",
        "fields": [{"name": "Certificate number"}, {"name": "Member name", "hint": "the member the shares are in"}]}
SAVED_KEYS = {"id", "product", "name", "description", "fields", "saved_at"}


def _lap_case(client: TestClient, root: Path, second: bool = False) -> str:
    person = applicant("Anil Joshi", "salaried", pan=PAN_B) if second else applicant("Meera Joshi", "salaried", pan=PAN_A)
    _, case_id = create(client, body([person]), root)
    return case_id


def _make(client: TestClient, headers: dict, case_id: str, payload: dict = MADE) -> dict:
    response = client.post(f"/api/cases/{case_id}/document-types", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _offered(client: TestClient, headers: dict, case_id: str) -> list[dict]:
    response = client.get(f"/api/cases/{case_id}/user-document-types", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _saved_log(root: Path) -> list[sqlite3.Row]:
    with db.connect(root) as conn:
        return list(conn.execute("SELECT actor, detail FROM decision_log WHERE action = 'document_type.user_saved'"))


def test_making_a_type_saves_it_for_the_product_as_a_new_version_and_writes_the_file(
        client, published_data_root, user_types_file):
    # Arrange
    root = published_data_root
    case_id = _lap_case(client, root)
    before = reader.published_version(root)
    repository_file = writer.USER_TYPES_FILE.read_bytes()
    # Act
    made = _make(client, sign_in(client, ANALYST), case_id)
    # Assert: the appraisal's own type, as before
    assert made["id"].startswith("CDT-") and made["case_id"] == case_id
    # Assert: a new version by the Files page, with only this section changed (the classifier's sections untouched)
    after = reader.published_version(root)
    assert after["version"] != before["version"] and after["prior_version"] == before["version"]
    changed = {k for k, h in after["section_hashes"].items() if before["section_hashes"].get(k) != h}
    assert changed == {"user_document_types"}
    assert after["author"] == "Files page" and "Society share certificate (lap)" in after["note"]
    version_dir = root / "config_store" / "versions" / after["version"]
    assert not (version_dir / "ingestion.user_document_types.json").exists()
    # Assert: the saved type names no person; the decision log keeps who made it
    [published] = json.loads((version_dir / "user_document_types.json").read_text(encoding="utf-8"))["types"]
    assert set(published) == SAVED_KEYS and published["product"] == "lap" and published["id"].startswith("UDT-")
    assert [f["name"] for f in published["fields"]] == ["certificate_number", "member_name"]
    [logged] = _saved_log(root)
    detail = json.loads(logged["detail"])
    assert logged["actor"] == made["made_by"]
    assert detail["user_type_id"] == published["id"] and detail["type_id"] == made["id"]
    assert detail["version"] == after["version"]
    # Assert: the whole section written to the types file, in the shape a publish from the files reads
    text = user_types_file.read_text(encoding="utf-8")
    assert text.startswith("# User-defined document types") and "automatically" in text
    assert yaml.safe_load(text) == {"types": [published]}
    assert [t.id for t in writer.load_authored_sections()["user_document_types"].types] == [published["id"]]
    assert writer.USER_TYPES_FILE.read_bytes() == repository_file


def test_a_name_saved_already_for_the_product_is_reused_and_nothing_new_published(client, published_data_root):
    # Arrange
    root = published_data_root
    analyst = sign_in(client, ANALYST)
    first, second = _lap_case(client, root), _lap_case(client, root, second=True)
    _make(client, analyst, first)
    version = reader.published_version(root)["version"]
    # Act
    again = _make(client, analyst, second, {**MADE, "name": "  society SHARE  certificate "})
    # Assert: the second appraisal has its own type; the saved one is kept as it was
    assert again["case_id"] == second
    assert reader.published_version(root)["version"] == version
    assert [t["name"] for t in _offered(client, analyst, second)] == ["Society share certificate"]
    assert len(_saved_log(root)) == 1


def test_a_type_made_is_offered_on_appraisals_of_its_product_only(client, published_data_root):
    # Arrange
    root = published_data_root
    analyst = sign_in(client, ANALYST)
    first, second = _lap_case(client, root), _lap_case(client, root, second=True)
    business = make_case(client, sign_in(client, RM), root)
    # Act
    _make(client, analyst, first)
    # Assert
    offered = _offered(client, analyst, second)
    assert [t["name"] for t in offered] == ["Society share certificate"]
    assert set(offered[0]) == SAVED_KEYS
    assert _offered(client, analyst, business) == []
    listed = client.get("/api/user-document-types", headers=analyst).json()
    assert [(t["product"], t["name"]) for t in listed] == [("lap", "Society share certificate")]
    assert client.get("/api/user-document-types?product=bbg", headers=analyst).json() == []


def test_the_separate_save_route_is_gone(client, published_data_root):
    # Arrange
    case_id = _lap_case(client, published_data_root)
    # Act
    response = client.post(f"/api/cases/{case_id}/user-document-types", json=MADE, headers=sign_in(client, ANALYST))
    # Assert
    assert response.status_code == 405


def test_another_appraisal_uses_a_saved_type_as_its_own_once(client, published_data_root):
    # Arrange
    root = published_data_root
    analyst = sign_in(client, ANALYST)
    first, second = _lap_case(client, root), _lap_case(client, root, second=True)
    business = make_case(client, sign_in(client, RM), root)
    _make(client, analyst, first)
    [saved] = _offered(client, analyst, second)
    version = reader.published_version(root)["version"]
    # Act
    used = client.post(f"/api/cases/{second}/user-document-types/{saved['id']}/use", headers=analyst)
    again = client.post(f"/api/cases/{second}/user-document-types/{saved['id']}/use", headers=analyst)
    wrong_product = client.post(f"/api/cases/{business}/user-document-types/{saved['id']}/use", headers=analyst)
    by_rm = client.post(f"/api/cases/{second}/user-document-types/{saved['id']}/use", headers=sign_in(client, RM))
    # Assert: the appraisal's own type, with the saved name and fields, made once; nothing published
    assert used.status_code == 201, used.text
    own = used.json()
    assert own["id"].startswith("CDT-") and own["case_id"] == second and own["name"] == saved["name"]
    assert [f["name"] for f in own["fields"]] == ["certificate_number", "member_name"]
    assert again.json()["id"] == own["id"]
    assert wrong_product.status_code == 404
    assert by_rm.status_code == 403
    assert reader.published_version(root)["version"] == version


def test_an_unidentified_document_takes_a_saved_type_and_is_read_by_its_fields(client, published_data_root):
    # Arrange: made on one business banking appraisal, used on another whose document was not identified
    root = published_data_root
    elsewhere = make_case(client, sign_in(client, RM), root)
    _make(client, sign_in(client, ANALYST), elsewhere, {"name": "Shop and establishment certificate",
                                                        "fields": [{"name": "Registration number"},
                                                                   {"name": "issue date"}]})
    rm, analyst, case_id = _case(client, root)
    doc = _unknown(client, rm, case_id)
    [saved] = _offered(client, analyst, case_id)
    # Act
    own = client.post(f"/api/cases/{case_id}/user-document-types/{saved['id']}/use", headers=analyst).json()
    _assign(client, root, analyst, case_id, own["id"])
    # Assert: read as that type, its named fields found
    fields = _fields(client, analyst, case_id, doc["id"])
    assert {"registration_number", "issue_date"} <= set(fields)


def test_a_save_that_fails_still_makes_the_type_and_is_logged(client, published_data_root, user_types_file,
                                                              monkeypatch: pytest.MonkeyPatch, caplog):
    # Arrange
    root = published_data_root
    case_id = _lap_case(client, root)
    version = reader.published_version(root)["version"]

    def refused(**_):
        raise OSError("the version store cannot be written")

    monkeypatch.setattr(writer, "publish_edited", refused)
    # Act
    with caplog.at_level(logging.WARNING, logger="creditiq.api"):
        made = _make(client, sign_in(client, ANALYST), case_id)
    # Assert
    assert made["id"].startswith("CDT-")
    assert reader.published_version(root)["version"] == version
    assert not user_types_file.exists() and _saved_log(root) == []
    assert any("not saved for lap" in r.getMessage() for r in caplog.records)


def test_a_publish_from_the_files_keeps_the_saved_types_and_a_save_risks_no_screen_edit(client, published_data_root):
    # Arrange
    root = published_data_root
    _make(client, sign_in(client, ANALYST), _lap_case(client, root))
    saved_ids = [t.id for t in reader.load_user_document_types(root).types]
    # Act
    at_risk = writer.app_edits_at_risk(data_root=root)
    writer.publish(data_root=root, author="test", note="from the files")
    # Assert: kept once (the published section and the file it was written to hold the same type)
    assert at_risk == []
    assert len(saved_ids) == 1
    assert [t.id for t in reader.load_user_document_types(root).types] == saved_ids


def test_a_version_published_with_the_saver_named_still_reads():
    # Arrange: a section published before the saved type stopped naming a person
    earlier = {"types": [{"id": "UDT-1", "product": "lap", "name": "test 1", "description": None, "fields": [],
                          "saved_by": "U-1", "saved_by_name": "A Person", "saved_at": "2026-12-14T10:00:00+00:00"}]}
    # Act
    section = UserDocumentTypesSection.model_validate(earlier)
    # Assert
    assert [t.name for t in section.types] == ["test 1"]
    assert set(section.model_dump()["types"][0]) == SAVED_KEYS


def test_the_section_refuses_an_unknown_product_a_configured_name_and_a_name_saved_twice(published_data_root):
    # Arrange
    root = published_data_root
    sections = reader.published_sections(root)
    configured = sections["document_types"].types[0].name

    def saved(type_id: str, product: str, name: str) -> UserDocumentTypeDef:
        return UserDocumentTypeDef(id=type_id, product=product, name=name, saved_at="2026-12-14T10:00:00+00:00")

    sections["user_document_types"] = UserDocumentTypesSection(types=[
        saved("UDT-1", "xyz", "Gift deed"), saved("UDT-2", "lap", configured),
        saved("UDT-3", "lap", "Gift deed"), saved("UDT-4", "lap", "gift  DEED")])
    # Act
    problems = cross_check(sections, products={"bbg", "lap"})
    # Assert
    assert any("UDT-1: unknown product 'xyz'" in p for p in problems)
    assert any("UDT-2" in p and "configured document type" in p for p in problems)
    assert any("UDT-4" in p and "saved twice" in p for p in problems)
