"""XV Phase 4: Comparator — determines pass/fail for one window of values.

One CompareResult per window (one year, one YTD slice).  The Evaluator
(xv_evaluate.py) calls this for every window of every scalar field, and
the Set evaluator (xv_sets.py) calls it for every member attribute.

Methods (docs/cross-verification-schema.md §2.5):
  exact      → all string values must be identical (case-insensitive)
  name       → similarity >= tolerance.ratio for every pair
  name_parts → first+last split, re-assembled, then similarity check
  amount     → with a base source (compare.base): each other source within its
               own tolerance (source.tolerance, else the compare's) of the base,
               as a share of the base; without one, all numeric values within
               the tolerance of the largest. If tolerance.amount is set and
               pass_when='either', passing within amount OR percent is sufficient
  none       → always pass (the window is shown but not checked)

Documents of one source that state different values for a period (xv_combine
Conflict) make the window incomplete: a person decides which counts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .configstore.schema import Tolerance
    from .xv_combine import CombinedValue, Conflict
    from .xv_config import CompareSpec, SourceSpec

from .xv_config import Limit


# ---------------------------------------------------------------------------
# Output type
# ---------------------------------------------------------------------------

@dataclass
class SideResult:
    source_index: int
    doc_type: str
    value: object
    differs: bool = False
    manual: bool = False
    pending: bool = False
    evidence: list = field(default_factory=list)
    label: str | None = None


@dataclass
class Leg:
    """One source measured against the base source."""
    base_index: int
    other_index: int
    gap_abs: float
    gap_pct: float
    """As a share of the base."""
    limit: Limit | None
    """The limit the leg is held to: the source's own, else the comparison's."""
    breached: bool


@dataclass
class CompareResult:
    outcome: str
    """'pass', 'fail', 'incomplete' (pending value), 'missing' (no values), 'skip' (method=none)."""
    sides: list[SideResult] = field(default_factory=list)
    gap_pct: float | None = None
    """Largest percentage gap between any two values (amount method)."""
    gap_abs: float | None = None
    """Largest absolute gap in rupees (amount method)."""
    tolerance_pct: float | None = None
    tolerance_amount: float | None = None
    pass_when: str | None = None
    note: str = ""
    legs: list[Leg] = field(default_factory=list)
    """With a base source: each other source's gap against it."""
    conflicts: list["Conflict"] = field(default_factory=list)
    """Documents of one source stating different values for the period: why the window is incomplete."""


# ---------------------------------------------------------------------------
# Name helpers (mirrors facts.py similarity)
# ---------------------------------------------------------------------------

def _name_similarity(a: str, b: str) -> float:
    from .names import similarity
    return similarity(a, b)


def _split_name_parts(name: str) -> str:
    """Canonical re-join of first and last (strips middle names and honorifics)."""
    from .names import normalise_name
    parts = normalise_name(name).split()
    if len(parts) <= 2:
        return " ".join(parts).upper()
    # first + last
    return f"{parts[0]} {parts[-1]}".upper()


# ---------------------------------------------------------------------------
# Amount comparison
# ---------------------------------------------------------------------------

def limit_of(spec: "CompareSpec | SourceSpec", tolerances: "dict[str, Tolerance]") -> Limit | None:
    """The limit a comparison or a source is held to: its own, else the shared limit it names, read as
    a Limit (percentage, rupees, either or both; a similarity for names). None when it has neither."""
    if isinstance(spec.limit, Limit):
        return spec.limit
    t = tolerances.get(spec.tolerance) if isinstance(spec.tolerance, str) else None
    if t is None:
        return None
    percent = t.percent if t.percent is not None else (t.value if t.unit == "%" else None)
    amount = t.amount if t.amount is not None else (t.value if t.unit == "inr" else None)
    ratio = t.ratio if t.ratio is not None else (t.value if t.unit == "ratio" else None)
    similarity = ratio if ratio is not None and 0 < ratio <= 1 else None
    if percent is None and amount is None and similarity is None:
        return None
    return Limit.model_construct(percent=percent, amount=amount, pass_when=t.pass_when or "either",
                                 similarity=similarity)


def _within(gap_abs: float, gap_pct: float, tol: Limit) -> bool:
    """A gap within a tolerance: its percentage, its amount, or both (pass_when)."""
    pct_ok = tol.percent is None or gap_pct <= tol.percent
    abs_ok = tol.amount is None or gap_abs <= tol.amount
    if tol.percent is not None and tol.amount is not None:
        return (pct_ok or abs_ok) if tol.pass_when == "either" else (pct_ok and abs_ok)
    return pct_ok and abs_ok


