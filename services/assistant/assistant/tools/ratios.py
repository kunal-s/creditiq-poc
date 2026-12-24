"""calculate_ratio (plan tool 5). First match wins:
  1. a ratio on the engine's spread (key, label or a ratios.yaml `also_called` name): a ratio row, or a derived row in
     a ratio unit ("EBITDA margin", "Net profit margin"); its values, method "engine";
  2. a norm in the engine's policy (ratio, id or label): its actual, method "engine", so the ratio and the norm check
     always agree (skipped when the user may not read the policy);
  3. an entry of ratios.yaml: its methods tried in order, the first whose lines all exist that year (a method after
     the first is flagged, and caps the confidence at medium);
  4. not found and no formula: "not_listed" with the closest names, so the model can give a formula;
  5. not found, formula given: worked out over spread lines here, marked approved: false.
Arithmetic is Decimal on rupee values; the value is rounded for display (x 2 decimals, % 1, days 0)."""

from __future__ import annotations

import re

from decimal import ROUND_HALF_UP, Decimal

from .. import formula as fx
from ..engine_client import case_path
from . import ToolContext, closest, engine_refusal, norm_name, tool
from .spread import Year, cell, line_values, not_on_file, pick_years, rows, years

PLACES = {"x": Decimal("0.01"), "%": Decimal("0.1"), "days": Decimal("1")}
EXACT_PLACES = 6     # the unrounded value, for the check: enough to trace any rounding shown
# While the assessment is not open there is no ratio, but the figures it uses are printed in the documents.
RATIO_NOT_OPEN = ("give the figures it uses as printed in the documents (get_document_fields); never work the "
                  "ratio out yourself")


def rounded(value: Decimal, unit: str) -> float:
    return float(value.quantize(PLACES.get(unit, Decimal("0.01")), rounding=ROUND_HALF_UP))


def _figures(ctx: ToolContext, spread: dict, year: Year, names: list[str]) -> dict:
    held = rows(spread, ("line", "derived"))
    out = {}
    for name in names:
        row = held.get(name)
        if row is None:
            continue
        c = cell(row, year)
        if c.get("value") is not None:
            out[name] = {**ctx.amount(c["value"]), "docs": ctx.docs(c.get("evidence"))}
    return out


def _negative_notes(values: dict, names: list[str]) -> list[str]:
    return [f"{n} is negative" for n in names if n in values and values[n] < 0]


def _evaluate(ctx: ToolContext, spread: dict, year: Year, expression: str, unit: str) -> dict:
    names = fx.names(expression)
    values = line_values(spread, year)
    absent = [n for n in names if n not in values]
    if absent:
        return {"value": None, "missing": [f"{n}: no value for {year.name}" for n in absent]}
    try:
        result = fx.evaluate(expression, values)
    except fx.ZeroDenominator:
        return {"value": None, "reason": "denominator is zero", "figures": _figures(ctx, spread, year, names)}
    out = {"value": rounded(result, unit), "exact": float(round(result, EXACT_PLACES)), "unit": unit,
           "figures": _figures(ctx, spread, year, names)}
    if (notes := _negative_notes(values, names)):
        out["notes"] = notes
    return out


_DIVIDES = re.compile(r"[/*]")


def _has_hundred(formula: str) -> bool:
    """Whether the formula already multiplies by 100 ("a / b * 100", "100.0 * a / b"), read from its parts."""
    return any(kind == "num" and Decimal(v) == 100 for kind, v in fx.tokens(formula))


def _written_formula(asked: str, spread: dict) -> str | None:
    """The ratio's name when it is itself a formula in line names ("inventories/total_assets"), else None."""
    if not _DIVIDES.search(asked):          # "debt-equity" is a name, not debt minus equity
        return None
    try:
        used = fx.names(asked)
    except fx.FormulaError:
        return None
    held = rows(spread, ("line", "derived"))
    return asked if used and all(n in held for n in used) else None


def spread_ratios(spread: dict) -> dict[str, dict]:
    """The spread's ratios: its ratio rows, then its derived rows in a ratio unit."""
    found = dict(rows(spread, ("ratio",)))
    found.update({k: r for k, r in rows(spread, ("derived",)).items() if r.get("unit") in PLACES})
    return found


