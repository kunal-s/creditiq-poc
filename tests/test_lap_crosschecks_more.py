"""Loan against property checks XL-08 (GST turnover), XL-17 (valuation variance) and XL-18 (the same property on
another case): pass, fail, incomplete, not applicable and a value awaiting review. Every name is fictional."""

from __future__ import annotations

import calendar
import itertools

from engine import db
from tests.lap_xv import add_doc, applicant, bank, months, new_case, run

NAME = "Meera Joshi"
BANK_SCOPE = f"{NAME} · bank credits"
RETURN_SCOPE = f"{NAME} · income tax return"
PROPERTY = "Property 1 (Pune 411038)"
WINDOW = months((2025, 12), 12)
FY = months((2025, 4), 12)


def _period(ym: str) -> str:
    year, month = ym.split("-")
    return f"{calendar.month_name[int(month)]} {year}"


_count = itertools.count(1)
PANS: dict[str, tuple[str, str]] = {}
"""Each case's applicant's PAN and GSTIN: a PAN is on one case only."""


def _ids() -> tuple[str, str]:
    pan = f"ABCDE{1000 + next(_count)}F"
    return pan, f"27{pan}1Z5"


def _business(client, root, **extra) -> str:
    pan, gstin = _ids()
    case_id = new_case(client, root, [applicant(NAME, "senp", pan=pan, gstin=gstin, monthly_income_inr=50_000, **extra)])
    PANS[case_id] = (pan, gstin)
    return case_id


def _gst(root, case_id, window: list[str], monthly: int = 500_000, rate: float = 0, **extra) -> None:
    """GSTR-3B for each month; `rate`: the tax charged on the taxable value (half CGST, half SGST)."""
    for ym in window:
        row = {"description": "(a) Outward taxable supplies", "taxable_value": monthly}
        if rate:
            row |= {"igst": 0, "cgst": round(monthly * rate / 2), "sgst": round(monthly * rate / 2)}
        add_doc(root, case_id, "gstr_3b", {
            "gstin": PANS[case_id][1], "legal_name": NAME, "tax_period": _period(ym),
            "outward_supplies": [row], **extra})


def _credits(root, case_id, window: list[str], monthly: int = 500_000) -> str:
    last = window[-1]
    year, month = (int(x) for x in last.split("-"))
    return bank(root, case_id, [{"date": f"{ym}-15", "description": "NEFT CR CUSTOMER RECEIPT", "credit": monthly}
                                for ym in window], start=f"{window[0]}-01",
                end=f"{last}-{calendar.monthrange(year, month)[1]}", holder=NAME)


def _return(root, case_id, turnover: int = 6_000_000) -> str:
    return add_doc(root, case_id, "income_tax_return", {
        "pan": PANS[case_id][0], "assessment_year": "2026-27", "total_income": 600_000,
        "income_computation": [{"particulars": "Gross receipts", "amount": turnover}]})


# --- XL-08 ---


def test_gst_against_the_banks_credits_over_the_months_the_returns_cover(client, published_data_root):
    root = published_data_root
    case_id = _business(client, root)
    _gst(root, case_id, WINDOW)
    _credits(root, case_id, WINDOW)
    assert run(root, case_id)[("XL-08", BANK_SCOPE)]["outcome"] == "pass"
    other = _business(client, root)
    _gst(root, other, WINDOW)
    _credits(root, other, WINDOW, 300_000)
    found = run(root, other)[("XL-08", BANK_SCOPE)]
    assert found["outcome"] == "fail" and found["amount"] == 2_400_000
    assert "Dec 2025 to Nov 2026" in found["explanation"] and found["query"]


def test_the_bank_is_held_against_gst_with_the_tax_customers_paid(client, published_data_root):
    """A trader at 18%: customers pay the taxable value and the tax, so the bank's credits are held against the
    gross figure; the return's turnover, which leaves tax out, against the taxable value."""
    root = published_data_root
    case_id = _business(client, root)
    _gst(root, case_id, WINDOW, rate=0.18)
    _credits(root, case_id, WINDOW, 590_000)
    found = run(root, case_id)[("XL-08", BANK_SCOPE)]
    assert found["outcome"] == "pass" and found["sides"][0]["value"] == 590_000 * 12
    other = _business(client, root)
    _gst(root, other, WINDOW, rate=0.18)
    _credits(root, other, WINDOW, 500_000)
    found = run(root, other)[("XL-08", BANK_SCOPE)]
    assert found["outcome"] == "fail" and found["amount"] == 1_080_000, "credits at the taxable value alone are short"
    year = _business(client, root)
    _gst(root, year, FY, rate=0.18)
    _return(root, year)
    assert run(root, year)[("XL-08", RETURN_SCOPE)]["outcome"] == "pass", "the return's turnover excludes tax"


