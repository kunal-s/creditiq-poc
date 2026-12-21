"""XV Phase 5: Scalar field evaluator.

Runs the four-step pipeline for one scalar VerificationField (VF-01 to VF-08):
  1. Collect   – xv_collect.collect_field
  2. Combine   – xv_combine.combine_all (per source)
  3. Window    – resolve completed_years or year_to_date windows
  4. Compare   – xv_compare.compare_window

Returns a list of FieldResult — one per window (year, YTD) for windowed fields,
one overall for document-grain fields.

The Integration layer (Phase 7) turns FieldResults into Finding objects stored in
the DB, maintaining stable XV-NNNNNN reference numbers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING

from .xv_collect import CollectedValue, collect_field, collect_source, docs_by_type as _dbt
from .xv_combine import (
    CombinedValue,
    CompletedYearsResult,
    YtdWindow,
    combine_all,
    resolve_completed_years,
    resolve_year_to_date,
)
from .xv_compare import CompareResult, compare_window, limit_of
from .xv_config import VerificationField, VerificationFieldsConfig

if TYPE_CHECKING:
    from .configstore.schema import StatementsSection, Tolerance
    from .facts import Doc
    from .xv_config import RowFilter


# ---------------------------------------------------------------------------
# Output type
# ---------------------------------------------------------------------------

@dataclass
class WindowResult:
    scope: str
    """Human label for this window: '2024-25', 'Apr–Oct 2024', or '' for document-grain."""
    period_key: str | None
    """Financial year end or YTD end month, for reference numbering."""
    result: CompareResult
    missing_sources: list[int] = field(default_factory=list)
    """Source indices that have no value for this window (non-optional)."""
    values: list[CombinedValue] = field(default_factory=list)


@dataclass
class FieldResult:
    field_id: str
    title: str
    area: str
    enabled: bool
    windows: list[WindowResult] = field(default_factory=list)
    """One entry per window; a document-grain field has exactly one with scope=''."""
    line: str | None = None
    """The statement line, for a field checked once per line (VerificationField.expand)."""

    @property
    def overall_outcome(self) -> str:
        """Worst outcome across all windows."""
        order = {"fail": 0, "incomplete": 1, "missing": 2, "pass": 3, "skip": 4}
        if not self.windows:
            return "missing"
        return min((w.result.outcome for w in self.windows), key=lambda o: order.get(o, 5))


# ---------------------------------------------------------------------------
# Scope label helpers
# ---------------------------------------------------------------------------

def _year_scope(period_key: str, fy_start_month: int) -> str:
    """'2023-24' style label from a fiscal year end date like '2024-03-31'."""
    try:
        d = date.fromisoformat(period_key)
    except ValueError:
        return period_key
    end_year = d.year
    start_year = end_year - 1 if d.month <= fy_start_month else end_year
    return f"{start_year}-{str(end_year)[-2:]}"


def _ytd_scope(ytd: YtdWindow) -> str:
    """'Apr–Oct 2024' style label."""
    if not ytd.periods:
        return "YTD"
    import calendar
    start = ytd.periods[0]
    end = ytd.periods[-1]
    sy, sm = int(start[:4]), int(start[5:7])
    ey, em = int(end[:4]), int(end[5:7])
    return f"{calendar.month_abbr[sm]}–{calendar.month_abbr[em]} {ey}"


def _totals_by_source(values: "list[CombinedValue]") -> "list[CombinedValue]":
    """Each source's months summed over the window: the year to date is one figure a source."""
    by_source: dict[int, list[CombinedValue]] = {}
    for v in values:
        by_source.setdefault(v.source_index, []).append(v)
    out = []
    for parts in by_source.values():
        first = parts[0]
        out.append(CombinedValue(
            source_index=first.source_index, doc_type=first.doc_type, period_key=None,
            value=sum(float(v.value) for v in parts),
            evidence=[e for v in parts for e in v.evidence],
            manual=any(v.manual for v in parts), pending=any(v.pending for v in parts),
            grain=first.grain, role=first.role, optional=first.optional,
            doc_count=sum(v.doc_count for v in parts),
            parts=sorted(parts, key=lambda v: v.period_key or ""),
            label=first.label, conflicts=[c for v in parts for c in v.conflicts],
        ))
    return out


