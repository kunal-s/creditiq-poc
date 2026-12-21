"""The main income programs of a loan against property applicant (docs/lap-functional-requirements.md L-20.1):
normal income of a salaried applicant, normal income of a self-employed one, and the banking surrogate. Each is
worked out from the applicant's own documents with the factors of config/lap_income_programs.yaml, and says what is
missing when its documents are not all on file (L-20.3).

- Salaried: each slip's gross pay less its variable pay, the pay not counted at all and its statutory deductions
  (never more than the slip takes off in all, gross less net pay, as the norms read it); averaged over the slips;
  plus variable pay over the months set, at the share counted.
- Self-employed: for each of the latest assessment years, the profit the return's computation starts from, less
  the year's tax, plus depreciation and, for a firm, what it pays its partners (unless a partner on the case counts
  it in their own income, L-20.5); averaged, a twelfth. The audited statements' profit after tax and depreciation
  only where no return is read.
- Banking surrogate: the business account's credits after the banking analysis's exclusions, less the credits
  counted as other income (L-20.5), times the margin; or the average balance on the days set divided by the
  multiple, an instalment capacity."""

from __future__ import annotations

from datetime import date
from statistics import fmean

from .. import facts as facts_module, statements
from ..contracts import LapApplicant
from ..contracts.lap_income import IncomeProgram
from ..util import assessment_year_start, month_add, month_label, parse_date, parse_period
from .crosschecks.bank import Statements, statements_of
from .crosschecks.view import mentions, text
from .income_working import MONTHS_PER_YEAR, PERCENT, IncomeEnv, Working, ay_label, fy_label, number

TOTAL = "total"


# --- Salaried ---


def _earnings(slip: facts_module.Doc, words: list[str]) -> tuple[float, list]:
    """The earnings of a slip whose names hold one of these words, and their cells."""
    total, cells = 0.0, []
    for row in slip.rows("earnings"):
        name = text(row["component"].value) if row.get("component") else ""
        value = number(row["amount"].value) if row.get("amount") else None
        if value and TOTAL not in name.lower() and mentions(words, name):
            total, cells = total + value, [*cells, row["amount"]]
    return total, cells


def _statutory(slip: facts_module.Doc, gross: float, words: list[str]) -> tuple[float, list]:
    """The statutory deductions of a slip by name, never more than gross less net pay; a slip whose table names
    none is taken to have only statutory deductions (its net pay, the lower figure)."""
    total, cells = 0.0, []
    for row in slip.rows("deductions"):
        name = text(row["component"].value) if row.get("component") else ""
        value = number(row["amount"].value) if row.get("amount") else number(name.split()[-1] if name else None)
        if value and TOTAL not in name.lower() and mentions(words, name):
            total, cells = total + value, [*cells, row.get("amount") or row.get("component")]
    net_stored = slip.get("net_pay")
    net = number(net_stored.value) if net_stored is not None else None
    if net is None or net > gross:
        return total, cells
    if total:
        return min(total, gross - net), cells
    return gross - net, [net_stored]


def _slips(env: IncomeEnv, a: LapApplicant) -> list[tuple[tuple[int, int] | None, facts_module.Doc, object, float]]:
    """Each slip read for its gross pay, one per month, the latest last."""
    found: dict[object, tuple] = {}
    for slip in env.v.of(a.key, "salary_slip"):
        stored = slip.get("gross_salary")
        gross = number(stored.value) if stored is not None else None
        if not gross:
            continue
        month_stored = slip.get("pay_month")
        month = parse_period(month_stored.value if month_stored else None) or parse_period(env.v.instance_key(slip))
        found.setdefault(month or slip.id, (month, slip, stored, gross))
    return sorted(found.values(), key=lambda s: s[0] or (0, 0))


