"""XV Phase 7: Integration layer.

Bridges the new XV engine (Phases 1–6) to the existing pipeline. Called from
crosschecks.run() to evaluate all enabled VerificationFields and produce
Finding objects that share the same DB table and stable-ref mechanism as the
class-C cross-check rules.

Entry point: evaluate(root, case, facts, docs) → list[Finding]
"""

from __future__ import annotations

import logging

from dataclasses import dataclass
from dataclasses import replace as dc_replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from .contracts import (
    CaseFacts,
    Evidence,
    EvidenceRow,
    Finding,
    FindingDetail,
    FindingDetailRow,
    FindingSide,
    GapLeg,
    SourceColumn,
)
from .util import display_date, format_inr, month_label, ranges_label, stable_id
from .xv_compare import limit_of

# XV engine outcomes → Finding.outcome (the pipeline's closed list)
_OUTCOME_MAP = {
    "pass": "pass",
    "fail": "fail",
    "incomplete": "incomplete",
    "missing": "incomplete",   # no data: treat as incomplete (check can't run)
    "skip": "not_applicable",  # method: none → not applicable
}

if TYPE_CHECKING:
    from .configstore.schema import Tolerance
    from .contracts import CaseDetail
    from .xv_collect import CollectedValue
    from .xv_combine import CombinedValue
    from .xv_compare import CompareResult
    from .xv_config import CompareSpec, Limit, VerificationField, VerificationFieldsConfig
    from .xv_evaluate import FieldResult, WindowResult
    from .xv_sets import MemberResult, MemberRow, SetResult


# ---------------------------------------------------------------------------
# Complex derives: CollectedValue injection from CaseFacts
# ---------------------------------------------------------------------------

def _bank_months(src, facts: CaseFacts) -> list[tuple[str, float, list[Evidence]]]:
    """The months of cleansed bank credits a source counts, by its coverage: every_account (the months
    every account's statements cover) or any_account (every month some account covers), each month's
    credits added across the accounts, every counted credit with it."""
    from .xv_config import DERIVES
    mode = src.coverage or DERIVES["cleansed_credits"].coverage[0]
    cover = [set(ms) for ms in (getattr(facts, "bank_coverage", None) or {}).values()]
    if not cover:
        # Facts built without each account's coverage: the months every account covers, as computed.
        return [(m.month, m.bank, list(m.bank_evidence)) for m in facts.months if m.bank is not None] \
            if mode == "every_account" else []
    months = set.intersection(*cover) if mode == "every_account" else set.union(*cover)
    net: dict[str, float] = {m: 0.0 for m in months}
    evidence: dict[str, list[Evidence]] = {m: [] for m in months}
    for acct in facts.credits:
        for am in acct.by_month:
            if am.month in net:
                net[am.month] += am.net
                evidence[am.month] += am.credit_evidence or am.evidence
    return [(m, net[m], evidence[m]) for m in sorted(months)]


def _supply_cleansed_credits(src, src_idx: int, facts: CaseFacts) -> "list[CollectedValue]":
    from .xv_collect import CollectedValue
    return [CollectedValue(source_index=src_idx, doc_type="bank_statement", doc_id="bank_statement",
                           period_key=month, value=value, evidence=evidence, grain=src.grain,
                           combine=src.combine, role=src.role, optional=src.optional, label=src.label)
            for month, value, evidence in _bank_months(src, facts)]


def _supply_instalments(src, src_idx: int, facts: CaseFacts) -> "list[CollectedValue]":
    from .xv_collect import CollectedValue
    return [CollectedValue(source_index=src_idx, doc_type="bank_statement", doc_id=obl.lender, period_key=month,
                           value=obl.typical_amount, evidence=list(obl.evidence), grain=src.grain,
                           combine=src.combine, role=src.role, optional=src.optional, label=src.label)
            for obl in facts.obligations for month in obl.months]


SCALAR_SUPPLIERS = {
    "cleansed_credits": _supply_cleansed_credits,
    "recurring_instalments": _supply_instalments,
    "recurring_instalments.typical_amount": _supply_instalments,
}
"""The values of each derive computed from the case's facts (xv_config.DERIVES kind case_facts), for a
scalar field's source."""


def _extra_by_field(
    vf_config: "VerificationFieldsConfig",
    facts: CaseFacts,
) -> "dict[str, list[CollectedValue]]":
    """The values of every source a derive computes from the case's facts, by field id."""
    extras: dict[str, list[CollectedValue]] = {}
    for vf in vf_config.enabled_fields:
        if vf.kind != "scalar":
            continue
        field_extras: list[CollectedValue] = []
        for src_idx, src in enumerate(vf.sources):
            supply = SCALAR_SUPPLIERS.get(src.derive or "") if src.enabled and not src.from_ else None
            if supply is not None:
                field_extras += supply(src, src_idx, facts)
        if field_extras:
            extras[vf.id] = field_extras
    return extras


# ---------------------------------------------------------------------------
# Too little to compare
# ---------------------------------------------------------------------------

def _derived_from(derive: str | None) -> str | None:
    """The document type a derive is computed from (xv_config.DERIVES)."""
    from .xv_config import DERIVES
    return DERIVES[derive].doc_type if derive in DERIVES else None


