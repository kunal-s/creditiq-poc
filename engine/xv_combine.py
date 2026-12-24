"""XV Phase 3: Combiner and Window resolver.

Combiner (§2.3):
  Groups CollectedValues by (source_index, period_key) and applies the
  combine operation:
    each   → one CombinedValue per document (no aggregation, no grouping)
    as_is  → one value per period: the documents for it should agree; where
              they do not, the source's documents_differ says what happens
              (review: the first is shown and the others carried as conflicts,
              so the check waits for a person; first or latest: that one is used)
    sum    → one value per period: each document's rows added; documents of a
              return_period are alternatives for it (a duplicate or a revision is
              not added), as with as_is; documents of other grains are added
    latest → one value per period (the document read last wins)

Window resolver (§2.4):
  completed_years  → the N most-recent financial years with data: year-grain values,
                     and monthly or return-period values summed over a year they
                     cover in full; a required source absent from a year is noted.
  year_to_date     → the period from the financial year start to
                     last_full_month; with snap=coarsest_grain the end is
                     pushed back to the latest month all GST-filing-grain
                     sources share.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING

from .xv_collect import CollectedValue
from .xv_config import Combine, CompletedYearsWindow, Grain, VerificationField, WindowsSpec, YearToDateWindow

if TYPE_CHECKING:
    pass


# ---------------------------------------------------------------------------
# CombinedValue — one aggregated value ready for comparison
# ---------------------------------------------------------------------------

@dataclass
class CombinedValue:
    source_index: int
    doc_type: str
    period_key: str | None
    """Financial year end ('2024-03-31'), month ('2024-01'), or None."""
    value: object
    evidence: list = field(default_factory=list)
    manual: bool = False
    pending: bool = False
    grain: Grain = "document"
    role: str = "judged"
    optional: bool = False
    doc_count: int = 1
    """How many documents were aggregated into this value."""
    parts: list["CombinedValue"] = field(default_factory=list)
    """The monthly or return-period values a summed value was made of, oldest first: carried so the
    card can show what was added, never added again."""
    label: str | None = None
    """The source's own label (SourceSpec.label)."""
    conflicts: list["Conflict"] = field(default_factory=list)
    """Other documents' values for the same period that differ from this one (documents_differ: review)."""


@dataclass
class Conflict:
    """Documents of one source that state different values for one period."""
    doc_type: str
    label: str | None
    period_key: str | None
    values: list[tuple[str, object, list]]
    """(document id, value, evidence) of each document, in the order read."""


# ---------------------------------------------------------------------------
# Combine step
# ---------------------------------------------------------------------------

def _same(a: object, b: object) -> bool:
    """Two documents' values for one period agree: amounts to the rupee, text as written (case ignored)."""
    try:
        return abs(float(a) - float(b)) < 1  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return str(a or "").strip().upper() == str(b or "").strip().upper()


def _per_document(group: list[CollectedValue], combine: Combine) -> list[CombinedValue]:
    """Each document's value for the period: its rows added (sum), or its first (as_is, latest)."""
    docs: dict[str, list[CollectedValue]] = {}
    for v in group:
        docs.setdefault(v.doc_id, []).append(v)
    out = []
    for rows in docs.values():
        first = rows[0]
        if combine == "sum":
            total, evidence = 0.0, []
            for v in rows:
                try:
                    total += float(v.value)  # type: ignore[arg-type]
                except (TypeError, ValueError):
                    continue
                evidence.extend(v.evidence)
            value: object = total
        else:
            value, evidence = first.value, list(first.evidence)
        out.append(CombinedValue(
            source_index=first.source_index, doc_type=first.doc_type, period_key=first.period_key,
            value=value, evidence=evidence, manual=any(v.manual for v in rows),
            pending=any(v.pending for v in rows), grain=first.grain, role=first.role,
            optional=first.optional, doc_count=1, label=first.label,
        ))
    return out


def _one_of(docs: list[CombinedValue], combine: Combine, differ: str, doc_ids: list[str]) -> CombinedValue:
    """One value for a period that several documents state: the one they agree on, or, where they do
    not, the one `combine` (latest) or `documents_differ` names, with the others carried for review."""
    if len(docs) == 1:
        return docs[0]
    agree = all(_same(d.value, docs[0].value) for d in docs[1:])
    pick = docs[-1] if combine == "latest" or (not agree and differ == "latest") else docs[0]
    chosen = CombinedValue(**{**pick.__dict__, "doc_count": len(docs), "evidence": list(pick.evidence)})
    if not agree and combine != "latest" and differ == "review":
        chosen.conflicts = [Conflict(doc_type=pick.doc_type, label=pick.label, period_key=pick.period_key,
                                     values=[(i, d.value, d.evidence) for i, d in zip(doc_ids, docs)])]
    return chosen