def test_gst_against_the_bank_is_incomplete_with_the_months_missing_named(client, published_data_root):
    root = published_data_root
    case_id = _business(client, root)
    _gst(root, case_id, WINDOW)
    _credits(root, case_id, WINDOW[:8])
    found = run(root, case_id)[("XL-08", BANK_SCOPE)]
    assert found["outcome"] == "incomplete"
    assert "Business credits in bank statements cover 8 of 12 months" in found["explanation"]
    assert "Aug 2026 not on file" in found["explanation"], "the appraisal date is 29 September 2026"
    short = _business(client, root)
    _gst(root, short, WINDOW[:7])
    _credits(root, short, WINDOW)
    found = run(root, short)[("XL-08", BANK_SCOPE)]
    assert found["outcome"] == "incomplete" and "GST outward supplies cover 7 of 12 months" in found["explanation"]


def test_gst_against_the_return_over_the_financial_year(client, published_data_root):
    root = published_data_root
    case_id = _business(client, root)
    _gst(root, case_id, FY)
    _return(root, case_id)
    assert run(root, case_id)[("XL-08", RETURN_SCOPE)]["outcome"] == "pass"
    other = _business(client, root)
    _gst(root, other, FY, 300_000)
    _return(root, other)
    found = run(root, other)[("XL-08", RETURN_SCOPE)]
    assert found["outcome"] == "fail" and "FY 2025-26" in found["explanation"]


def test_gst_that_does_not_cover_the_return_year_is_incomplete(client, published_data_root):
    root = published_data_root
    case_id = _business(client, root)
    _gst(root, case_id, WINDOW)
    _return(root, case_id)
    found = run(root, case_id)[("XL-08", RETURN_SCOPE)]
    assert found["outcome"] == "incomplete" and "GST outward supplies cover 4 of 12 months" in found["explanation"]
    assert "Apr 2025 to Nov 2025 not on file" in found["explanation"]


def test_gst_is_not_applicable_without_returns_and_incomplete_when_unread(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [applicant(NAME, "senp", pan="ABCDE9999F", monthly_income_inr=50_000)])
    found = run(root, case_id)
    assert found[("XL-08", BANK_SCOPE)]["outcome"] == "not_applicable"
    assert "no GSTIN" in found[("XL-08", BANK_SCOPE)]["explanation"]
    unread = _business(client, root)
    add_doc(root, unread, "gstr_3b", {"gstin": PANS[unread][1], "tax_period": "December 2025"})
    assert run(root, unread)[("XL-08", BANK_SCOPE)]["outcome"] == "incomplete"


def test_a_gst_figure_awaiting_review_makes_the_comparison_incomplete(client, published_data_root):
    root = published_data_root
    case_id = _business(client, root)
    for ym in FY:
        add_doc(root, case_id, "gstr_3b", {
            "gstin": PANS[case_id][1], "tax_period": _period(ym),
            "outward_supplies": [{"description": "(a) Outward taxable supplies", "taxable_value": 500_000}]},
                pending={"outward_supplies[0].taxable_value"})
    _return(root, case_id)
    assert run(root, case_id)[("XL-08", RETURN_SCOPE)]["outcome"] == "incomplete"


# --- XL-17 ---


def _valuation(root, case_id, value: int) -> str:
    return add_doc(root, case_id, "valuation_report", {"market_value": value, "valuer": "Fictional Valuers"})


def _owner(client, root) -> str:
    return new_case(client, root, [applicant(NAME, "salaried", pan=_ids()[0])])


def test_two_valuations_within_the_variance_pass_and_beyond_it_fail(client, published_data_root):
    root = published_data_root
    case_id = _owner(client, root)
    _valuation(root, case_id, 32_350_000)
    _valuation(root, case_id, 31_125_000)
    found = run(root, case_id)[("XL-17", PROPERTY)]
    assert found["outcome"] == "pass" and "3.8%" in found["explanation"]
    other = _owner(client, root)
    _valuation(root, other, 32_350_000)
    _valuation(root, other, 25_000_000)
    found = run(root, other)[("XL-17", PROPERTY)]
    assert found["outcome"] == "fail" and found["amount"] == 7_350_000 and "22.7%" in found["explanation"]


def test_one_valuation_has_nothing_to_compare_and_an_unread_one_is_incomplete(client, published_data_root):
    root = published_data_root
    case_id = _owner(client, root)
    _valuation(root, case_id, 32_350_000)
    assert run(root, case_id)[("XL-17", PROPERTY)]["outcome"] == "not_applicable"
    unread = _owner(client, root)
    _valuation(root, unread, 32_350_000)
    add_doc(root, unread, "valuation_report", {"valuer": "Fictional Valuers"})
    assert run(root, unread)[("XL-17", PROPERTY)]["outcome"] == "incomplete"


def test_a_valuation_awaiting_review_makes_the_variance_incomplete(client, published_data_root):
    root = published_data_root
    case_id = _owner(client, root)
    _valuation(root, case_id, 32_350_000)
    add_doc(root, case_id, "valuation_report", {"market_value": 20_000_000}, pending={"market_value"})
    assert run(root, case_id)[("XL-17", PROPERTY)]["outcome"] == "incomplete"


