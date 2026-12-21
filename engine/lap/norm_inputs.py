"""What the loan against property norms read (docs/lap-functional-requirements.md L-25; engine/lap/norms.py).

Every input comes from the documents through the cross-checks' `LapView` (engine/lap/crosschecks/view.py), so a
document is attributed to an applicant or a property exactly as the checks attribute it, and the same readings
carry their evidence, their review state and whether a person entered them. Dates of birth are read as XL-02 reads
them; ages and vintages run to the case's fixed `as_of` date, never the clock (CLAUDE.md rule 5).

An input comes back as a `Fact`: its value (a number or words), the source figures with their evidence, and what
stands in the way of using it: what is not on file, or which reading still awaits review. A fact with either is
never judged: the norm cannot be evaluated (L-25.2).

This module holds the case's and the applicants' inputs; engine/lap/norm_property.py the properties', and
engine/lap/norm_income.py documented income, obligations and the figures built on them."""

from __future__ import annotations

import re
import sqlite3
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .. import completeness, facts as facts_module, policy as policy_module
from ..configstore import reader
from ..configstore.lap_policy_schema import LapNormsConfig
from ..contracts import CaseDetail, Evidence, LapApplicant, LapProperty, NormFigure, NormInput, NormStep
from ..crosschecks import Context
from ..util import display_date, format_inr, parse_date
from .config import load_lap_config
from .crosschecks.view import LapView, Reading, amount, evidence, readings, text, view
from .policy import LapPolicy

MONTHS_PER_YEAR = 12
THREE_MONTHS = 3
NORM_MONTHS = 36
DPD_WINDOW = 12


@dataclass
class Fact:
    """One input of a norm for one applicant, one property or the case."""

    value: float | None = None
    text: str | None = None
    """Words, where the input is words (an opinion, a property type)."""
    key: str | None = None
    """The identifier a list is tested by (a property type's id), where it is not the text shown."""
    inputs: list[NormInput] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    awaiting: list[str] = field(default_factory=list)
    note: str | None = None
    """How the figure was reached, where it matters: "on declared value"."""
    threshold: float | None = None
    """A cap this input carries with it (the FOIR cap of its income band, a property's loan-to-value cap)."""
    formula: str | None = None
    not_applicable: bool = False
    values: list[str] = field(default_factory=list)
    """Several readings of words (every opinion of the reports on file), each tested."""
    steps: list[NormStep] = field(default_factory=list)
    """How the figure was reached, step by step, where the input says more than its figures listed."""
    sum: str | None = None
    """The formula with the case's own figures ("INR 16,00,000 ÷ INR 30,00,000 × 100")."""
    cap_basis: str | None = None
    """Where the cap this input carries comes from."""

    @property
    def ready(self) -> bool:
        return not self.missing and not self.awaiting and not self.not_applicable


@dataclass
class Env:
    """What every input reads: the case, the cross-checks' view of its documents, and the configuration."""

    conn: sqlite3.Connection
    root: Path
    case: CaseDetail
    v: LapView
    config: LapNormsConfig
    grids: LapPolicy
    as_of: date
    cache: dict = field(default_factory=dict)

    @property
    def loan_inr(self) -> int:
        return int(self.case.amount_inr or 0)

    @property
    def case_type(self) -> str:
        return text(self.v.loan.get("case_type"))

    @property
    def tenor_months(self) -> int:
        value = self.v.loan.get("tenor_months")
        return int(value) if isinstance(value, int) and not isinstance(value, bool) and value > 0 \
            else self.grids.tenor.default_months

    def once(self, key: str, make):
        """One computation per assessment, however many norms read it."""
        if key not in self.cache:
            self.cache[key] = make()
        return self.cache[key]


def build_env(conn: sqlite3.Connection, root: Path, case: CaseDetail, config: LapNormsConfig, grids: LapPolicy) -> Env:
    ctx = Context(root, case, facts_module.compute(conn, root, case))
    return Env(conn=conn, root=root, case=case, v=view(ctx), config=config, grids=grids,
               as_of=date.fromisoformat(case.as_of))


# --- Words and figures ---


def years_text(value: float) -> str:
    return policy_module.unit_text(value, "years")


def count_text(value: float, word: str) -> str:
    return f"{int(value)} {word}" if value == 1 else f"{int(value)} {word}s"


