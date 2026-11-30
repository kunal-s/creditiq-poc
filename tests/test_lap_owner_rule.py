"""Loan against property: an owner who is not an applicant (docs/lap-functional-requirements.md L-03.4;
test plan TC-L23). The case is still created; each such owner is a blocking login-stage item of the
property, asked in the query list, until the owner is an applicant on the case. Every name is fictional."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import RM, sign_in
from tests.test_lap_checklist import absent, applicant, body, checklist, create, items

ITEM = "lap_owner_to_join"


def _owned_by(*names: str, owners: list[str] | None = None) -> dict:
    place = {"city": "Pune", "pin": "411038", "other_owners": list(names)}
    if owners is not None:
        place["owners"] = owners
    return place


def test_a_case_with_an_owner_who_is_not_an_applicant_is_still_created(client: TestClient):
    payload = body([applicant("Meera Joshi", "salaried")], [_owned_by("Ramesh Kulkarni", owners=["a1"])])
    headers = sign_in(client, RM)
    response = client.post("/api/lap/cases", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    detail = client.get(f"/api/lap/cases/{response.json()['id']}", headers=headers).json()
    assert detail["properties"][0]["values"]["other_owners"] == ["Ramesh Kulkarni"]


def test_each_such_owner_is_a_blocking_login_item_of_the_property_with_a_request(client: TestClient):
    payload = body([applicant("Meera Joshi", "salaried")], [_owned_by("Ramesh Kulkarni", "Sunita Kulkarni")])
    headers, case_id = create(client, payload)
    r = checklist(client, headers, case_id)
    owners = {i["item_id"]: i for i in r["items"] if i["item_id"].startswith(f"{ITEM}:")}
    assert set(owners) == {f"{ITEM}:p1:ramesh-kulkarni", f"{ITEM}:p1:sunita-kulkarni"}
    item = owners[f"{ITEM}:p1:ramesh-kulkarni"]
    assert item["name"] == "Owner to join as co-applicant: Ramesh Kulkarni"
    assert (item["stage"], item["blocking"], item["status"]) == ("login", True, "missing")
    assert item["section"] == "Property 1 · Pune 411038"
    assert item["request"] == ("Joining form signed by Ramesh Kulkarni, owner of Property 1 (Pune 411038), "
                               "to join the application as a co-applicant")
    assert r["blocking_open"] >= 2 and r["gate_met"] is False


def test_the_request_is_in_the_query_list(client: TestClient):
    headers, case_id = create(client, body([applicant("Meera Joshi", "salaried")], [_owned_by("Ramesh Kulkarni")]))
    needed = [q["text"] for q in client.get(f"/api/cases/{case_id}/queries", headers=headers).json()
              if q["group"] == "documents_needed"]
    assert any(t.startswith("Joining form signed by Ramesh Kulkarni, owner of Property 1") for t in needed)


def test_a_property_without_such_an_owner_has_no_item(client: TestClient):
    headers, case_id = create(client, body([applicant("Meera Joshi", "salaried")]))
    r = checklist(client, headers, case_id)
    assert not [i for i in items(r) if i.startswith(ITEM)] and not [i for i in absent(r) if i.startswith(ITEM)]


def test_the_item_is_per_property(client: TestClient):
    places = [_owned_by("Ramesh Kulkarni"), {"city": "Mumbai", "other_owners": ["Ramesh Kulkarni"]}]
    headers, case_id = create(client, body([applicant("Meera Joshi", "salaried")], places))
    found = {i for i in items(checklist(client, headers, case_id)) if i.startswith(ITEM)}
    assert found == {f"{ITEM}:p1:ramesh-kulkarni", f"{ITEM}:p2:ramesh-kulkarni"}


def test_an_owner_who_is_an_applicant_by_name_is_not_applicable(client: TestClient):
    payload = body([applicant("Meera Joshi", "salaried"), applicant("Ramesh Kulkarni", "salaried", "co_applicant")],
                   [_owned_by("ramesh  kulkarni")])
    headers, case_id = create(client, payload)
    r = checklist(client, headers, case_id)
    assert not [i for i in items(r) if i.startswith(ITEM)]
    skipped = absent(r)[f"{ITEM}:p1:ramesh-kulkarni"]
    assert skipped["reason"] == "ramesh  kulkarni is an applicant on this case"


def test_the_form_refuses_names_that_are_not_names(client: TestClient):
    headers = sign_in(client, RM)
    for bad, field in (("Ramesh", "properties[0].other_owners"), (["A", "a"], "properties[0].other_owners"),
                       (["x" * 201], "properties[0].other_owners")):
        payload = body([applicant("Meera Joshi", "salaried")], [{"city": "Pune", "other_owners": bad}])
        response = client.post("/api/lap/cases", json=payload, headers=headers)
        assert response.status_code == 422, bad
        assert field in {i["field"] for i in response.json()["detail"]["invalid"]}, bad
