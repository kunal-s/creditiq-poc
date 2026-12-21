"""The statements a financial statements document must carry (engine/completeness.py `Evaluator.sections`, F-13.2):
judged across the parts of one file, so a page the reader split off on its own (an accountant's certificate) is not
reported as missing the balance sheet the rest of the file carries."""

from __future__ import annotations

from types import SimpleNamespace

from engine.completeness import Doc, Evaluator

REQUIRED = ["balance_sheet", "profit_and_loss"]


def _doc(doc_id: str, file_id: str, sections: list[str]) -> Doc:
    row = {"id": doc_id, "file_id": file_id, "archive_path": None, "original_name": f"{file_id}.pdf",
           "status": "accepted", "page_from": 1, "defects": "[]", "period": None, "instance_key": "FY2026"}
    fields = {f"{s}[total]": (1000, 2) for s in sections}
    return Doc(row=row, types=["audited_financial_statements"], fields=fields)


def _problems(docs: list[Doc]) -> list[str]:
    evaluator = SimpleNamespace(_doc_name=lambda d: d.label)
    return [d.text for d in Evaluator.sections(evaluator, docs, REQUIRED)]


def test_a_certificate_page_split_off_is_not_missing_the_statements_its_file_carries():
    # Arrange: the accountant's certificate page and the statements, read as two documents of one file
    cover, statements = _doc("d1", "f1", []), _doc("d2", "f1", REQUIRED)
    # Act / Assert
    assert _problems([cover, statements]) == []


def test_a_file_without_the_statements_is_still_asked_for_them():
    # Arrange: the certificate alone, and another file's full statements
    cover, other = _doc("d1", "f1", []), _doc("d2", "f2", REQUIRED)
    # Act
    problems = _problems([cover, other])
    # Assert
    assert len(problems) == 1 and "balance sheet" in problems[0].lower()
