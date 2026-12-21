"""Loan against property norms, deviations and the result each gives (docs/lap-functional-requirements.md L-25).

`policy.assess()` calls `assess()` here for a loan against property case. The norms are those of the published
policy section's `lap` block; each tests one input (engine/lap/norm_inputs.py and its siblings) for each applicant
or property it concerns, and its result is the worst of its parts: a deviation, then cannot evaluate, then met.

The judging is business banking's own (engine/policy.py: the comparison, the wording of a requirement and of an
actual). What a norm can say is the same: met, deviation, or cannot evaluate (L-25.2), never met on an input that
is not on file, never judged on a reading still awaiting review (F-17.2), and never judged against a list the bank
has not supplied."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .. import facts as facts_module, policy as policy_module
from ..configstore import reader
from ..configstore.lap_policy_schema import LapNorm, LapTest
from ..contracts import (CaseDetail, LapApplicant, LapProperty, NormInput, NormPart, NormResult, NormStep,
                         PolicyAssessment)
from . import norm_income, norm_inputs as ni, norm_property as np_
from .norm_inputs import Env, Fact
from .policy import LapPolicy, load_policy
from .verification_config import load_verification_config

Inst = LapApplicant | LapProperty | None
facts_inr = facts_module.inr
SEVERITY = ("deviation", "cannot_evaluate", "pass", "not_applicable")
"""Worst first: the result of a norm, and of a part with more than one test."""

GATHER: dict[str, Callable[[Env, Inst], Fact]] = {
    "age_at_application": ni.age_at_application,
    "age_at_maturity": ni.age_at_maturity,
    "vintage_years": ni.vintage_years,
    "bureau_score": ni.bureau_score,
    "max_dpd_12m": ni.max_dpd_12m,
    "adverse_accounts_36m": ni.adverse_accounts_36m,
    "unsecured_enquiries_3m": ni.unsecured_enquiries_3m,
    "loan_amount": ni.loan_amount,
    "topup_pct": ni.topup_pct,
    "end_use": ni.end_use,
    "blocking_items_open": ni.blocking_items_open,
    "foir": norm_income.foir,
    "loan_to_income": norm_income.loan_to_income,
    "ltv": np_.loan_to_value,
    "residual_life_margin_years": np_.residual_life_margin_years,
    "valuation_count": np_.valuation_count,
    "valuation_variance_pct": np_.valuation_variance_pct,
    "property_type": np_.property_type,
    "property_pin": np_.property_pin,
    "title_opinion": np_.title_opinion,
}


@dataclass
class Tested:
    """One test's outcome for one applicant, one property or the case."""

    outcome: str
    required: str = ""
    actual_text: str | None = None
    actual: float | None = None
    threshold_text: str | None = None
    comparator: str = "min"
    unit: str | None = None
    label: str | None = None
    formula: str | None = None
    note: str | None = None
    inputs: list[NormInput] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    reason: str | None = None
    reason_inputs: list[str] = field(default_factory=list)
    steps: list[NormStep] = field(default_factory=list)
    sum: str | None = None
    cap_basis: str | None = None


def _worst(outcomes: list[str]) -> str:
    return next((o for o in SEVERITY if o in outcomes), "not_applicable")


# --- A test ---


def _list_values(env: Env, test: LapTest):
    """The values a list test holds an input against, and the list's label when the bank supplies it."""
    if test.values is not None:
        return [v.lower() for v in test.values], None, True
    listed = env.config.lists[test.from_list or ""]
    return ([v.lower() for v in listed.values] if listed.values is not None else None), listed.label, \
        listed.values is not None


def _required_list(test: LapTest, label: str | None) -> str:
    if test.values is not None:
        return " or ".join(test.values)
    return f"{'in' if test.kind == 'in' else 'not in'} {(label or '').lower()}"


