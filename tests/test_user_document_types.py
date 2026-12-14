"""F-09.11 (FRD decision 13): every document type made on an appraisal is also saved, with no step of a person's, for
every appraisal of its product. The save publishes a new configuration version with only the user-defined types
changed, by the Files page, names no person (the decision log keeps who made it), and writes the whole section to the
types file; a name saved already for the product is not saved again; the classifier never sees the types; another
appraisal of the product uses one by making its own type from it, read as any case document type; a publish from the
files keeps them, and a save puts no screen edit at risk. A type made on a document keeps the name of its file (the last
part of the path inside an archive) in the published version only, never in the types file, and a publish from the
files keeps it; one made without a document keeps none, and an entry saved before the name was kept still loads."""

from __future__ import annotations

import io
import json
import logging
import sqlite3
import zipfile
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from engine import db
from engine.configstore import reader, writer
from engine.configstore.schema import UserDocumentTypeDef, UserDocumentTypesSection, cross_check
from tests.conftest import ANALYST, RM, fixture_file, make_case, run_jobs, sign_in, upload
from tests.test_case_types import PARTIAL, _assign, _case, _fields, _unknown
from tests.test_lap_checklist import PAN_A, PAN_B, applicant, body, create

MADE = {"name": "Society share certificate", "description": "Share certificate the housing society issues",
        "fields": [{"name": "Certificate number"}, {"name": "Member name", "hint": "the member the shares are in"}]}
SAVED_KEYS = {"id", "product", "name", "description", "made_from_file", "fields", "saved_at"}
# The types file is in the repository: it never holds the name of the file a type was made from.
FILE_ORDER = ["id", "product", "name", "description", "fields", "saved_at"]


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
    assert yaml.safe_load(text) == {"types": [{k: v for k, v in published.items() if k != "made_from_file"}]}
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


def _zipped_case(client: TestClient, root: Path) -> tuple[dict, str]:
    """A business banking appraisal whose unidentified document is a file inside an archive."""
    rm = sign_in(client, RM)
    case_id = make_case(client, rm, root, borrower="Heronbay Polymers Pvt Ltd", facilities=["cash_credit"],
                        amount_inr=30000000, collateral_present=False)
    pack = io.BytesIO()
    with zipfile.ZipFile(pack, "w") as zf:
        zf.writestr("unsorted/scan_0412.pdf", fixture_file("scan_0412.pdf"))
    upload(client, rm, case_id, [*((n, fixture_file(n)) for n in PARTIAL), ("case-pack.zip", pack.getvalue())])
    run_jobs(root)
    return sign_in(client, ANALYST), case_id


def _published_types(root: Path) -> list[dict]:
    version_dir = root / "config_store" / "versions" / reader.published_version(root)["version"]
    return json.loads((version_dir / "user_document_types.json").read_text(encoding="utf-8"))["types"]


def test_a_type_made_on_a_document_keeps_its_file_name_in_the_published_section_not_the_file(
        client, published_data_root, user_types_file):
    # Arrange
    root = published_data_root
    analyst, case_id = _zipped_case(client, root)
    doc = _unknown(client, analyst, case_id)
    # Act
    _make(client, analyst, case_id, {**MADE, "document_id": doc["id"]})
    # Assert: the published section (data root) keeps the file's own name, not the archive's or the path inside it
    [published] = _published_types(root)
    assert published["made_from_file"] == "scan_0412.pdf"
    # Assert: the types file (in the repository) has no file name, under any key
    text = user_types_file.read_text(encoding="utf-8")
    [entry] = yaml.safe_load(text)["types"]
    assert list(entry) == FILE_ORDER and "made_from_file" not in entry
    assert "scan_0412" not in text
    # Assert: Administration (a reader of the configuration) is answered with the file name, and still no person stored
    [listed] = client.get("/api/user-document-types", headers=analyst).json()
    assert listed["made_from_file"] == "scan_0412.pdf" and set(listed) == SAVED_KEYS
    # Assert: nobody else is. The name can be another appraisal's borrower's: an appraisal's own list never carries
    # it, and a user who does not read the configuration is not given it by the full list either.
    assert [t["made_from_file"] for t in _offered(client, analyst, case_id)] == [None]
    [for_rm] = client.get("/api/user-document-types", headers=sign_in(client, RM)).json()
    assert for_rm["made_from_file"] is None and for_rm["name"] == MADE["name"]


def test_a_publish_from_the_files_keeps_the_published_file_name(client, published_data_root, user_types_file):
    # Arrange: a type saved on a document, then a type the file adds, so the publish makes a new version
    root = published_data_root
    analyst, case_id = _zipped_case(client, root)
    _make(client, analyst, case_id, {**MADE, "document_id": _unknown(client, analyst, case_id)["id"]})
    written = yaml.safe_load(user_types_file.read_text(encoding="utf-8"))["types"]
    user_types_file.write_text(writer.USER_TYPES_HEADER + yaml.safe_dump({"types": [*written, {
        "id": "UDT-FROMFILE0001", "product": "lap", "name": "Gift deed", "description": None, "fields": [],
        "saved_at": "2026-12-14T10:00:00+00:00"}]}, sort_keys=False), encoding="utf-8")
    before = reader.published_version(root)["version"]
    # Act
    record = writer.publish(data_root=root, author="test", note="from the files")
    listed = client.get("/api/user-document-types", headers=analyst).json()
    # Assert: a new version, the saved type with its file name from the published version, the file's type with none
    assert record["version"] != before and record["origin"] == "cli"
    assert [(t["name"], t["made_from_file"]) for t in _published_types(root)] == [
        ("Society share certificate", "scan_0412.pdf"), ("Gift deed", None)]
    assert [(t["name"], t["made_from_file"]) for t in listed] == [
        ("Society share certificate", "scan_0412.pdf"), ("Gift deed", None)]


