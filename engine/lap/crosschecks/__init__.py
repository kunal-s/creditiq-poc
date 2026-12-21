"""Loan against property cross-checks (docs/lap-functional-requirements.md L-24; plan 2026-12-07).

Business banking's cross-checks compare one borrowing entity. A loan against property case has several
applicants and properties, so each check here runs for each applicant or property it concerns (the finding's
scope names them), on the documents attributed to that applicant or property by the checklist's own reading
(engine/lap/attribution.py). The rules and their words are configuration (config/crosschecks.yaml `lap_rules`);
engine/crosschecks.py builds, stores and shows the findings as it does business banking's, and
engine/xv_cards/lap.py builds their cards.

A check whose documents are not read for a value says so (outcome incomplete) rather than passing, and a value a
person has yet to confirm makes it incomplete too (F-17.2).

- case.py        whose documents and bank accounts are on the case (XL-22, XL-24)
- identity.py    PAN, name, date of birth, Aadhaar, residence (XL-20, XL-01, XL-02, XL-21, XL-03)
- income.py      declared income, salary, Form 16, employer, turnover, rent (XL-23, XL-04 to XL-07, XL-09)
- obligations.py the bureau, the bank and the declaration; the loan taken over (XL-10 to XL-12)
- rent.py        rent declared as other income waits for its agreement (XL-09)
- turnover.py    GST turnover against the return and the bank (XL-08)
- property.py    owners and address (XL-13 to XL-15)
- property_more.py valuation variance, the same property on another case (XL-17, XL-18)
- property_charges.py charges on a property against the loans known (XL-16)
- field_visit.py   a field investigation against the application and documents (XL-19)
- view.py        what every check reads, and the sides a reading makes
"""

from __future__ import annotations

from collections.abc import Callable

from ...configstore.schema import CrossCheckRule
from ...contracts import Finding
from ...crosschecks import Context
from . import (case, field_visit, identity, income, obligations, property, property_charges, property_more, rent,
               turnover)

Evaluator = Callable[[Context, CrossCheckRule], list[Finding]]

EVALUATORS: dict[str, Evaluator] = {
    "lap_applicant_pan": identity.pan,
    "lap_applicant_name": identity.name,
    "lap_applicant_dob": identity.dob,
    "lap_applicant_aadhaar": identity.aadhaar,
    "lap_residence_pin": identity.residence,
    "lap_files_named_others": case.named_others,
    "lap_bank_holders": case.bank_holders,
    "lap_itr_income": income.itr_income,
    "lap_salary_vs_bank": income.salary_vs_bank,
    "lap_form16_vs_slips": income.form16_vs_slips,
    "lap_employer_name": income.employer_name,
    "lap_itr_turnover_vs_bank": income.itr_turnover_vs_bank,
    "lap_rent_vs_credits": rent.rent_declared,
    "lap_gst_turnover": turnover.gst_turnover,
    "lap_bureau_vs_bank_emis": obligations.bureau_vs_bank,
    "lap_bureau_obligations": obligations.declared_vs_bureau,
    "lap_bt_outstanding": obligations.bt_outstanding,
    "lap_deed_owners": property.deed_owners,
    "lap_property_owner_names": property.owner_names,
    "lap_property_address": property.property_address,
    "lap_valuation_variance": property_more.valuation_variance,
    "lap_property_on_other_case": property_more.same_property,
    "lap_charges": property_charges.charges,
    "lap_field_visit": field_visit.field_visit,
}
