"""Masking, cleaning, formulas and number reading: the helpers every answer leans on."""

from decimal import Decimal

import pytest

from assistant import formula, masking, numbers, untrusted


@pytest.mark.parametrize("raw, expected", [
    ("PAN ABCDE1234F", "PAN XXXXXX234F"),
    ("pan abcde 1234 f here", None),
    ("GSTIN 27ABCDE1234F1Z5", None),
    ("Aadhaar 2345 6789 0123", None),
    ("VID 1234567890123456", None),
])
def test_identity_numbers_are_masked(raw, expected):
    out = masking.sweep(raw)
    assert out != raw
    assert not any(token in out for token in ("ABCDE1234F", "abcde", "27ABCDE", "2345 6789", "1234567890123456"))
    if expected:
        assert out.startswith("PAN X")


def test_any_twelve_digits_are_masked_even_starting_with_0_or_1():
    assert masking.sweep("ref 1234 5678 9012") == "ref XXXX XXXX 9012"
    assert masking.sweep("ack 357204118290925") == "ack XXXXXX0925"           # 13 to 18 digits: kept to the last 4
    assert masking.sweep("ref 1234567890123456789") == "ref 1234567890123456789"  # 19 digits: no account is that long


def test_numbers_are_never_swept_and_mask_does_not_mutate():
    data = {"amount": 234567890123, "pan": "ABCDE1234F", "din": "01234567", "nested": [{"aadhaar": "234567890123"}]}
    out = masking.mask(data)
    assert out["amount"] == 234567890123
    assert out["din"] == "XXXX4567"
    assert "ABCDE1234F" not in str(out) and "234567890123" not in str(out["nested"])
    assert data["pan"] == "ABCDE1234F"


def test_untrusted_text_is_cleaned_and_cut():
    assert untrusted.clean("a\u200b\x00b\n\n  c", 50) == "ab c"
    assert untrusted.clean("x" * 30, 10).endswith("…")
    assert len(untrusted.clean("x" * 30, 10)) == 10
    assert untrusted.clean(None, 10) is None


@pytest.mark.parametrize("text, expected", [
    ("(a - b) / c", Decimal(2)), ("-a + b", Decimal(-6)), ("a * 2 / (b - 1)", Decimal(9)),
])
def test_formula_evaluates(text, expected):
    assert formula.evaluate(text, {"a": Decimal(9), "b": Decimal(3), "c": Decimal(3)}) == expected


@pytest.mark.parametrize("text", ["a ** 2", "__import__('os')", "a; b", "1e5 * a", "a.b", "a +", "(a", "", "x" * 201])
def test_formula_refuses_anything_but_arithmetic(text):
    with pytest.raises(formula.FormulaError):
        formula.evaluate(text, {"a": Decimal(1), "b": Decimal(1)})


def test_formula_zero_denominator_and_missing_name():
    with pytest.raises(formula.ZeroDenominator):
        formula.evaluate("a / b", {"a": Decimal(1), "b": Decimal(0)})
    assert formula.evaluate("a / zz", {"a": Decimal(1)}) is None
    assert formula.names("pbit / finance_costs") == ["pbit", "finance_costs"]


def test_numbers_are_read_with_unit_and_decimals():
    found = numbers.find("Sales were ₹4.10 cr, margin 12.5%, cover 1.34x over 90 days in FY2026 (Rs 1,20,000).")
    got = [(f.value, f.unit, f.decimals) for f in found]
    assert (Decimal("4.10"), "cr", 2) in got
    assert (Decimal("12.5"), "%", 1) in got
    assert (Decimal("1.34"), "x", 2) in got
    assert (Decimal("90"), "days", 0) in got
    assert (Decimal("-120000"), "rupee", 0) in got and found[-1].bracketed
    assert all(f.value != 2026 for f in found)
    assert [f.unit for f in numbers.find("margin 12.5% in March 2026")] == ["%"]
    assert [p for _, p in numbers.periods("margin 12 in Sept 2025")] == ["2025-09"]


def test_case_ids_dates_and_d_numbers_are_not_numbers():
    text = "Case BBG-2026-000101, on 2026-03-31, page 4 of D3, pages 2-3, month 2025-10, FY2025-26."
    assert numbers.find(text, r"(?<![A-Za-z0-9])(?:BBG|LAP)-\d{4}-\d{6}(?![0-9])") == []


def test_periods_and_rounding():
    assert [p for _, p in numbers.periods("FY2025-26 and 2026-09 and FY2024")] == ["FY2026", "2026-09", "FY2024"]
    assert numbers.rounds_to(Decimal("1.3399"), Decimal("1.34"), 2)
    assert not numbers.rounds_to(Decimal("1.33"), Decimal("1.34"), 2)
    assert numbers.rounds_to(Decimal("1003"), Decimal("1000"), 0)


@pytest.mark.parametrize("raw, expected", [
    ("PAN card (02_PAN_Card_R.pdf)", "PAN card"), ("see scan 0042.JPG here", "see scan a file here"),
    ("Statement [bank-stmt.xlsx]", "Statement"), ("ratio 1.34x and 3.5 cr", "ratio 1.34x and 3.5 cr"),
    ("mail a.b@c.pdf.com", "mail a.b@c.pdf.com"), ("Read report.pdf.", "Read a file."),
])
def test_file_names_are_never_sent(raw, expected):
    assert untrusted.clean(raw, 200) == expected


@pytest.mark.parametrize("label, name", [("FY 2024-25", "FY2025"), ("FY2025", "FY2025"), ("2024-25", "FY2025"),
                                         ("FY25", "FY2025"), ("FY 2026-27", "FY2027"), ("Year 1", "Year 1")])
def test_year_names(label, name):
    from assistant.years import fy_name
    assert fy_name(label) == name


@pytest.mark.parametrize("text, expected", [
    ("a/(b-c)+d", ["a", "b", "c", "d"]), ("(a-b)/(c-d)*100", ["a", "b", "c", "d"]), ("(a/(b-c))", ["a", "b", "c"]),
    ("a - a / (b - b)", ["a", "b"]),
])
def test_names_never_evaluate(text, expected):
    assert formula.names(text) == expected


def test_a_written_division_by_zero_is_a_formula_error():
    with pytest.raises(formula.FormulaError):
        formula.names("a / 0")
