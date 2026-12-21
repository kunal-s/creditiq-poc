"""Phase 4 tests: xv_compare — comparison method logic."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest


def _combined(source_index=0, doc_type="src", value=100.0, pending=False, manual=False, grain="year"):
    from engine.xv_combine import CombinedValue
    return CombinedValue(
        source_index=source_index, doc_type=doc_type, period_key="2024-03-31",
        value=value, pending=pending, manual=manual, grain=grain,
    )


def _spec(method="exact", tolerance=None):
    from engine.xv_config import CompareSpec
    return CompareSpec(method=method, tolerance=tolerance)


def _tolerance(percent=None, ratio=None, days=None, amount=None, pass_when=None):
    from engine.configstore.schema import Tolerance
    return Tolerance(
        key="t", label="t", value=percent or ratio or days or 0, unit="%",
        percent=percent, ratio=ratio, days=days, amount=amount, pass_when=pass_when,
        source="provisional",
    )


# ---------------------------------------------------------------------------
# method: none
# ---------------------------------------------------------------------------

class TestMethodNone:
    def test_always_skip(self):
        from engine.xv_compare import compare_window
        result = compare_window([_combined(0, value="x"), _combined(1, value="y")],
                                _spec("none"), {})
        assert result.outcome == "skip"

    def test_sides_populated(self):
        from engine.xv_compare import compare_window
        result = compare_window([_combined(0, value="x"), _combined(1, value="y")],
                                _spec("none"), {})
        assert len(result.sides) == 2


# ---------------------------------------------------------------------------
# method: exact
# ---------------------------------------------------------------------------

class TestMethodExact:
    def test_identical_values_pass(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value="AABCU9603R"), _combined(1, value="AABCU9603R")]
        result = compare_window(vals, _spec("exact"), {})
        assert result.outcome == "pass"

    def test_case_insensitive(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value="aabcu9603r"), _combined(1, value="AABCU9603R")]
        result = compare_window(vals, _spec("exact"), {})
        assert result.outcome == "pass"

    def test_different_values_fail(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value="AABCU9603R"), _combined(1, value="ZZZCC1234P")]
        result = compare_window(vals, _spec("exact"), {})
        assert result.outcome == "fail"
        # At least one side is flagged
        assert any(s.differs for s in result.sides)

    def test_empty_values_pass(self):
        from engine.xv_compare import compare_window
        result = compare_window([], _spec("exact"), {})
        assert result.outcome == "missing"

    def test_pending_gives_incomplete(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value="AABCU9603R"), _combined(1, value="AABCU9603R", pending=True)]
        result = compare_window(vals, _spec("exact"), {})
        assert result.outcome == "incomplete"


# ---------------------------------------------------------------------------
# method: name
# ---------------------------------------------------------------------------

class TestMethodName:
    def test_similar_names_pass(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value="Acme Technologies Private Limited"),
                _combined(1, value="ACME TECHNOLOGIES PVT LTD")]
        tols = {"name_match": _tolerance(ratio=0.70)}
        result = compare_window(vals, _spec("name", "name_match"), tols)
        assert result.outcome == "pass"

    def test_different_names_fail(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value="Acme Technologies"),
                _combined(1, value="Zenith Enterprises")]
        tols = {"name_match": _tolerance(ratio=0.90)}
        result = compare_window(vals, _spec("name", "name_match"), tols)
        assert result.outcome == "fail"

    def test_a_single_value_is_not_a_pass(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value="Acme Technologies")]
        tols = {"name_match": _tolerance(ratio=0.90)}
        result = compare_window(vals, _spec("name", "name_match"), tols)
        assert result.outcome == "missing"
        assert [s.value for s in result.sides] == ["Acme Technologies"]


# ---------------------------------------------------------------------------
# method: name_parts
# ---------------------------------------------------------------------------

class TestMethodNameParts:
    def test_same_first_last_pass(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value="Rahul Kumar Singh"),  # middle name present
                _combined(1, value="Rahul Singh")]
        tols = {"name_match": _tolerance(ratio=0.90)}
        result = compare_window(vals, _spec("name_parts", "name_match"), tols)
        assert result.outcome == "pass"

    def test_different_first_last_fail(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value="Rahul Singh"),
                _combined(1, value="Priya Verma")]
        tols = {"name_match": _tolerance(ratio=0.85)}
        result = compare_window(vals, _spec("name_parts", "name_match"), tols)
        assert result.outcome == "fail"


# ---------------------------------------------------------------------------
# method: amount
# ---------------------------------------------------------------------------

class TestMethodAmount:
    def test_within_percent_passes(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value=1000000.0), _combined(1, value=1005000.0)]
        tols = {"tv": _tolerance(percent=1.0)}
        result = compare_window(vals, _spec("amount", "tv"), tols)
        assert result.outcome == "pass"

    def test_outside_percent_fails(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value=1000000.0), _combined(1, value=1020000.0)]
        tols = {"tv": _tolerance(percent=1.0)}
        result = compare_window(vals, _spec("amount", "tv"), tols)
        assert result.outcome == "fail"
        assert result.gap_pct == pytest.approx(2.0, abs=0.1)

    def test_percent_only_no_amount(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value=5000000.0), _combined(1, value=5010000.0)]
        tols = {"tv": _tolerance(percent=1.0)}  # 0.2% gap — passes
        result = compare_window(vals, _spec("amount", "tv"), tols)
        assert result.outcome == "pass"

    def test_non_numeric_excluded(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value="not a number"), _combined(1, value=1000.0)]
        tols = {"tv": _tolerance(percent=1.0)}
        result = compare_window(vals, _spec("amount", "tv"), tols)
        # Only one numeric value → trivially passes (gap=0)
        assert result.outcome == "pass"

    def test_sides_populated_on_fail(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value=1000000.0), _combined(1, value=1200000.0)]
        tols = {"tv": _tolerance(percent=1.0)}
        result = compare_window(vals, _spec("amount", "tv"), tols)
        assert result.outcome == "fail"
        assert len(result.sides) == 2

    def test_gap_values_reported(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value=10000000.0), _combined(1, value=10200000.0)]
        tols = {"tv": _tolerance(percent=1.0)}
        result = compare_window(vals, _spec("amount", "tv"), tols)
        assert result.gap_pct == pytest.approx(2.0, abs=0.05)
        assert result.gap_abs == pytest.approx(200000.0, abs=1.0)

    def test_zero_values_no_pct_gap(self):
        from engine.xv_compare import compare_window
        vals = [_combined(0, value=0.0), _combined(1, value=0.0)]
        tols = {"tv": _tolerance(percent=1.0)}
        result = compare_window(vals, _spec("amount", "tv"), tols)
        assert result.outcome == "pass"
        assert result.gap_pct == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# _amount_compare: pass_when logic
# ---------------------------------------------------------------------------

class TestPassWhen:
    def test_either_passes_within_percent(self):
        from engine.xv_compare import _amount_compare
        tol = _tolerance(percent=1.0, amount=10000000, pass_when="either")
        # 0.5% gap, big absolute — passes on percent
        result = _amount_compare([10000000.0, 10050000.0], tol)
        assert result.outcome == "pass"

    def test_either_passes_within_amount_even_if_percent_fails(self):
        """Small absolute values: 5% gap but only 50 rupees — passes on amount floor."""
        from engine.xv_compare import _amount_compare
        tol = _tolerance(percent=1.0, amount=100, pass_when="either")
        # 5% gap but only 5 rupees → within amount
        result = _amount_compare([100.0, 105.0], tol)
        assert result.outcome == "pass"


def test_nil_holds_each_value_on_its_own_against_nil():
    from engine.xv_compare import adverse

    patterns = [r"\bSMA\b", r"(?<!no )suit\s+filed"]
    assert [adverse(v, patterns) for v in ["0", "Nil", "", None, "Standard", "No suit filed"]] == [False] * 6
    assert [adverse(v, patterns) for v in ["1,20,000", "SMA-2", "Suit filed"]] == [True] * 3


def test_adverse_patterns_belong_to_a_nil_comparison_and_must_compile():
    from engine.xv_config import CompareSpec

    assert CompareSpec(method="nil", adverse=[r"\bSMA\b"]).adverse == [r"\bSMA\b"]
    with pytest.raises(ValueError, match="nil comparison"):
        CompareSpec(method="exact", adverse=["SMA"])
    with pytest.raises(ValueError, match="does not compile"):
        CompareSpec(method="nil", adverse=["(SMA"])
