"""XV Phase 7: Integration layer.

Bridges the new XV engine (Phases 1–6) to the existing pipeline. Called from
crosschecks.run() to evaluate all enabled VerificationFields and produce
Finding objects that share the same DB table and stable-ref mechanism as the
class-C cross-check rules.

Entry point: evaluate(root, case, facts, docs) → list[Finding]
"""

from __future__ import annotations

from dataclasses import dataclass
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
from .util import display_date, month_label, ranges_label, stable_id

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
    from .xv_config import VerificationField, VerificationFieldsConfig
    from .xv_evaluate import FieldResult, WindowResult
    from .xv_sets import MemberResult, MemberRow, SetResult


# ---------------------------------------------------------------------------
# Complex derives: CollectedValue injection from CaseFacts
# ---------------------------------------------------------------------------

def _extra_by_field(
    vf_config: "VerificationFieldsConfig",
    facts: CaseFacts,
) -> "dict[str, list[CollectedValue]]":
    """Build CollectedValue lists for derives that need CaseFacts.

    Two derives are bridged here:
      cleansed_credits                    — the month's bank credits after cleansing, across every
                                            account, for the months every account's statements cover
      recurring_instalments.typical_amount — per-lender typical instalment per month
    """
    from .xv_collect import CollectedValue

    extras: dict[str, list[CollectedValue]] = {}
    for vf in vf_config.enabled_fields:
        if vf.kind != "scalar":
            continue
        field_extras: list[CollectedValue] = []
        for src_idx, src in enumerate(vf.sources):
            if not src.enabled:
                continue
            if src.derive == "cleansed_credits":
                for m in facts.months:
                    if m.bank is None:
                        continue
                    field_extras.append(CollectedValue(
                        source_index=src_idx,
                        doc_type="bank_statement",
                        doc_id="bank_statement",
                        period_key=m.month,
                        value=m.bank,
                        evidence=list(m.bank_evidence),
                        grain=src.grain,
                        combine=src.combine,
                    ))
            elif src.derive in (
                "recurring_instalments",
                "recurring_instalments.typical_amount",
            ):
                for obl in facts.obligations:
                    for month in obl.months:
                        field_extras.append(CollectedValue(
                            source_index=src_idx,
                            doc_type="bank_statement",
                            doc_id=obl.lender,
                            period_key=month,
                            value=obl.typical_amount,
                            evidence=list(obl.evidence),
                            grain=src.grain,
                            combine=src.combine,
                        ))
        if field_extras:
            extras[vf.id] = field_extras
    return extras


# ---------------------------------------------------------------------------
# Too little to compare
# ---------------------------------------------------------------------------

_DERIVED_FROM = {"cleansed_credits": "bank_statement", "recurring_instalments": "bank_statement",
                 "recurring_instalments.typical_amount": "bank_statement",
                 "own_accounts_in_narration": "bank_statement"}


def _required_types(vf: "VerificationField") -> list[str]:
    """The document types a field's mandatory sources (or a set's lists) come from: not optional,
    and compared (a reference source is shown beside the comparison, not part of it)."""
    specs = vf.members.lists if vf.members else [
        s for s in vf.sources if not s.optional and s.role != "reference"]
    out = []
    for s in specs:
        if not s.enabled:
            continue
        doc_type = s.from_.split(".")[0] if s.from_ else _DERIVED_FROM.get(s.derive or "")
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

def _tol_text(key: str | None, tolerances: "dict[str, Tolerance]") -> str | None:
    if not key or key not in tolerances:
        return None
    t = tolerances[key]
    if t.unit == "%":
        return f"{t.value:g}%"
    if t.unit == "ratio":
        return f"{t.value:.0%}"
    if t.unit == "days":
        return f"{int(t.value)} days"
    return f"{t.value:g}"


