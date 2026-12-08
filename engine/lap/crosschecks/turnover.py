"""GST turnover against the return's turnover and the bank's credits (L-24.1 XL-08), per applicant.

Business banking's turnover rules (engine/crosschecks.py TO-02, TX-05; engine/facts.py) hold one entity's sources
against each other over one period. Here each applicant who runs a business is held on their own documents, with
the same flow:

- the same window for every source;
- every source must cover the whole window, or the outcome is incomplete and says which months are missing
  (the wording is engine/crosschecks.py `_months_short`);
- otherwise the two figures are within the tolerance or not.

Two comparisons are made for each applicant, each its own finding (the finding's scope names the applicant and
the comparison):

- GST outward supplies against the applicant's cleansed bank credits, over the twelve months the GST returns end
  with (the months need not be a financial year);
- GST outward supplies against the turnover in the income tax return (which excludes tax), on the taxable value, over the financial year
  the return covers."""

from __future__ import annotations

from dataclasses import dataclass

from ... import facts as facts_module
from ... import statements as statements_module
from ...configstore import reader
from ...configstore.schema import CrossCheckRule
from ...contracts import Finding, FindingSide, TurnoverFigure
from ...crosschecks import Context, _finding, _months_short, _side, _variance
from ...util import assessment_year_start, month_add, month_label, period_months
from .bank import statements_of
from .view import LapView, absent, text, view

TURNOVER_PROFILES = {"sep", "senp", "non_individual"}
WINDOW = 12
TAX_COLUMNS = ("igst", "cgst", "sgst", "cess")
inr = facts_module.inr

Month = tuple[int, int]


@dataclass(frozen=True)
class Return:
    """One GSTR-3B: the months it covers and its outward supplies."""

    months: tuple[Month, ...]
    value: float
    doc: object
    line: statements_module.Line
    gross: float = 0.0
    """Outward supplies with the tax charged on them (taxable value, IGST, CGST, SGST and cess of the same rows):
    what customers paid, so what the bank's credits are held against."""


def _returns(v: LapView, key: str, cfg) -> list[Return]:
    """The applicant's GST returns (the first for a period); a quarter's figure is one figure, never divided."""
    found: dict[tuple[Month, ...], Return] = {}
    for d in v.of(key, "gstr_3b"):
        tp, fy = d.get("tax_period"), d.get("financial_year")
        months = tuple(period_months(tp.value, fy.value if fy else None)) if tp else ()
        # A return whose period is not read is placed by the period the document was filed under ("Dec 2025").
        months = months or tuple(period_months(v.instance_key(d)))
        line = statements_module.gst_outward(d, cfg)
        if months and line and months not in found:
            found[months] = Return(months, line.value, d, line, _gross(d, cfg, line))
    return sorted(found.values(), key=lambda r: r.months)


def _gross(d, cfg, taxable: statements_module.Line) -> float:
    """The taxable value with the tax charged, from the same rows of the return's table. Business banking holds the
    taxable value against the bank (the bank's credits then run above it by the tax); a customer pays the tax too, so
    here the bank's credits are held against the gross figure and the return's turnover (which excludes tax) against
    the taxable one."""
    spec = cfg.gst_outward
    pattern = spec if spec.wordings else spec.row
    tax = sum(n for column in TAX_COLUMNS
              for n, _ in statements_module._find_all(d, spec.table, pattern, column, spec.label))
    return taxable.value + tax


def _present(returns: list[Return]) -> set[Month]:
    return {m for r in returns for m in r.months}


def _gst_side(returns: list[Return], label: str, window: list[Month], *, gross: bool = False) -> FindingSide:
    inside = [r for r in returns if set(r.months) <= set(window)]
    return _side(label, sum(r.gross if gross else r.value for r in inside), [e for r in inside[:12] for e in r.line.evidence[:1]],
                 any(r.line.manual for r in inside), awaiting=any(r.line.pending for r in inside),
                 field_ids=[i for r in inside for i in r.line.field_ids], sources=["gstr_3b"])


def _figure(label: str, source: str, covered: set[Month], window: list[Month]) -> TurnoverFigure:
    present = [m for m in window if m in covered]
    return TurnoverFigure(source=source, label=label, value=None, months_covered=len(present),  # type: ignore[arg-type]
                          months_missing=[month_label(m) for m in window if m not in covered])


def _short(ctx: Context, figures: list[TurnoverFigure]) -> str:
    return _months_short(ctx, [f for f in figures if f.months_missing]) + "."


def _compare(ctx: Context, rule: CrossCheckRule, scope: str, name: str, period: str, left: FindingSide,
             right: FindingSide, left_label: str, right_label: str, allowed: float) -> Finding:
    a, b = float(left.value or 0), float(right.value or 0)
    variance = _variance(a, b)
    failed = variance > allowed
    left.differs = right.differs = failed
    if failed:
        return _finding(ctx, rule, "fail", [left, right], scope, name=name, period=period, left=inr(a), right=inr(b),
                        left_label=left_label, right_label=right_label, variance=f"{variance:.1f}%")
    return _finding(ctx, rule, "pass", [left, right], scope,
                    note=f"Variance {variance:.1f}% within {allowed:g}%.")