def _threshold(env: Env, test: LapTest, inst: Inst, fact: Fact) -> tuple[float | None, float | None]:
    if test.by_profile is not None:
        return test.by_profile.get(getattr(inst, "profile", None) or ""), None
    source = test.threshold_from
    if source in ("foir_grid", "ltv_grid"):
        return fact.threshold, None
    if source == "loan_to_income_grid":
        return env.grids.loan_to_income.multiple, None
    if source == "product_range":
        return float(env.grids.product.min_inr), float(env.grids.product.max_inr)
    if source == "valuer_bands":
        return float(load_verification_config().valuers.count_for(env.loan_inr)), None
    return test.threshold, test.threshold_max


def _required(test: LapTest, low: float | None, high: float | None, display: str) -> str:
    unit = test.unit
    if test.kind == "range":
        return (f"between {policy_module.unit_text(low or 0, unit, display_unit=display)} and "
                f"{policy_module.unit_text(high or 0, unit, display_unit=display)}")
    return policy_module.required_text(test.kind, low or 0, unit, display)


def _listed(fact: Fact) -> list[NormStep]:
    """The working of an input that gives no steps of its own: what was read, each figure with where it came from."""
    return [ni.step("What was read", figures=[ni.figure_of(i) for i in fact.inputs])] if fact.inputs else []


def _cap_basis(env: Env, test: LapTest) -> str | None:
    """Where the value an input is held to comes from, when it is not the norm's one threshold."""
    source = test.threshold_from
    if test.by_profile is not None:
        return "The value set for the applicant's profile"
    if source == "loan_to_income_grid":
        return "The multiple of annual income set in the configuration (lap_grids.loan_to_income.multiple)"
    if source == "product_range":
        return "The product's range set in the configuration (lap_grids.product)"
    if source == "valuer_bands":
        return (f"The number of valuation reports a loan of {facts_inr(env.loan_inr)} calls for "
                "(lap_verifications.valuers)")
    return None


def run_test(env: Env, test: LapTest, inst: Inst, display: str) -> Tested:
    fact = GATHER[test.input](env, inst)
    out = Tested(outcome="cannot_evaluate", unit=test.unit, label=test.label, formula=fact.formula, note=fact.note,
                 inputs=fact.inputs, comparator="max" if test.kind == "max" else "min",
                 steps=fact.steps or _listed(fact), sum=fact.sum, cap_basis=fact.cap_basis or _cap_basis(env, test))
    if fact.not_applicable:
        out.outcome = "not_applicable"
        return out
    if test.kind in ("in", "not_in"):
        return _judge_list(env, test, fact, out)
    low, high = _threshold(env, test, inst, fact)
    if low is None and test.by_profile is not None:
        out.outcome = "not_applicable"
        return out
    if low is not None:
        out.required = _required(test, low, high, display)
        out.threshold_text = policy_module.unit_text(low, test.unit, display_unit=display)
    if fact.missing:
        out.missing = fact.missing
        return out
    if fact.awaiting:
        out.reason, out.reason_inputs = "awaiting_review", fact.awaiting
        return out
    if low is None:  # an input with a value of its own cap gives it; one without has nothing to be held to
        out.missing = ["The cap that applies"]
        return out
    actual = fact.value or 0.0
    ok = (policy_module.within(actual, "min", low) and policy_module.within(actual, "max", high)
          if test.kind == "range" and high is not None else policy_module.within(actual, test.kind, low))
    out.outcome = "pass" if ok else "deviation"
    out.actual = round(actual, 4)
    out.actual_text = (policy_module.actual_text(actual, test.unit, low, out.outcome, display)
                       if test.kind != "range" else policy_module.unit_text(actual, test.unit, display_unit=display))
    return out