def _norm_figures(ctx: ToolContext, norm: dict) -> dict:
    """The figures a policy norm was worked from, by their labels ("Annual instalments on existing facilities"), in
    the shape of a spread ratio's `figures`. Without them a model asked why a norm falls short fills the formula in
    from other lines (finance costs for instalments) and explains it wrongly."""
    out: dict = {}
    for i in norm.get("inputs") or []:
        value = i.get("value") if isinstance(i, dict) else None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue                     # a figure the engine gives as text or not at all: nothing to show
        label = ctx.text(i.get("label") or i.get("name"))
        if label:
            out[label] = ctx.amount(value) if norm.get("unit") != "count" and i.get("unit", "inr") == "inr" \
                else {"value": value, "unit": i.get("unit")}
    return out


def _spread_ratio(ctx: ToolContext, spread: dict, row: dict, picked: list[Year]) -> dict:
    out = {}
    for y in picked:
        c = cell(row, y)
        working = c.get("working") or {}
        entry: dict = {"unit": row.get("unit"), "formula": ctx.text(row.get("formula") or working.get("formula")),
                       "method": "engine", "approved": True, "basis": y.basis}
        if c.get("value") is None:
            entry["value"] = None
            entry["missing"] = [f"{i.get('key')}: no value" for i in working.get("inputs") or []
                                if isinstance(i, dict) and i.get("value") is None] or ["no value on the spread"]
        else:
            entry["value"] = rounded(Decimal(str(c["value"])), str(row.get("unit")))
            entry["exact"] = round(float(c["value"]), EXACT_PLACES)
            figures = {}
            for i in working.get("inputs") or []:
                if isinstance(i, dict) and i.get("key") and i.get("value") is not None:
                    figures[i["key"]] = ctx.amount(i["value"]) if i.get("unit", "inr") == "inr" else {
                        "value": i["value"], "unit": i.get("unit")}
            if figures:
                entry["figures"] = figures
            entry["docs"] = ctx.docs(c.get("evidence"))
            entry["manual"] = bool(c.get("relies_on_manual"))
        out[y.name] = entry
    return out


@tool("calculate_ratio")
async def calculate_ratio(ctx: ToolContext, args: dict) -> dict:
    """The ratio for the years asked. Its status is "missing" when no year has a value (each year says why), so a
    ratio that cannot be worked out on this case never reads as an answer."""
    result = await _calculate(ctx, args)
    years_out = result.get("years")
    if "status" not in result and isinstance(years_out, dict) and all(
            isinstance(y, dict) and y.get("value") is None for y in years_out.values()):
        result["status"] = "missing"             # no year has a value, or no year asked is on file
    return result