def gst_turnover(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    cfg = reader.load_statements(ctx.root)
    allowed = ctx.tol(rule.tolerance, 10.0)
    for a in v.applicants:
        if a.profile not in TURNOVER_PROFILES:
            continue
        returns = _returns(v, a.key, cfg)
        out.append(_against_bank(ctx, rule, v, a, returns, allowed))
        out.append(_against_return(ctx, rule, v, a, returns, allowed))
    return out


def scope_of(name: str, against: str) -> str:
    return f"{name} · {against}"


def _no_returns(ctx: Context, rule: CrossCheckRule, v: LapView, a, scope: str) -> Finding:
    registered = bool(text(a.values.get("gstin")))
    return absent(v, rule, scope, a.key, types=["gstr_3b"],
                  na=(f"No GST returns of {a.name} have been read yet." if registered
                      else f"{a.name} has no GSTIN on the application and no GST return on file."),
                  unread=f"The GST returns of {a.name} are not read for outward supplies yet.")


def _against_bank(ctx: Context, rule: CrossCheckRule, v: LapView, a, returns: list[Return], allowed: float) -> Finding:
    scope = scope_of(a.name, "bank credits")
    if not returns:
        return _no_returns(ctx, rule, v, a, scope)
    last = max(m for r in returns for m in r.months)
    window = [month_add(*last, k - (WINDOW - 1)) for k in range(WINDOW)]
    period = f"{month_label(window[0])} to {month_label(window[-1])}"
    gst = _gst_side(returns, "GST outward supplies including tax", window, gross=True)
    stm = statements_of(v, a.key)
    if not stm.docs:
        return absent(v, rule, scope, a.key, types=["bank_statement"], sides=[gst],
                      na=f"No bank statement of {a.name} has been read yet.")
    short = [_figure("GST outward supplies", "gst", _present(returns), window),
             _figure("Business credits in bank statements", "bank", stm.covered, window)]
    if any(f.months_missing for f in short):
        return _finding(ctx, rule, "incomplete", [gst], scope, note=_short(ctx, short))
    net = 0.0
    for credits in ctx.facts.credits:
        if credits.account in stm.accounts:
            net += sum(m.net for m in credits.by_month if _month(m.month) in window)
    bank = _side("Business credits in bank statements", net, [], sources=["bank_statement"])
    return _compare(ctx, rule, scope, a.name, period, gst, bank, "GST outward supplies including tax",
                    "business credits in bank statements", allowed)


def _month(value: str) -> Month:
    year, _, mon = value.partition("-")
    return int(year), int(mon)


def _return_turnover(d, cfg):
    from . import income

    return statements_module.itr_lines(d, cfg).get("turnover") or income._presumptive(d)


def _against_return(ctx: Context, rule: CrossCheckRule, v: LapView, a, returns: list[Return],
                    allowed: float) -> Finding:
    scope = scope_of(a.name, "income tax return")
    cfg = reader.load_statements(ctx.root)
    filed = []
    for d in v.of(a.key, "income_tax_return"):
        line, ay = _return_turnover(d, cfg), assessment_year_start(_stored(d, "assessment_year"))
        if line is not None and ay:
            filed.append((ay, d, line))
    if not filed:
        return absent(v, rule, scope, a.key, types=["income_tax_return"],
                      sides=[_gst_side(returns, "GST outward supplies", sorted(_present(returns)))] if returns else [],
                      na=f"No income tax return of {a.name} is on file.",
                      unread=f"The income tax return of {a.name} prints no turnover line, so GST outward supplies "
                             "cannot be held against it.")
    if not returns:
        return _no_returns(ctx, rule, v, a, scope)
    present = _present(returns)
    start = ctx.fy_start
    years = [(ay, d, line, facts_module.fy_of(ay, 3, start)) for ay, d, line in sorted(filed, key=lambda f: -f[0])]
    # The latest return whose year the GST returns cover; else the latest return, which says what is missing.
    ay, d, line, fy = next((y for y in years if set(facts_module.fy_months(y[3], start)) <= present), years[0])
    window = facts_module.fy_months(fy, start)
    label = facts_module.fy_name(fy, start)
    itr = _side("Turnover in the income tax return", line.value, line.evidence[:12], line.manual,
                awaiting=line.pending, field_ids=line.field_ids, sources=["income_tax_return"])
    gst = _gst_side(returns, "GST outward supplies", window)
    short = [_figure("GST outward supplies", "gst", present, window)]
    if short[0].months_missing:
        return _finding(ctx, rule, "incomplete", [itr, gst], scope, note=_short(ctx, short))
    return _compare(ctx, rule, scope, a.name, label, gst, itr, "GST outward supplies",
                    "turnover in the income tax return", allowed)


def _stored(d, name: str):
    stored = d.get(name)
    return stored.value if stored is not None else None
