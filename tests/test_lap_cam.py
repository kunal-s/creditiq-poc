"""The loan against property memo (engine/lap/cam; docs/lap-functional-requirements.md L-29).

A LAP case's memo follows its own configured layout, not business banking's; it states the same figures as the norms
and the Income section, every figure read from a document cites its page, the eligibility lists each limit and the
one that binds, what is not on file is named, and the Word, PDF and Excel downloads serve it. Every name is
fictional."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from engine.configstore import reader
from engine.configstore.schema import LapCamLayout
from tests.conftest import ANALYST, RM, make_case, open_assessment, sign_in
from tests.test_lap_norms import _bureau, _case, _dob, _norms, _property, _slip
from tests.triangulation import add_doc

REPO = Path(__file__).resolve().parents[1]


def _layout() -> dict:
    return yaml.safe_load((REPO / "config" / "cam.yaml").read_text())["lap"]


def _memo(client: TestClient, root: Path, case_id: str) -> dict:
    open_assessment(root, case_id)
    response = client.get(f"/api/cases/{case_id}/cam", headers=sign_in(client, ANALYST))
    assert response.status_code == 200, response.text
    return response.json()


def _section(memo: dict, section_id: str) -> dict:
    return next(s for s in memo["sections"] if s["id"] == section_id)


def _facts(section: dict) -> dict[str, dict]:
    return {f["label"]: f["value"] for b in section["blocks"] if b["kind"] == "facts" for f in b["facts"]}


def _tables(section: dict) -> list[dict]:
    return [b["table"] for b in section["blocks"] if b["kind"] == "table"]


def _documented_case(client: TestClient, root: Path) -> str:
    """A salaried applicant with two slips, a bureau report with one live loan, and a property valued twice."""
    case_id = _case(client, root, properties=[_property(10_000_000)], loan_amount_inr=5_000_000)
    _dob(root, case_id, "1985-06-01")
    _slip(root, case_id, 220_000)
    _bureau(root, case_id, score=780, accounts=[{"lender": "Alpha Finance", "account_type": "Personal loan",
                                                 "status": "Active", "emi": 20_000}])
    for value in (9_000_000, 8_000_000):
        add_doc(root, case_id, "valuation_report", {"market_value": value, "residual_life_years": 40})
    return case_id


def test_a_loan_against_property_case_gets_its_own_memo_in_the_configured_order(client: TestClient,
                                                                                published_data_root: Path):
    # Arrange
    root = published_data_root
    case_id = _documented_case(client, root)
    layout = _layout()
    # Act
    memo = _memo(client, root, case_id)
    # Assert: the LAP layout, numbered, then the risks and the recommendation; nothing of business banking's
    assert memo["product"] == "lap" and memo["template_id"] == "lap"
    assert [s["title"] for s in memo["sections"]] == [s["title"] for s in layout["sections"]]
    assert [s["number"] for s in memo["sections"]] == list(range(1, len(layout["sections"]) + 1))
    assert memo["summary_title"] == "Risks and Mitigants" and memo["summary_number"] == len(layout["sections"]) + 1
    assert memo["recommendation_number"] == len(layout["sections"]) + 2
    assert "Borrower and Group Profile" not in {s["title"] for s in memo["sections"]}
    header = {f["label"]: f["value"]["text"] for f in memo["header"]}
    assert header["Product"] == "Loan against property" and header["Case ID"] == case_id
    assert header["Status"] == "Draft" and "Meera Joshi" in header["Applicants"]


def test_the_memo_states_the_norms_own_foir_and_loan_to_value(client: TestClient, published_data_root: Path):
    # Arrange
    root = published_data_root
    case_id = _documented_case(client, root)
    norms = _norms(root, case_id)
    # Act
    memo = _memo(client, root, case_id)
    glance = _facts(_section(memo, "lap-glance"))
    working = _facts(_section(memo, "lap-obligations"))
    # Assert: one figure everywhere, and the working's sum ends in the norm's result
    assert glance["FOIR"]["text"].startswith(norms["LN-07"]["actual_text"] + " · Met")
    assert glance["Loan to value"]["text"].startswith(norms["LN-08"]["actual_text"])
    assert working["With this case's figures"]["text"] == f"{norms['LN-07']['sum_text']} = {norms['LN-07']['actual_text']}"
    assert "FOIR grid" in working["Held to"]["text"]


def test_eligibility_lists_every_limit_and_marks_the_one_that_binds(client: TestClient, published_data_root: Path):
    # Arrange: INR 50 lakh asked; the lower valuation is INR 80 lakh, so loan to value allows INR 48 lakh
    root = published_data_root
    case_id = _documented_case(client, root)
    # Act
    section = _section(_memo(client, root, case_id), "lap-eligibility")
    # Assert
    rows = {r[0]["text"]: r for r in _tables(section)[0]["rows"]}
    assert list(rows) == ["Requested", "FOIR", "Loan to value (binding)", "Loan to income", "Product maximum"]
    assert rows["Loan to value (binding)"][1]["text"] == "60% × INR 80,00,000 value used"
    assert rows["Loan to value (binding)"][2]["text"] == "INR 48,00,000"
    facts = _facts(section)
    assert facts["Eligible loan"]["text"] == "INR 48,00,000, bound by loan to value"
    assert facts["Shortfall against the request"]["text"] == "INR 2,00,000"


def test_every_figure_read_from_a_document_cites_its_page(client: TestClient, published_data_root: Path):
    # Arrange
    root = published_data_root
    case_id = _documented_case(client, root)
    # Act
    memo = _memo(client, root, case_id)
    working = _tables(_section(memo, "lap-income"))[0]
    valuations = _tables(_section(memo, "lap-valuation"))[0]
    # Assert: a slip's figure names its document and page; each valuation's market value is cited
    read = [r for r in working["rows"] if r[2]["text"].startswith("Salary slip (")]
    assert read and all(r[1]["citations"] and r[1]["citations"][0]["page"] >= 1 for r in read)
    assert [r[2]["text"] for r in valuations["rows"]] == ["INR 90,00,000", "INR 80,00,000"]
    assert all(r[2]["citations"] for r in valuations["rows"])
    assert memo["sources"], "the memo lists the documents it cites"


def test_what_is_not_on_file_is_named_rather_than_judged(client: TestClient, published_data_root: Path):
    # Arrange: a case with no documents at all
    root = published_data_root
    case_id = _case(client, root, properties=[_property(10_000_000)], loan_amount_inr=5_000_000)
    # Act
    memo = _memo(client, root, case_id)
    glance = _section(memo, "lap-glance")
    # Assert
    assert _facts(glance)["FOIR"]["text"].startswith("Not assessed; still needed:")
    assert _facts(glance)["Eligible loan"]["text"].startswith("Not yet worked out; still needed:")
    assert "cannot be worked out yet; still needed:" in glance["blocks"][0]["paragraph"]["text"]
    assert all(s["blocks"] or s["empty"] for s in memo["sections"])


@pytest.mark.parametrize("fmt, starts", [("pdf", b"%PDF"), ("docx", b"PK"), ("xlsx", b"PK")])
def test_the_lap_memo_downloads_as_word_pdf_and_excel(client: TestClient, published_data_root: Path, fmt: str,
                                                      starts: bytes):
    # Arrange
    root = published_data_root
    case_id = _documented_case(client, root)
    open_assessment(root, case_id)
    # Act
    response = client.get(f"/api/cases/{case_id}/cam/download", params={"format": fmt},
                          headers=sign_in(client, ANALYST))
    # Assert
    assert response.status_code == 200, response.text
    assert response.content.startswith(starts)


def test_a_version_published_without_the_lap_memo_is_refused(client: TestClient, published_data_root: Path,
                                                             monkeypatch: pytest.MonkeyPatch):
    # Arrange: the configuration as published before the LAP memo existed
    root = published_data_root
    case_id = _case(client, root, properties=[_property(10_000_000)], loan_amount_inr=5_000_000)
    open_assessment(root, case_id)
    load = reader.load_cam
    monkeypatch.setattr(reader, "load_cam", lambda r: load(r).model_copy(update={"lap": None}))
    # Act
    response = client.get(f"/api/cases/{case_id}/cam", headers=sign_in(client, ANALYST))
    # Assert
    assert response.status_code == 503 and "loan against property memo" in response.json()["detail"]


def test_business_banking_memo_keeps_its_layout(client: TestClient, published_data_root: Path):
    # Arrange
    case_id = make_case(client, sign_in(client, RM), published_data_root)
    # Act
    response = client.get(f"/api/cases/{case_id}/cam", headers=sign_in(client, ANALYST))
    # Assert
    assert response.status_code == 200, response.text
    memo = response.json()
    assert memo["product"] == "bbg" and memo["header"] == []
    assert memo["sections"][0]["title"] == "Borrower and Group Profile"


def test_a_layout_drafting_a_part_twice_is_refused():
    raw = _layout()
    raw["sections"][1]["parts"] = raw["sections"][0]["parts"]
    with pytest.raises(ValidationError, match="each part id is used once"):
        LapCamLayout.model_validate(raw)


def _exposure(memo: dict) -> dict[str, str]:
    return {k: v["text"] for k, v in _facts(_section(memo, "lap-obligations")).items()}


def test_a_balance_transfer_leaves_the_loan_it_takes_over_out_of_the_exposure(client: TestClient,
                                                                              published_data_root: Path):
    # Arrange: the bureau lists the loan taken over and one other
    root = published_data_root
    case_id = _case(client, root, properties=[_property(10_000_000)], case_type="balance_transfer",
                    loan_amount_inr=3_000_000, existing_lender="Beta Housing Finance",
                    existing_outstanding_inr=2_900_000)
    _bureau(root, case_id, score=780, accounts=[
        {"lender": "Beta Housing Finance", "account_type": "Loan against property", "status": "Active",
         "emi": 35_000, "current_balance": 2_900_000},
        {"lender": "Alpha Finance", "account_type": "Personal loan", "status": "Active", "emi": 20_000,
         "current_balance": 400_000}])
    # Act
    exposure = _exposure(_memo(client, root, case_id))
    # Assert: only the loan that continues, then the new loan on top of it
    assert exposure["Live loans that continue"] == "1 loan, INR 4,00,000 outstanding"
    assert exposure["Taken over by this loan"] == "Beta Housing Finance, INR 29,00,000 (declared)"
    assert exposure["After disbursal"] == "INR 34,00,000"


def test_a_top_up_keeps_the_existing_loan_as_continuing(client: TestClient, published_data_root: Path):
    # Arrange: a top-up names its existing lender, but takes over nothing
    root = published_data_root
    case_id = _case(client, root, properties=[_property(10_000_000)], case_type="top_up",
                    loan_amount_inr=1_000_000, existing_lender="Beta Housing Finance",
                    existing_outstanding_inr=2_900_000)
    _bureau(root, case_id, score=780, accounts=[
        {"lender": "Beta Housing Finance", "account_type": "Loan against property", "status": "Active",
         "emi": 35_000, "current_balance": 2_900_000}])
    # Act
    memo = _memo(client, root, case_id)
    exposure = _exposure(memo)
    # Assert
    assert "Taken over by this loan" not in exposure
    assert exposure["After disbursal"] == "INR 39,00,000"
    assert "existing loan with Beta Housing Finance" in _facts(_section(memo, "lap-glance"))["Case type"]["text"]


def test_a_value_awaiting_review_is_not_used_for_the_eligibility(client: TestClient, published_data_root: Path):
    # Arrange
    root = published_data_root
    case_id = _case(client, root, properties=[_property(10_000_000)], loan_amount_inr=5_000_000)
    _slip(root, case_id, 220_000)
    add_doc(root, case_id, "valuation_report", {"market_value": 9_000_000}, pending={"market_value"})
    # Act
    facts = _facts(_section(_memo(client, root, case_id), "lap-eligibility"))
    # Assert
    assert facts["Eligible loan"]["text"].startswith("Not yet worked out (still needed:")
    assert "value awaiting review" in facts["Eligible loan"]["text"]
