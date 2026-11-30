"""Read-only administration and audit views."""

from fastapi.testclient import TestClient

from tests.conftest import ANALYST, RM, new_case, sign_in


def test_rm_cannot_read_administration_or_audit(client: TestClient):
    rm = sign_in(client, RM)
    for path in ("/api/config/versions", "/api/users", "/api/audit"):
        assert client.get(path, headers=rm).status_code == 403


def test_config_versions_list_the_published_version_as_current(client: TestClient):
    headers = sign_in(client, ANALYST)
    versions = client.get("/api/config/versions", headers=headers).json()
    assert len(versions) == 1
    assert versions[0]["current"] is True
    assert versions[0]["prior_version"] is None
    assert versions[0]["sections_changed"], "the first version changes every section"
    assert versions[0]["version"] == client.get("/api/config/version", headers=headers).json()["version"]


def test_user_directory_has_roles_and_permissions(client: TestClient):
    headers = sign_in(client, ANALYST)
    users = client.get("/api/users", headers=headers).json()
    roles = {u["role"] for u in users}
    assert {"rm", "analyst", "credit-manager"} <= roles
    rm = next(u for u in users if u["role"] == "rm")
    assert "case.create" in rm["permissions"] and "config.read" not in rm["permissions"]


def test_audit_trail_shows_actions_newest_first_and_filters(client: TestClient):
    headers = sign_in(client, ANALYST)
    assert client.post("/api/cases", json=new_case(), headers=headers).status_code in (200, 201)
    page = client.get("/api/audit", headers=headers).json()
    actions = [e["action"] for e in page["entries"]]
    assert "session.signed_in" in actions and "case.created" in actions
    seqs = [e["seq"] for e in page["entries"]]
    assert seqs == sorted(seqs, reverse=True)
    assert page["entries"][0]["actor_name"]
    only = client.get("/api/audit", params={"action": "case.created"}, headers=headers).json()
    assert {e["action"] for e in only["entries"]} == {"case.created"}
    paged = client.get("/api/audit", params={"limit": 1}, headers=headers).json()
    assert len(paged["entries"]) == 1 and paged["next_before"] == paged["entries"][0]["seq"]


def test_case_trail_lists_one_case_newest_first_for_anyone_who_can_open_it(client: TestClient):
    rm = sign_in(client, RM)
    mine = client.post("/api/cases", json=new_case(), headers=rm).json()["id"]
    client.post(f"/api/cases/{mine}/messages", headers=rm, json={
        "to": "accounts@example.com", "subject": "Documents needed", "body": "Please send them.", "idempotency_key": "k1"})
    analyst = sign_in(client, ANALYST)
    other = client.post("/api/cases", json=new_case(borrower="Other Works Pvt Ltd"), headers=analyst).json()["id"]

    trail = client.get(f"/api/cases/{mine}/trail", headers=rm).json()  # the RM reads it without audit.read
    actions = [e["action"] for e in trail["entries"]]
    assert actions[0] == "message.send" and "case.created" in actions and "session.signed_in" not in actions
    assert trail["entries"][0]["detail"]["to"] == "accounts@example.com"
    assert trail["entries"][0]["actor_name"] and {e["case_id"] for e in trail["entries"]} == {mine}
    assert all("file_names" not in e["detail"] for e in trail["entries"] if "files" not in e["detail"])
    paged = client.get(f"/api/cases/{mine}/trail", params={"limit": 1}, headers=rm).json()
    assert len(paged["entries"]) == 1 and paged["next_before"] == paged["entries"][0]["seq"]
    # An RM sees only their own cases, so another's trail is not found.
    assert client.get(f"/api/cases/{other}/trail", headers=rm).status_code == 404


def test_case_trail_names_the_files_an_upload_listed(client: TestClient, published_data_root):
    from tests.conftest import fixture_file, make_case, upload

    rm = sign_in(client, RM)
    case_id = make_case(client, rm, published_data_root, borrower="Trailmark Castings Pvt Ltd")
    upload(client, rm, case_id, [("pan.pdf", fixture_file("Tarun Velankar PAN.pdf"))])
    entry = next(e for e in client.get(f"/api/cases/{case_id}/trail", headers=rm).json()["entries"]
                 if e["action"] == "files.uploaded")
    assert entry["detail"]["file_names"] == ["pan.pdf"]