def given(name: str, label: str, value: float | None = None, *, words: str | None = None,
          found: list[Evidence] | None = None, manual: bool = False, pending: bool = False, basis: str = "document",
          refs: list[str] | None = None) -> NormInput:
    return NormInput(name=name, label=label, value=value, text=words, evidence=found or [], relies_on_manual=manual,
                     awaiting_review=pending, basis=basis, refs=refs or [])  # type: ignore[arg-type]


def rupees(value: float | None) -> str:
    """An amount to the rupee, for a sum a reader can check: INR 4,35,500 (never INR 4.36 lakh)."""
    return "—" if value is None else f"INR {format_inr(round(value))}"


def figure(label: str, words: str, *, found: list[Evidence] | None = None, basis: str = "document",
           key: str | None = None, manual: bool = False, pending: bool = False,
           document: str | None = None) -> NormFigure:
    """One figure of a working. The document's name is filled in from its evidence when the norm is put together
    (engine/lap/norms.py)."""
    return NormFigure(label=label, text=words, evidence=found or [], basis=basis, key=key,  # type: ignore[arg-type]
                      relies_on_manual=manual, awaiting_review=pending, document=document)


def configured(label: str, words: str, key: str) -> NormFigure:
    """A figure the configuration sets, with where it is set."""
    return figure(label, words, basis="configuration", key=key)


def figure_of(i: NormInput, label: str | None = None) -> NormFigure:
    """An input as a figure of a working: every page it was read from, or where else it came from."""
    words = i.text if i.text is not None else ("—" if i.value is None else f"{i.value:g}")
    basis = i.basis if i.basis in ("form", "declared", "case", "checklist") else "document"
    return figure(label or i.label, words, found=list(i.evidence), basis=basis, manual=i.relies_on_manual,
                  pending=i.awaiting_review)


def step(label: str, words: str | None = None, *, how: str | None = None, figures: list[NormFigure] | None = None,
         steps: list[NormStep] | None = None) -> NormStep:
    return NormStep(label=label, text=words, how=how, figures=figures or [], steps=steps or [])


def of_reading(name: str, label: str, r: Reading, value: float | None = None, words: str | None = None) -> NormInput:
    stored = r.stored
    return given(name, label, value, words=words if words is not None else r.value, found=evidence(r),
                 manual=bool(stored and stored.manual), pending=bool(stored and stored.pending))


def add_months(start: date, months: int) -> date:
    """The date this many months on; the last day of a shorter month (31 January + 1 month is 28 February)."""
    index = start.year * MONTHS_PER_YEAR + start.month - 1 + months
    year, month = divmod(index, MONTHS_PER_YEAR)
    return date(year, month + 1, min(start.day, monthrange(year, month + 1)[1]))


def months_between(since: date, until: date) -> int:
    return policy_module.completed_months(since, until)


def form_value(values: dict, key: str) -> str:
    return text(values.get(key))


def option_label(list_id: str, option: str) -> str:
    cfg = load_lap_config()
    return next((o.label for o in cfg.options.get(list_id, []) if o.id == option), option.replace("_", " "))


# --- The documents' dates ---


def _full_date(value: str) -> str:
    parsed = parse_date(value) if len(value) > 4 else None
    return parsed.isoformat() if parsed else ""


def birth_date(env: Env, a: LapApplicant) -> Fact:
    """The applicant's date of birth as the documents give it (XL-02's sources): a full date only, the same on
    every document that gives one. Documents that differ are a finding of XL-02; here they are an input that cannot
    be relied on, so the norm is not judged on either."""
    def read() -> Fact:
        rule = next((r for r in reader.load_crosschecks(env.root).lap_rules if r.id == "XL-02"), None)
        sources = list(rule.sources) if rule else ["pan_card", "aadhaar_masked", "consumer_bureau_report"]
        found = readings(env.v, env.v.of(a.key), sources, ("date_of_birth",), identity="dob", clean=_full_date)
        fact = Fact()
        if not found:
            fact.missing.append("Date of birth")
            return fact
        dates = {r.value for r in found}
        shown = [of_reading(f"date_of_birth:{a.key}", "Date of birth", r,
                            words=display_date(date.fromisoformat(r.value))) for r in found]
        fact.inputs = shown
        if len(dates) > 1:
            fact.missing.append("Date of birth (the documents give different dates)")
            return fact
        fact.awaiting = ["Date of birth"] if any(i.awaiting_review for i in shown) else []
        fact.text = found[0].value
        return fact

    return env.once(f"dob:{a.key}", read)