def salaried(env: IncomeEnv, a: LapApplicant) -> IncomeProgram:
    cfg = env.cfg.programs.salaried
    w = Working("salaried", cfg.label, "Fixed pay less statutory deductions (average of the slips) + variable pay "
                "(its average over the months set) × the share counted")
    slips = _slips(env, a)
    if not slips:
        w.missing.append("Salary slips")
        return w.result()
    share = w.factor("programs.salaried.variable_pay_share_pct", "Share of variable pay counted",
                     cfg.variable_pay_share_pct, "pct")
    span = int(w.factor("programs.salaried.variable_pay_months", "Months variable pay is averaged over",
                        cfg.variable_pay_months, "months"))
    dated = [m for m, *_ in slips if m]
    since = month_add(*max(dated), -(span - 1)) if dated else None
    fixed, variable = [], 0.0
    for month, slip, stored, gross in slips:
        when = month_label(month) if month else env.v.file(slip)
        paid, paid_cells = _earnings(slip, cfg.variable_pay_words)
        left_out, left_cells = _earnings(slip, cfg.excluded_pay_words)
        statutory, cells = _statutory(slip, gross, cfg.statutory_deductions)
        w.stored(env.v, slip, f"Gross pay, {when}", stored, gross)
        for label, value, at in ((f"Statutory deductions, {when}", statutory, cells),
                                 (f"Variable pay, {when}", paid, paid_cells),
                                 (f"Pay not counted (reimbursements, one-time), {when}", left_out, left_cells)):
            if value:
                w.figure(label, value, document=env.v.label(slip), evidence=slip.evidence(*at))
        fixed.append(gross - paid - left_out - statutory)
        variable += paid if since is None or month is None or month >= since else 0.0
    average = w.step(f"Fixed pay after statutory deductions, average of {len(fixed)} "
                     f"slip{'s' if len(fixed) != 1 else ''}", fmean(fixed))
    counted = 0.0
    if variable:
        monthly_variable = w.step(f"Variable pay, over {span} months", variable / span)
        counted = w.step(f"Variable pay counted ({share:g}%)", monthly_variable * share / PERCENT)
    return w.result(w.step("Eligible monthly income", average + counted))


# --- Self-employed ---


def _itr_years(env: IncomeEnv, a: LapApplicant) -> dict[int, tuple[facts_module.Doc, statements.Line]]:
    """The returns whose computation prints the profit line, one per assessment year."""
    out: dict[int, tuple] = {}
    for d in env.v.of(a.key, "income_tax_return"):
        stored = d.get("assessment_year")
        year = assessment_year_start(stored.value if stored else None)
        profit = statements.printed_row(d, env.cfg.programs.self_employed.profit)
        if year and profit is not None:
            out.setdefault(year, (d, profit))
    return out


def _return_year(env: IncomeEnv, w: Working, a: LapApplicant, year: int, d, profit, partners: bool) -> float | None:
    """One assessment year: profit less the year's tax, plus depreciation and a firm's payments to its partners."""
    cfg, name = env.cfg.programs.self_employed, ay_label(year)
    w.line(env.v, d, f"{profit.label or 'Profit'}, {name}", profit)
    tax_stored = d.get("tax_payable")
    tax = number(tax_stored.value) if tax_stored is not None else None
    if tax is None:
        w.missing.append(f"Tax for the year in the income tax return, {name}")
        return None
    w.stored(env.v, d, f"Tax for the year, {name}", tax_stored, tax)
    total = profit.value - tax
    depreciation = statements.printed_row(d, cfg.depreciation)
    if depreciation is not None:
        w.line(env.v, d, f"Depreciation, {name}", depreciation)
        total += depreciation.value
    else:
        w.notes.append(f"The computation of {name} prints no depreciation added back: none is added.")
    if a.profile in cfg.firm_profiles:
        for spec, label in ((cfg.partner_remuneration, "Remuneration to partners"),
                            (cfg.partner_interest, "Interest to partners")):
            found = statements.printed_row(d, spec)
            if found is None:
                continue
            w.line(env.v, d, f"{label}, {name}", found)
            if partners:
                w.notes.append(f"{label} of {name} is not added: a partner on this case counts it in their own "
                               "income.")
            else:
                total += found.value
    return w.step(f"{name}: profit after tax, depreciation added", total)