def _required_types(vf: "VerificationField") -> list[str]:
    """The document types a field's mandatory sources (or a set's lists) come from: not optional,
    and compared (a reference source is shown beside the comparison, not part of it)."""
    specs = vf.members.lists if vf.members else [
        s for s in vf.sources if not s.optional and s.role != "reference"]
    out = []
    for s in specs:
        if not s.enabled:
            continue
        doc_type = s.from_.split(".")[0] if s.from_ else _derived_from(s.derive)
        if doc_type and doc_type != "case_documents":
            out.append(doc_type)
    return list(dict.fromkeys(out))


@dataclass
class _Expected:
    """What the case's checklist expects and what is on file, to say why a check could not run."""
    expected: set[str]
    on_file: set[str]
    type_names: dict[str, str]


def _lower(label: str) -> str:
    """A label as it reads inside a sentence: "Bank statement" -> "bank statement", "GSTR-3B" kept."""
    return label[:1].lower() + label[1:] if label[1:2].islower() else label


def _listed(labels: list[str]) -> str:
    """"A", "A and b", "A, b and c": the first as it is, the rest as they read inside a sentence."""
    words = [label if i == 0 else _lower(label) for i, label in enumerate(labels)]
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _too_little(vf: "VerificationField", exp: _Expected, present: list[str],
                scope: str) -> tuple[str, str, list[str]]:
    """Outcome, explanation and missing documents of a check with fewer than two sources to compare:
    the document types that gave a value, the mandatory ones not on file, and those on file that
    give nothing for the period. Incomplete when the checklist expects a document not on file."""
    def name(doc_type: str) -> str:
        return exp.type_names.get(doc_type, doc_type.replace("_", " ").capitalize())

    given = list(dict.fromkeys(present))
    required = [t for t in _required_types(vf) if t not in given]
    absent = [t for t in required if t not in exp.on_file]
    silent = [t for t in required if t in exp.on_file]
    parts = []
    if given:
        parts.append(f"{_listed([name(t) for t in given])} available.")
    if absent:
        parts.append(f"{_listed([name(t) for t in absent])} not available.")
    if silent:
        period = f" for {scope}" if scope else ""
        verb = "does" if len(silent) == 1 else "do"
        parts.append(f"{_listed([name(t) for t in silent])} on file, but {verb} not state the "
                     f"{_lower(vf.title)}{period}.")
    missing = [name(t) for t in absent if t in exp.expected]
    return ("incomplete" if missing else "not_applicable",
            " ".join(parts) or "Fewer than two sources state this.", missing)


# ---------------------------------------------------------------------------
# Finding assembly helpers
# ---------------------------------------------------------------------------

def _tol_text(limit: "Limit | None") -> str | None:
    """A limit in words: "1%", "INR 50,000", "1% or INR 50,000" (within either), "1% and INR 50,000"
    (within both), "90%" for names."""
    if limit is None:
        return None
    if limit.similarity is not None:
        return f"{limit.similarity:.0%}"
    parts = []
    if limit.percent is not None:
        parts.append(f"{limit.percent:g}%")
    if limit.amount is not None:
        parts.append(f"INR {format_inr(limit.amount)}")
    return (" and " if limit.pass_when == "both" else " or ").join(parts) or None


def _source_label(doc_type: str, label: str | None, type_names: dict[str, str]) -> str:
    """How a source is named: its own label (SourceSpec.label), or its document type's name."""
    return label or type_names.get(doc_type, doc_type.replace("_", " ").title())


def _sides(result: "CompareResult", type_names: dict[str, str]) -> list[FindingSide]:
    """One FindingSide per source and value: however many documents and pages of a type state a value,
    it is one source of it, unless the field labels two sources of one type apart; documents of one
    source that disagree are a side each."""
    by_type: dict[tuple[str, str, object], list] = {}
    for s in result.sides:
        key = s.value if isinstance(s.value, (int, float)) else str(s.value or "").strip().upper()
        by_type.setdefault((s.doc_type, _source_label(s.doc_type, s.label, type_names), key), []).append(s)
    out = []
    for (doc_type, label, _), parts in by_type.items():
        evidence = []
        for p in parts:
            evidence.extend(getattr(p, "evidence", []) or [])
        value = parts[0].value
        out.append(FindingSide(
            label=label,
            value=value if isinstance(value, (int, float)) else (str(value) if value is not None else None),
            evidence=evidence,
            relies_on_manual=any(p.manual for p in parts),
            awaiting_review=any(p.pending for p in parts),
            differs=any(p.differs for p in parts),
            sources=[doc_type],
        ))
    return out


def _shown_beside(
    vf: "VerificationField",
    wr: "WindowResult",
    sides: list[FindingSide],
    type_names: dict[str, str],
    exp: _Expected,
) -> tuple[list[FindingSide], list, dict[str, str]]:
    """What a window shows beside the sources it compared: each reference value, and each required
    source that states nothing for the window. Returns those sides, the window's values with each
    reference value under its side's label (so its block finds it), and why each such source is empty."""
    taken = {s.label for s in sides}
    extra: list[FindingSide] = []
    values = []
    for v in wr.values:
        if v.role != "reference":
            values.append(v)
            continue
        label = _source_label(v.doc_type, v.label, type_names)
        if label in taken:  # a compared source of the same type, and no label of its own: name its field
            spec = vf.sources[v.source_index]
            label = f"{label} · {(spec.from_ or spec.derive or '').split('.')[-1].split(':')[-1].replace('_', ' ')}"
        taken.add(label)
        values.append(dc_replace(v, label=label))
        extra.append(FindingSide(
            label=label,
            value=v.value if isinstance(v.value, (int, float)) else (str(v.value) if v.value is not None else None),
            evidence=list(v.evidence), relies_on_manual=v.manual, awaiting_review=v.pending,
            sources=[v.doc_type], role="reference",
        ))
    why: dict[str, str] = {}
    for i in wr.missing_sources:
        spec = vf.sources[i]
        doc_type = spec.doc_type or ""
        label = _source_label(doc_type, spec.label, type_names)
        if not spec.enabled or spec.role != "judged" or label in taken:
            continue
        taken.add(label)
        why[label] = "Does not state it" if doc_type in exp.on_file else "Not on file"
        extra.append(FindingSide(label=label, value=None, sources=[doc_type], role="unstated"))
    return extra, values, why