def combine_source(
    values: list[CollectedValue],
    combine: Combine,
) -> list[CombinedValue]:
    """Apply the combine operation to a list of collected values for one source.

    For 'each': return one CombinedValue per input (no grouping).
    For others: group by period_key, then aggregate.
    """
    if combine == "each":
        return [
            CombinedValue(
                source_index=v.source_index, doc_type=v.doc_type,
                period_key=v.period_key, value=v.value,
                evidence=v.evidence, manual=v.manual, pending=v.pending,
                grain=v.grain, role=v.role, optional=v.optional, doc_count=1, label=v.label,
            )
            for v in values
        ]

    groups: dict[str | None, list[CollectedValue]] = {}
    for v in values:
        groups.setdefault(v.period_key, []).append(v)

    out: list[CombinedValue] = []
    for period_key, group in groups.items():
        first = group[0]
        docs = _per_document(group, combine)
        doc_ids = list(dict.fromkeys(v.doc_id for v in group))
        if combine == "sum" and first.grain != "return_period":
            # Documents of a month or a year add up (the months of several accounts, say).
            out.append(CombinedValue(
                source_index=first.source_index, doc_type=first.doc_type, period_key=period_key,
                value=sum(float(d.value) for d in docs),  # type: ignore[arg-type]
                evidence=[e for d in docs for e in d.evidence], manual=any(d.manual for d in docs),
                pending=any(d.pending for d in docs), grain=first.grain, role=first.role,
                optional=first.optional, doc_count=len(docs), label=first.label,
            ))
            continue
        out.append(_one_of(docs, combine, first.documents_differ, doc_ids))
    return out


def combine_all(
    collected: list[CollectedValue],
    sources_combine: list[Combine],
) -> list[CombinedValue]:
    """Combine all collected values, using each source's own combine setting."""
    # Group by source_index
    by_source: dict[int, list[CollectedValue]] = {}
    for v in collected:
        by_source.setdefault(v.source_index, []).append(v)
    out: list[CombinedValue] = []
    for src_idx, group in sorted(by_source.items()):
        if src_idx < len(sources_combine):
            combine = sources_combine[src_idx]
        elif group:
            combine = group[0].combine
        else:
            continue
        out.extend(combine_source(group, combine))
    return out


# ---------------------------------------------------------------------------
# Window: completed_years
# ---------------------------------------------------------------------------

def _year_sort_key(period_key: str | None) -> date:
    """Sort period keys as dates; None sorts last."""
    if period_key is None:
        return date.max
    try:
        return date.fromisoformat(period_key)
    except ValueError:
        return date.max


@dataclass
class YearWindow:
    period_key: str
    """Financial year end date."""
    values: list[CombinedValue] = field(default_factory=list)
    """All combined values covering this year, across all sources."""


@dataclass
class CompletedYearsResult:
    windows: list[YearWindow]
    """The N most-recent completed year windows, oldest first."""
    missing_per_year: dict[str, list[int]]
    """period_key → source indices that have no value for that year."""


def _months_of(period_key: str) -> list[tuple[int, int]]:
    """The calendar months of a 'YYYY-MM' or 'YYYY-MM_YYYY-MM' key, oldest first."""
    try:
        ends = [(int(p[:4]), int(p[5:7])) for p in period_key.split("_")]
    except ValueError:
        return []
    (y, m), last = ends[0], ends[-1]
    out = []
    while (y, m) <= last and len(out) < 12:
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _fy_end(year: int, month: int, fy_start_month: int) -> str:
    """The last day of the financial year a calendar month falls in."""
    end_month = fy_start_month - 1 or 12
    end_year = year + 1 if fy_start_month != 1 and month >= fy_start_month else year
    return date(end_year, end_month, calendar.monthrange(end_year, end_month)[1]).isoformat()


