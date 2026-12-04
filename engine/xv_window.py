"""XV Phase 3a: window resolver.

Resolves completed_years and year_to_date windows from the case's as_of date
(hard rule 5 — no wall clock). Returns one Window object per configured window.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .facts import fy_end_date, fy_months, fy_name, fy_of
from .util import month_add


@dataclass
class Window:
    """One resolved window: a name, the months it covers, and its compare spec."""

    name: str
    """'completed_years:FY 2024-25' or 'year_to_date'."""
    fy_label: str | None
    """Financial year label for completed-year windows ('FY 2024-25'); None for YTD."""
    months: list[tuple[int, int]]
    """Calendar months (year, month) that fall inside this window, in order."""
    compare_method: str
    compare_tolerance: str | None

    @property
    def start(self) -> tuple[int, int]:
        return self.months[0] if self.months else (0, 0)

    @property
    def end(self) -> tuple[int, int]:
        return self.months[-1] if self.months else (0, 0)

    @property
    def is_ytd(self) -> bool:
        return self.fy_label is None

    def contains(self, period_key: str | None) -> bool:
        """True if the period key (YYYY-MM or YYYY-MM_YYYY-MM) lies fully inside this window."""
        if period_key is None:
            return True   # grain=document: not period-filtered
        if "_" in period_key:
            # Quarter: start_YYYY-MM_end_YYYY-MM
            parts = period_key.split("_")
            start_ym = _parse_ym(parts[0])
            end_ym = _parse_ym(parts[1])
            if start_ym is None or end_ym is None:
                return False
            # All months of the period must lie in the window.
            ym = start_ym
            while ym <= end_ym:
                if ym not in self.months:
                    return False
                ym = month_add(*ym, 1)
            return True
        ym = _parse_ym(period_key)
        return ym in self.months if ym else False


def _parse_ym(key: str) -> tuple[int, int] | None:
    parts = key.split("-")
    if len(parts) == 2:
        try:
            return (int(parts[0]), int(parts[1]))
        except ValueError:
            pass
    return None


def resolve_windows(
    windows_spec,           # WindowsSpec from xv_config
    as_of: str,
    fy_start: int = 4,
    *,
    coarsest_grain: str = "month",   # 'month' or 'quarter', from actual returns
) -> list[Window]:
    """Resolve a field's windows against the case's as_of date.

    coarsest_grain: for year_to_date with snap=coarsest_grain, determined
    by the caller from the actual tax_period values in uploaded returns.
    """
    as_of_date = date.fromisoformat(as_of)
    result: list[Window] = []

    if windows_spec.completed_years:
        cy = windows_spec.completed_years
        # Last `count` completed financial years, each its own window.
        # "Completed" = last day of the year < as_of.
        current_fy_end_year = fy_of(as_of_date.year, as_of_date.month, fy_start)
        # The year that just ended before as_of is the first completed year.
        for offset in range(cy.count):
            end_year = current_fy_end_year - 1 - offset
            label = fy_name(end_year, fy_start)
            months = fy_months(end_year, fy_start)
            result.append(Window(
                name=f"completed_years:{label}",
                fy_label=label,
                months=months,
                compare_method=cy.compare.method,
                compare_tolerance=cy.compare.tolerance,
            ))

    if windows_spec.year_to_date:
        ytd = windows_spec.year_to_date
        # From the first day of the financial year as_of falls in,
        # to 'last_full_month' = the month before as_of's month.
        fy_end_year = fy_of(as_of_date.year, as_of_date.month, fy_start)
        all_fy_months = fy_months(fy_end_year, fy_start)
        # Last full month: the month before as_of's month.
        last_full = month_add(as_of_date.year, as_of_date.month, -1)
        ytd_months = [m for m in all_fy_months if m <= last_full]
        if ytd_months:
            # snap: coarsest_grain — snap the window end back to the last full quarter
            # when any source turns out to be quarterly (determined from actual returns).
            if ytd.snap == "coarsest_grain" and coarsest_grain == "quarter":
                # Keep only months up to the end of the last complete quarter.
                # A quarter ends at month 3, 6, 9, or 12 relative to fy_start.
                quarter_ends = set()
                for month_offset in (2, 5, 8, 11):   # offsets from fy_start in a 12-month year
                    qm = month_add(fy_end_year - 1, fy_start, month_offset)
                    quarter_ends.add(qm)
                snap_to = max((m for m in ytd_months if m in quarter_ends), default=None)
                if snap_to:
                    ytd_months = [m for m in ytd_months if m <= snap_to]
                else:
                    ytd_months = []
            if ytd_months:
                result.append(Window(
                    name="year_to_date",
                    fy_label=None,
                    months=ytd_months,
                    compare_method=ytd.compare.method,
                    compare_tolerance=ytd.compare.tolerance,
                ))

    return result


def detect_coarsest_grain(docs, fy_start: int = 4) -> str:
    """Return 'quarter' if any GSTR-3B in the docs has a quarterly tax_period, else 'month'.

    Implements snap: coarsest_grain — the actual grain of uploaded returns
    determines where the YTD window snaps, not the configured grain.
    """
    from .util import period_months
    for doc in docs:
        if "gstr_3b" not in doc.types:
            continue
        tp = doc.get("tax_period")
        fy_v = doc.get("financial_year")
        if tp:
            months = period_months(tp.value, fy_v.value if fy_v else None)
            if len(months) == 3:   # a quarter
                return "quarter"
    return "month"