def test_no_valuation_report_is_named_when_the_checklist_expects_one(client, published_data_root):
    root = published_data_root
    found = run(root, _owner(client, root))[("XL-17", PROPERTY)]
    assert found["outcome"] == "incomplete" and found["missing"]


# --- XL-18 ---


def _tax(root, case_id, number: str = "PTN-4471-209") -> str:
    return add_doc(root, case_id, "property_tax_receipt", {"property_id": number, "assessee_name": NAME})


def test_the_same_property_tax_number_on_another_case_fails_and_names_it(client, published_data_root):
    root = published_data_root
    first = _owner(client, root)
    _tax(root, first)
    second = _owner(client, root)
    _tax(root, second)
    found = run(root, second)[("XL-18", PROPERTY)]
    assert found["outcome"] == "fail" and first in found["explanation"]
    assert "property tax number PTN-4471-209" in " ".join(s["value"] or "" for s in found["sides"])
    compared = found["detail"]["rows"][0]
    assert compared["label"] == "Other appraisals compared" and first in compared["cells"][1]


def test_another_branchs_case_is_not_named(client, published_data_root):
    root = published_data_root
    first = _owner(client, root)
    _tax(root, first)
    conn = db.connect(root)
    try:
        conn.execute("UPDATE cases SET created_by = 'someone-else' WHERE id = ?", (first,))
        conn.commit()
    finally:
        conn.close()
    second = _owner(client, root)
    _tax(root, second)
    found = run(root, second)[("XL-18", PROPERTY)]
    text = found["explanation"] + str(found["detail"]) + str(found["sides"]) + (found["query"] or "")
    assert found["outcome"] == "fail" and "another appraisal" in found["explanation"] and first not in text


def test_the_deed_registration_number_and_the_pin_with_the_unit_are_keys_too(client, published_data_root):
    root = published_data_root
    first = _owner(client, root)
    add_doc(root, first, "property_title", {"registration_number": "PUN-7/2019/5521"})
    add_doc(root, first, "valuation_report", {"property_address": "Flat No. 402, Orchid Heights, Pune 411038"})
    deed = _owner(client, root)
    add_doc(root, deed, "property_title", {"registration_number": "PUN-7/2019/5521"})
    assert "deed registration number" in run(root, deed)[("XL-18", PROPERTY)]["explanation"]
    unit = _owner(client, root)
    add_doc(root, unit, "valuation_report", {"property_address": "Flat 402, Orchid Heights, Pune 411038"})
    assert "PIN code and unit" in run(root, unit)[("XL-18", PROPERTY)]["explanation"]
    elsewhere = _owner(client, root)
    add_doc(root, elsewhere, "valuation_report", {"property_address": "Flat No. 402, Lake View, Pune 411045"})
    assert run(root, elsewhere)[("XL-18", PROPERTY)]["outcome"] == "pass", "a unit number alone is not a key"


def test_a_property_on_no_other_case_passes_and_records_what_it_compared(client, published_data_root):
    root = published_data_root
    _owner(client, root)
    case_id = _owner(client, root)
    _tax(root, case_id, "PTN-9000-001")
    found = run(root, case_id)[("XL-18", PROPERTY)]
    assert found["outcome"] == "pass" and found["detail"]["rows"][0]["cells"][0] != "0"



def test_another_case_whose_property_has_no_pin_does_not_stop_the_checks(client, published_data_root):
    # A case saved by an earlier form (or a draft) may hold a property with no PIN code at all. Comparing against
    # it must not raise: the store's other cases are data, and one of them never stops another case's checks.
    import json

    root = published_data_root
    older = _owner(client, root)
    conn = db.connect(root)
    try:
        row = conn.execute('SELECT key, "values" FROM lap_properties WHERE case_id = ?', (older,)).fetchone()
        values = {k: v for k, v in json.loads(row["values"]).items() if k != "pin"}
        conn.execute('UPDATE lap_properties SET "values" = ? WHERE case_id = ? AND key = ?',
                     (json.dumps(values), older, row["key"]))
        conn.commit()
    finally:
        conn.close()
    case_id = _owner(client, root)
    _tax(root, case_id, "PTN-9000-002")
    assert run(root, case_id)[("XL-18", PROPERTY)]["outcome"] == "pass"

def test_a_property_with_no_key_is_not_applicable_or_incomplete(client, published_data_root):
    root = published_data_root
    found = run(root, _owner(client, root))[("XL-18", PROPERTY)]
    assert found["outcome"] in ("incomplete", "not_applicable")
    unread = _owner(client, root)
    add_doc(root, unread, "property_tax_receipt", {"assessee_name": NAME})
    assert run(root, unread)[("XL-18", PROPERTY)]["outcome"] == "incomplete"


def test_a_property_tax_number_awaiting_review_makes_the_check_incomplete(client, published_data_root):
    root = published_data_root
    first = _owner(client, root)
    _tax(root, first)
    second = _owner(client, root)
    add_doc(root, second, "property_tax_receipt", {"property_id": "PTN-4471-209"}, pending={"property_id"})
    assert run(root, second)[("XL-18", PROPERTY)]["outcome"] == "incomplete"