def _amount_compare(
    values: list[float],
    tol: Limit,
) -> CompareResult:
    if not values:
        return CompareResult(outcome="missing")
    max_val = max(abs(v) for v in values)
    abs_gap = abs(max(values) - min(values))
    pct_gap = (abs_gap / max_val * 100.0) if max_val else 0.0
    return CompareResult(
        outcome="pass" if _within(abs_gap, pct_gap, tol) else "fail",
        gap_pct=round(pct_gap, 2),
        gap_abs=round(abs_gap, 2),
        tolerance_pct=tol.percent,
        tolerance_amount=tol.amount,
        pass_when=tol.pass_when,
    )


def _apart(a: float, b: float, tol: Limit) -> bool:
    """Two amounts further apart than a tolerance allows, as a share of the larger."""
    gap = abs(a - b)
    base = max(abs(a), abs(b))
    return not _within(gap, (gap / base * 100.0) if base else 0.0, tol)


def _is_base(v: "CombinedValue", base: str) -> bool:
    return base in {v.label, v.doc_type}


def _amount_against_base(
    values: list["CombinedValue"],
    floats: list[float | None],
    spec: "CompareSpec",
    tol: Limit | None,
    leg_limits: dict[int, Limit],
) -> CompareResult | None:
    """Each source measured against the base source, each leg with its own tolerance. None when the base
    states nothing for the window (the sources are then compared with each other)."""
    base_at = next((i for i, v in enumerate(values) if _is_base(v, spec.base or "") and floats[i] is not None), None)
    if base_at is None:
        return None
    b = floats[base_at]
    assert b is not None
    legs: list[Leg] = []
    for i, v in enumerate(values):
        a = floats[i]
        if i == base_at or a is None or _is_base(v, spec.base or ""):
            continue
        held = leg_limits.get(v.source_index) or tol
        gap = abs(a - b)
        pct = (gap / abs(b) * 100.0) if b else (0.0 if not gap else 100.0)
        legs.append(Leg(base_index=base_at, other_index=i, gap_abs=round(gap, 2), gap_pct=round(pct, 2),
                        limit=held, breached=held is not None and not _within(gap, pct, held)))
    if not legs:
        return None
    breached = [leg for leg in legs if leg.breached]
    worst = max(breached or legs, key=lambda leg: leg.gap_pct)
    result = CompareResult(
        outcome="fail" if breached else "pass", gap_pct=worst.gap_pct, gap_abs=worst.gap_abs,
        tolerance_pct=tol.percent if tol else None, tolerance_amount=tol.amount if tol else None,
        pass_when=tol.pass_when if tol else None, legs=legs)
    off = {leg.other_index for leg in breached}
    for i, v in enumerate(values):
        result.sides.append(SideResult(
            source_index=v.source_index, doc_type=v.doc_type, value=v.value, differs=i in off,
            manual=v.manual, pending=v.pending, evidence=v.evidence, label=v.label))
    return result


# ---------------------------------------------------------------------------
# Main compare function
# ---------------------------------------------------------------------------

def _side(v: "CombinedValue", differs: bool = False) -> SideResult:
    return SideResult(source_index=v.source_index, doc_type=v.doc_type, value=v.value, differs=differs,
                      manual=v.manual, pending=v.pending, evidence=v.evidence, label=v.label)


def adverse(value: object, patterns: list[str]) -> bool:
    """Whether a value a nil comparison holds is not nil: an amount above zero, or a text one of the
    patterns finds. An empty value, "Nil", "-" or zero is nil."""
    text = str(value if value is not None else "").strip()
    try:
        return float(text.replace(",", "")) > 0
    except ValueError:
        return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def _nil(values: list["CombinedValue"], spec: "CompareSpec") -> CompareResult:
    """Each source on its own, against nil (an overdue amount, an asset classification): no gap between
    sources, so one source is enough."""
    if not values:
        return CompareResult(outcome="missing")
    if any(v.pending for v in values):
        return CompareResult(outcome="incomplete", sides=[_side(v) for v in values])
    off = [adverse(v.value, spec.adverse) for v in values]
    return CompareResult(outcome="fail" if any(off) else "pass", note="adverse" if any(off) else "nil",
                         sides=[_side(v, d) for v, d in zip(values, off)])