def _sides(result: "CompareResult", type_names: dict[str, str]) -> list[FindingSide]:
    """One FindingSide per document type and value: however many documents and pages of a type state
    a value, it is one source of it; documents of one type that disagree are a side each."""
    by_type: dict[tuple[str, object], list] = {}
    for s in result.sides:
        key = s.value if isinstance(s.value, (int, float)) else str(s.value or "").strip().upper()
        by_type.setdefault((s.doc_type, key), []).append(s)
    out = []
    for (doc_type, _), parts in by_type.items():
        label = type_names.get(doc_type, doc_type.replace("_", " ").title())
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
) -> list[SourceColumn]:
    """The sources a window compared, as blocks side by side (F-19.7): each one's value, its
    provenance, what it covers and, for a value summed from months or returns, each of them with
    its page and the total. Built from the values the comparison used: nothing is added again
    (the total row is the side's own value)."""
    from .xv_combine import _months_of
    by_type: dict[str, list] = {}
    for v in values:
        if v.role != "reference":
            by_type.setdefault(v.doc_type, []).append(v)
    per_type: dict[str, int] = {}
    for s in sides:
        for t in s.sources[:1]:
            per_type[t] = per_type.get(t, 0) + 1
    out: list[SourceColumn] = []
    for i, side in enumerate(sides):
        doc_type = side.sources[0] if side.sources else ""
        vals = by_type.get(doc_type, [])
        # Documents of one type that disagree are a side each: their months cannot be told apart.
        parts = [p for v in vals for p in v.parts] if per_type.get(doc_type) == 1 else []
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
        out.append(SourceColumn(
            key=doc_type if per_type.get(doc_type) == 1 else f"{doc_type or 'source'}-{i}",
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
        ))
    return out


def _gaps(sides: list[FindingSide], result: "CompareResult", outcome: str) -> list[GapLeg]:
    """The gap the comparison measured, as one leg between the lowest and the highest source: the
    rupees between them and that as a share of the highest (engine/xv_compare.py measures it so).
    None for a comparison of text, or where fewer than two sources state an amount."""
    amounts = [s for s in sides if isinstance(s.value, (int, float)) and not isinstance(s.value, bool)]
    if result.gap_pct is None or len(amounts) < 2:
        return []
    low = min(amounts, key=lambda s: float(s.value))  # type: ignore[arg-type]
    high = max(amounts, key=lambda s: float(s.value))  # type: ignore[arg-type]
    if low is high:
        return []
    return [GapLeg(label=f"Gap between {low.label} and {high.label}", amount=result.gap_abs, pct=result.gap_pct,
                   base=high.label, legs=f"{low.label} against {high.label}", breached=outcome == "fail")]


def _explanation(
    vf: "VerificationField",
    result: "CompareResult",
    scope: str,
    tol_txt: str | None,
) -> str:
    out = vf.title
    if scope:
        out += f" ({scope})"
    if result.outcome == "pass":
        return "Values are consistent."
    if result.outcome == "skip":
        return "Window shown for reference; comparison not performed."
    if result.outcome == "missing":
        return f"{out}: one or more sources have no value for this period."
    if result.outcome == "incomplete":
        return f"{out}: one or more values are awaiting review."
    # fail
    if result.gap_pct is not None:
        abs_part = f" (₹{result.gap_abs:,.0f})" if result.gap_abs else ""
        tol_part = f" (tolerance {tol_txt})" if tol_txt else ""
        return f"{out} gap of {result.gap_pct:.1f}%{abs_part} exceeds tolerance{tol_part}."
    return f"{out} values do not match."


