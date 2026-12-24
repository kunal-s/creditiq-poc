"""get_financial_lines: balance sheet and profit and loss lines by year from the engine's spread, in the display
unit, with the document and page of each value (plan tool 2). A projected year is always labelled projected. Where
two documents disagree, this is the spread's value; the disagreement belongs to get_cross_check_results."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

from ..engine_client import case_path
from . import FROM_DOCUMENTS, ToolContext, closest, engine_refusal, norm_name, tool
from .spread import cell, not_on_file, pick_years, rows, years


def _only_extension(asked: str, held: dict) -> str | None:
    """The one line whose name only adds words after the asked one ("fixed_assets" -> "fixed_assets_total"), or its
    total ("borrowings" -> "total_borrowings"); None when there is none or more than one ("profit": after and
    before tax). A name that only ends the same way is never taken: "tax" is not "profit_after_tax"."""
    want = re.sub(r"[^a-z0-9]+", "_", str(asked).lower()).strip("_")     # "Fixed assets" -> fixed_assets
    if not want:
        return None
    found = [k for k in held if k.startswith(want + "_")]
    if not found and f"total_{want}" in held:
        return f"total_{want}"
    return found[0] if len(found) == 1 else None


def _statements(ctx: ToolContext, held: dict, picked: list) -> dict[str, str]:
    """For each year, the document most of that year's figures come from (its statement)."""
    out = {}
    for y in picked:
        counts: dict[str, int] = {}
        for row in held.values():
            for d in ctx.docs(cell(row, y).get("evidence")):
                if d.get("doc"):
                    counts[d["doc"]] = counts.get(d["doc"], 0) + 1
        if counts:
            out[y.name] = max(sorted(counts), key=lambda d: counts[d])
    return out


PLACES = {"x": Decimal("0.01"), "%": Decimal("0.1"), "days": Decimal("1")}


def _ratio_figure(value, unit: str | None) -> dict:
    """A % or x line (PAT margin 7.2011) as the ratio tool gives it: 7.2, with the exact value for the check."""
    if unit not in PLACES or not isinstance(value, (int, float)):
        return {"value": value, "unit": unit}
    exact = Decimal(str(value))
    return {"value": float(exact.quantize(PLACES[unit], rounding=ROUND_HALF_UP)), "exact": float(exact), "unit": unit}


def _not_printed(c: dict) -> bool:
    """A line the statement does not print: the spread keeps 0 for it ("working": {"state": "not_printed"}), but it is
    no figure. Given as ₹0, a proprietor's reserves passed for the capital account the statement does print."""
    return (c.get("working") or {}).get("state") == "not_printed"


def _changes(ctx: ToolContext, row: dict, picked: list) -> dict:
    """Each year's change from the year before it, worked out here in rupees: "which year was higher, and by how
    much" is answered by copying it, never by the model's own sum. Keyed "FY2025 to FY2026" (not a year alone), so
    the check may match it whichever of the two years the answer names next to it."""
    out = {}
    ordered = sorted(picked, key=lambda y: (y.name.split(" ")[0], y.index))      # "FY2025" < "FY2026"
    for before, after in zip(ordered, ordered[1:]):
        a, b = cell(row, before).get("value"), cell(row, after).get("value")
        if _not_printed(cell(row, before)) or _not_printed(cell(row, after)):
            continue
        if a is None or b is None or "provisional" in (before.basis, after.basis):
            continue              # a provisional year may cover only some months: no change against a full year
        old, new = Decimal(str(a)), Decimal(str(b))
        entry = {"direction": "up" if new > old else "down" if new < old else "same", **ctx.amount(abs(new - old))}
        if old:
            entry["change_pct"] = float(((new - old) / abs(old) * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
        out[f"{before.name} to {after.name}"] = entry
    return out


@tool("get_financial_lines")
async def get_financial_lines(ctx: ToolContext, args: dict) -> dict:
    read = await ctx.engine.get(case_path(ctx.case_id, "/spread"))
    if (refusal := engine_refusal(read, FROM_DOCUMENTS)):
        return refusal
    spread = read.body or {}
    all_years = years(spread)
    if not all_years:
        return {"status": "missing", "reason": "no financial years have been read on this case"}
    held = rows(spread, ("line", "derived"))
    by_name = {norm_name(k): k for k in held} | {norm_name(r.get("label") or ""): k for k, r in held.items()}
    picked, absent_years = pick_years(all_years, args.get("years"))
    lines: dict[str, dict] = {}
    missing = not_on_file(absent_years, all_years)
    unknown = []
    changes: dict[str, dict] = {}
    read_as, statement = {}, _statements(ctx, held, picked)
    for asked in args["lines"]:
        key = by_name.get(norm_name(asked)) or _only_extension(asked, held)
        if key is None:
            unknown.append(asked)
            continue
        if norm_name(asked) not in by_name:
            read_as[asked] = key
        row, out = held[key], {}
        for y in picked:
            c = cell(row, y)
            value = c.get("value")
            if _not_printed(c):
                where = f" on {statement[y.name]}" if y.name in statement else ""
                missing.append(f"{key} {y.name}: not printed{where}, so not a zero; read the statement for its own lines")
                continue
            if value is None:                    # the year's statement may still show it: say which one to read
                where = f"; read {statement[y.name]} with get_document_fields" if y.name in statement else ""
                missing.append(f"{key} {y.name}: no value{where}")
                continue
            figure = ctx.amount(value) if row.get("unit") == "inr" else _ratio_figure(value, row.get("unit"))
            out[y.name] = {**figure, "docs": ctx.docs(c.get("evidence")), "manual": bool(c.get("relies_on_manual"))}
        lines[key] = out
        if row.get("unit") == "inr" and (moved := _changes(ctx, row, picked)):
            changes[key] = moved
    if unknown and not lines:
        return {"status": "refused", "reason": f"call again with a name from known; not a line on this case: "
                                               f"{', '.join(unknown)}",
                "known": closest(unknown[0], list(held))}
    for name in unknown:
        missing.append(f"{name}: not a line on this case; closest: {', '.join(closest(name, list(held), 3))}")
    result = {"lines": lines, "years": {y.name: y.basis for y in picked}, "missing": missing}
    if changes:
        result["changes"] = changes
    periods = {y.name: f"{doc.period}, {y.basis}: months already past, not a forecast"
               if y.basis == "provisional" else doc.period
               for y in picked if y.basis != "audited" and y.name in statement
               and (doc := ctx.card.by_d(statement[y.name])) is not None and doc.period}
    if periods:                                # "FY2027": "Apr 2026–Sep 2026": a part year, never a full one
        result["periods"] = periods
    if read_as:
        result["read_as"] = read_as
    if missing and not any(lines.values()):
        result["status"] = "missing"
    return result