def _judge_list(env: Env, test: LapTest, fact: Fact, out: Tested) -> Tested:
    allowed, label, supplied = _list_values(env, test)
    out.required = _required_list(test, label)
    out.cap_basis = f"The bank's list: {label}" if label else None
    if fact.missing:
        out.missing = fact.missing
        return out
    if fact.awaiting:
        out.reason, out.reason_inputs = "awaiting_review", fact.awaiting
        return out
    if not supplied or allowed is None:
        out.reason, out.reason_inputs = "list_not_supplied", [label or ""]
        return out
    tokens = [t.lower() for t in (fact.values or [fact.key or fact.text or ""])]
    ok = all(t in allowed for t in tokens) if test.kind == "in" else not any(t in allowed for t in tokens)
    out.outcome = "pass" if ok else "deviation"
    out.actual_text = fact.text
    return out


# --- A part: one applicant, one property or the case ---


def _part(key: str, label: str, tests: list[Tested]) -> NormPart:
    live = [t for t in tests if t.outcome != "not_applicable"] or tests
    outcome = _worst([t.outcome for t in tests])
    several = len(live) > 1
    shown = lambda t, text: f"{t.label}: {text}" if several and t.label and text else text  # noqa: E731
    first = next((t for t in live if t.outcome == outcome), live[0])
    inputs = list({i.name: i for t in live for i in t.inputs}.values())
    # One test's working is the part's; several are a step each, under the test's name.
    steps = (first.steps if not several else
             [ni.step(t.label or "", t.actual_text, how=t.sum, steps=t.steps) for t in live if t.steps])
    return NormPart(
        steps=steps, sum_text=first.sum if not several else None,
        threshold_basis=("; ".join(dict.fromkeys(t.cap_basis for t in live if t.cap_basis)) or None),
        key=key, label=label, outcome=outcome,  # type: ignore[arg-type]
        required="; ".join(shown(t, t.required) for t in live if t.required),
        actual_text="; ".join(shown(t, t.actual_text) for t in live if t.actual_text) or None,
        actual=first.actual if not several else None, basis_note=next((t.note for t in live if t.note), None),
        inputs=inputs, missing=list(dict.fromkeys(m for t in live for m in t.missing)),
        reason=next((t.reason for t in live if t.reason), None),  # type: ignore[arg-type]
        reason_inputs=list(dict.fromkeys(r for t in live for r in t.reason_inputs)))


def instances(env: Env, norm: LapNorm) -> list[tuple[str, str, Inst]]:
    """What the norm is tested on: (key, name, applicant or property or None)."""
    if norm.scope == "property":
        return [(p.key, env.v.property_scope(p), p) for p in env.v.properties]
    if norm.scope == "case":
        return [("case", "", None)]
    income = env.grids.income
    roles = norm.roles or income.roles
    out = []
    for a in env.v.applicants:
        if a.role not in roles or a.profile in income.excluded_profiles:
            continue
        if norm.profiles is not None and a.profile not in norm.profiles:
            continue
        # A test per profile is made of the profiles it names; another profile's applicant is not tested.
        if any(t.by_profile is not None and (a.profile or "") not in t.by_profile for t in norm.tests):
            continue
        out.append((a.key, a.name, a))
    return out


# --- A norm ---