def _slug(text: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _period_label(period_key: str) -> str:
    """'Apr 2025' for a month, 'Apr 2025 to Jun 2025' for a return covering several."""
    from .xv_combine import _months_of
    months = _months_of(period_key)
    if len(months) == 1:
        return month_label(months[0])
    return ranges_label(months) or period_key


def _excluded_rows(exclusions: list, months: set[tuple[int, int]]) -> list[EvidenceRow]:
    """The credits removed before counting (F-18.2) in the months a bank figure covers, oldest
    first: each with its date, account, why it was removed, its amount and its page."""
    out = []
    for e in sorted(exclusions, key=lambda e: e.date or ""):
        try:
            d = date.fromisoformat(e.date) if e.date else None
        except ValueError:
            d = None
        if d is None or (d.year, d.month) not in months:
            continue
        out.append(EvidenceRow(cells=[display_date(d), e.account, f"{e.label}: {e.narration}", float(e.amount)],
                               evidence=list(e.evidence[:1]), kind="excluded"))
    return out


def _columns(
    sides: list[FindingSide],
    values: "list[CombinedValue]",
    provenance: dict[str, str],
    scope: str,
    exclusions: list | None = None,
    type_names: dict[str, str] | None = None,
    notes: dict[str, str] | None = None,
) -> list[SourceColumn]:
    """The sources a window compared, as blocks side by side (F-19.7): each one's value, its
    provenance, what it covers and, for a value summed from months or returns, each of them with
    its page and the total. Built from the values the comparison used: nothing is added again
    (the total row is the side's own value)."""
    from .xv_combine import _months_of
    # A source is its label: a document type's name, or the field's own label for one of two sources
    # of a type. Every key below is the side's label.
    names = {s.label: (s.sources[0] if s.sources else "") for s in sides}
    by_label: dict[str, list] = {}
    for v in values:
        by_label.setdefault(_source_label(v.doc_type, v.label, type_names or {}), []).append(v)
    per_label: dict[str, int] = {}
    for s in sides:
        per_label[s.label] = per_label.get(s.label, 0) + 1
    labelled = {s.label for s in sides if sum(1 for o in sides if (o.sources[:1] == s.sources[:1])) > 1
                and per_label[s.label] == 1}
    out: list[SourceColumn] = []
    for i, side in enumerate(sides):
        doc_type = names.get(side.label, "")
        vals = by_label.get(side.label, [])
        # Documents of one source that disagree are a side each: their months cannot be told apart.
        parts = [p for v in vals for p in v.parts] if per_label.get(side.label) == 1 else []
        amount = isinstance(side.value, (int, float)) and not isinstance(side.value, bool)
        coverage: str | None = None
        row_columns: list[str] = []
        rows: list[EvidenceRow] = []
        if parts and amount:
            months = sorted({m for p in parts for m in _months_of(p.period_key or "")})
            single = all(len(_months_of(p.period_key or "")) == 1 for p in parts)
            noun = ("monthly returns" if single else "returns") if parts[0].grain == "return_period" else "months"
            coverage = f"{len(parts)} {noun}, {ranges_label(months)}"
            # Every line a part was added from goes with it: a month of bank credits opens all the
            # credits counted in it, not the first, so what is highlighted adds up to the row.
            if parts[0].grain == "month":
                row_columns = ["Month", "Credits", "Amount"]
                rows = [
                    EvidenceRow(cells=[_period_label(p.period_key or ""), len(p.evidence), float(p.value)],
                                evidence=list(p.evidence))
                    for p in parts
                ]
            else:
                row_columns = ["Month" if single else "Period", "Amount"]
                rows = [
                    EvidenceRow(cells=[_period_label(p.period_key or ""), float(p.value)], evidence=list(p.evidence))
                    for p in parts
                ]
            total = [f"Total {scope}".strip(), float(side.value)]
            if parts[0].grain == "month":
                total.insert(1, sum(len(p.evidence) for p in parts))
            rows.append(EvidenceRow(cells=total, kind="total"))  # type: ignore[arg-type]
            # Bank credits: what was left out of the count in these months, and why, after the total.
            if doc_type == "bank_statement" and exclusions:
                rows += _excluded_rows(exclusions, set(months))
        elif vals and vals[0].grain == "year" and vals[0].period_key:
            try:
                coverage = f"Year ended {display_date(date.fromisoformat(vals[0].period_key))}"
            except ValueError:
                coverage = None
        own = side.label in labelled
        # A required source with nothing for the period: why its block is empty.
        coverage = (notes or {}).get(side.label) or coverage
        out.append(SourceColumn(
            key=(f"{doc_type}-{_slug(side.label)}" if own else doc_type) if per_label.get(side.label) == 1
            else f"{doc_type or 'source'}-{i}",
            label=side.label,
            sources=list(side.sources),
            provenance=[provenance[doc_type]] if doc_type in provenance else [],  # type: ignore[list-item]
            value=side.value,
            unit="inr" if amount else "text",
            coverage=coverage,
            differs=side.differs,
            relies_on_manual=side.relies_on_manual,
            awaiting_review=side.awaiting_review,
            field_ids=list(side.field_ids),
            # Every line the value rests on: a sum's in its months' order (Apr to Mar), so the
            # pages a figure opens are all it was added from, in the order it was added.
            evidence=[e for p in parts for e in p.evidence] if parts else list(side.evidence),
            row_columns=row_columns,
            rows=rows,
            role=side.role,
        ))
    return out


def _gaps(sides: list[FindingSide], result: "CompareResult", outcome: str,
          type_names: dict[str, str] | None = None,
          tolerances: "dict[str, Tolerance] | None" = None) -> list[GapLeg]:
    """The gaps the comparison measured. Against a base source: a leg per other source, as a share of
    the base, each with the limit it was held to. Otherwise one leg between the lowest and the highest
    source: the rupees between them and that as a share of the highest (engine/xv_compare.py measures
    it so). None for a comparison of text, or where fewer than two sources state an amount."""
    if result.legs:
        out = []
        for leg in result.legs:
            b, o = result.sides[leg.base_index], result.sides[leg.other_index]
            base = _source_label(b.doc_type, b.label, type_names or {})
            other = _source_label(o.doc_type, o.label, type_names or {})
            out.append(GapLeg(label=f"Gap between {other} and {base}", amount=leg.gap_abs, pct=leg.gap_pct,
                              base=base, legs=f"{other} against {base}", breached=leg.breached,
                              tolerance=_tol_text(leg.limit)))
        return out
    amounts = [s for s in sides if s.role == "judged"
               and isinstance(s.value, (int, float)) and not isinstance(s.value, bool)]
    if result.gap_pct is None or len(amounts) < 2:
        return []
    low = min(amounts, key=lambda s: float(s.value))  # type: ignore[arg-type]
    high = max(amounts, key=lambda s: float(s.value))  # type: ignore[arg-type]
    if low is high:
        return []
    return [GapLeg(label=f"Gap between {low.label} and {high.label}", amount=result.gap_abs, pct=result.gap_pct,
                   base=high.label, legs=f"{low.label} against {high.label}", breached=outcome == "fail")]


def _period_words(period_key: str | None) -> str:
    """" for Apr 2025", " for the year ended 31 Mar 2025", or nothing for a value of no period."""
    if not period_key:
        return ""
    if len(period_key) == 10:   # a financial year's end
        try:
            return f" for the year ended {display_date(date.fromisoformat(period_key))}"
        except ValueError:
            return ""
    return f" for {_period_label(period_key)}"


def _conflict_text(result: "CompareResult", type_names: dict[str, str]) -> str:
    """Documents of one source that state different values for a period, as a sentence each."""
    out = []
    for c in result.conflicts:
        label = _source_label(c.doc_type, c.label, type_names)
        when = _period_words(c.period_key)
        values = ", ".join(
            f"INR {float(v):,.0f}" if isinstance(v, (int, float)) else str(v) for _, v, _ in c.values)
        out.append(f"{len(c.values)} {label} documents{when} state different values ({values}); "
                   "confirm which one counts.")
    return " ".join(out)


def _stated(value: object) -> str:
    try:
        return f"INR {float(str(value).replace(',', '')):,.0f}"
    except ValueError:
        return f'"{value}"'


def _explanation(
    vf: "VerificationField",
    result: "CompareResult",
    scope: str,
    tol_txt: str | None,
    type_names: dict[str, str] | None = None,
    tolerances: "dict[str, Tolerance] | None" = None,
) -> str:
    out = vf.title
    if scope:
        out += f" ({scope})"
    if result.outcome == "pass":
        return "Nothing adverse is stated." if result.note == "nil" else "Values are consistent."
    if result.outcome == "skip":
        return "Window shown for reference; comparison not performed."
    if result.outcome == "missing":
        return f"{out}: one or more sources have no value for this period."
    if result.outcome == "incomplete":
        if result.conflicts:
            return _conflict_text(result, type_names or {})
        return f"{out}: one or more values are awaiting review."
    if result.note == "adverse":   # a nil comparison: each source that states something other than nil
        parts = [f"{_source_label(s.doc_type, s.label, type_names or {})} states {_stated(s.value)}"
                 for s in result.sides if s.differs]
        return f"{out}: {'; '.join(parts)}, where nil is expected."
    breached = [leg for leg in result.legs if leg.breached]
    if breached:
        parts = []
        for leg in breached:
            b, o = result.sides[leg.base_index], result.sides[leg.other_index]
            limit = _tol_text(leg.limit)
            parts.append(f"{_source_label(o.doc_type, o.label, type_names or {})} is {leg.gap_pct:.1f}% "
                         f"(INR {leg.gap_abs:,.0f}) from {_source_label(b.doc_type, b.label, type_names or {})}"
                         + (f", beyond {limit}" if limit else ""))
        return f"{out}: {'; '.join(parts)}."
    # fail
    if result.gap_pct is not None:
        abs_part = f" (₹{result.gap_abs:,.0f})" if result.gap_abs else ""
        tol_part = f" (tolerance {tol_txt})" if tol_txt else ""
        return f"{out} gap of {result.gap_pct:.1f}%{abs_part} exceeds tolerance{tol_part}."
    return f"{out} values do not match."


def _compare_for_window(vf: "VerificationField", wr: "WindowResult") -> "CompareSpec":
    """The comparison that governs this particular window."""
    spec = vf.windows
    if spec.completed_years and wr.period_key and len(wr.period_key) == 10:
        # It's a completed-year window (period_key = "YYYY-MM-DD")
        return spec.completed_years.compare
    if spec.year_to_date and wr.scope and "–" in wr.scope:
        return spec.year_to_date.compare
    # Document-grain or fallback
    return vf.compare


def _window_to_finding(
    vf: "VerificationField",
    wr: "WindowResult",
    case_id: str,
    cfg_version: str,
    type_names: dict[str, str],
    tolerances: "dict[str, Tolerance]",
    exp: _Expected,
    provenance: dict[str, str] | None = None,
    exclusions: list | None = None,
) -> Finding:
    scope = wr.scope or ""
    result = wr.result
    tol_txt = _tol_text(limit_of(_compare_for_window(vf, wr), tolerances))

    title = f"{vf.title} · {scope}" if scope else vf.title
    outcome = _OUTCOME_MAP.get(result.outcome, "incomplete")
    explanation = _explanation(vf, result, scope, tol_txt, type_names, tolerances)
    missing: list[str] = []
    if result.outcome == "missing":
        present = [v.doc_type for v in wr.values if v.role != "reference"]
        outcome, explanation, missing = _too_little(vf, exp, present, scope)

    sides = _sides(result, type_names)
    beside, values, why = _shown_beside(vf, wr, sides, type_names, exp)
    return Finding(
        # A field checked once per statement line names the line in its id; any other keeps its id.
        id=stable_id("FND", case_id, vf.id, vf.line, scope) if vf.line else stable_id("FND", case_id, vf.id, scope),
        case_field=vf.case_field,
        case_id=case_id,
        rule_id=vf.id,
        title=title,
        area=vf.area,  # type: ignore[arg-type]
        scope=scope or None,
        outcome=outcome,  # type: ignore[arg-type]
        severity=vf.severity,  # type: ignore[arg-type]
        blocking=vf.blocking,
        explanation=explanation,
        missing=missing,
        tolerance=tol_txt,
        config_version=cfg_version,
        compares=vf.title,
        amount=result.gap_abs,
        sides=sides + beside,
        columns=_columns(sides + beside, values, provenance or {}, scope, exclusions, type_names, why),
        gaps=_gaps(sides, result, outcome, type_names, tolerances),
        gap_tolerance=tol_txt,
    )


def _field_result_to_findings(
    fr: "FieldResult",
    vf: "VerificationField",
    case_id: str,
    cfg_version: str,
    type_names: dict[str, str],
    tolerances: "dict[str, Tolerance]",
    exp: _Expected,
    provenance: dict[str, str] | None = None,
    exclusions: list | None = None,
) -> list[Finding]:
    return [
        _window_to_finding(vf, wr, case_id, cfg_version, type_names, tolerances, exp, provenance, exclusions)
        for wr in fr.windows
    ]


YES, NO = "✓", "—"


def _list_type(spec) -> str | None:
    return spec.from_.split(".")[0] if spec.from_ else _derived_from(spec.derive)


def _list_pages(sr: "SetResult", i: int) -> list[Evidence]:
    """The pages a list was read from (every member it names), without any one member's line: what
    the reader opens to see that a member is not on it."""
    seen: dict[tuple[str, int], Evidence] = {}
    for mr in sr.members:
        for r in mr.member.rows:
            if r.list_index == i:
                for e in r.evidence:
                    seen.setdefault((e.document_id, e.page), Evidence(document_id=e.document_id, page=e.page))
    return list(seen.values())


def _named_in(m, i: int, sr: "SetResult") -> list[Evidence]:
    """Where list `i` names the member, or, where it does not, the pages of that list."""
    if i in m.list_sources:
        return [e for r in m.rows if r.list_index == i for e in r.evidence]
    return _list_pages(sr, i)


def _member_table(sr: "SetResult", vf: "VerificationField", type_names: dict[str, str]) -> FindingDetail:
    """A row per member: its identifiers, whether each list on file names it, and where it was read."""
    match_on = vf.members.match_on if vf.members else []
    # The key a member is named by is its label; the others are columns where any member has one.
    keys = [k for k in match_on if k != "name" and len(match_on) > 1
            and any(mr.member.keys.get(k) for mr in sr.members)]
    lists = sr.lists_on_file
    columns = [k.upper() if len(k) <= 3 else k.replace("_", " ").capitalize() for k in keys]
    columns += [type_names.get(t, t) for t in (_list_type(vf.members.lists[i]) for i in lists) if t]
    columns.append("Status")
    rows = []
    for mr in sr.members:
        m = mr.member
        failed = {a.attribute for a in mr.attributes if a.outcome == "fail"}
        flags = (["missing from a list"] if mr.is_gap else []) + [
            f"{a} reported" if vf.attributes[a].compare.method == "nil" else f"{a} differs" for a in sorted(failed)]
        flagged = [i for i, k in enumerate(keys) if k in failed]
        flagged += [len(keys) + j for j, i in enumerate(lists) if mr.is_gap and i not in m.list_sources]
        rows.append(FindingDetailRow(
            label=m.canonical_name,
            cells=[str(m.keys[k][0].value) if m.keys.get(k) else None for k in keys]
            + [YES if i in m.list_sources else NO for i in lists]
            + [", ".join(flags) or "consistent"],
            flagged=bool(flags),
            flagged_cells=flagged,
            evidence=[e for r in m.rows for e in r.evidence],
            # An identifier opens where it was read; failing that, the rows of the lists that state it.
            cell_evidence=[[e for v in m.keys.get(k, []) for e in v.evidence]
                           or [e for r in m.rows if r.keys.get(k) for e in r.evidence] for k in keys]
            + [_named_in(m, i, sr) for i in lists]
            + [[]],
        ))
    return FindingDetail(columns=columns, rows=rows)


def _injected_rows(vf: "VerificationField", facts: CaseFacts) -> "list[MemberRow]":
    """The rows of a set's lists that a derive makes: the bank's recurring instalments, one per lender
    paid, carrying the typical instalment as the value the bank gives."""
    from .xv_sets import MemberRow

    rows: list[MemberRow] = []
    for i, spec in enumerate(vf.members.lists if vf.members else []):
        supply = SET_SUPPLIERS.get(spec.derive or "") if spec.enabled and not spec.from_ else None
        if supply is not None:
            rows += supply(i, spec.derive, facts)
    return rows


def _supply_instalment_rows(list_index: int, derive: str, facts: CaseFacts) -> "list[MemberRow]":
    """The bank's recurring instalments as a set's list: one row per lender paid, keyed as the derive says
    (xv_config.DERIVES member_key), carrying the typical instalment for an attribute to compare."""
    from .xv_config import DERIVES
    from .xv_sets import MemberRow
    key = DERIVES[derive].member_key or "name"
    return [MemberRow(list_index=list_index, doc_type="bank_statement", doc_id=f"bank:{o.account}:{o.lender}",
                      keys={key: o.lender}, evidence=list(o.evidence),
                      values={"recurring_instalments.typical_amount": o.typical_amount})
            for o in facts.obligations]


SET_SUPPLIERS = {"recurring_instalments": _supply_instalment_rows}
"""The rows of each derive computed from the case's facts, for a set's list."""


def _attribute_label(name: str) -> str:
    return name.replace("_", " ").capitalize()


def _member_detail(mr: "MemberResult", vf: "VerificationField", lists: list[int],
                   type_names: dict[str, str], sr: "SetResult") -> FindingDetail:
    """One member across the lists on file: whether each names it, and each attribute as each gives it."""
    types = [_list_type(vf.members.lists[i]) or "" for i in lists] if vf.members else []
    rows = [FindingDetailRow(
        label="Named",
        cells=[YES if i in mr.member.list_sources else NO for i in lists],
        flagged=mr.is_gap,
        flagged_cells=[j for j, i in enumerate(lists) if i in mr.missing_from],
        evidence=[e for r in mr.member.rows for e in r.evidence],
        cell_evidence=[_named_in(mr.member, i, sr) for i in lists],
    )]
    for ac in mr.attributes:
        if ac.result is None:
            continue
        by_type: dict[str, object] = {}
        pages: dict[str, list] = {}
        for side in ac.result.sides:
            by_type.setdefault(side.doc_type, side.value)
            pages.setdefault(side.doc_type, list(side.evidence or []))
        rows.append(FindingDetailRow(
            label=_attribute_label(ac.attribute),
            cells=[by_type.get(t) for t in types],  # type: ignore[misc]
            flagged=ac.outcome == "fail",
            flagged_cells=[j for j, t in enumerate(types)
                           if any(s.differs and s.doc_type == t for s in ac.result.sides)],
            evidence=[e for s in ac.result.sides for e in (s.evidence or [])],
            cell_evidence=[pages.get(t, []) for t in types],
        ))
    return FindingDetail(columns=[type_names.get(t, t) for t in types], rows=rows)


def _member_findings(
    sr: "SetResult",
    vf: "VerificationField",
    case_id: str,
    cfg_version: str,
    type_names: dict[str, str],
    tolerances: "dict[str, Tolerance]",
    provenance: dict[str, str] | None = None,
) -> list[Finding]:
    """A finding per member (is it in every list that must name it?) and one per attribute the field
    compares for it (the sanctioned amount, the instalment), each with its sources side by side."""
    lists = sr.lists_on_file
    keys = vf.members.match_on if vf.members else []
    out: list[Finding] = []

    def finding(scope: str, outcome: str, explanation: str, sides: list[FindingSide], **more) -> Finding:
        return Finding(
            id=stable_id("FND", case_id, vf.id, scope), case_id=case_id, rule_id=vf.id,
            title=f"{vf.title} · {scope}", area=vf.area,  # type: ignore[arg-type]
            scope=scope, outcome=outcome,  # type: ignore[arg-type]
            severity=vf.severity,  # type: ignore[arg-type]
            blocking=vf.blocking, explanation=explanation, sides=sides,
            config_version=cfg_version, compares=vf.title, **more,
        )

    for mr in sr.members:
        name = mr.member.canonical_name
        sides = []
        for i in lists:
            rows = [r for r in mr.member.rows if r.list_index == i]
            if rows:
                doc_type = rows[0].doc_type
                value = next((str(r.keys[k]) for r in rows for k in keys if r.keys.get(k)), name)
                sides.append(FindingSide(label=type_names.get(doc_type, doc_type), value=value, sources=[doc_type],
                                         evidence=[e for r in rows for e in r.evidence]))
        absent = [type_names.get(t, t) for t in (_list_type(vf.members.lists[i]) for i in mr.missing_from) if t]
        if mr.is_gap and absent:
            explanation = f"{name} is not in the {_lower(_listed(absent))}."
        elif mr.is_gap:
            explanation = f"{name} is not in every list on file."
        else:
            explanation = f"Named in the {_lower(_listed([s.label for s in sides]))}."
        out.append(finding(name, "fail" if mr.is_gap else "pass", explanation, sides,
                           detail=_member_detail(mr, vf, lists, type_names, sr)))

        for ac in mr.attributes:
            spec = vf.attributes[ac.attribute]
            if ac.result is None or spec.compare.method == "none":
                continue
            scope = f"{name} · {_attribute_label(ac.attribute)}"
            tol = _tol_text(limit_of(spec.compare, tolerances))
            attr_sides = _sides(ac.result, type_names)
            if ac.outcome == "missing":
                stated = _lower(_listed([s.label for s in attr_sides])) if attr_sides else "no source"
                out.append(finding(scope, "not_applicable",
                                   f"Only the {stated} states the {_lower(_attribute_label(ac.attribute))}.",
                                   attr_sides, tolerance=tol))
                continue
            out.append(finding(scope, _OUTCOME_MAP.get(ac.outcome, "incomplete"),
                               _explanation(vf, ac.result, scope, tol, type_names, tolerances), attr_sides,
                               tolerance=tol, amount=ac.result.gap_abs,
                               columns=_columns(attr_sides, [], provenance or {}, scope, type_names=type_names),
                               gaps=_gaps(attr_sides, ac.result, _OUTCOME_MAP.get(ac.outcome, "incomplete"),
                                          type_names, tolerances),
                               gap_tolerance=tol))
    return out


def _set_result_to_finding(
    sr: "SetResult",
    vf: "VerificationField",
    case_id: str,
    cfg_version: str,
    exp: _Expected,
    type_names: dict[str, str],
) -> Finding:
    detail = _member_table(sr, vf, type_names) if sr.members else None

    if sr.outcome == "fail":
        gaps = sum(
            1 for mr in sr.members
            if mr.is_gap or any(ac.outcome == "fail" for ac in mr.attributes)
        )
        explanation = (
            f"{vf.title}: {gaps} member{'s' if gaps != 1 else ''} with discrepancies."
        )
    else:
        explanation = "Members are consistent across sources."
    outcome = _OUTCOME_MAP.get(sr.outcome, "incomplete")
    missing: list[str] = []
    if sr.outcome == "missing" and vf.members:
        present = [t for t in (_list_type(vf.members.lists[i]) for i in sr.lists_on_file) if t]
        outcome, explanation, missing = _too_little(vf, exp, present, "")

    return Finding(
        id=stable_id("FND", case_id, vf.id, ""),
        case_id=case_id,
        rule_id=vf.id,
        title=vf.title,
        area=vf.area,  # type: ignore[arg-type]
        scope=None,
        outcome=outcome,  # type: ignore[arg-type]
        severity=vf.severity,  # type: ignore[arg-type]
        blocking=vf.blocking,
        explanation=explanation,
        sides=[],
        detail=detail,
        missing=missing,
        config_version=cfg_version,
        compares=vf.title,
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def evaluate(
    root: Path,
    case: "CaseDetail",
    facts: CaseFacts,
    docs: list,
    config: "VerificationFieldsConfig | None" = None,
) -> list[Finding]:
    """Evaluate all enabled VerificationFields; return one Finding per window or set.

    The findings share the findings table, references and run record with the rules in
    crosschecks.yaml, which run beside them only when the section's legacy_rules is true.
    """
    from .configstore import reader
    from .xv_evaluate import evaluate_scalar
    from .xv_sets import evaluate_set

    vf_config = config or reader.load_verification_fields(root)
    if not vf_config.enabled_fields:
        return []

    tolerances = {t.key: t for t in reader.load_tolerances(root).tolerances}
    alignment = reader.load_alignment(root)
    cfg = reader.load_statements(root)
    cfg_version = reader.published_version(root)["version"]
    fy_start = alignment.financial_year_start_month

    name_tol = tolerances.get("name_match")
    name_threshold = (name_tol.ratio if name_tol and name_tol.ratio else None) or 0.85

    from .completeness import applicable_items

    types = reader.load_document_types(root).types
    type_names = {t.id: t.name for t in types}
    provenance = {t.id: t.provenance for t in types if t.provenance}
    type_names.update({d.types[0]: d.type_names[0] for d in docs if d.case_type})
    items ={i.id for i in applicable_items(root, case, None)[0]}
    exp = _Expected(expected={t.id for t in types if set(t.satisfies) & items},
                    on_file=set(facts.types_on_file), type_names=type_names)

    as_of = date.fromisoformat(case.as_of)
    extra_by_field = _extra_by_field(vf_config, facts)

    from .facts import same_lender
    from .xv_evaluate import line_labels

    labels = line_labels(cfg)
    exclusions = [e for a in getattr(facts, "credits", []) or [] for e in a.exclusions]
    noise = [w.lower() for w in alignment.name_noise_words]
    same = {"lender": lambda a, b: same_lender(a, b, noise, name_threshold)}
    findings: list[Finding] = []
    # Each field on its own: one that fails to evaluate records its error and the others still run.
    for field_ in vf_config.enabled_fields:
        try:
            if field_.kind == "scalar":
                for vf in field_.expand(labels):
                    fr = evaluate_scalar(vf, docs, cfg, tolerances, fy_start, as_of, extra_by_field.get(vf.id),
                                         vf_config.filters)
                    findings += _field_result_to_findings(fr, vf, case.id, cfg_version, type_names, tolerances, exp,
                                                          provenance, exclusions)
                continue
            sr = evaluate_set(field_, docs, cfg, tolerances, name_threshold=name_threshold,
                              injected=_injected_rows(field_, facts), same=same,
                              filters=vf_config.filters, keys=vf_config.keys)
            if field_.members and field_.members.per_member and sr.outcome != "missing":
                findings += _member_findings(sr, field_, case.id, cfg_version, type_names, tolerances, provenance)
            else:
                findings.append(_set_result_to_finding(sr, field_, case.id, cfg_version, exp, type_names))
        except Exception as e:  # noqa: BLE001 - one check's failure is its own finding, not the run's
            findings = [f for f in findings if f.rule_id != field_.id]
            findings.append(_error_finding(field_, case.id, cfg_version, e))
    return findings


def _error_finding(vf: "VerificationField", case_id: str, cfg_version: str, error: Exception) -> Finding:
    """The finding of a check that could not run: its error, in place of any finding it would have given."""
    logging.getLogger(__name__).exception("case %s: %s could not be evaluated", case_id, vf.id)
    return Finding(
        id=stable_id("FND", case_id, vf.id, ""), case_id=case_id, rule_id=vf.id, title=vf.title,
        area=vf.area,  # type: ignore[arg-type]
        scope=None, outcome="error", severity=vf.severity,  # type: ignore[arg-type]
        blocking=vf.blocking, explanation=f"{vf.title}: the check could not run ({type(error).__name__}: {error}).",
        sides=[], config_version=cfg_version, compares=vf.title,
    )


# ---------------------------------------------------------------------------
# Dry run: one field against one case, every step shown
# ---------------------------------------------------------------------------

def _plain(value: object) -> object:
    return round(value, 2) if isinstance(value, float) else value


def trial(
    root: Path,
    case: "CaseDetail",
    facts: CaseFacts,
    docs: list,
    field: "VerificationField",
    config: "VerificationFieldsConfig | None" = None,
    paths: bool = True,
) -> dict:
    """What one verification field (published, or a draft) makes of one case, step by step: the values
    each source collected, what was combined for each period (and any documents that disagree), and the
    findings it would give. Reads only; records nothing. With `paths`, each source is named with what
    it reads (for the command line); without, by its label, and by its position where labels repeat."""
    from .configstore import reader
    from .xv_collect import collect_field, docs_by_type
    from .xv_combine import combine_all
    from .xv_config import VerificationFieldsConfig
    from .xv_evaluate import line_labels

    base = config or reader.load_verification_fields(root)
    live = field.model_copy(update={"enabled": True})
    single = VerificationFieldsConfig.model_construct(
        legacy_rules=False, filters=base.filters, keys=base.keys, verification_fields=[live])
    cfg = reader.load_statements(root)
    type_names = {t.id: t.name for t in reader.load_document_types(root).types}
    out: dict = {"field": field.id, "title": field.title, "kind": field.kind, "case": case.id, "as_of": case.as_of,
                 "steps": []}
    if field.kind == "scalar":
        extras = _extra_by_field(single, facts).get(field.id, [])
        index = docs_by_type(docs)
        for vf in live.expand(line_labels(cfg)):
            collected = collect_field(vf, index, cfg, base.filters) + extras
            shared_labels: dict[str, int] = {}
            for i, s in enumerate(vf.sources):
                doc = s.from_.split(".")[0] if s.from_ else (s.derive or "")
                text = _source_label(doc, s.label, type_names)
                shared_labels[text] = shared_labels.get(text, 0) + 1
            combined = combine_all(collected, [s.combine for s in vf.sources])

            def name(src_index: int, doc_type: str, label: str | None) -> str:
                spec = vf.sources[src_index] if src_index < len(vf.sources) else None
                if not spec:
                    return doc_type
                text = _source_label(doc_type, label, type_names)
                if paths:
                    return f"{text} ({spec.from_ or spec.derive})"
                return f"{text} · Source {src_index + 1}" if shared_labels.get(text, 0) > 1 else text

            out["steps"].append({
                "line": vf.line,
                "collected": [{"source": name(v.source_index, v.doc_type, v.label), "document": v.doc_id,
                               "period": v.period_key, "value": _plain(v.value), "awaiting_review": v.pending,
                               "corrected": v.manual} for v in collected],
                "combined": [{"source": name(v.source_index, v.doc_type, v.label), "period": v.period_key,
                              "value": _plain(v.value), "documents": v.doc_count,
                              "documents_differ": [{"document": d, "value": _plain(val)}
                                                   for c in v.conflicts for d, val, _ in c.values]}
                             for v in combined],
            })
    findings = evaluate(root, case, facts, docs, config=single)
    out["findings"] = [{
        "title": f.title, "scope": f.scope, "outcome": f.outcome, "explanation": f.explanation,
        "sides": [{"source": s.label, "value": _plain(s.value), "differs": s.differs} for s in f.sides],
        "gaps": [{"leg": g.legs, "amount": g.amount, "pct": g.pct, "breached": g.breached,
                  "limit": g.tolerance or f.gap_tolerance} for g in f.gaps],
        "missing": f.missing,
    } for f in findings]
    return out
