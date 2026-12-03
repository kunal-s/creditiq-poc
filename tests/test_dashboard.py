"""The opening Workbench, one page at a time (GET /api/dashboard, GET /api/dashboard/readiness)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from engine import db
from tests.conftest import ANALYST, RM, new_case, sign_in


#: Names far enough apart that the duplicate-borrower check lets each through.
NAMES = ["Asterion Tools", "Brightfield Agro", "Calloway Dyes", "Dunmore Textiles", "Everline Plastics", "Fenwick Foods",
         "Galloway Metals", "Hartwell Paper", "Ironbridge Cables", "Juniper Ceramics", "Kestrel Valves", "Larkspur Glass",
         "Moorgate Polymers", "Northcote Spices"]
_made = {"n": 0}


def _cases(client: TestClient, headers: dict, n: int, root: Path) -> list[str]:
    """`n` cases, each created a minute after the one before (the Workbench lists the newest first)."""
    ids = []
    for _ in range(n):
        k = _made["n"] = _made["n"] + 1
        r = client.post("/api/cases", json=new_case(borrower=f"{NAMES[k % len(NAMES)]} Pvt Ltd"), headers=headers)
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
        _set(root, "UPDATE cases SET created_at = ? WHERE id = ?", f"2026-12-02T{k // 60:02d}:{k % 60:02d}:00+00:00", ids[-1])
    return ids


def _set(root: Path, sql: str, *args) -> None:
    conn = db.connect(root)
    try:
        conn.execute(sql, args)
        conn.commit()
    finally:
        conn.close()


def _review_item(root: Path, case_id: str, n: int) -> None:
    for i in range(n):
        _set(root, "INSERT INTO review_items (id, case_id, kind, ref, summary, created_at) VALUES (?, ?, 'field', ?, 's', ?)",
             f"RI-{case_id}-{i}", case_id, f"ref-{i}", "2026-12-02T00:00:00Z")


def test_dashboard_pages_through_cases_newest_first(client: TestClient, published_data_root: Path):
    rm = sign_in(client, RM)
    ids = _cases(client, rm, 12, published_data_root)
    newest_first = list(reversed(ids))

    first = client.get("/api/dashboard", params={"limit": 5}, headers=rm).json()
    assert [c["id"] for c in first["items"]] == newest_first[:5]
    assert (first["total"], first["offset"], first["limit"], first["cases"], first["in_progress"]) == (12, 0, 5, 12, 12)
    assert first["borrowers"] == 12

    last = client.get("/api/dashboard", params={"limit": 5, "offset": 10}, headers=rm).json()
    assert [c["id"] for c in last["items"]] == newest_first[10:]
    assert last["total"] == 12

    beyond = client.get("/api/dashboard", params={"limit": 5, "offset": 40}, headers=rm).json()
    assert beyond["items"] == [] and beyond["total"] == 12


def test_dashboard_rows_are_the_case_list_rows(client: TestClient, published_data_root: Path):
    rm = sign_in(client, RM)
    _cases(client, rm, 3, published_data_root)
    page = client.get("/api/dashboard", headers=rm).json()
    assert page["items"] == client.get("/api/cases", headers=rm).json()


def test_dashboard_filters_by_stage_owner_and_open_review_items(client: TestClient, published_data_root: Path):
    rm = sign_in(client, RM)
    analyst = sign_in(client, ANALYST)
    mine = _cases(client, analyst, 2, published_data_root)
    theirs = _cases(client, rm, 2, published_data_root)
    _set(published_data_root, "UPDATE cases SET stage = 'Completed' WHERE id = ?", theirs[0])
    _review_item(published_data_root, mine[0], 2)
    _review_item(published_data_root, theirs[1], 1)

    every = client.get("/api/dashboard", headers=analyst).json()
    # No stage: every case not completed; the counts cover every case the analyst may see.
    assert {c["id"] for c in every["items"]} == {*mine, theirs[1]}
    assert (every["cases"], every["in_progress"], every["open_review_items"]) == (4, 3, 3)
    assert {s["stage"]: s["count"] for s in every["stages"]} == {"Intake": 3, "Completed": 1}

    done = client.get("/api/dashboard", params={"stage": "Completed"}, headers=analyst).json()
    assert [c["id"] for c in done["items"]] == [theirs[0]]

    own = client.get("/api/dashboard", params={"mine": True}, headers=analyst).json()
    assert {c["id"] for c in own["items"]} == set(mine)

    flagged = client.get("/api/dashboard", params={"review": True}, headers=analyst).json()
    assert {c["id"] for c in flagged["items"]} == {mine[0], theirs[1]}
    # Most open review items first; the review queue's cases are named.
    assert [c["id"] for c in every["attention"]] == [mine[0], theirs[1]] and every["flagged"] == 2
    assert every["names"][mine[0]] == every["attention"][0]["borrower"]


def test_an_rm_sees_only_their_own_cases(client: TestClient, published_data_root: Path):
    rm = sign_in(client, RM)
    analyst = sign_in(client, ANALYST)
    _cases(client, analyst, 2, published_data_root)
    own = _cases(client, rm, 1, published_data_root)
    page = client.get("/api/dashboard", headers=rm).json()
    assert [c["id"] for c in page["items"]] == own
    assert page["cases"] == 1 and set(page["names"]) == set(own)


def test_dashboard_page_size_is_bounded(client: TestClient):
    rm = sign_in(client, RM)
    assert client.get("/api/dashboard", params={"limit": 0}, headers=rm).status_code == 422
    assert client.get("/api/dashboard", params={"limit": 101}, headers=rm).status_code == 422
    assert client.get("/api/dashboard", params={"offset": -1}, headers=rm).status_code == 422


def test_dashboard_readiness_counts_the_cases_in_progress(client: TestClient, published_data_root: Path):
    rm = sign_in(client, RM)
    ids = _cases(client, rm, 3, published_data_root)
    _set(published_data_root, "UPDATE cases SET stage = 'Completed' WHERE id = ?", ids[0])
    counts = client.get("/api/dashboard/readiness", headers=rm).json()
    singles = [client.get(f"/api/cases/{i}/checklist", headers=rm).json() for i in ids[1:]]
    assert counts == {
        "in_progress": 2,
        "ready": sum(1 for s in singles if s["ready_for_credit"]),
        "blocking": sum(s["blocking_open"] for s in singles),
    }


def test_dashboard_needs_a_session(client: TestClient):
    assert client.get("/api/dashboard").status_code == 401
    assert client.get("/api/dashboard/readiness").status_code == 401
