"""Other income of a loan against property applicant (docs/lap-functional-requirements.md L-20.1, L-20.1a): rent,
agricultural and commission income, each added to the program applied and never applied on its own. A line is
worked out when the applicant declares it on the form or one of its documents is on file; each says what is missing
when its documents are not all on file (L-20.3).

- Rental: the lower of the rent the agreements give and the rent credited in the applicant's bank statements (the
  credits XL-09 reads: naming rent, or the tenant), times the share counted; an agreement with less than the term
  set left at the as-of date is not counted.
- Agricultural: the lower of the land record's crop income and the agricultural income the return states, times the
  share counted, a twelfth. The cap on its share of the applicant's total income is applied with the program applied
  (engine/lap/income.py).
- Commission: the commission credited in the bank over the months set, a month's average, times the share counted.
  A commission certificate is not read for figures."""

from __future__ import annotations

from .. import policy as policy_module, statements
from ..contracts import LapApplicant
from ..contracts.lap_income import IncomeProgram
from ..util import display_date, month_label, parse_date
from .crosschecks.bank import Statements, statements_of
from .crosschecks.view import mentions, text, vocabulary
from .income_working import MONTHS_PER_YEAR, PERCENT, IncomeEnv, Working, number

RENTAL, AGRICULTURAL, COMMISSION = "rental", "agricultural", "commission"
MIN_WORD = 3
"""The shortest part of a tenant's name a narration is searched for."""


def declared(a: LapApplicant, line: str) -> bool:
    value = a.values.get("other_income")
    return isinstance(value, list) and line in value


def _brought_in(env: IncomeEnv, a: LapApplicant, line: str, documents: list[str]) -> bool:
    return declared(a, line) or bool(env.v.of(a.key, *documents))


# --- Rental ---


def _agreed(env: IncomeEnv, w: Working, docs: list, min_months: int) -> tuple[float, list[str]]:
    """The monthly rent of the agreements with enough of their term left, and the tenants' names."""
    total, tenants = 0.0, []
    for d in docs:
        stored = d.get("monthly_rent", "rent")
        rent = number(stored.value) if stored is not None else None
        if not rent:
            w.missing.append(f"Monthly rent on the rent agreement ({env.v.file(d)})")
            continue
        w.stored(env.v, d, f"Rent agreed, {env.v.file(d)}", stored, rent)
        end_stored = d.get("end_date")
        end = parse_date(end_stored.value) if end_stored is not None else None
        if end is None:
            w.missing.append(f"End date of the rent agreement ({env.v.file(d)})")
            continue
        left = policy_module.completed_months(env.as_of, end) if end > env.as_of else 0
        w.figure(f"Term left at {display_date(env.as_of)}", left, document=env.v.label(d),
                 evidence=d.evidence(end_stored), words=f"{left} months (to {display_date(end)})")
        if left < min_months:
            w.notes.append(f"The agreement {env.v.file(d)} has {left} months of its term left, less than "
                           f"{min_months}: its rent is not counted.")
            continue
        total += rent
        tenants.append(text(d.get("tenant_name").value) if d.get("tenant_name") else "")
    return total, tenants


def _credited(env: IncomeEnv, w: Working, stm: Statements, tenants: list[str]) -> float:
    """The rent credited, a month's average over the months the statements cover."""
    words = [n.split()[0].lower() for n in tenants if n and len(n.split()[0]) >= MIN_WORD]
    rent_words = list(vocabulary().rent)
    found = [c for c in stm.credits if c.when and (c.when.year, c.when.month) in stm.covered
             and (mentions(rent_words, c.narration) or any(t in c.narration.lower() for t in words))]
    months = max(len(stm.covered), 1)
    average = sum(c.amount for c in found) / months
    w.figure(f"Rent credited in the bank, a month's average over {len(stm.covered)} months", average,
             document=", ".join(stm.accounts), evidence=[e for c in found[:3] for e in c.evidence[:1]])
    return average


def rental(env: IncomeEnv, a: LapApplicant) -> IncomeProgram | None:
    cfg = env.cfg.other_income.rental
    if not _brought_in(env, a, RENTAL, cfg.documents):
        return None
    w = Working(RENTAL, cfg.label, "The lower of the rent agreed and the rent credited × the share counted")
    share = w.factor("other_income.rental.share_counted_pct", "Share of rent counted", cfg.share_counted_pct, "pct")
    min_months = int(w.factor("other_income.rental.min_residual_months", "Term the agreement must have left",
                              cfg.min_residual_months, "months"))
    docs = env.v.of(a.key, *cfg.documents)
    if not docs:
        w.missing.append("Rent agreement")
        return w.result()
    agreed, tenants = _agreed(env, w, docs, min_months)
    stm = statements_of(env.v, a.key)
    if not stm.docs:
        w.missing.append("Bank statements showing the rent credited")
    if w.missing:
        return w.result()
    credited = _credited(env, w, stm, tenants)
    lower = w.step("The lower of the rent agreed and the rent credited", min(agreed, credited))
    return w.result(w.step(f"Eligible monthly income ({share:g}% of the rent)", lower * share / PERCENT))