def evaluate(env: Env, norm: LapNorm, categories: dict[str, str], display: str) -> NormResult:
    first = norm.tests[0]
    result = NormResult(
        id=norm.id, family=norm.family, label=norm.label, formula=norm.label,  # type: ignore[arg-type]
        required="", comparator="max" if first.kind == "max" else "min", unit=first.unit, outcome="not_applicable",
        category=norm.category, category_label=categories.get(norm.category, norm.category), source=norm.source,
        note=norm.note, provisional=norm.status == "provisional", scope=norm.scope)
    if norm.case_types and env.case_type not in norm.case_types:
        return result
    parts, made = [], {}
    for key, label, inst in instances(env, norm):
        made[key] = [run_test(env, t, inst, display) for t in norm.tests]
        parts.append(_part(key, label, made[key]))
    if not parts:
        return result
    live = [p for p in parts if p.outcome != "not_applicable"]
    outcome = _worst([p.outcome for p in parts])
    rep = next((p for p in live if p.outcome == outcome), parts[0])
    result.outcome = outcome  # type: ignore[assignment]
    result.required, result.actual_text, result.actual = rep.required, rep.actual_text, rep.actual
    shown = made[rep.key]
    result.threshold_text = shown[0].threshold_text if len(shown) == 1 else None
    result.formula = next((t.formula for t in shown if t.formula), norm.label)
    result.inputs = list({i.name: i for p in parts for i in p.inputs}.values())
    result.missing = list(dict.fromkeys(m for p in live if p.outcome == "cannot_evaluate" for m in p.missing))
    result.reason = rep.reason if outcome == "cannot_evaluate" else None
    result.reason_inputs = rep.reason_inputs if outcome == "cannot_evaluate" else []
    for p in parts:
        _name_documents(env, p.steps)
    if norm.scope != "case":
        result.parts = parts
    else:
        result.steps, result.sum_text = rep.steps, rep.sum_text
    result.threshold_basis = rep.threshold_basis
    if first.input == "ltv":
        _total_ltv(env, result)
    return result


def _name_documents(env: Env, steps: list[NormStep]) -> None:
    """Every figure read from a document says which, as the screens name it. A figure read from several documents
    becomes a line for each, so each line is one document, one page."""
    names = env.once("document_names", lambda: {d.id: env.v.label(d) for d in env.v.docs})
    for s in steps:
        named = []
        for f in s.figures:
            by_doc: dict[str, list] = {}
            for e in f.evidence:
                by_doc.setdefault(e.document_id, []).append(e)
            if f.document is not None or len(by_doc) <= 1:
                only = next(iter(by_doc), None)
                named.append(f if f.document is not None or only is None
                             else f.model_copy(update={"document": names.get(only)}))
                continue
            named += [f.model_copy(update={"document": names.get(doc), "evidence": found})
                      for doc, found in by_doc.items()]
        s.figures = named
        _name_documents(env, s.steps)


def _total_ltv(env: Env, result: NormResult) -> None:
    """The loan to value for the whole case: the loan over every property's value, against the cap the grid gives
    them together; the parts are the properties' own shares of it."""
    found = np_.total_ltv(env)
    if found is None:
        return
    total, cap = found
    result.actual, result.actual_text = round(total, 4), f"{total:.1f}%"
    result.threshold_text = f"{cap:.1f}%"
    result.required = f"at most {cap:.1f}%"
    result.formula = "Loan ÷ Value used × 100"
    values = np_.ltv_summary(env)
    result.sum_text = f"{ni.rupees(env.loan_inr)} ÷ {ni.rupees(sum(v.value or 0 for v in values))} × 100"
    if len(values) > 1:
        result.threshold_basis = "Each property's cap in the loan-to-value grid, weighted by its value (lap_grids.ltv)"


def assess(conn: sqlite3.Connection, root: Path, case: CaseDetail) -> PolicyAssessment:
    policy = reader.load_policy(root)
    config = policy.lap
    version = reader.published_version(root)["version"]
    if config is None:
        return PolicyAssessment(case_id=case.id, period=None, product="lap", norms=[], config_version=version)
    grids: LapPolicy = load_policy(root)
    env = ni.build_env(conn, root, case, config, grids)
    return assess_env(env, policy, version, reader.load_statements(root).display_unit)


def assess_env(env: Env, policy, version: str, display: str) -> PolicyAssessment:
    """The norms judged on an environment already built, so a reader of the case's other figures (the memo) works
    from the same readings and the same income."""
    case, config = env.case, policy.lap
    categories = {c.key: c.label for c in config.deviation_categories}
    norms = [evaluate(env, n, categories, display) for n in config.norms]
    return PolicyAssessment(
        case_id=case.id, period=None, product="lap", norms=norms, config_version=version,
        counts=policy_module.count_outcomes(norms),
        groups=[policy_module.family_group(f, [n for n in norms if n.family == f]) for f in config.families])
