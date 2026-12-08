"""Cards for the loan against property checks (XL-01 to XL-24; engine/lap/crosschecks/).

Presentation only: built after the rule has decided its outcome (see engine/xv_cards/__init__.py). The columns
are the finding's sides (the source each check compared, with the page its value came from). This builder adds
what the sides do not say on their own:

- the amount: for a check that holds two figures against each other (income, salary, turnover, rent, instalments,
  outstanding), the size of the gap in rupees, so the board can rank by it;
- the mismatch: for any other failed check, the difference in words (the finding's explanation);
- the key figures of the area's overview card: the figures side by side, and a short note ("27% apart · tolerance
  25%"; "waiting for review"; what would complete a check that could not run).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..contracts import Finding
from . import builds, fact, highlight, sentence, wanted

if TYPE_CHECKING:
    from ..configstore.schema import CrossCheckRule
    from ..crosschecks import Context

VARIABLES = (
    "lap_applicant_pan", "lap_applicant_name", "lap_applicant_dob", "lap_applicant_aadhaar", "lap_residence_pin",
    "lap_files_named_others", "lap_bank_holders", "lap_itr_income", "lap_salary_vs_bank", "lap_form16_vs_slips",
    "lap_employer_name", "lap_itr_turnover_vs_bank", "lap_rent_vs_credits", "lap_bureau_vs_bank_emis",
    "lap_bureau_obligations", "lap_bt_outstanding", "lap_deed_owners", "lap_property_owner_names",
    "lap_property_address", "lap_gst_turnover", "lap_valuation_variance", "lap_property_on_other_case", "lap_charges", "lap_field_visit",
)
MAX_FACTS = 3


def _figures(finding: Finding) -> list[float]:
    return [float(s.value) for s in finding.sides
            if isinstance(s.value, (int, float)) and not isinstance(s.value, bool)]


def _note(rule: "CrossCheckRule", finding: Finding) -> str | None:
    if finding.outcome == "incomplete":
        return wanted(finding)
    if finding.outcome == "fail":
        return " · ".join(p for p in (finding.tolerance and f"tolerance {finding.tolerance}",) if p) or "differs"
    if finding.outcome == "pass":
        return "agrees"
    return None


@builds(*VARIABLES)
def lap_card(ctx: "Context", rule: "CrossCheckRule", finding: Finding) -> None:
    figures = _figures(finding)
    if len(figures) >= 2 and finding.outcome in ("fail", "pass"):
        finding.amount = abs(figures[0] - figures[1])
    if finding.outcome == "fail" and finding.amount is None:
        finding.mismatch = sentence(finding.explanation)
    finding.gap_tolerance = finding.tolerance
    facts = [fact(s.label.split(" (")[0], s.value, "inr" if isinstance(s.value, (int, float)) and not isinstance(s.value, bool) else "text",
                  s.differs) for s in finding.sides[:MAX_FACTS] if s.value not in (None, "")]
    if finding.outcome in ("fail", "incomplete"):
        finding.highlights = [highlight(finding, finding.scope or rule.title, facts, _note(rule, finding))]
