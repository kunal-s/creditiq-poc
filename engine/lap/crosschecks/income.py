"""Income checks (L-24.1 XL-04 to XL-07, XL-09, and XL-23, the declared income against the return): what each
applicant says they earn against what their documents and their bank show.

Each check runs for the applicants of the profiles it concerns, on the documents attributed to them. A figure a
person has yet to confirm makes the check incomplete (F-17.2); a document that is expected and not on file, or on
file and not read for the value, is named."""

from __future__ import annotations

import calendar
from types import SimpleNamespace
from datetime import date, timedelta

from ... import facts as facts_module
from ... import statements as statements_module
from ...configstore import reader
from ...configstore.schema import CrossCheckRule
from ...contracts import Finding, FindingSide, TurnoverFigure
from ...crosschecks import Context, _finding, _months_short, _rows, _side, _variance
from ...util import assessment_year_start, month_label, parse_period
from ..business import is_organisation
from .bank import Credit, statements_of
from .view import LapView, absent, amount, declared_side, join, text, view, vocabulary

INCOME_PROFILES = {"sep", "senp", "non_individual"}
ITR_TYPES = ("income_tax_return", "itr_acknowledgement")
ITR_INCOME_FIELDS = ("total_income", "gross_total_income")
RECENT_MONTHS = 6
"""A salary certificate states one monthly figure: it is held against this many of the latest months covered."""
inr = facts_module.inr


def _stored_side(v: LapView, label: str, d, stored, value, *, differs: bool = False) -> FindingSide:
    return _side(label, value, d.evidence(stored), bool(stored and stored.manual),
                 awaiting=bool(stored and stored.pending), differs=differs,
                 field_ids=[stored.field_id] if stored is not None and stored.field_id else [], sources=d.types[:1])


# --- XL-23: the declared income against the return ---