# ---------------------------------------------------------------------------
# Main evaluator
# ---------------------------------------------------------------------------

def evaluate_scalar(
    vf: VerificationField,
    docs: "list[Doc]",
    cfg: "StatementsSection",
    tolerances: "dict[str, Tolerance]",
    fy_start_month: int,
    as_of: date,
    extra_collected: "list[CollectedValue] | None" = None,
    filters: "dict[str, RowFilter] | None" = None,
) -> FieldResult:
    """Run the full pipeline for one scalar verification field.

    extra_collected: pre-computed values injected for complex derives
    (cleansed_credits, recurring_instalments) — supplied by the Phase 7
    integration layer.
    """
    result = FieldResult(
        field_id=vf.id, title=vf.title, area=vf.area, enabled=vf.enabled, line=vf.line,
    )
    if not vf.enabled:
        return result

    # Step 1 — Collect
    dbt = _dbt(docs)
    collected = collect_field(vf, dbt, cfg, filters)
    if extra_collected:
        collected = collected + extra_collected

    # Each source's own limit, for its leg against the compare's base source.
    legs = {i: lim for i, s in enumerate(vf.sources) if (lim := limit_of(s, tolerances)) is not None}

    # Step 2 — Combine
    sources_combine = [s.combine for s in vf.sources]
    combined = combine_all(collected, sources_combine)

    # Identify optional source indices
    optional = {i for i, s in enumerate(vf.sources) if s.optional}
    source_indices = list(range(len(vf.sources)))

    # Step 3 + 4 — Window → Compare
    windows_spec = vf.windows

    if windows_spec.completed_years is None and windows_spec.year_to_date is None:
        # Document-grain field: compare all combined values together
        compare_spec = vf.compare
        all_values = [v for v in combined if v.role != "reference"]
        window_result = compare_window(all_values, compare_spec, tolerances, legs)
        result.windows.append(WindowResult(
            scope="", period_key=None,
            result=window_result, values=combined,
        ))
    else:
        # Windowed field
        if windows_spec.completed_years is not None:
            cy_result = resolve_completed_years(
                combined, windows_spec.completed_years, source_indices, optional, fy_start_month
            )
            for yw in cy_result.windows:
                scope = _year_scope(yw.period_key, fy_start_month)
                judged = [v for v in yw.values if v.role != "reference"]
                cmp = compare_window(judged, windows_spec.completed_years.compare, tolerances, legs)
                result.windows.append(WindowResult(
                    scope=scope, period_key=yw.period_key,
                    result=cmp,
                    missing_sources=cy_result.missing_per_year.get(yw.period_key, []),
                    values=yw.values,
                ))

        if windows_spec.year_to_date is not None:
            ytd = resolve_year_to_date(combined, windows_spec.year_to_date,
                                       fy_start_month, as_of)
            scope = _ytd_scope(ytd)
            totals = _totals_by_source(ytd.values)
            ytd_cmp = compare_window([v for v in totals if v.role != "reference"],
                                     windows_spec.year_to_date.compare, tolerances, legs)
            result.windows.append(WindowResult(
                scope=scope, period_key=ytd.end or None,
                result=ytd_cmp, values=totals,
            ))

    return result


def evaluate_all_scalar(
    config: VerificationFieldsConfig,
    docs: "list[Doc]",
    cfg: "StatementsSection",
    tolerances: "dict[str, Tolerance]",
    fy_start_month: int,
    as_of: date,
    extra_by_field: "dict[str, list[CollectedValue]] | None" = None,
) -> "list[FieldResult]":
    """Evaluate all enabled scalar fields in a VerificationFieldsConfig: a field that lists statement
    lines once per line."""
    results = []
    for field_ in config.enabled_fields:
        if field_.kind != "scalar":
            continue
        extra = (extra_by_field or {}).get(field_.id)
        for vf in field_.expand(line_labels(cfg)):
            results.append(evaluate_scalar(vf, docs, cfg, tolerances, fy_start_month, as_of, extra, config.filters))
    return results


def line_labels(cfg: "StatementsSection | None") -> dict[str, str]:
    """Each statement line's name, as a field checked once per line titles it."""
    if cfg is None:
        return {}
    return {k: (v.wordings[0] if getattr(v, "wordings", None) else k.replace("_", " ").capitalize())
            for k, v in cfg.lines.items()}