def compare_window(
    values: list["CombinedValue"],
    spec: "CompareSpec",
    tolerances: "dict[str, Tolerance]",
    leg_limits: dict[int, Limit] | None = None,
) -> CompareResult:
    """Compare a list of CombinedValues for one window.

    leg_limits: source index → its own limit, for its leg against the base source.
    Returns a CompareResult with outcome and sides populated.
    """
    if spec.method == "none":
        return CompareResult(
            outcome="skip",
            sides=[SideResult(
                source_index=v.source_index, doc_type=v.doc_type,
                value=v.value, manual=v.manual, pending=v.pending,
                evidence=v.evidence, label=v.label,
            ) for v in values],
        )

    if spec.method == "nil":
        return _nil(values, spec)

    if len(values) < 2:
        # One value is compared with nothing: not a pass.
        return CompareResult(outcome="missing", sides=[SideResult(
            source_index=v.source_index, doc_type=v.doc_type, value=v.value, manual=v.manual,
            pending=v.pending, evidence=v.evidence, label=v.label) for v in values])

    tol = limit_of(spec, tolerances)

    # A value awaiting review, or documents of one source disagreeing for the period: a person decides.
    conflicts = [c for v in values for c in v.conflicts]
    if conflicts or any(v.pending for v in values):
        return CompareResult(outcome="incomplete", sides=[_side(v) for v in values], conflicts=conflicts)

    if spec.method == "exact":
        str_values = [str(v.value or "").strip().upper() for v in values]
        # Exclude empty strings from comparison
        non_empty = [s for s in str_values if s]
        passes = len(set(non_empty)) <= 1
        sides = []
        if not passes:
            # Mark differing sides
            majority = max(set(non_empty), key=non_empty.count) if non_empty else ""
            for i, v in enumerate(values):
                sv = str(v.value or "").strip().upper()
                sides.append(SideResult(
                    source_index=v.source_index, doc_type=v.doc_type,
                    value=v.value, differs=(sv != majority and sv != ""),
                    manual=v.manual, pending=v.pending, evidence=v.evidence, label=v.label,
                ))
        else:
            sides = [SideResult(
                source_index=v.source_index, doc_type=v.doc_type,
                value=v.value, manual=v.manual, pending=v.pending,
                evidence=v.evidence, label=v.label,
            ) for v in values]
        return CompareResult(outcome="pass" if passes else "fail", sides=sides)

    if spec.method in ("name", "name_parts"):
        ratio = tol.similarity if tol is not None and tol.similarity is not None else 0.85
        str_vals = [
            _split_name_parts(str(v.value or "")) if spec.method == "name_parts"
            else str(v.value or "").strip()
            for v in values
        ]
        non_empty = [s for s in str_vals if s]
        passes = True
        if len(non_empty) > 1:
            for i in range(len(non_empty)):
                for j in range(i + 1, len(non_empty)):
                    if _name_similarity(non_empty[i], non_empty[j]) < ratio:
                        passes = False
                        break
                if not passes:
                    break
        sides = []
        for i, v in enumerate(values):
            sv = str_vals[i]
            differs = not passes and sv != ""
            sides.append(SideResult(
                source_index=v.source_index, doc_type=v.doc_type,
                value=v.value, differs=differs,
                manual=v.manual, pending=v.pending, evidence=v.evidence, label=v.label,
            ))
        return CompareResult(outcome="pass" if passes else "fail", sides=sides)

    if spec.method == "amount":
        by_value: list[float | None] = []
        for v in values:
            try:
                by_value.append(float(v.value))  # type: ignore[arg-type]
            except (TypeError, ValueError):
                by_value.append(None)
        floats = [f for f in by_value if f is not None]
        if not floats or tol is None:
            return CompareResult(outcome="missing", sides=[_side(v) for v in values])
        if spec.base:
            against = _amount_against_base(values, by_value, spec, tol, leg_limits or {})
            if against is not None:
                return against
        result = _amount_compare(floats, tol)
        # A source differs when it is further from the middle value than the tolerance allows: with two
        # sources both do, with more the one out of line.
        middle = sorted(floats)[len(floats) // 2] if len(floats) % 2 else sum(sorted(floats)[len(floats) // 2 - 1:
                                                                                              len(floats) // 2 + 1]) / 2
        for v, f in zip(values, by_value):
            differs = result.outcome == "fail" and f is not None and (
                _apart(f, middle, tol) if len(floats) > 2 else True)
            result.sides.append(_side(v, differs))
        return result

    # Fallback
    return CompareResult(outcome="pass")
