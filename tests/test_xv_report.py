"""The cross-verification report of a case store (engine/scoring.py): the baseline every Part B change is
compared with."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from engine import cli, scoring
from tests.conftest import ANALYST, make_case, sign_in
from tests.triangulation import bank


def _case(client: TestClient, root: Path, borrower: str = "Kestrel Tools Pvt Ltd") -> str:
    analyst = sign_in(client, ANALYST)
    case_id = make_case(client, analyst, root, borrower=borrower)
    bank(root, case_id, [
        {"date": "2025-04-05", "description": "NEFT CR ORCHID TRADERS", "credit": 400_000},
        {"date": "2025-04-06", "description": "LOAN DISBURSAL TL 7781", "credit": 2_500_000},
        {"date": "2025-05-05", "description": "NACH DR LOTUSCREST FINANCE EMI", "debit": 50_000},
    ])
    return case_id


def test_a_refreshed_store_reports_each_case_with_its_checks_credits_and_entities(client: TestClient,
                                                                                  published_data_root: Path):
    case_id = _case(client, published_data_root)
    out = scoring.report(published_data_root, refresh=True, label="t")
    assert out["cases"] == 1 and out["errors"] == {} and out["refreshed"]
    case = out["per_case"][0]
    assert case["case_id"] == case_id and case["product"] == "bbg"
    assert case["bank"]["credits_by_category"]["customer_receipt"] == {"count": 1, "amount": 400_000}
    assert case["bank"]["credits_by_category"]["loan_disbursal"]["amount"] == 2_500_000
    assert (case["bank"]["gross"], case["bank"]["business"]) == (2_900_000, 400_000)
    assert any(a["statement"] for a in case["entities"]["accounts"])
    # Every check that ran is counted per case and across the store, by outcome.
    assert sum(case["findings"]["outcomes"].values()) == sum(sum(v.values()) for v in out["per_check"].values())
    assert set(out["outcomes"]) <= set(scoring.OUTCOMES)


def test_a_case_that_fails_is_reported_with_its_error_and_the_others_still_run(
        client: TestClient, published_data_root: Path, monkeypatch: pytest.MonkeyPatch):
    first, second = _case(client, published_data_root), _case(client, published_data_root, "Heron Castings Pvt Ltd")
    real = scoring.pipeline.refresh_case

    def refresh(conn, root, case_id, **kw):
        if case_id == first:
            raise ValueError("unreadable fact")
        return real(conn, root, case_id, **kw)

    monkeypatch.setattr(scoring.pipeline, "refresh_case", refresh)
    out = scoring.report(published_data_root, refresh=True, label="t")
    assert out["errors"] == {first: "ValueError: unreadable fact"}
    assert next(c for c in out["per_case"] if c["case_id"] == second)["findings"]


def test_compare_lists_what_moved():
    base = {"outcomes": {"fail": 3, "pass": 5}, "per_check": {"VF-05": {"fail": 2}},
            "per_case": [{"case_id": "C1", "bank": {"business": 100}, "findings": {"checks": {"VF-05": {"outcomes": {"fail": 1}}}}}]}
    new = {"outcomes": {"fail": 2, "pass": 6}, "per_check": {"VF-05": {"fail": 1, "pass": 1}},
           "per_case": [{"case_id": "C1", "bank": {"business": 80}, "findings": {"checks": {"VF-05": {"outcomes": {"pass": 1}}}}}]}
    assert scoring.compare(base, new) == [
        "total fail: 3 -> 2", "total pass: 5 -> 6", "VF-05 fail: 2 -> 1", "VF-05 pass: 0 -> 1",
        "C1 business credits: 100 -> 80", "C1 no longer fails VF-05",
    ]
    assert scoring.compare(base, base) == []


def test_refresh_is_refused_on_the_default_data_root(capsys: pytest.CaptureFixture):
    assert cli.main(["xv", "report", "--refresh", "--data-root", cli.DEFAULT_DATA_ROOT]) == 2
    assert "test copy" in capsys.readouterr().err