def _whole_years(combined: list[CombinedValue], fy_start_month: int) -> list[CombinedValue]:
    """Monthly and return-period values summed into each financial year they cover in full. A part
    year is never compared with a year's figure."""
    groups: dict[tuple[int, str], list[CombinedValue]] = {}
    covered: dict[tuple[int, str], set[tuple[int, int]]] = {}
    for v in combined:
        if v.grain not in ("month", "return_period") or not v.period_key:
            continue
        months = _months_of(v.period_key)
        years = {_fy_end(y, m, fy_start_month) for y, m in months}
        if len(years) != 1:
            continue
        key = (v.source_index, years.pop())
        groups.setdefault(key, []).append(v)
        covered.setdefault(key, set()).update(months)
    out = []
    for (source_index, fy_end), parts in groups.items():
        if len(covered[(source_index, fy_end)]) < 12:
            continue
        parts = sorted(parts, key=lambda v: v.period_key or "")
        first = parts[0]
        out.append(CombinedValue(
            source_index=source_index, doc_type=first.doc_type, period_key=fy_end,
            value=sum(float(v.value) for v in parts),
            # Every line each month was added from (every credit in a month of bank credits), in
            # month order: the year opens all it rests on, not one line a month.
            evidence=[e for v in parts for e in v.evidence],
            manual=any(v.manual for v in parts), pending=any(v.pending for v in parts),
            grain="year", role=first.role, optional=first.optional,
            doc_count=sum(v.doc_count for v in parts),
            parts=parts, label=first.label, conflicts=[c for v in parts for c in v.conflicts],
        ))
    return out


def resolve_completed_years(
    combined: list[CombinedValue],
    spec: CompletedYearsWindow,
    source_indices: list[int],
    optional_sources: set[int],
    fy_start_month: int,
) -> CompletedYearsResult:
    """Select the N most-recent years for which at least one required source has data.

    A required source that is absent in a year contributes to missing_per_year for
    that year (not blocking — the window still runs with the sources present).
    An optional source that is absent is not noted.
    """
    year_values = [v for v in combined if v.grain == "year" and v.period_key is not None]
    year_values += _whole_years(combined, fy_start_month)

    # All distinct year periods, most recent first
    all_periods = sorted(
        {v.period_key for v in year_values},
        key=_year_sort_key,
        reverse=True,
    )
    # Take the N most recent
    selected = all_periods[:spec.count]

    windows: list[YearWindow] = []
    missing: dict[str, list[int]] = {}
    for period_key in reversed(selected):  # oldest first
        window_values = [v for v in year_values if v.period_key == period_key]
        present = {v.source_index for v in window_values}
        absent_required = [i for i in source_indices if i not in present and i not in optional_sources]
        if absent_required:
            missing[period_key] = absent_required
        windows.append(YearWindow(period_key=period_key, values=window_values))
    return CompletedYearsResult(windows=windows, missing_per_year=missing)


# ---------------------------------------------------------------------------
# Window: year_to_date
# ---------------------------------------------------------------------------

@dataclass
class YtdWindow:
    periods: list[str]
    """Month or return_period keys covered, oldest first (YYYY-MM)."""
    end: str
    """The final period key included."""
    snapped: bool = False
    """True when the end was pulled back by snap=coarsest_grain."""
    values: list[CombinedValue] = field(default_factory=list)


def _months_in_range(fy_start_month: int, as_of: date) -> list[str]:
    """Calendar months from the financial year start to last_full_month."""
    # Last full month = the month before as_of's month
    last_month = as_of.month - 1 if as_of.month > 1 else 12
    last_year = as_of.year if as_of.month > 1 else as_of.year - 1
    # Build the list from fy_start forward
    out = []
    year, month = last_year, last_month
    # Walk back to fy_start
    while True:
        out.append(f"{year:04d}-{month:02d}")
        if month == fy_start_month:
            break
        month -= 1
        if month == 0:
            month = 12
            year -= 1
        # Safety: at most 12 months
        if len(out) >= 12:
            break
    return list(reversed(out))


def resolve_year_to_date(
    combined: list[CombinedValue],
    spec: YearToDateWindow,
    fy_start_month: int,
    as_of: date,
) -> YtdWindow:
    """Build the year-to-date window, applying snap when configured."""
    expected = _months_in_range(fy_start_month, as_of)
    if not expected:
        return YtdWindow(periods=[], end="", values=[])

    end = expected[-1]
    snapped = False

    if spec.snap == "coarsest_grain":
        # Return_period sources dictate the latest month available.
        rp_periods = {v.period_key for v in combined if v.grain == "return_period" and v.period_key}
        if rp_periods:
            # Latest available return_period month
            latest_rp = max(rp_periods)  # YYYY-MM strings sort correctly
            if latest_rp < end:
                end = latest_rp
                snapped = True
        # Trim expected to those <= end
        expected = [m for m in expected if m <= end]

    # Only the window's own months: from the financial year's start to its end, a return only when
    # every month it covers is in the window.
    months = set(expected)
    window_values = [
        v for v in combined
        if v.period_key is not None and v.grain in ("month", "return_period")
        and (covered := _months_of(v.period_key))
        and all(f"{y:04d}-{m:02d}" in months for y, m in covered)
    ]
    return YtdWindow(periods=expected, end=end, snapped=snapped, values=window_values)