# --- Agricultural ---


def agricultural(env: IncomeEnv, a: LapApplicant) -> IncomeProgram | None:
    cfg = env.cfg.other_income.agricultural
    if not _brought_in(env, a, AGRICULTURAL, cfg.documents):
        return None
    w = Working(AGRICULTURAL, cfg.label, "The lower of the land record's crop income and the agricultural income in "
                "the return × the share counted ÷ 12")
    share = w.factor("other_income.agricultural.share_counted_pct", "Share of agricultural income counted",
                     cfg.share_counted_pct, "pct")
    w.factor("other_income.agricultural.cap_pct", "Most of the total eligible income it may make up", cfg.cap_pct,
             "pct")
    land = 0.0
    for d in env.v.of(a.key, *cfg.documents):
        stored = d.get("agricultural_income")
        value = number(stored.value) if stored is not None else None
        if value:
            w.stored(env.v, d, f"Crop income on the land record, {env.v.file(d)}", stored, value)
            land += value
    if not land:
        w.missing.append("Crop income on the land record")
    in_return = _in_return(env, w, a)
    if w.missing or in_return is None:
        return w.result()
    lower = w.step("The lower of the two, a year", min(land, in_return))
    counted = w.step(f"Counted ({share:g}%)", lower * share / PERCENT)
    return w.result(w.step("Eligible monthly income (a twelfth)", counted / MONTHS_PER_YEAR))


def _in_return(env: IncomeEnv, w: Working, a: LapApplicant) -> float | None:
    """The agricultural income the latest return that states it gives."""
    spec = env.cfg.other_income.agricultural.in_return
    found = [(text(d.get("assessment_year").value) if d.get("assessment_year") else "", d, line)
             for d in env.v.of(a.key, "income_tax_return") if (line := statements.printed_row(d, spec)) is not None]
    if not found:
        w.missing.append("Agricultural income in the income tax return")
        return None
    year, d, line = max(found, key=lambda f: f[0])
    w.line(env.v, d, f"Agricultural income in the income tax return{', AY ' + year if year else ''}", line)
    return line.value


# --- Commission ---


def commission(env: IncomeEnv, a: LapApplicant) -> IncomeProgram | None:
    cfg = env.cfg.other_income.commission
    if not _brought_in(env, a, COMMISSION, cfg.documents):
        return None
    w = Working(COMMISSION, cfg.label, "Commission credited over the months set, a month's average × the share "
                "counted")
    share = w.factor("other_income.commission.share_counted_pct", "Share of commission counted",
                     cfg.share_counted_pct, "pct")
    months = int(w.factor("other_income.commission.months", "Months averaged over", cfg.months, "months"))
    if env.v.of(a.key, *cfg.documents):
        w.notes.append("The commission certificate is not read for figures: the commission credited in the bank is "
                       "used.")
    stm = statements_of(env.v, a.key)
    covered = sorted(stm.covered)
    if not stm.docs:
        w.missing.append("Bank statements showing the commission credited")
    elif len(covered) < months:
        w.missing.append(f"Bank statements for {months} months ({len(covered)} on file)")
    if w.missing:
        return w.result()
    window = covered[-months:]
    found = [c for c in stm.credits if c.when and (c.when.year, c.when.month) in window
             and mentions(cfg.words, c.narration)]
    for ym in window:
        value = sum(c.amount for c in found if (c.when.year, c.when.month) == ym)  # type: ignore[union-attr]
        if value:
            w.figure(f"Commission credited, {month_label(ym)}", value, document=", ".join(stm.accounts),
                     evidence=[e for c in found if (c.when.year, c.when.month) == ym for e in c.evidence[:1]][:1])  # type: ignore[union-attr]
    average = w.step(f"A month's average over {months} months", sum(c.amount for c in found) / months)
    return w.result(w.step(f"Eligible monthly income ({share:g}% of the commission)", average * share / PERCENT))


def other_lines(env: IncomeEnv, a: LapApplicant) -> list[IncomeProgram]:
    """The applicant's other-income lines, in the configuration's order."""
    return [line for line in (rental(env, a), agricultural(env, a), commission(env, a)) if line is not None]


def credit_words(env: IncomeEnv, lines: list[IncomeProgram]) -> list[str]:
    """The narration words of the credits these lines count (not counted again by the banking surrogate)."""
    words: list[str] = []
    for line in lines:
        if line.id == RENTAL:
            words += list(vocabulary().rent)
        elif line.id == COMMISSION:
            words += env.cfg.other_income.commission.words
    return words
