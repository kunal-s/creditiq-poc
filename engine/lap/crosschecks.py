"""Loan against property cross-checks (docs/lap-functional-requirements.md L-17 to L-22).

Business banking's cross-checks compare one borrowing entity. A loan against property case has several
applicants and properties, so each check here runs for each applicant or property it concerns (the
finding's scope names them), on the documents matched to that applicant (engine/lap/checklist.py: by
PAN, then Aadhaar last four digits, then name). The rules and their words are configuration
(config/crosschecks.yaml, `products: [lap]`); engine/crosschecks.py builds, stores and shows the findings
as it does business banking's.

A check whose documents are not read for values says so (outcome incomplete) rather than passing.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field

from .. import completeness
from ..configstore.schema import CrossCheckRule
from ..contracts import Evidence, Finding, FindingSide
from ..crosschecks import Context, _finding, _side
from ..db import connect
from ..names import similarity
from ..parties import name_tolerance
from .checklist import AADHAAR_FIELDS, NAMES_SOMEONE_ELSE, _owner
from .config import load_lap_config
from .labels import place, property_name
from .read import lap_case

INCOME_PROFILES = {"sep", "senp", "non_individual"}
ITR_TYPES = ("income_tax_return", "itr_acknowledgement")
NAME_FIELDS = ("person_name", "name", "taxpayer_name", "account_holder_name", "holder_name")
ITR_INCOME_FIELDS = ("total_income", "gross_total_income")
DECLARED = "Application form"


@dataclass
class _Case:
    """What every LAP check reads, loaded once per run."""

    detail: object
    docs: list
    owners: dict[str, str | None]
    files: dict[str, str] = field(default_factory=dict)

    @property
    def applicants(self) -> list:
        return list(self.detail.applicants) if self.detail else []

    @property
    def properties(self) -> list:
        return list(self.detail.properties) if self.detail else []


def _case(ctx: Context) -> _Case:
    cached = getattr(ctx, "_lap_case", None)
    if cached is not None:
        return cached
    conn = connect(ctx.root)
    try:
        detail = lap_case(conn, ctx.case.id)
        data = completeness.load_case_data(conn, ctx.case)
    finally:
        conn.close()
    applicants = detail.applicants if detail else []
    tolerance = name_tolerance(ctx.root)
    docs = [d for d in data.docs if d.status in completeness.USABLE]
    owners = {d.id: _owner(d, applicants, tolerance) for d in docs}
    found = _Case(detail=detail, docs=docs, owners=owners, files={d.id: d.label for d in docs})
    ctx._lap_case = found  # type: ignore[attr-defined]
    return found


def _identity(d) -> dict:
    return json.loads(d.row["identity"] or "{}") if "identity" in d.row.keys() else {}


def _text(value: object) -> str:
    return str(value).strip() if value not in (None, "") else ""


def _evidence(d) -> list[Evidence]:
    return [Evidence(document_id=d.id, page=max(1, int(d.row["page_from"] or 1)))]


def _doc_label(ctx: Context, d) -> str:
    kind = next((ctx.type_names.get(t, t) for t in d.types), "Document")
    return f"{kind} ({d.label})"


def _declared(value: object) -> FindingSide:
    return _side(DECLARED, _text(value) or None, [], manual=True)


def _of(lap: _Case, key: str) -> list:
    return [d for d in lap.docs if lap.owners.get(d.id) == key]


def _join(items: list[str]) -> str:
    items = list(dict.fromkeys(i for i in items if i))
    if not items:
        return ""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _sides(ctx: Context, declared: str, stated: list[tuple], differs: Callable[[str], bool]) -> list[FindingSide]:
    return [_declared(declared)] + [_side(_doc_label(ctx, d), v, _evidence(d), differs=differs(v)) for d, v in stated[:6]]


# --- Identity (L-17) ---


def _pan(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    lap, out = _case(ctx), []
    for a in lap.applicants:
        declared = _text(a.values.get("pan")).upper()
        if not declared:
            out.append(_finding(ctx, rule, "not_applicable", [], a.name, note=f"No PAN for {a.name} on the form."))
            continue
        stated = [(d, (_text(_identity(d).get("pan")) or _text(d.value("pan"))).upper()) for d in _of(lap, a.key)]
        stated = [(d, p) for d, p in stated if p]
        if not stated:
            out.append(_finding(ctx, rule, "incomplete", [_declared(declared)], a.name,
                                note=f"No document of {a.name} states a PAN yet."))
            continue
        differ = [(d, p) for d, p in stated if p != declared]
        sides = _sides(ctx, declared, stated, lambda v: v != declared)
        if differ:
            out.append(_finding(ctx, rule, "fail", sides, a.name, name=a.name, declared=declared,
                                found=_join([p for _, p in differ]), files=_join([lap.files[d.id] for d, _ in differ])))
        else:
            out.append(_finding(ctx, rule, "pass", sides, a.name, note=f"Every document of {a.name} states this PAN."))
    return out


def _name(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    lap, out = _case(ctx), []
    threshold = ctx.tol(rule.tolerance, 0.85)
    for a in lap.applicants:
        stated = [(d, _text(_identity(d).get("name")) or _text(d.value(*NAME_FIELDS))) for d in _of(lap, a.key)]
        stated = [(d, n) for d, n in stated if n]
        if not stated:
            out.append(_finding(ctx, rule, "incomplete", [_declared(a.name)], a.name,
                                note=f"No document of {a.name} states a name yet."))
            continue
        differ = [(d, n) for d, n in stated if similarity(n, a.name) < threshold]
        sides = _sides(ctx, a.name, stated, lambda v: similarity(v, a.name) < threshold)
        if differ:
            out.append(_finding(ctx, rule, "fail", sides, a.name, name=a.name,
                                found=_join([n for _, n in differ]), files=_join([lap.files[d.id] for d, _ in differ])))
        else:
            out.append(_finding(ctx, rule, "pass", sides, a.name, note=f"Every document of {a.name} names them alike."))
    return out


def _last4(value: object) -> str:
    digits = "".join(ch for ch in _text(value) if ch.isdigit())
    return digits[-4:] if len(digits) >= 4 else ""


def _aadhaar(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    lap, out = _case(ctx), []
    for a in lap.applicants:
        declared = _last4(a.values.get("aadhaar_last4"))
        if not declared:
            out.append(_finding(ctx, rule, "not_applicable", [], a.name,
                                note=f"No Aadhaar digits for {a.name} on the form."))
            continue
        stated = [(d, _last4(_identity(d).get("aadhaar") or d.value(*AADHAAR_FIELDS))) for d in _of(lap, a.key)]
        stated = [(d, f"·{x}") for d, x in stated if x]
        shown = f"·{declared}"
        if not stated:
            out.append(_finding(ctx, rule, "incomplete", [_declared(shown)], a.name,
                                note=f"No document of {a.name} shows Aadhaar digits yet."))
            continue
        differ = [(d, x) for d, x in stated if x != shown]
        sides = _sides(ctx, shown, stated, lambda v: v != shown)
        if differ:
            out.append(_finding(ctx, rule, "fail", sides, a.name, name=a.name, declared=declared,
                                found=_join([x.lstrip("·") for _, x in differ]),
                                files=_join([lap.files[d.id] for d, _ in differ])))
        else:
            out.append(_finding(ctx, rule, "pass", sides, a.name,
                                note=f"Every document of {a.name} shows the same last four digits."))
    return out


def _named_others(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    lap = _case(ctx)
    if not lap.docs:
        return [_finding(ctx, rule, "not_applicable", [], note="No document has been read yet.")]
    others = [d for d in lap.docs if lap.owners.get(d.id) == NAMES_SOMEONE_ELSE]
    if not others:
        return [_finding(ctx, rule, "pass", [],
                         note="Every document that names a person names someone on this application.")]
    by_file: dict[str, list] = {}
    for d in others:
        by_file.setdefault(lap.files[d.id], []).append(d)
    sides = [_side(name, f"{len(docs)} document{'s' if len(docs) != 1 else ''}",
                   [e for d in docs[:3] for e in _evidence(d)], differs=True) for name, docs in list(by_file.items())[:6]]
    return [_finding(ctx, rule, "fail", sides, files=_join(list(by_file)), n=str(len(others)))]


# --- Income and banking (L-19, L-20) ---


def _amount(value: object) -> float | None:
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _itr_income(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    lap, out = _case(ctx), []
    allowed = ctx.tol(rule.tolerance, 25.0)
    for a in lap.applicants:
        if a.profile not in INCOME_PROFILES:
            continue
        monthly = _amount(a.values.get("monthly_income_inr"))
        if not monthly:
            out.append(_finding(ctx, rule, "not_applicable", [], a.name,
                                note=f"No monthly income declared for {a.name} on the form."))
            continue
        declared = monthly * 12
        shown = f"INR {declared:,.0f} a year"
        returns = [d for d in _of(lap, a.key)
                   if set(d.types) & set(ITR_TYPES) and _amount(d.value(*ITR_INCOME_FIELDS)) is not None]
        if not returns:
            out.append(_finding(ctx, rule, "incomplete", [_declared(shown)], a.name,
                                note=f"No income tax return of {a.name} has been read yet.",
                                missing=[ctx.type_names.get(ITR_TYPES[0], ITR_TYPES[0])]))
            continue
        latest = max(returns, key=lambda d: _text(d.value("assessment_year")))
        income = _amount(latest.value(*ITR_INCOME_FIELDS)) or 0.0
        variance = abs(income - declared) / declared * 100
        over = variance > allowed
        sides = [_declared(shown), _side(_doc_label(ctx, latest), f"INR {income:,.0f}", _evidence(latest), differs=over)]
        out.append(_finding(ctx, rule, "fail" if over else "pass", sides, a.name, name=a.name,
                            declared=f"INR {declared:,.0f}", found=f"INR {income:,.0f}",
                            year=_text(latest.value("assessment_year")) or "the latest year",
                            variance=f"{variance:.0f}%",
                            note=f"The return's income is within {allowed:.0f}% of the income declared."))
    return out


def _bank_holders(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    lap = _case(ctx)
    threshold = ctx.tol(rule.tolerance, 0.85)
    statements = [d for d in lap.docs if "bank_statement" in d.types]
    if not statements:
        return [_finding(ctx, rule, "not_applicable", [], note="No bank statement has been read yet.")]
    names = [a.name for a in lap.applicants]
    stated = [(d, _text(d.value("account_holder_name"))) for d in statements]
    stated = [(d, n) for d, n in stated if n]
    if not stated:
        return [_finding(ctx, rule, "incomplete", [], note="No bank statement shows its account holder yet.")]

    def stranger(holder: str) -> bool:
        return not names or max(similarity(holder, x) for x in names) < threshold

    differ = [(d, n) for d, n in stated if stranger(n)]
    sides = [_side(_doc_label(ctx, d), n, _evidence(d), differs=stranger(n)) for d, n in stated[:6]]
    if differ:
        return [_finding(ctx, rule, "fail", sides, holders=_join([n for _, n in differ]),
                         files=_join([lap.files[d.id] for d, _ in differ]))]
    return [_finding(ctx, rule, "pass", sides, note="Every bank statement is in the name of an applicant.")]


# --- Checks whose documents are not read for values yet ---


def _not_read(what: str, scope_of: Callable[[_Case], list[str]]) -> Callable[[Context, CrossCheckRule], list[Finding]]:
    def evaluate(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
        return [_finding(ctx, rule, "incomplete", [], scope,
                         note=f"{what} are not read for values, so this check cannot run yet.")
                for scope in scope_of(_case(ctx))]
    return evaluate


def _salaried(lap: _Case) -> list[str]:
    return [a.name for a in lap.applicants if a.profile == "salaried"]


def _with_obligations(lap: _Case) -> list[str]:
    return [a.name for a in lap.applicants if a.values.get("monthly_obligations_inr")]


def _properties(lap: _Case) -> list[str]:
    config = load_lap_config()
    out = []
    for p in lap.properties:
        name, where = property_name(config, p.seq), place(p.values)
        out.append(f"{name} ({where})" if where else name)
    return out


EVALUATORS: dict[str, Callable[[Context, CrossCheckRule], list[Finding]]] = {
    "lap_applicant_pan": _pan,
    "lap_applicant_name": _name,
    "lap_applicant_aadhaar": _aadhaar,
    "lap_files_named_others": _named_others,
    "lap_itr_income": _itr_income,
    "lap_bank_holders": _bank_holders,
    "lap_salary_vs_bank": _not_read("Salary slips", _salaried),
    "lap_bureau_obligations": _not_read("Consumer bureau reports", _with_obligations),
    "lap_deed_owners": _not_read("Sale deeds", _properties),
    "lap_property_address": _not_read("Sale deeds and property tax receipts", _properties),
}