def _from_returns(env: IncomeEnv, w: Working, a: LapApplicant, found: dict, years: int, partners: bool) -> IncomeProgram:
    latest = sorted(found, reverse=True)[:years]
    if len(latest) < years:
        read = ", ".join(ay_label(y) for y in sorted(latest))
        w.missing.append(f"Income tax return with computation for {years} assessment years ({read} read)")
    totals = [_return_year(env, w, a, y, *found[y], partners) for y in sorted(latest)]
    if w.missing or any(t is None for t in totals):
        return w.result()
    average = w.step(f"Average of {len(totals)} year{'s' if len(totals) != 1 else ''}", fmean(totals))
    return w.result(w.step("Eligible monthly income (a twelfth)", average / MONTHS_PER_YEAR))


def _statement_years(env: IncomeEnv, a: LapApplicant) -> dict[int, tuple]:
    """Profit after tax and depreciation by year end, from the audited statements: a statement's own year first,
    then the year before from its previous-year column."""
    out: dict[int, tuple] = {}
    docs = [(end, d) for d in env.v.of(a.key, "audited_financial_statements") if (end := statements.period_end(d))]
    for column, back in ((None, 0), ("previous_period", 1)):
        for end, d in docs:
            year = end.year - back
            lines = statements.lines(d, env.lines, column=column) if year not in out else {}
            if "profit_after_tax" in lines:
                out[year] = (d, lines["profit_after_tax"], lines.get("depreciation"))
    return out


def _from_statements(env: IncomeEnv, w: Working, a: LapApplicant, years: int) -> IncomeProgram:
    found = _statement_years(env, a)
    if not found:
        w.missing.append("Income tax returns with computation, or audited financial statements")
        return w.result()
    latest = sorted(found, reverse=True)[:years]
    if len(latest) < years:
        w.missing.append(f"Audited financial statements for {years} years ({len(latest)} read)")
    totals = []
    for year in sorted(latest):
        d, pat, dep = found[year]
        w.line(env.v, d, f"Profit after tax, {fy_label(year)}", pat)
        if dep is not None:
            w.line(env.v, d, f"Depreciation, {fy_label(year)}", dep)
        totals.append(w.step(f"{fy_label(year)}: profit after tax and depreciation",
                             pat.value + (dep.value if dep is not None else 0.0)))
    if w.missing:
        return w.result()
    average = w.step(f"Average of {len(totals)} year{'s' if len(totals) != 1 else ''}", fmean(totals))
    return w.result(w.step("Eligible monthly income (a twelfth)", average / MONTHS_PER_YEAR))


def self_employed(env: IncomeEnv, a: LapApplicant, partners: bool) -> IncomeProgram:
    """`partners`: an applicant of a partner profile also counts on the case (L-20.5)."""
    cfg = env.cfg.programs.self_employed
    w = Working("self_employed", cfg.label, "(Profit − tax for the year + depreciation) for each year, averaged, ÷ 12")
    years = int(w.factor("programs.self_employed.years", "Years averaged", cfg.years, "years"))
    found = _itr_years(env, a)
    if found:
        return _from_returns(env, w, a, found, years, partners)
    if env.v.of(a.key, "income_tax_return"):
        w.notes.append("The income tax returns on file are not read for the profit their computation starts from: "
                       "the audited statements are used.")
    w.formula = "(Profit after tax + depreciation) for each year, averaged, ÷ 12"
    return _from_statements(env, w, a, years)


# --- Banking surrogate ---


def _window(w: Working, stm: Statements, months: int) -> list[tuple[int, int]]:
    """The latest months every account's statements cover, as many as are set; what is short is missing."""
    if not stm.docs:
        w.missing.append("Bank statements of the business account")
        return []
    covered = sorted(stm.covered)
    if len(covered) < months:
        w.missing.append(f"Bank statements for {months} months ({len(covered)} on file)")
        return []
    return covered[-months:]


def _other_credits(env: IncomeEnv, stm: Statements, window: list, words: list[str]) -> dict[tuple[int, int], float]:
    """The credits of the window naming rent or commission (counted as other income), by month, unless the banking
    analysis already left them out."""
    excluded = {(e.account, (e.date or "")[:10], round(e.amount, 2)) for c in env.ctx.facts.credits
                for e in c.exclusions}
    out: dict[tuple[int, int], float] = {}
    for c in stm.credits:
        month = (c.when.year, c.when.month) if c.when else None
        key = (c.account, c.when.isoformat() if c.when else "", round(c.amount, 2))
        if month in window and words and mentions(words, c.narration) and key not in excluded:
            out[month] = out.get(month, 0.0) + c.amount
    return out


