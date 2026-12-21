"""Phase 3 tests: xv_combine — Combiner and Window resolver."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pytest


def _cv(source_index=0, doc_type="src", period_key=None, value=100.0,
        grain="document", combine="each", role="judged", optional=False, doc_id=None,
        documents_differ="review"):
    from engine.xv_collect import CollectedValue
    return CollectedValue(
        source_index=source_index, doc_type=doc_type, doc_id=doc_id or f"doc_{source_index}",
        period_key=period_key, value=value, grain=grain, combine=combine,
        role=role, optional=optional, documents_differ=documents_differ,
    )


# ---------------------------------------------------------------------------
# combine_source: each
# ---------------------------------------------------------------------------

class TestCombineEach:
    def test_no_aggregation(self):
        from engine.xv_combine import combine_source
        vals = [_cv(0, "a", "2024-03-31", 100.0), _cv(0, "b", "2024-03-31", 200.0)]
        result = combine_source(vals, "each")
        assert len(result) == 2
        assert result[0].value == 100.0
        assert result[1].value == 200.0

    def test_different_periods_preserved(self):
        from engine.xv_combine import combine_source
        vals = [_cv(0, "a", "2024-03-31", 100.0), _cv(0, "a", "2023-03-31", 90.0)]
        result = combine_source(vals, "each")
        assert {r.period_key for r in result} == {"2024-03-31", "2023-03-31"}


# ---------------------------------------------------------------------------
# combine_source: as_is
# ---------------------------------------------------------------------------

class TestCombineAsIs:
    def test_documents_that_agree_are_one_value(self):
        from engine.xv_combine import combine_source
        vals = [_cv(0, "a", "2024-03-31", 100.0, doc_id="d1"), _cv(0, "a", "2024-03-31", 100.0, doc_id="d2")]
        (result,) = combine_source(vals, "as_is")
        assert result.value == 100.0
        assert result.doc_count == 2
        assert result.conflicts == []

    def test_documents_that_differ_are_kept_for_review(self):
        # A restated set of statements for the same year: the first is shown, both are carried.
        from engine.xv_combine import combine_source
        vals = [_cv(0, "a", "2024-03-31", 100.0, doc_id="d1"), _cv(0, "a", "2024-03-31", 200.0, doc_id="d2")]
        (result,) = combine_source(vals, "as_is")
        assert result.value == 100.0
        assert result.doc_count == 2
        (conflict,) = result.conflicts
        assert [(d, v) for d, v, _ in conflict.values] == [("d1", 100.0), ("d2", 200.0)]

    @pytest.mark.parametrize("rule, value", [("first", 100.0), ("latest", 200.0)])
    def test_documents_differ_can_name_the_one_used(self, rule, value):
        from engine.xv_combine import combine_source
        vals = [_cv(0, "a", "2024-03-31", 100.0, doc_id="d1", documents_differ=rule),
                _cv(0, "a", "2024-03-31", 200.0, doc_id="d2", documents_differ=rule)]
        (result,) = combine_source(vals, "as_is")
        assert result.value == value
        assert result.conflicts == []

    def test_different_periods_give_separate_values(self):
        from engine.xv_combine import combine_source
        vals = [_cv(0, "a", "2024-03-31", 100.0), _cv(0, "a", "2023-03-31", 90.0)]
        result = combine_source(vals, "as_is")
        assert len(result) == 2


# ---------------------------------------------------------------------------
# combine_source: sum
# ---------------------------------------------------------------------------

class TestCombineSum:
    def test_sums_same_period(self):
        from engine.xv_combine import combine_source
        vals = [
            _cv(0, "a", "2024-01", 100.0, grain="return_period", combine="sum"),
            _cv(0, "b", "2024-01", 200.0, grain="return_period", combine="sum"),
            _cv(0, "c", "2024-01", 150.0, grain="return_period", combine="sum"),
        ]
        result = combine_source(vals, "sum")
        assert len(result) == 1
        assert result[0].value == pytest.approx(450.0)

    def test_a_second_return_for_a_period_is_not_added(self):
        # A return filed twice for one month: the same figure once, not twice.
        from engine.xv_combine import combine_source
        vals = [_cv(0, "g", "2024-01", 100.0, grain="return_period", doc_id="r1"),
                _cv(0, "g", "2024-01", 100.0, grain="return_period", doc_id="r2")]
        (result,) = combine_source(vals, "sum")
        assert result.value == pytest.approx(100.0)
        assert result.conflicts == []

    def test_returns_for_a_period_that_differ_wait_for_review(self):
        from engine.xv_combine import combine_source
        vals = [_cv(0, "g", "2024-01", 100.0, grain="return_period", doc_id="r1"),
                _cv(0, "g", "2024-01", 130.0, grain="return_period", doc_id="r2")]
        (result,) = combine_source(vals, "sum")
        assert result.value == pytest.approx(100.0)
        assert len(result.conflicts) == 1

    def test_separate_periods_separate_sums(self):
        from engine.xv_combine import combine_source
        vals = [
            _cv(0, "a", "2024-01", 100.0),
            _cv(0, "a", "2024-02", 200.0),
        ]
        result = combine_source(vals, "sum")
        assert len(result) == 2
        values = {r.period_key: r.value for r in result}
        assert values["2024-01"] == pytest.approx(100.0)
        assert values["2024-02"] == pytest.approx(200.0)


# ---------------------------------------------------------------------------
# combine_source: latest
# ---------------------------------------------------------------------------

class TestCombineLatest:
    def test_last_doc_wins(self):
        from engine.xv_combine import combine_source
        vals = [
            _cv(0, "a", "2024-03-31", 100.0, doc_id="d1"),
            _cv(0, "b", "2024-03-31", 999.0, doc_id="d2"),
        ]
        result = combine_source(vals, "latest")
        assert len(result) == 1
        assert result[0].value == pytest.approx(999.0)
        assert result[0].doc_type == "b"


# ---------------------------------------------------------------------------
# combine_all
# ---------------------------------------------------------------------------

class TestCombineAll:
    def test_respects_per_source_combine(self):
        from engine.xv_combine import combine_all
        vals = [
            _cv(source_index=0, doc_type="a", period_key="2024-01", value=100.0),
            _cv(source_index=0, doc_type="b", period_key="2024-01", value=200.0),  # same period as source 0
            _cv(source_index=1, doc_type="c", period_key="2024-01", value=50.0),
            _cv(source_index=1, doc_type="d", period_key="2024-01", value=70.0),
        ]
        result = combine_all(vals, sources_combine=["sum", "as_is"])
        values_by_src = {}
        for r in result:
            values_by_src[r.source_index] = r.value
        assert values_by_src[0] == pytest.approx(300.0)   # sum
        assert values_by_src[1] == pytest.approx(50.0)    # as_is (first)


# ---------------------------------------------------------------------------
# resolve_completed_years
# ---------------------------------------------------------------------------

class TestResolvedCompletedYears:
    def _make_combined(self, source_index, period_key, value=100.0):
        from engine.xv_combine import CombinedValue
        return CombinedValue(
            source_index=source_index, doc_type="src", period_key=period_key,
            value=value, grain="year",
        )

    def test_selects_n_most_recent(self):
        from engine.xv_config import CompletedYearsWindow, CompareSpec
        from engine.xv_combine import resolve_completed_years, CombinedValue
        window_spec = CompletedYearsWindow(count=2, compare=CompareSpec(method="exact"))
        vals = [
            self._make_combined(0, "2024-03-31"),
            self._make_combined(0, "2023-03-31"),
            self._make_combined(0, "2022-03-31"),
        ]
        result = resolve_completed_years(vals, window_spec, [0], set(), fy_start_month=4)
        assert len(result.windows) == 2
        periods = [w.period_key for w in result.windows]
        assert periods == ["2023-03-31", "2024-03-31"]  # oldest first

    def test_missing_source_recorded(self):
        from engine.xv_config import CompletedYearsWindow, CompareSpec
        from engine.xv_combine import resolve_completed_years
        window_spec = CompletedYearsWindow(count=2, compare=CompareSpec(method="exact"))
        # source 0 has both years, source 1 only has 2024
        vals = [
            self._make_combined(0, "2024-03-31"),
            self._make_combined(0, "2023-03-31"),
            self._make_combined(1, "2024-03-31"),
        ]
        result = resolve_completed_years(vals, window_spec, [0, 1], set(), fy_start_month=4)
        assert "2023-03-31" in result.missing_per_year
        assert 1 in result.missing_per_year["2023-03-31"]

    def test_optional_source_not_in_missing(self):
        from engine.xv_config import CompletedYearsWindow, CompareSpec
        from engine.xv_combine import resolve_completed_years
        window_spec = CompletedYearsWindow(count=1, compare=CompareSpec(method="exact"))
        vals = [self._make_combined(0, "2024-03-31")]
        result = resolve_completed_years(vals, window_spec, [0, 1], optional_sources={1}, fy_start_month=4)
        assert "2024-03-31" not in result.missing_per_year

    def test_non_year_grain_excluded(self):
        from engine.xv_config import CompletedYearsWindow, CompareSpec
        from engine.xv_combine import resolve_completed_years, CombinedValue
        window_spec = CompletedYearsWindow(count=1, compare=CompareSpec(method="exact"))
        vals = [
            CombinedValue(source_index=0, doc_type="src", period_key="2024-01",
                          value=100.0, grain="return_period"),
        ]
        result = resolve_completed_years(vals, window_spec, [0], set(), fy_start_month=4)
        # return_period values not included in year windows
        assert len(result.windows) == 0


# ---------------------------------------------------------------------------
# resolve_year_to_date
# ---------------------------------------------------------------------------

class TestResolveYearToDate:
    def _cv_rp(self, period_key, value=100.0):
        from engine.xv_combine import CombinedValue
        return CombinedValue(
            source_index=0, doc_type="gstr_3b", period_key=period_key,
            value=value, grain="return_period",
        )

    def test_builds_month_range(self):
        from engine.xv_config import YearToDateWindow, CompareSpec
        from engine.xv_combine import resolve_year_to_date
        spec = YearToDateWindow(to="last_full_month", snap=None, compare=CompareSpec(method="none"))
        # As of 2024-11-29 (November 2024); FY starts April (month 4)
        result = resolve_year_to_date([], spec, fy_start_month=4, as_of=date(2024, 11, 29))
        # Oct is last full month; Apr-Oct = 7 months
        assert result.periods == [
            "2024-04", "2024-05", "2024-06", "2024-07",
            "2024-08", "2024-09", "2024-10",
        ]
        assert result.end == "2024-10"

    def test_snap_coarsest_grain(self):
        from engine.xv_config import YearToDateWindow, CompareSpec
        from engine.xv_combine import resolve_year_to_date
        spec = YearToDateWindow(to="last_full_month", snap="coarsest_grain",
                                compare=CompareSpec(method="none"))
        # Latest GST return available is August; snap to that
        vals = [
            self._cv_rp("2024-04"), self._cv_rp("2024-05"),
            self._cv_rp("2024-06"), self._cv_rp("2024-07"), self._cv_rp("2024-08"),
        ]
        result = resolve_year_to_date(vals, spec, fy_start_month=4, as_of=date(2024, 11, 29))
        assert result.end == "2024-08"
        assert result.snapped is True
        assert result.periods == ["2024-04", "2024-05", "2024-06", "2024-07", "2024-08"]

    def test_snap_no_returns_no_trim(self):
        """With snap=coarsest_grain but no return-period values, end stays at last_full_month."""
        from engine.xv_config import YearToDateWindow, CompareSpec
        from engine.xv_combine import resolve_year_to_date
        spec = YearToDateWindow(to="last_full_month", snap="coarsest_grain",
                                compare=CompareSpec(method="none"))
        result = resolve_year_to_date([], spec, fy_start_month=4, as_of=date(2024, 11, 29))
        assert result.end == "2024-10"
        assert result.snapped is False

    def test_ytd_values_included(self):
        from engine.xv_config import YearToDateWindow, CompareSpec
        from engine.xv_combine import resolve_year_to_date
        spec = YearToDateWindow(to="last_full_month", snap=None,
                                compare=CompareSpec(method="none"))
        vals = [self._cv_rp("2024-04"), self._cv_rp("2024-05"), self._cv_rp("2024-06")]
        result = resolve_year_to_date(vals, spec, fy_start_month=4, as_of=date(2024, 11, 29))
        assert len(result.values) == 3


# ---------------------------------------------------------------------------
# One return per period; months summed into whole financial years
# ---------------------------------------------------------------------------

class TestReturnsAndWholeYears:
    def _gst(self, period, value, doc_id):
        from engine.xv_collect import CollectedValue
        return CollectedValue(source_index=1, doc_type="gstr_3b", doc_id=doc_id, period_key=period, value=value,
                              grain="return_period", combine="sum")

    def test_a_second_return_for_a_period_is_not_added(self):
        from engine.xv_combine import combine_source
        vals = [self._gst("2025-04", 100.0, "r1"), self._gst("2025-04", 20.0, "r1"),  # two rows of one return
                self._gst("2025-04", 120.0, "r2")]                                  # the same month again
        [one] = combine_source(vals, "sum")
        assert one.value == 120.0

    def _year(self, months, value=10.0):
        from engine.xv_combine import CombinedValue
        return [CombinedValue(source_index=1, doc_type="gstr_3b", period_key=m, value=value,
                              grain="return_period") for m in months]

    def _spec(self):
        from engine.xv_config import CompareSpec, CompletedYearsWindow
        return CompletedYearsWindow(count=2, compare=CompareSpec(method="amount", tolerance="t"))

    def test_twelve_months_make_a_financial_year(self):
        from engine.xv_combine import CombinedValue, resolve_completed_years
        months = [f"2025-{m:02d}" for m in range(4, 13)] + [f"2026-{m:02d}" for m in range(1, 4)]
        audited = CombinedValue(source_index=0, doc_type="audited_financial_statements",
                                period_key="2026-03-31", value=125.0, grain="year")
        result = resolve_completed_years([audited, *self._year(months)], self._spec(), [0, 1], set(),
                                         fy_start_month=4)
        [window] = result.windows
        assert window.period_key == "2026-03-31"
        assert sorted((v.doc_type, v.value) for v in window.values) == [
            ("audited_financial_statements", 125.0), ("gstr_3b", 120.0)]

    def test_quarterly_returns_make_a_financial_year(self):
        from engine.xv_combine import resolve_completed_years
        quarters = ["2025-04_2025-06", "2025-07_2025-09", "2025-10_2025-12", "2026-01_2026-03"]
        [window] = resolve_completed_years(self._year(quarters, 30.0), self._spec(), [1], set(),
                                           fy_start_month=4).windows
        assert [v.value for v in window.values] == [120.0]

    def test_a_part_year_is_not_a_year(self):
        from engine.xv_combine import resolve_completed_years
        months = [f"2025-{m:02d}" for m in range(4, 13)] + ["2026-01", "2026-02"]
        assert resolve_completed_years(self._year(months), self._spec(), [1], set(), fy_start_month=4).windows == []


class TestYearToDateWindow:
    def _value(self, source_index, period, value, grain="return_period"):
        from engine.xv_combine import CombinedValue
        return CombinedValue(source_index=source_index, doc_type="gstr_3b", period_key=period, value=value, grain=grain)

    def test_only_the_current_financial_years_months_are_in_the_window(self):
        from engine.xv_combine import resolve_year_to_date
        from engine.xv_config import CompareSpec, YearToDateWindow
        spec = YearToDateWindow(to="last_full_month", compare=CompareSpec(method="none"))
        values = [self._value(3, "2025-09", 10.0), self._value(3, "2026-03", 10.0),
                  self._value(3, "2026-04", 20.0), self._value(3, "2026-10", 20.0)]
        ytd = resolve_year_to_date(values, spec, fy_start_month=4, as_of=date(2026, 11, 30))
        assert ytd.periods[0] == "2026-04" and ytd.end == "2026-10"
        assert sorted(v.period_key for v in ytd.values) == ["2026-04", "2026-10"]