def age_at_application(env: Env, a: LapApplicant) -> Fact:
    dob = birth_date(env, a)
    if not dob.ready:
        return Fact(inputs=dob.inputs, missing=dob.missing, awaiting=dob.awaiting)
    born = date.fromisoformat(dob.text or "")
    years = months_between(born, env.as_of) / MONTHS_PER_YEAR
    return Fact(value=round(years, 4), text=years_text(years), inputs=dob.inputs,
                formula="Date of birth to the as-of date", sum=f"{display_date(born)} to {display_date(env.as_of)}",
                steps=[_born(dob, born), _as_of(env)])


def age_at_maturity(env: Env, a: LapApplicant) -> Fact:
    dob = birth_date(env, a)
    tenor = env.tenor_months
    if not dob.ready:
        return Fact(inputs=dob.inputs, missing=dob.missing, awaiting=dob.awaiting)
    maturity = add_months(env.as_of, tenor)
    born = date.fromisoformat(dob.text or "")
    years = months_between(born, maturity) / MONTHS_PER_YEAR
    basis = "form" if isinstance(env.v.loan.get("tenor_months"), int) else "case"
    ends = step("Date the tenor ends", display_date(maturity),
                how=f"{display_date(env.as_of)} + {count_text(tenor, 'month')}", figures=[tenor_figure(env)])
    return Fact(value=round(years, 4), text=years_text(years), formula="Date of birth to the date the tenor ends",
                sum=f"{display_date(born)} to {display_date(maturity)}", steps=[_born(dob, born), _as_of(env), ends],
                inputs=[*dob.inputs, given("tenor_months", "Requested tenor", tenor,
                                           words=count_text(tenor, "month"), basis=basis)])


def _born(dob: Fact, born: date) -> NormStep:
    """The date of birth, with every document that gives it."""
    return step("Date of birth", display_date(born), how="The same date on every document that gives one",
                figures=[figure_of(i) for i in dob.inputs])


def _as_of(env: Env) -> NormStep:
    return step("As-of date of the appraisal", display_date(env.as_of),
                figures=[figure("As-of date", display_date(env.as_of), basis="case")])


def tenor_figure(env: Env) -> NormFigure:
    """The tenor asked for on the application form; the configured default when the form gives none."""
    tenor = env.tenor_months
    if isinstance(env.v.loan.get("tenor_months"), int):
        return figure("Requested tenor", count_text(tenor, "month"), basis="form")
    return configured("Tenor (the form gives none)", count_text(tenor, "month"), "lap_grids.tenor.default_months")


# --- Vintage ---


def vintage_years(env: Env, a: LapApplicant) -> Fact:
    """Employment (date of joining) or business vintage (registration date), by the applicant's profile."""
    sources = env.config.vintage_sources.get(a.profile or "", [])
    for source in sources:
        doc_type, _, name = source.partition(".")
        found = readings(env.v, env.v.of(a.key), [doc_type], (name,), clean=_full_date)
        if found:
            # The latest date any of them gives: the shortest vintage, so a doubt never helps the applicant.
            latest = max(found, key=lambda r: r.value)
            since = date.fromisoformat(latest.value)
            years = months_between(since, env.as_of) / MONTHS_PER_YEAR
            label = "Date of joining" if name == "date_of_joining" else "Start date"
            shown = of_reading(f"vintage_start:{a.key}", label, latest, words=display_date(since))
            how = "The latest date the documents give" if len(found) > 1 else None
            return Fact(value=round(years, 4), text=years_text(years), inputs=[shown],
                        awaiting=["Start date"] if shown.awaiting_review else [],
                        formula="Start date to the as-of date",
                        sum=f"{display_date(since)} to {display_date(env.as_of)}",
                        steps=[step(label, display_date(since), how=how,
                                    figures=[figure_of(of_reading("", label, r, words=display_date(
                                        date.fromisoformat(r.value)))) for r in found]), _as_of(env)])
    return Fact(missing=["Date of joining or of starting the business"] if sources else ["Start date"])


# --- The bureau ---


def _latest_bureau(env: Env, a: LapApplicant):
    reports = env.v.of(a.key, "consumer_bureau_report")
    if not reports:
        return None

    def dated(d) -> tuple[date, int]:
        stored = d.get("report_date")
        return (parse_date(stored.value) if stored else None) or date.min, reports.index(d)

    return max(reports, key=dated)


def _no_report(label: str) -> Fact:
    return Fact(missing=[label])