def _credit_summation(env: IncomeEnv, w: Working, stm: Statements, window: list, other_words: list[str]) -> IncomeProgram:
    cfg = env.cfg.programs.banking
    margin = w.factor("programs.banking.credit_margin_pct", "Margin on credits", cfg.credit_margin_pct, "pct")
    by_month = {m: 0.0 for m in window}
    found: dict[tuple[int, int], list] = {m: [] for m in window}
    for credits in env.ctx.facts.credits:
        if credits.account not in stm.accounts:
            continue
        for m in credits.by_month:
            year, _, month = m.month.partition("-")
            ym = (int(year), int(month))
            if ym in by_month:
                by_month[ym] += m.net
                found[ym] += m.evidence[:1]
    for ym in window:
        w.figure(f"Credits after exclusions, {month_label(ym)}", by_month[ym], document=", ".join(stm.accounts),
                 evidence=found[ym])
    total = w.step(f"Credits after exclusions, {len(window)} months", sum(by_month.values()))
    other = _other_credits(env, stm, window, other_words)
    if other:
        total -= w.step("Less credits counted as other income (rent, commission)", sum(other.values()))
    average = w.step("A month's average", total / len(window))
    return w.result(w.step(f"Eligible monthly income ({margin:g}% of credits)", average * margin / PERCENT))


def _balances(stm: Statements) -> dict[str, list[tuple[date, int, float, list]]]:
    """Each account's balances in the order printed: (date, place, balance, evidence)."""
    from .crosschecks.bank import account_label

    out: dict[str, list] = {}
    for d in stm.docs:
        rows = out.setdefault(account_label(d), [])
        for r in d.rows("transactions"):
            when = parse_date(r["date"].value) if r.get("date") else None
            balance = number(r["balance"].value) if r.get("balance") else None
            if when and balance is not None:
                rows.append((when, len(rows), balance, d.evidence(r["balance"])))
    return {k: sorted(v, key=lambda x: (x[0], x[1])) for k, v in out.items()}


def _average_balance(env: IncomeEnv, w: Working, stm: Statements, window: list) -> IncomeProgram:
    cfg = env.cfg.programs.banking
    w.measure = "instalment_capacity"
    w.formula = "Average of the balances on the days set ÷ the multiple: the instalment the applicant can carry"
    multiple = w.factor("programs.banking.balance_multiple", "Average balance divided by", cfg.balance_multiple, "x")
    days = ", ".join(str(d) for d in cfg.balance_days)
    accounts, points = _balances(stm), []
    for ym in window:
        month = []
        for day in cfg.balance_days:
            at = date(ym[0], ym[1], day)
            known = [[r for r in rows if r[0] <= at][-1:] for rows in accounts.values()]
            if any(not k for k in known):
                w.missing.append(f"The balance on {day} {month_label(ym)}")
                continue
            month.append((sum(k[0][2] for k in known), [k[0][3][0] for k in known if k[0][3]]))
        if month:
            w.figure(f"Average of the balances on days {days}, {month_label(ym)}", fmean(b for b, _ in month),
                     document=", ".join(stm.accounts), evidence=month[0][1])
            points += [b for b, _ in month]
    if w.missing or not points:
        return w.result()
    average = w.step(f"Average balance, {len(window)} months", fmean(points))
    return w.result(w.step(f"Instalment capacity (÷ {multiple:g})", average / multiple))


def banking(env: IncomeEnv, a: LapApplicant, other_words: list[str]) -> IncomeProgram:
    """`other_words`: the narration words of the applicant's other-income lines, whose credits are not counted
    again here (L-20.5)."""
    cfg = env.cfg.programs.banking
    w = Working("banking", cfg.label, "Credits after exclusions, a month's average × the margin")
    months = int(w.factor("programs.banking.months", "Months of statements", cfg.months, "months"))
    stm = statements_of(env.v, a.key)
    window = _window(w, stm, months)
    if not window:
        return w.result()
    if cfg.variant == "average_balance":
        return _average_balance(env, w, stm, window)
    return _credit_summation(env, w, stm, window, other_words)