def _tol_key_for_window(vf: "VerificationField", wr: "WindowResult") -> str | None:
    """Find the tolerance key that governs this particular window."""
    spec = vf.windows
    if spec.completed_years and wr.period_key and len(wr.period_key) == 10:
        # It's a completed-year window (period_key = "YYYY-MM-DD")
        return spec.completed_years.compare.tolerance
    if spec.year_to_date and wr.scope and "–" in wr.scope:
        return spec.year_to_date.compare.tolerance
    # Document-grain or fallback
    return vf.compare.tolerance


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
    tol_key = _tol_key_for_window(vf, wr)
    tol_txt = _tol_text(tol_key, tolerances)

    title = f"{vf.title} · {scope}" if scope else vf.title
    outcome = _OUTCOME_MAP.get(result.outcome, "incomplete")
    explanation = _explanation(vf, result, scope, tol_txt)
    missing: list[str] = []
    if result.outcome == "missing":
        present = [v.doc_type for v in wr.values if v.role != "reference"]
        outcome, explanation, missing = _too_little(vf, exp, present, scope)

    sides = _sides(result, type_names)
    return Finding(
        id=stable_id("FND", case_id, vf.id, scope),
        case_id=case_id,
        rule_id=vf.id,
        title=title,
        area=vf.area,  # type: ignore[arg-type]
        scope=scope or None,
        outcome=outcome,  # type: ignore[arg-type]
        severity=vf.severity,  # type: ignore[arg-type]
        blocking=vf.blocking,
        explanation=explanation,
        sides=sides,
        missing=missing,
        tolerance=tol_txt,
        config_version=cfg_version,
        compares=vf.title,
        amount=result.gap_abs,
        columns=_columns(sides, wr.values, provenance or {}, scope, exclusions),
        gaps=_gaps(sides, result, outcome),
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
    return spec.from_.split(".")[0] if spec.from_ else _DERIVED_FROM.get(spec.derive or "")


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
        flags = (["missing from a list"] if mr.is_gap else []) + [f"{a} differs" for a in sorted(failed)]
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
        if spec.enabled and spec.derive == "recurring_instalments":
            rows += [MemberRow(list_index=i, doc_type="bank_statement", doc_id=f"bank:{o.account}:{o.lender}",
                               keys={"lender": o.lender}, evidence=list(o.evidence),
                               values={"recurring_instalments.typical_amount": o.typical_amount})
                     for o in facts.obligations]
    return rows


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
            tol = _tol_text(spec.compare.tolerance, tolerances)
            attr_sides = _sides(ac.result, type_names)
            if ac.outcome == "missing":
                stated = _lower(_listed([s.label for s in attr_sides])) if attr_sides else "no source"
                out.append(finding(scope, "not_applicable",
                                   f"Only the {stated} states the {_lower(_attribute_label(ac.attribute))}.",
                                   attr_sides, tolerance=tol))
                continue
            out.append(finding(scope, _OUTCOME_MAP.get(ac.outcome, "incomplete"),
                               _explanation(vf, ac.result, scope, tol), attr_sides,
                               tolerance=tol, amount=ac.result.gap_abs,
                               columns=_columns(attr_sides, [], provenance or {}, scope),
                               gaps=_gaps(attr_sides, ac.result, _OUTCOME_MAP.get(ac.outcome, "incomplete")),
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
) -> list[Finding]:
    """Evaluate all enabled VerificationFields; return one Finding per window or set.

    The findings share the findings table, references and run record with the rules in
    crosschecks.yaml, which run beside them only when the section's legacy_rules is true.
    """
    from .configstore import reader
    from .xv_evaluate import evaluate_all_scalar
    from .xv_sets import evaluate_set

    vf_config = reader.load_verification_fields(root)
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

    # --- Scalar fields -------------------------------------------------
    scalar_results = evaluate_all_scalar(
        vf_config, docs, cfg, tolerances,
        fy_start_month=fy_start, as_of=as_of,
        extra_by_field=extra_by_field,
    )

    findings: list[Finding] = []
    for fr in scalar_results:
        vf = vf_config.by_id(fr.field_id)
        if vf is None:
            continue
        findings.extend(
            _field_result_to_findings(fr, vf, case.id, cfg_version, type_names, tolerances, exp, provenance,
                                      [e for a in getattr(facts, "credits", []) or [] for e in a.exclusions])
        )

    # --- Set fields ----------------------------------------------------
    from .facts import same_lender

    noise = [w.lower() for w in alignment.name_noise_words]
    same = {"lender": lambda a, b: same_lender(a, b, noise, name_threshold)}
    for vf in vf_config.enabled_fields:
        if vf.kind != "set":
            continue
        sr = evaluate_set(vf, docs, cfg, tolerances, name_threshold=name_threshold,
                          injected=_injected_rows(vf, facts), same=same)
        if vf.members and vf.members.per_member and sr.outcome != "missing":
            findings += _member_findings(sr, vf, case.id, cfg_version, type_names, tolerances, provenance)
        else:
            findings.append(_set_result_to_finding(sr, vf, case.id, cfg_version, exp, type_names))

    return findings