async def _calculate(ctx: ToolContext, args: dict) -> dict:
    asked = args["ratio"]
    key = norm_name(asked)
    read = await ctx.engine.get(case_path(ctx.case_id, "/spread"))
    if (refusal := engine_refusal(read, RATIO_NOT_OPEN)):
        return refusal
    spread = read.body or {}
    all_years = years(spread)
    picked, absent_years = pick_years(all_years, args.get("years"))
    missing_years = not_on_file(absent_years, all_years)
    if args.get("years") and not picked and all_years:
        # A ratio is mostly asked to compare years ("and the year before?"): give the years on file, labelled.
        picked = all_years
        missing_years = [f"{m}; those are given" for m in missing_years]
    known_names: list[str] = []

    also = ctx.cfg.ratios.also_called

    # 1. a ratio on the spread
    for rkey, row in spread_ratios(spread).items():
        known_names.append(str(row.get("label") or rkey))
        if key in {norm_name(rkey), norm_name(row.get("label") or ""), *(norm_name(n) for n in also.get(rkey, []))}:
            return {"ratio": ctx.text(row.get("label") or rkey), "years": _spread_ratio(ctx, spread, row, picked),
                    "missing": missing_years}

    # 2. a norm in the policy
    if ctx.principal.can("finding.read"):
        pol = await ctx.engine.get(case_path(ctx.case_id, "/policy"))
        if pol.ok:
            for n in (pol.body or {}).get("norms") or []:
                if not isinstance(n, dict):
                    continue
                known_names.append(str(n.get("label") or n.get("id")))
                ids = [x for x in (n.get("ratio"), n.get("id"), n.get("label")) if x]
                if key in {norm_name(x) for x in ids + [a for i in ids for a in also.get(str(i), [])]}:
                    period = (pol.body or {}).get("period") or "latest"
                    entry = {"value": n.get("actual"), "actual": ctx.text(n.get("actual_text")), "unit": n.get("unit"),
                             "formula": ctx.text(n.get("formula")), "method": "engine", "approved": True}
                    if n.get("actual") is None:
                        entry["missing"] = [ctx.text(m) for m in n.get("missing") or []] or ["no value"]
                        entry["reason"] = ctx.text(n.get("reason"))
                    elif (figures := _norm_figures(ctx, n)):
                        entry["figures"] = figures      # what the norm was worked from, so "why" is answered with it
                    return {"ratio": ctx.text(n.get("label")), "years": {period: entry},
                            "note": "the norm's value for the period the policy assesses"}

    # 3. the ratio list
    for entry in ctx.cfg.ratios.ratios:
        known_names.append(entry.label)
        names = {norm_name(entry.key), norm_name(entry.label), *(norm_name(n) for n in entry.names)}
        if key not in names:
            continue
        methods = [("listed", entry.expression, entry.formula)] + [(m.id, m.expression, m.formula) for m in entry.methods]
        out = {}
        for y in picked:
            values = line_values(spread, y)
            chosen = None
            for n, (mid, expr, text) in enumerate(methods):
                if all(name in values for name in fx.names(expr)):
                    chosen = (n, mid, expr, text)
                    break
            if chosen is None:
                result = _evaluate(ctx, spread, y, methods[0][1], entry.unit)
                result.update(formula=methods[0][2], method="listed", approved=True, basis=y.basis)
            else:
                n, mid, expr, text = chosen
                result = _evaluate(ctx, spread, y, expr, entry.unit)
                result.update(formula=text, method=mid, approved=True, basis=y.basis)
                if n > 0:
                    result["second_method"] = True
            out[y.name] = result
        return {"ratio": entry.label, "years": out, "missing": missing_years}

    # An engine ratio (a spread row or a norm, as named in also_called) that this case does not work out: a formula of
    # the model's own under its name would pass for the engine's (DSCR on a loan against property has no norm).
    if key in {norm_name(k) for k in also} | {norm_name(n) for names in also.values() for n in names}:
        return {"status": "missing", "reason": "the engine works this ratio out only where it applies, and not for "
                                               "this case; it cannot be given"}

    # 4 and 5: not found anywhere
    formula = args.get("formula") or _written_formula(asked, spread)
    if not formula:
        return {"status": "not_listed",
                "reason": "call again with formula over the lines below (and unit): not a ratio the engine or the "
                          "ratio list works out",
                "known": closest(asked, known_names), "lines": sorted(rows(spread, ("line", "derived")))[:80]}
    try:
        used = fx.names(formula)
    except fx.FormulaError as e:
        return {"status": "refused", "reason": str(e)}
    held = rows(spread, ("line", "derived"))
    unknown = [n for n in used if n not in held]
    if unknown:
        return {"status": "refused", "reason": f"not lines on this case: {', '.join(unknown)}",
                "known": closest(unknown[0], list(held))}
    unit = args.get("unit") or "x"
    if unit == "%" and not _has_hundred(formula):
        formula = f"({formula}) * 100"           # a share asked in %: "inventories / total_assets" is 0.38, so 38%
    out = {}
    for y in picked:
        try:
            result = _evaluate(ctx, spread, y, formula, unit)
        except fx.FormulaError as e:
            return {"status": "refused", "reason": str(e)}
        result.update(formula=ctx.text(formula), method="formula", approved=False, basis=y.basis)
        out[y.name] = result
    return {"ratio": ctx.text(asked), "years": out, "missing": missing_years,
            "note": "not a bank-approved method"}