def bureau_score(env: Env, a: LapApplicant) -> Fact:
    report = _latest_bureau(env, a)
    stored = report.get("score") if report else None
    if report is None or stored is None:
        return _no_report("Bureau score")
    value = amount(stored.value)
    if value is None:
        return _no_report("Bureau score")
    shown = given(f"bureau_score:{a.key}", "Bureau score", value, words=f"{value:g}", found=report.evidence(stored),
                  manual=stored.manual, pending=stored.pending)
    return Fact(value=value, text=f"{value:g}", inputs=[shown], awaiting=["Bureau score"] if stored.pending else [])


def _dpd_of(raw: object) -> int | None:
    """The worst days past due in a printed history ("000 000 030 ..."), the most recent 12 months."""
    months = [int(t) for t in re.findall(r"(?<![\d.])\d{1,3}(?![\d.])", text(raw))][:DPD_WINDOW]
    return max(months) if months else None


def _printed_dpd(report, a: LapApplicant) -> Fact:
    """When the accounts table carries no history, the days past due the report prints for its accounts, in the
    order printed (`dpd_values`): the worst of them, labelled as taken from the whole report."""
    found = [(int(t), v) for v in report.list("dpd_values")
             for t in re.findall(r"(?<![\d.])\d{1,3}(?![\d.])", text(v.value))]
    if not found:
        return _no_report("Days past due on the bureau accounts")
    worst, stored = max(found, key=lambda x: x[0])
    pending = any(v.pending for _, v in found)
    shown = given(f"max_dpd_12m:{a.key}", "Worst days past due", worst, words=count_text(worst, "day"),
                  found=report.evidence(stored), manual=stored.manual, pending=pending)
    return Fact(value=worst, text=count_text(worst, "day"), inputs=[shown],
                awaiting=["Days past due"] if pending else [],
                formula="Worst of the days past due the report prints for its accounts")


def max_dpd_12m(env: Env, a: LapApplicant) -> Fact:
    report = _latest_bureau(env, a)
    if report is None:
        return _no_report("Bureau report")
    rows = [(r, _dpd_of(r["dpd_history"].value)) for r in report.rows("accounts") if r.get("dpd_history")]
    rows = [(r, d) for r, d in rows if d is not None]
    if not rows:
        return _printed_dpd(report, a)
    cell, worst = max(rows, key=lambda x: x[1])
    stored = cell["dpd_history"]
    pending = any(r["dpd_history"].pending for r, _ in rows)
    shown = given(f"max_dpd_12m:{a.key}", "Worst days past due", worst, words=count_text(worst, "day"),
                  found=report.evidence(stored), manual=stored.manual, pending=pending)
    return Fact(value=worst, text=count_text(worst, "day"), inputs=[shown],
                awaiting=["Days past due"] if pending else [], formula="Worst of the accounts' last 12 months")


def _has(words: list[str], where: str) -> bool:
    """Whether any of the words is in the text as a whole word ("car" is not in "credit card")."""
    return any(re.search(rf"(?<![a-z]){re.escape(w.lower())}(?![a-z])", where.lower()) for w in words)


LEADING_DATE = re.compile(r"^\s*(\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}[ -][A-Za-z]{3,9}[ -,]+\d{4})")
"""A date at the start of a cell: some bureau layouts set the next column so close that the reader takes the two as
one cell ("22-11-2026 Quickcred Finance Ltd")."""


def _row_date(row: dict, *names: str) -> date | None:
    for name in names:
        if not row.get(name):
            continue
        value = row[name].value
        parsed = parse_date(value)
        if parsed is None and isinstance(value, str) and (lead := LEADING_DATE.match(value)):
            parsed = parse_date(lead.group(1))
        if parsed:
            return parsed
    return None


def _report_date(report) -> date | None:
    stored = report.get("report_date") if report else None
    return parse_date(stored.value) if stored else None


