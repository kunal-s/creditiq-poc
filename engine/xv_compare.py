"""XV Phase 4: Comparator — determines pass/fail for one window of values.

One CompareResult per window (one year, one YTD slice).  The Evaluator
(xv_evaluate.py) calls this for every window of every scalar field, and
the Set evaluator (xv_sets.py) calls it for every member attribute.

Methods (docs/cross-verification-schema.md §2.5):
  exact      → all string values must be identical (case-insensitive)
  name       → similarity >= tolerance.ratio for every pair
  name_parts → first+last split, re-assembled, then similarity check
  amount     → all numeric values within tolerance.percent of the largest;
               if tolerance.amount is set and pass_when='either', passing
               within amount OR percent is sufficient
  none       → always pass (the window is shown but not checked)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .configstore.schema import Tolerance
    from .xv_combine import CombinedValue
    from .xv_config import CompareSpec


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
    tolerance_amount: int | None = None
    pass_when: str | None = None
    note: str = ""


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

def _amount_compare(
    values: list[float],
    tol: "Tolerance",
) -> CompareResult:
    if not values:
        return CompareResult(outcome="missing")

    pct_tol = tol.percent
    abs_tol = tol.amount
    pass_when = tol.pass_when

    # If only percent is configured and no amount: simpler check
    # Largest absolute difference relative to the largest value
    max_val = max(abs(v) for v in values) if values else 0.0
    min_val = min(values)
    max_v = max(values)
    abs_gap = abs(max_v - min_val)
    pct_gap = (abs_gap / max_val * 100.0) if max_val else 0.0

    result_pct_ok = (pct_tol is None) or (pct_gap <= pct_tol)
    result_abs_ok = (abs_tol is None) or (abs_gap <= abs_tol)

    if pct_tol is not None and abs_tol is not None:
        # Both legs configured
        if pass_when == "either":
            passes = result_pct_ok or result_abs_ok
        else:
            passes = result_pct_ok and result_abs_ok
    elif pct_tol is not None:
        passes = result_pct_ok
    elif abs_tol is not None:
        passes = result_abs_ok
    else:
        passes = True  # no criteria configured

    return CompareResult(
        outcome="pass" if passes else "fail",
        gap_pct=round(pct_gap, 2),
        gap_abs=round(abs_gap, 2),
        tolerance_pct=pct_tol,
        tolerance_amount=abs_tol,
        pass_when=pass_when,
    )


# ---------------------------------------------------------------------------
# Main compare function
# ---------------------------------------------------------------------------

def compare_window(
    values: list["CombinedValue"],
    spec: "CompareSpec",
    tolerances: "dict[str, Tolerance]",
) -> CompareResult:
    """Compare a list of CombinedValues for one window.

    Returns a CompareResult with outcome and sides populated.
    """
    if spec.method == "none":
        return CompareResult(
            outcome="skip",
            sides=[SideResult(
                source_index=v.source_index, doc_type=v.doc_type,
                value=v.value, manual=v.manual, pending=v.pending,
                evidence=v.evidence,
            ) for v in values],
        )

    if len(values) < 2:
        # One value is compared with nothing: not a pass.
        return CompareResult(outcome="missing", sides=[SideResult(
            source_index=v.source_index, doc_type=v.doc_type, value=v.value, manual=v.manual,
            pending=v.pending, evidence=v.evidence) for v in values])

    tol = tolerances.get(spec.tolerance) if spec.tolerance else None

    # Check for pending values
    if any(v.pending for v in values):
        return CompareResult(
            outcome="incomplete",
            sides=[SideResult(
                source_index=v.source_index, doc_type=v.doc_type,
                value=v.value, manual=v.manual, pending=v.pending,
                evidence=v.evidence,
            ) for v in values],
        )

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
                    manual=v.manual, pending=v.pending, evidence=v.evidence,
                ))
        else:
            sides = [SideResult(
                source_index=v.source_index, doc_type=v.doc_type,
                value=v.value, manual=v.manual, pending=v.pending,
                evidence=v.evidence,
            ) for v in values]
        return CompareResult(outcome="pass" if passes else "fail", sides=sides)

    if spec.method in ("name", "name_parts"):
        ratio = tol.ratio if tol else 0.85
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
                manual=v.manual, pending=v.pending, evidence=v.evidence,
            ))
        return CompareResult(outcome="pass" if passes else "fail", sides=sides)

    if spec.method == "amount":
        floats: list[float] = []
        for v in values:
            try:
                floats.append(float(v.value))
            except (TypeError, ValueError):
                pass
        if not floats:
            return CompareResult(outcome="missing")
        result = _amount_compare(floats, tol) if tol else CompareResult(outcome="missing")
        # Attach sides
        majority_v = sum(floats) / len(floats) if floats else 0
        for v in values:
            try:
                fv = float(v.value)
                differs = result.outcome == "fail" and abs(fv - majority_v) > (majority_v * 0.01)
            except (TypeError, ValueError):
                fv = None
                differs = False
            result.sides.append(SideResult(
                source_index=v.source_index, doc_type=v.doc_type,
                value=v.value, differs=differs,
                manual=v.manual, pending=v.pending, evidence=v.evidence,
            ))
        return result

    # Fallback
    return CompareResult(outcome="pass")
