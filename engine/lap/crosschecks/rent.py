"""XL-09 for an applicant who declares rental income (config/lap_intake.yaml `other_income`): the rent agreement is
then asked for (config/checklist_taxonomy.yaml), so the check says it is waiting for it, rather than leaving the
applicant out until an agreement is on file. With an agreement, income.rent_vs_credits compares it."""

from __future__ import annotations

from ...configstore.schema import CrossCheckRule
from ...contracts import Finding
from ...crosschecks import Context
from . import income
from .view import absent, view

RENTAL = "rental"


def rent_declared(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v = view(ctx)
    out = income.rent_vs_credits(ctx, rule)
    done = {f.scope for f in out}
    for a in v.applicants:
        declared = a.values.get("other_income")
        if a.name in done or not (isinstance(declared, list) and RENTAL in declared):
            continue
        out.append(absent(v, rule, a.name, a.key, types=["rent_agreement"],
                          na=f"No rent agreement of {a.name} has been read yet.",
                          unread=f"The rent agreement of {a.name} is not read yet."))
    return out