def adverse_accounts_36m(env: Env, a: LapApplicant) -> Fact:
    report = _latest_bureau(env, a)
    rows = report.rows("accounts") if report else []
    if not rows:
        return _no_report("Bureau accounts")
    words = [w.lower() for w in env.config.bureau.get("adverse_status", [])]
    since = add_months(env.as_of, -NORM_MONTHS)
    hits, cells, pending = [], [], False
    for r in rows:
        status = text(r["status"].value).lower() if r.get("status") else ""
        if not _has(words, status):
            continue
        # An account written off or settled is dated by its closing or reporting date; where the report gives
        # neither, the status is as reported on the report's own date (never the date it was opened: a loan opened
        # years ago may have been settled last year).
        when = _row_date(r, "date_closed", "date_reported") or _report_date(report)
        if when is None or since <= when <= env.as_of:
            hits.append(r)
            cells.append(r["status"])
            pending = pending or r["status"].pending
    shown = given(f"adverse_accounts_36m:{a.key}", "Written-off or settled accounts", len(hits),
                  words=count_text(len(hits), "account"),
                  found=[e for c in cells[:3] for e in report.evidence(c)] if hits else report.evidence(),
                  pending=pending)
    return Fact(value=len(hits), text=count_text(len(hits), "account"), inputs=[shown],
                awaiting=["Account status"] if pending else [], formula="Accounts written off or settled in 36 months")


def unsecured_enquiries_3m(env: Env, a: LapApplicant) -> Fact:
    report = _latest_bureau(env, a)
    rows = report.rows("enquiries") if report else []
    if not rows:
        return _no_report("Bureau enquiries")
    secured = [w.lower() for w in env.config.bureau.get("secured_purpose", [])]
    since = add_months(env.as_of, -THREE_MONTHS)
    hits, pending = [], False
    for r in rows:
        when = _row_date(r, "date")
        purpose = text(r["purpose"].value).lower() if r.get("purpose") else ""
        if when is None or not since <= when <= env.as_of or _has(secured, purpose):
            continue
        hits.append(r)
        pending = pending or any(c.pending for c in r.values())
    found = [e for r in hits[:3] for e in report.evidence(*r.values())]
    shown = given(f"unsecured_enquiries_3m:{a.key}", "Unsecured enquiries", len(hits),
                  words=count_text(len(hits), "enquiry").replace("enquirys", "enquiries"),
                  found=found or report.evidence(), pending=pending)
    return Fact(value=len(hits), text=shown.text, inputs=[shown], awaiting=["Enquiries"] if pending else [],
                formula="Enquiries in the last 3 months other than for secured credit")


# --- The case ---


def loan_amount(env: Env, _: object = None) -> Fact:
    return Fact(value=float(env.loan_inr), text=facts_module.inr(env.loan_inr),
                inputs=[given("loan_amount", "Loan amount", env.loan_inr, words=facts_module.inr(env.loan_inr),
                              basis="form")])


def topup_pct(env: Env, _: object = None) -> Fact:
    """The top-up as a share of the loan taken over: a BT plus top-up case's top-up over its BT amount; a top-up
    case's loan over what is outstanding."""
    loan, kind = env.v.loan, env.case_type
    top = amount(loan.get("topup_amount_inr")) if kind == "bt_top_up" else float(env.loan_inr)
    base = amount(loan.get("bt_amount_inr")) if kind == "bt_top_up" else amount(loan.get("existing_outstanding_inr"))
    missing = [label for label, v in (("Top-up amount", top), ("Loan taken over", base)) if not v]
    if missing:
        return Fact(missing=missing)
    pct = round(top / base * 100, 4)  # type: ignore[operator]
    return Fact(value=pct, text=f"{pct:.1f}%", formula="Top-up ÷ Loan taken over × 100",
                sum=f"{rupees(top)} ÷ {rupees(base)} × 100",
                inputs=[given("topup_amount", "Top-up", top, words=facts_module.inr(top or 0), basis="form"),
                        given("loan_taken_over", "Loan taken over", base, words=facts_module.inr(base or 0),
                              basis="form")])


def end_use(env: Env, _: object = None) -> Fact:
    use = form_value(env.v.loan, "end_use")
    if not use:
        return Fact(missing=["End use"])
    return Fact(text=option_label("end_uses", use), key=use,
                inputs=[given("end_use", "End use", words=option_label("end_uses", use), basis="form")])


def blocking_items_open(env: Env, _: object = None) -> Fact:
    readiness, _unused = completeness.evaluate(env.conn, env.root, env.case)
    open_items = [s.item_id for s in readiness.items if s.blocking and s.status not in ("satisfied", "waived")]
    count = readiness.blocking_open
    return Fact(value=count, text=str(count), formula="Blocking checklist items open",
                inputs=[given("blocking_items_open", "Blocking checklist items open", count, words=str(count),
                              basis="checklist", refs=open_items)])


def scope_name(env: Env, inst: LapApplicant | LapProperty | None) -> str:
    if isinstance(inst, LapApplicant):
        return inst.name
    if isinstance(inst, LapProperty):
        return env.v.property_scope(inst)
    return ""
