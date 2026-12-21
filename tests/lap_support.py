"""What every LAP form needs before a case can be created (config/lap_intake.yaml `required`), for the tests'
bodies: a value is added only where a test has not given the key itself, so a test that sends an empty value
still tests that value."""

from __future__ import annotations

#: The loan values every case needs beyond case type and amount.
LOAN = {"tenor_months": 180, "end_use": "business_expansion"}
#: The property values every property needs; the first applicant row (key a1) owns it.
PROPERTY = {"property_type": "residential_flat", "owners": ["a1"]}


def loan(values: dict | None) -> dict:
    return {**LOAN, **(values or {})}


def applicant(values: dict) -> dict:
    """An applicant row with a PAN or Form 60: a row given neither declares Form 60."""
    return values if "pan" in values or "form60" in values else {**values, "form60": True}


def prop(values: dict) -> dict:
    return {**PROPERTY, **values}