def test_a_type_made_without_a_document_keeps_no_file_name(client, published_data_root, user_types_file):
    # Arrange
    root = published_data_root
    analyst = sign_in(client, ANALYST)
    case_id = _lap_case(client, root)
    # Act
    _make(client, analyst, case_id)
    # Assert
    [saved] = reader.load_user_document_types(root).types
    assert saved.made_from_file is None
    [entry] = yaml.safe_load(user_types_file.read_text(encoding="utf-8"))["types"]
    assert list(entry) == FILE_ORDER and "made_from_file" not in entry
    assert [t["made_from_file"] for t in _offered(client, analyst, case_id)] == [None]


def test_a_document_of_another_appraisal_is_refused_and_nothing_is_made(client, published_data_root):
    # Arrange
    root = published_data_root
    analyst, elsewhere = _zipped_case(client, root)
    other_doc = _unknown(client, analyst, elsewhere)
    case_id = _lap_case(client, root)
    version = reader.published_version(root)["version"]
    # Act
    response = client.post(f"/api/cases/{case_id}/document-types", json={**MADE, "document_id": other_doc["id"]},
                           headers=analyst)
    # Assert
    assert response.status_code == 404
    assert client.get(f"/api/cases/{case_id}/document-types", headers=analyst).json() == []
    assert reader.published_version(root)["version"] == version


def test_an_entry_saved_before_the_file_name_was_kept_still_loads(client, published_data_root, user_types_file):
    # Arrange: the types file as it was written before the file name was kept
    root = published_data_root
    user_types_file.write_text(writer.USER_TYPES_HEADER + yaml.safe_dump({"types": [
        {"id": "UDT-4B89BE7543CF", "product": "lap", "name": "test 1", "description": None,
         "fields": [{"name": "field_1", "hint": None}], "saved_at": "2026-12-14T07:00:48.271+00:00"}]},
        sort_keys=False), encoding="utf-8")
    # Act
    from_file = writer.load_authored_sections()["user_document_types"]
    writer.publish(data_root=root, author="test", note="from the files")
    listed = client.get("/api/user-document-types", headers=sign_in(client, ANALYST)).json()
    # Assert
    assert [(t.name, t.made_from_file) for t in from_file.types] == [("test 1", None)]
    assert [(t["name"], t["made_from_file"]) for t in listed] == [("test 1", None)]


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


@pytest.mark.parametrize("payload,said", [
    ({**MADE, "description": "x" * 501}, "at most 500 characters"),
    ({**MADE, "name": "Share\u202ecertificate"}, "plain text"),
    ({**MADE, "fields": [{"name": "Number", "hint": "the\u0000number"}]}, "plain text"),
    ({**MADE, "fields": [{"name": f"Field {i}"} for i in range(21)]}, "at most 20 fields"),
])
def test_what_a_person_types_for_a_type_is_bounded_and_plain(client, published_data_root, payload, said):
    # Arrange
    root = published_data_root
    case_id = _lap_case(client, root)
    before = reader.published_version(root)["version"]
    # Act
    response = client.post(f"/api/cases/{case_id}/document-types", json=payload, headers=sign_in(client, ANALYST))
    # Assert: refused whole, nothing made and nothing published
    assert response.status_code == 422 and said in response.json()["detail"]
    assert reader.published_version(root)["version"] == before and reader.load_user_document_types(root).types == []


def test_no_more_than_the_limit_of_types_is_saved_for_a_product(client, published_data_root, monkeypatch, caplog):
    # Arrange: the limit set to one, and one type saved
    from engine import admin_config
    monkeypatch.setattr(admin_config, "MAX_USER_TYPES", 1)
    root = published_data_root
    analyst = sign_in(client, ANALYST)
    case_id = _lap_case(client, root)
    _make(client, analyst, case_id)
    before = reader.published_version(root)["version"]
    # Act: a second type is still made for the appraisal
    with caplog.at_level(logging.WARNING):
        second = _make(client, analyst, case_id, {"name": "Gift deed", "fields": []})
    # Assert: it is not saved for the product, and the log says why
    assert second["name"] == "Gift deed"
    assert reader.published_version(root)["version"] == before
    assert [t.name for t in reader.load_user_document_types(root).types] == [MADE["name"]]
    assert "user-defined document types are saved for lap already" in caplog.text


def test_a_types_file_left_behind_is_mended_when_the_name_is_made_again(client, published_data_root, user_types_file):
    # Arrange: a save published its version, but the types file was lost before it was written
    root = published_data_root
    analyst = sign_in(client, ANALYST)
    _make(client, analyst, _lap_case(client, root))
    user_types_file.unlink()
    before = reader.published_version(root)["version"]
    # Act: the same name is made on another appraisal of the product
    _make(client, analyst, _lap_case(client, root, second=True))
    # Assert: nothing new is published, and the file again holds what is published
    assert reader.published_version(root)["version"] == before
    assert [e["name"] for e in yaml.safe_load(user_types_file.read_text(encoding="utf-8"))["types"]] == [MADE["name"]]
