"""Tests for engine/xv_window.py — the Window helper.

Tests Window.contains(), resolve_windows(), and detect_coarsest_grain().
Combiner and YearWindow/YtdWindow resolution are tested in test_xv_combine.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from engine.xv_window import Window, detect_coarsest_grain, resolve_windows
try:
    from engine.xv_config import CompletedYearsWindowSpec, YearToDateWindowSpec
except ImportError:
    from engine.xv_config import CompletedYearsWindow as CompletedYearsWindowSpec
    from engine.xv_config import YearToDateWindow as YearToDateWindowSpec
from engine.xv_config import CompareSpec, WindowsSpec
from engine.facts import fy_months


# ---------------------------------------------------------------------------
# Minimal stub Doc for detect_coarsest_grain tests
# ---------------------------------------------------------------------------

@dataclass
class _Value:
    field_id: str
    value: object
    evidence: dict | None = None
    manual: bool = False

    @property
    def _as_value(self):
        return self


@dataclass
class _Doc:
    types: list[str]
    _fields: dict

    def get(self, *names: str):
        for name in names:
            v = self._fields.get(name)
            if v is not None and v.value not in (None, ""):
                return v
        return None


def _doc(type_id: str, fields: dict) -> _Doc:
    return _Doc(
        types=[type_id],
        _fields={k: _Value(field_id=k, value=v) for k, v in fields.items()},
    )


# ---------------------------------------------------------------------------
# Window: contains
# ---------------------------------------------------------------------------

class TestWindowContains:
    def _window(self, end_year: int) -> Window:
        months = fy_months(end_year, 4)
        return Window(
            name=f"fy_{end_year}",
            fy_label=f"FY {end_year - 1}-{end_year - 2000:02d}",
            months=months,
            compare_method="amount",
            compare_tolerance="turnover_variance",
        )

    def test_monthly_key_in_window(self):
        w = self._window(2026)  # Apr 2025 – Mar 2026
        assert w.contains("2025-04") is True
        assert w.contains("2026-03") is True

    def test_monthly_key_outside_window(self):
        w = self._window(2026)
        assert w.contains("2026-04") is False
        assert w.contains("2025-03") is False

    def test_none_period_key_always_in(self):
        w = self._window(2026)
        assert w.contains(None) is True

    def test_quarterly_key_fully_in_window(self):
        w = self._window(2026)
        # Apr-Jun 2025 (Q1) is fully inside FY 2025-26
        assert w.contains("2025-04_2025-06") is True

    def test_quarterly_key_straddles_boundary(self):
        w = self._window(2026)
        # Feb-Apr 2026: Apr 2026 is NOT in FY 2025-26
        assert w.contains("2026-02_2026-04") is False

    def test_window_start_end_properties(self):
        w = self._window(2026)
        assert w.start == (2025, 4)
        assert w.end == (2026, 3)

    def test_ytd_is_ytd(self):
        w = Window(name="year_to_date", fy_label=None, months=[(2026, 4), (2026, 5)],
                   compare_method="none", compare_tolerance=None)
        assert w.is_ytd is True

    def test_non_ytd_not_ytd(self):
        w = self._window(2026)
        assert w.is_ytd is False


# ---------------------------------------------------------------------------
# resolve_windows: completed_years
# ---------------------------------------------------------------------------

class TestResolveCompletedYears:
    def _spec(self, count: int = 1) -> WindowsSpec:
        return WindowsSpec(
            completed_years=CompletedYearsWindowSpec(
                count=count,
                compare=CompareSpec(method="amount", tolerance="turnover_variance"),
            )
        )

    def test_one_completed_year_nov_2026(self):
        windows = resolve_windows(self._spec(1), "2026-11-27")
        assert len(windows) == 1
        assert windows[0].fy_label == "FY 2025-26"

    def test_two_completed_years_nov_2026(self):
        windows = resolve_windows(self._spec(2), "2026-11-27")
        labels = [w.fy_label for w in windows]
        assert "FY 2025-26" in labels
        assert "FY 2024-25" in labels

    def test_completed_year_has_twelve_months(self):
        windows = resolve_windows(self._spec(1), "2026-11-27")
        assert len(windows[0].months) == 12

    def test_completed_year_has_correct_months(self):
        windows = resolve_windows(self._spec(1), "2026-11-27")
        w = windows[0]  # FY 2025-26
        assert (2025, 4) in w.months
        assert (2026, 3) in w.months
        assert (2026, 4) not in w.months

    def test_as_of_in_april_gives_prior_fy(self):
        windows = resolve_windows(self._spec(1), "2026-04-10")
        assert windows[0].fy_label == "FY 2025-26"

    def test_compare_spec_on_window(self):
        windows = resolve_windows(self._spec(1), "2026-11-27")
        assert windows[0].compare_method == "amount"
        assert windows[0].compare_tolerance == "turnover_variance"


# ---------------------------------------------------------------------------
# resolve_windows: year_to_date
# ---------------------------------------------------------------------------

class TestResolveYearToDate:
    def _spec(self, snap=None) -> WindowsSpec:
        return WindowsSpec(
            year_to_date=YearToDateWindowSpec(
                snap=snap,
                compare=CompareSpec(method="none"),
            )
        )

    def test_ytd_nov_2026_monthly(self):
        windows = resolve_windows(self._spec(), "2026-11-27", coarsest_grain="month")
        assert len(windows) == 1
        w = windows[0]
        assert w.is_ytd
        # FY 2026-27 starts Apr 2026; last full month before Nov = Oct 2026
        assert (2026, 4) in w.months
        assert (2026, 10) in w.months
        assert (2026, 11) not in w.months

    def test_ytd_snap_coarsest_quarter(self):
        # With quarterly grain, snap back to last full quarter = Sep 2026
        windows = resolve_windows(self._spec(snap="coarsest_grain"), "2026-11-27",
                                  coarsest_grain="quarter")
        assert len(windows) == 1
        w = windows[0]
        assert (2026, 9) in w.months
        assert (2026, 10) not in w.months

    def test_ytd_april_start_of_fy_is_empty(self):
        # as_of Apr 5: last full month is Mar, which is not in FY 2026-27
        windows = resolve_windows(self._spec(), "2026-04-05", coarsest_grain="month")
        assert len(windows) == 0

    def test_ytd_months_in_ascending_order(self):
        windows = resolve_windows(self._spec(), "2026-11-27", coarsest_grain="month")
        m = windows[0].months
        assert m == sorted(m)


# ---------------------------------------------------------------------------
# detect_coarsest_grain
# ---------------------------------------------------------------------------

class TestDetectCoarsestGrain:
    def test_monthly_filer_returns_month(self):
        docs = [_doc("gstr_3b", {"tax_period": "September", "financial_year": "2026-27"})]
        assert detect_coarsest_grain(docs) == "month"

    def test_quarterly_filer_returns_quarter(self):
        docs = [_doc("gstr_3b", {"tax_period": "Jul-Sep", "financial_year": "2026-27"})]
        assert detect_coarsest_grain(docs) == "quarter"

    def test_non_gstr3b_docs_ignored(self):
        docs = [_doc("audited_financial_statements", {"company_name": "Acme Ltd"})]
        assert detect_coarsest_grain(docs) == "month"

    def test_mixed_one_quarterly_gives_quarter(self):
        docs = [
            _doc("gstr_3b", {"tax_period": "September", "financial_year": "2026-27"}),
            _doc("gstr_3b", {"tax_period": "Jul-Sep", "financial_year": "2026-27"}),
        ]
        assert detect_coarsest_grain(docs) == "quarter"

    def test_no_docs_returns_month(self):
        assert detect_coarsest_grain([]) == "month"

    def test_q1_quarter_returns_quarter(self):
        docs = [_doc("gstr_3b", {"tax_period": "Apr-Jun", "financial_year": "2026-27"})]
        assert detect_coarsest_grain(docs) == "quarter"