def itr_income(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    allowed = ctx.tol(rule.tolerance, 25.0)
    for a in v.applicants:
        if a.profile not in INCOME_PROFILES:
            continue
        monthly = amount(a.values.get("monthly_income_inr"))
        if not monthly:
            out.append(_finding(ctx, rule, "not_applicable", [], a.name,
                                note=f"No monthly income declared for {a.name} on the form."))
            continue
        declared = monthly * 12
        shown = f"INR {declared:,.0f} a year"
        returns = [d for d in v.of(a.key, *ITR_TYPES) if amount(_value(d, *ITR_INCOME_FIELDS)) is not None]
        if not returns:
            out.append(absent(v, rule, a.name, a.key, types=ITR_TYPES[:1], sides=[declared_side(shown)],
                              na=f"No income tax return of {a.name} has been read yet.",
                              unread=f"No income tax return of {a.name} has been read yet."))
            continue
        latest = max(returns, key=lambda d: text(_value(d, "assessment_year")))
        stored = latest.get(*ITR_INCOME_FIELDS)
        income = amount(stored.value) or 0.0
        variance = abs(income - declared) / declared * 100
        over = variance > allowed
        sides = [_side("Application form, income a year", declared, [], manual=True, differs=over),
                 _stored_side(v, v.label(latest), latest, stored, income, differs=over)]
        out.append(_finding(ctx, rule, "fail" if over else "pass", sides, a.name, name=a.name,
                            declared=f"INR {declared:,.0f}", found=f"INR {income:,.0f}",
                            year=text(_value(latest, "assessment_year")) or "the latest year",
                            variance=f"{variance:.0f}%",
                            note=f"The return's income is within {allowed:.0f}% of the income declared."))
    return out


def _value(d, *names: str):
    stored = d.get(*names)
    return stored.value if stored is not None else None


# --- XL-04: salary slips against salary credits ---


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _slips(v: LapView, key: str) -> list[tuple[tuple[int, int], float, object, object]]:
    """Each salary slip's month, net pay, the net pay as stored and the document."""
    out = []
    for d in v.of(key, "salary_slip"):
        stored = d.get("net_pay")
        month = parse_period(_value(d, "pay_month")) or parse_period(v.instance_key(d))
        net = amount(stored.value) if stored is not None else None
        if stored is not None and month and net:
            out.append((month, net, stored, d))
    return sorted(out, key=lambda s: s[0])


def _salary_credits(ctx: Context, credits: list[Credit], month: tuple[int, int], employer: str) -> list[Credit]:
    """The credits that may be the month's salary: naming salary or the employer, dated in the month or in the
    days after it that the salary is allowed to take to arrive."""
    start, end = date(month[0], month[1], 1), _month_end(*month) + timedelta(days=int(ctx.tol("lap_salary_credit_days", 7)))
    words = facts_module.resolve_name(employer, ctx.noise).split() if employer else []
    lead = words[0] if words and len(words[0]) >= 3 else ""
    voc = vocabulary()
    return [c for c in credits if c.when and start <= c.when <= end
            and (voc.has("salary", c.narration) or (lead and lead in c.narration.lower()))]


def salary_vs_bank(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    allowed = ctx.tol(rule.tolerance, 5.0)
    for a in v.applicants:
        if a.profile != "salaried":
            continue
        out.append(_salary_for(ctx, rule, v, a, allowed))
    return out


def _expected_net(v: LapView, a) -> tuple[list[tuple], str]:
    """The months and the net pay to look for: each slip's, else the certificate's monthly net pay (held against
    the latest months the statements cover, resolved by the caller)."""
    slips = _slips(v, a.key)
    employer = next((text(_value(d, "employer_name")) for _, _, _, d in slips if _value(d, "employer_name")), "")
    return slips, employer


def _salary_for(ctx: Context, rule: CrossCheckRule, v: LapView, a, allowed: float) -> Finding:
    slips, employer = _expected_net(v, a)
    certificate = next(((d, d.get("net_monthly_salary")) for d in v.of(a.key, "salary_certificate")
                        if amount(_value(d, "net_monthly_salary"))), None)
    stm = statements_of(v, a.key)
    if not slips and certificate is None:
        return absent(v, rule, a.name, a.key, types=["salary_slip", "salary_certificate"],
                      na=f"No salary slip of {a.name} has been read yet.",
                      unread=f"No salary slip of {a.name} has been read for its net pay yet.")
    if not stm.docs:
        return absent(v, rule, a.name, a.key, types=["bank_statement"],
                      na=f"No bank statement of {a.name} has been read yet.")
    if slips:
        wanted = [(m, net, stored, d) for m, net, stored, d in slips]
    else:
        d, stored = certificate
        employer = text(_value(d, "employer_name"))
        recent = sorted(stm.covered)[-RECENT_MONTHS:]
        wanted = [(m, amount(stored.value), stored, d) for m in recent]
    compared = [w for w in wanted if w[0] in stm.covered]
    if not compared:
        gaps = ", ".join(month_label(m) for m, *_ in wanted[:6])
        return _finding(ctx, rule, "incomplete", [], a.name,
                        note=f"The bank statements of {a.name} do not cover the months of the salary slips ({gaps}).")
    rows, flagged, first = [], [], None
    for month, net, stored, d in compared:
        found = _salary_credits(ctx, stm.credits, month, employer)
        best = min(found, key=lambda c: abs(c.amount - net)) if found else None
        gap = abs(best.amount - net) / net * 100 if best else None
        bad = best is None or gap > allowed
        rows.append((month_label(month), [net, best.amount if best else None,
                                          best.when.strftime("%d %b %Y") if best and best.when else None,
                                          best.account if best else None, f"{gap:.1f}%" if gap is not None else None], bad))
        first = first or (month, net, stored, d, best)
        if bad:
            flagged.append((month, net, stored, d, best))
    month, net, stored, d, best = (flagged or [first])[0]
    sides = [_stored_side(v, "Net pay on the salary slips" if slips else "Net salary in the salary certificate", d,
                          stored, net, differs=bool(flagged)),
             _side("Salary credited in the bank", best.amount if best else None, best.evidence if best else [],
                   differs=bool(flagged), sources=["bank_statement"])]
    detail = _rows(["Net pay", "Salary credited", "Date", "Account", "Gap"], rows)
    if not flagged:
        return _finding(ctx, rule, "pass", sides, a.name, detail=detail,
                        note=f"Each month's salary credit is within {allowed:g}% of the net pay.")
    items = "; ".join(f"{month_label(m)} net pay {inr(n)}, " + (f"credited {inr(c.amount)}" if c else "no salary credit")
                      for m, n, _, _, c in flagged)
    return _finding(ctx, rule, "fail", sides, a.name, detail=detail, name=a.name, items=items,
                    months=join(month_label(m) for m, *_ in flagged), period=month_label(month))


# --- XL-05: Form 16 against twelve months of slips ---


def form16_vs_slips(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    allowed = ctx.tol(rule.tolerance, 15.0)
    for a in v.applicants:
        if a.profile != "salaried":
            continue
        forms = [(d, d.get("gross_salary")) for d in v.of(a.key, "form_16")]
        forms = [(d, s) for d, s in forms if s is not None and amount(s.value)]
        gross = [(d, s) for d in v.of(a.key, "salary_slip") if (s := d.get("gross_salary")) and amount(s.value)]
        if not gross:
            gross = [(d, s) for d in v.of(a.key, "salary_certificate") if (s := d.get("gross_monthly_salary"))
                     and amount(s.value)]
        if not forms or not gross:
            have = [_stored_side(v, v.label(d), d, s, amount(s.value)) for d, s in (forms or gross)[:1]]
            out.append(absent(v, rule, a.name, a.key, types=["form_16", "salary_slip", "salary_certificate"],
                              sides=have, na=f"{a.name} has no Form 16 and salary slips to hold against each other.",
                              unread="Form 16 or the salary slips of " + a.name + " are not read for gross salary yet."))
            continue
        d16, s16 = max(forms, key=lambda f: text(_value(f[0], "assessment_year")))
        yearly = amount(s16.value)
        monthly = sum(amount(s.value) for _, s in gross) / len(gross)
        annual = monthly * 12
        variance = _variance(yearly, annual)
        over = variance > allowed
        sides = [_stored_side(v, v.label(d16), d16, s16, yearly, differs=over),
                 _side("Twelve months of salary slips" if len(gross) else "", annual,
                       [e for d, s in gross[:3] for e in d.evidence(s)], awaiting=any(s.pending for _, s in gross),
                       differs=over, sources=[gross[0][0].types[0]])]
        fmt = dict(name=a.name, left=inr(yearly), right=inr(annual), variance=f"{variance:.1f}%",
                   year=text(_value(d16, "assessment_year")) or "the year")
        if over:
            out.append(_finding(ctx, rule, "fail", sides, a.name, **fmt))
        else:
            out.append(_finding(ctx, rule, "pass", sides, a.name,
                                note=f"Form 16 is {variance:.1f}% from twelve months of slips, within {allowed:g}%."))
    return out


# --- XL-06: the employer ---


def employer_name(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    from .view import doc_side, readings

    v, out = view(ctx), []
    for a in v.applicants:
        if a.profile != "salaried":
            continue
        found = readings(v, v.of(a.key), [t for t in rule.sources if t != "consumer_bureau_report"],
                         ("employer_name",))
        # The bureau's employment value counts only when it reads as an organisation ("Salaried" is not one).
        found += [r for r in readings(v, v.of(a.key), ["consumer_bureau_report"], ("employment",))
                  if is_organisation(r.value)]
        if len(found) < 2:
            out.append(absent(v, rule, a.name, a.key, sides=[doc_side(v, r) for r in found],
                              na=f"Fewer than two documents of {a.name} name an employer.",
                              unread=f"Fewer than two documents of {a.name} name an employer yet."))
            continue
        groups: list[list] = []
        for r in found:
            for g in groups:
                if _same_employer(ctx, r.value, g[0].value):
                    g.append(r)
                    break
            else:
                groups.append([r])
        order = sorted(range(len(groups)), key=lambda i: (-len(groups[i]), i))
        reference = order[0]
        sides = [doc_side(v, r, differs=gi != reference) for gi, g in enumerate(groups) for r in g][:6]
        if len(groups) == 1:
            out.append(_finding(ctx, rule, "pass", sides, a.name,
                                note=f"Every document of {a.name} names the same employer."))
            continue
        items = "; ".join(f"{g[0].value} in the " + join(v.ctx.type_names.get(r.doc.types[0], "document").lower()
                                                         for r in g) for g in (groups[i] for i in order))
        out.append(_finding(ctx, rule, "fail", sides, a.name, name=a.name, items=items,
                            files=join(v.file(r.doc) for gi, g in enumerate(groups) if gi != reference for r in g)))
    return out


def _same_employer(ctx: Context, a: str, b: str) -> bool:
    return facts_module.same_entity(a, b, ctx.noise, ctx.threshold) or _prefix(a, b)


def _prefix(a: str, b: str) -> bool:
    from ...names import normalise_name

    na, nb = sorted((normalise_name(a), normalise_name(b)), key=len)
    return len(na) >= 8 and len(na.split()) >= 2 and nb.startswith(na)


# --- XL-07: the return's turnover against the bank's credits ---


def _presumptive(d):
    """The gross receipts or turnover a return states for presumptive income (sections 44AD, 44ADA), where its
    computation prints no turnover line: read by rule from the return's text (`presumptive_receipts`)."""
    stored = d.get("presumptive_receipts")
    value = amount(stored.value) if stored is not None else None
    if value is None:
        return None
    return SimpleNamespace(value=value, evidence=d.evidence(stored), manual=stored.manual, pending=stored.pending,
                           field_ids=[stored.field_id] if stored.field_id else [])


def itr_turnover_vs_bank(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    """One financial year, as business banking's turnover checks: incomplete, with the missing coverage named,
    unless the applicant's bank statements cover every month of it; no annualising."""
    v, out = view(ctx), []
    cfg = reader.load_statements(ctx.root)
    allowed = ctx.tol(rule.tolerance, 20.0)
    start = ctx.fy_start
    for a in v.applicants:
        if a.profile not in INCOME_PROFILES:
            continue
        returns = []
        for d in v.of(a.key, "income_tax_return"):
            line = statements_module.itr_lines(d, cfg).get("turnover") or _presumptive(d)
            ay = assessment_year_start(_value(d, "assessment_year"))
            if line is not None and ay:
                returns.append((ay, d, line))
        if not returns:
            out.append(absent(v, rule, a.name, a.key, types=["income_tax_return"],
                              na=f"No income tax return of {a.name} is on file.",
                              unread=f"The income tax return of {a.name} prints no turnover line (revenue from operations "
                                     "or gross receipts) in its computation, so the business credits in the bank "
                                     "cannot be held against it."))
            continue
        ay, d, line = max(returns, key=lambda r: r[0])
        fy_end = date(ay, 3, 31)
        fy = facts_module.fy_of(fy_end.year, fy_end.month, start)
        fy_label = facts_module.fy_name(fy, start)
        itr_figure = _side("Turnover in the income tax return", line.value, line.evidence[:12], line.manual,
                           awaiting=line.pending, field_ids=line.field_ids, sources=["income_tax_return"])
        stm = statements_of(v, a.key)
        if not stm.docs:
            out.append(absent(v, rule, a.name, a.key, types=["bank_statement"], sides=[itr_figure], na=
                              f"No bank statement of {a.name} has been read yet."))
            continue
        out.append(_turnover_finding(ctx, rule, a.name, v, stm, fy, fy_label, itr_figure, line, allowed))
    return out


def _turnover_finding(ctx, rule, name, v, stm, fy, fy_label, itr_figure, line, allowed) -> Finding:
    months = facts_module.fy_months(fy, ctx.fy_start)
    covered = stm.covered
    present = [m for m in months if m in covered]
    net = 0.0
    for credits in ctx.facts.credits:
        if credits.account in stm.accounts:
            net += sum(m.net for m in credits.by_month if _ym(m.month) in present)
    shown = TurnoverFigure(source="bank", label="Business credits in bank statements", value=net,
                           months_covered=len(present),
                           months_missing=[month_label(m) for m in months if m not in covered])
    bank = _side(shown.label, net, [], differs=False, sources=["bank_statement"])
    if len(present) < 12:
        return _finding(ctx, rule, "incomplete", [itr_figure, bank], name, note=_months_short(ctx, [shown]) + ".")
    variance = _variance(line.value, net)
    failed = variance > allowed
    itr_figure.differs = bank.differs = failed
    fmt = dict(name=name, year=fy_label, left=inr(line.value), right=inr(net), variance=f"{variance:.1f}%")
    if failed:
        return _finding(ctx, rule, "fail", [itr_figure, bank], name, **fmt)
    return _finding(ctx, rule, "pass", [itr_figure, bank], name,
                    note=f"Variance {variance:.1f}% within {allowed:g}%.")


def _ym(month: str) -> tuple[int, int]:
    year, _, mon = month.partition("-")
    return int(year), int(mon)


# --- XL-09: rent ---


def rent_vs_credits(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    allowed = ctx.tol(rule.tolerance, 10.0)
    voc = vocabulary()
    for a in v.applicants:
        agreements = v.of(a.key, "rent_agreement")
        if not agreements:
            continue
        d = agreements[0]
        stored = d.get("monthly_rent", "rent")
        rent = amount(stored.value) if stored is not None else None
        tenant = text(_value(d, "tenant_name", "tenant"))
        if not rent:
            out.append(_finding(ctx, rule, "incomplete", [], a.name,
                                note=f"The rent agreement of {a.name} is not read for the monthly rent yet."))
            continue
        stm = statements_of(v, a.key)
        if not stm.docs:
            out.append(absent(v, rule, a.name, a.key, types=["bank_statement"], na=
                              f"No bank statement of {a.name} has been read yet."))
            continue
        words = tenant.lower().split()[:1]
        found = [c for c in stm.credits if voc.has("rent", c.narration) or any(w in c.narration.lower() for w in words if len(w) >= 3)]
        by_month: dict[tuple[int, int], float] = {}
        for c in found:
            if c.when:
                by_month[(c.when.year, c.when.month)] = by_month.get((c.when.year, c.when.month), 0.0) + c.amount
        months = sorted(m for m in stm.covered)
        average = sum(by_month.get(m, 0.0) for m in months) / len(months) if months else 0.0
        variance = _variance(rent, average)
        over = variance > allowed
        sides = [_stored_side(v, v.label(d), d, stored, rent, differs=over),
                 _side("Rent credited in the bank", average, [e for c in found[:3] for e in c.evidence],
                       differs=over, sources=["bank_statement"])]
        fmt = dict(name=a.name, left=inr(rent), right=inr(average), variance=f"{variance:.1f}%")
        if over:
            out.append(_finding(ctx, rule, "fail", sides, a.name, **fmt))
        else:
            out.append(_finding(ctx, rule, "pass", sides, a.name, note=f"Rent credited is within {allowed:g}% of the agreement."))
    return out
