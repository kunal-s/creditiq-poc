"""Arithmetic over figures the host returned, done here and never by the model.

A tool with a `compute` block fetches its source as any read tool does, then works out one configured formula for
each period in it: the model only chooses which formula. Formulas are + - * / and brackets over the source's line
keys and numbers; anything else is refused when the configuration loads. Each period's result carries its inputs and
the working with the figures put in, so the answer shows how it was reached. A missing input or a zero divisor gives
no number, and says which.
"""

from __future__ import annotations

import ast
import operator
import re
from typing import Any

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_SIGN = {"+": "+", "-": "−", "*": "×", "/": "÷"}
_NAME = re.compile(r"[A-Za-z_]\w*")


class FormulaError(ValueError):
    pass


def parse(expression: str) -> ast.expr:
    """The expression's tree, or FormulaError if it is anything but arithmetic over names and numbers."""
    try:
        tree = ast.parse(expression, mode="eval").body
    except SyntaxError as e:
        raise FormulaError(f"{expression!r}: {e.msg}") from None
    for node in ast.walk(tree):
        ok = isinstance(node, (ast.BinOp, ast.UnaryOp, ast.Name, ast.Load, ast.USub, ast.UAdd, *_OPS)) or (
            isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool))
        if not ok:
            raise FormulaError(f"{expression!r}: only + - * / and brackets over line names and numbers are allowed")
    return tree


def names(expression: str) -> list[str]:
    """The line keys an expression reads, in the order they first appear."""
    found = {n.id for n in ast.walk(parse(expression)) if isinstance(n, ast.Name)}
    return [n for n in dict.fromkeys(_NAME.findall(expression)) if n in found]


def _eval(node: ast.expr, values: dict[str, float]) -> float:
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        return values[node.id]
    if isinstance(node, ast.UnaryOp):
        v = _eval(node.operand, values)
        return -v if isinstance(node.op, ast.USub) else v
    assert isinstance(node, ast.BinOp)
    left, right = _eval(node.left, values), _eval(node.right, values)
    if isinstance(node.op, ast.Div) and right == 0:
        raise ZeroDivisionError
    return _OPS[type(node.op)](left, right)


def _divisors(node: ast.expr) -> list[ast.expr]:
    return [n.right for n in ast.walk(node) if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)]


def _amount(v: float, spec) -> str:
    return f"{v / spec.divisor:,.{spec.decimals}f}"


def inr(v: float) -> str:
    """A figure as the source gives it, written the Indian way (12,34,567): whole unless it has a fraction, with a
    minus sign when negative. A working is written in these, so it is exact and adds up."""
    cents = round(abs(v) * 100)
    whole, part = divmod(cents, 100)
    digits = str(whole)
    head, tail = (digits[:-3], digits[-3:]) if len(digits) > 3 else ("", digits)
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    text = ",".join([*([head] if head else []), *groups, tail]) + (f".{part:02d}" if part else "")
    return ("−" if v < 0 and cents else "") + text


def operand(v: float) -> str:
    """A figure inside a working: in brackets when negative, so the sign is not read as the operator."""
    return f"({inr(v)})" if v < 0 else inr(v)


def _result(v: float, f) -> str:
    return f"{v:,.{f.decimals}f}{f.suffix}"


def _working(expression: str, shown: dict[str, str]) -> str:
    # Operators first, so a sign in a figure or a hyphen in a label is left as it is.
    text = re.sub(r"\s*([+\-*/])\s*", lambda m: f" {_SIGN[m.group(1)]} ", expression)
    text = re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", text)).strip()
    return _NAME.sub(lambda m: shown.get(m.group(0), m.group(0)), text)


def _rows(data: Any, path: str) -> list:
    """The list at `path`, a key or a dotted path of keys (figures.rows); empty when there is none."""
    v = data
    for key in path.split("."):
        v = v.get(key) if isinstance(v, dict) else None
    return v if isinstance(v, list) else []


def unit(fmt, values: list) -> Any:
    """The format one answer's amounts are shown in: `fmt`, or its `small` unit when every amount given is under that
    unit's limit. One unit for the whole answer, so its rows compare."""
    small = getattr(fmt, "small", None)
    given = [abs(v) for v in values if v is not None]
    return small if small is not None and given and max(given) < small.below else fmt


def _period_name(P, period: dict, i: int) -> str:
    try:
        return P.label.format(**period)
    except (KeyError, IndexError, ValueError):
        return f"Period {i + 1}"


def _period_values(lines: dict, keys: list[str], L, i: int) -> tuple[dict[str, float], list[str]]:
    """Period i's value of each key that has one, and the statuses those values carry."""
    values: dict[str, float] = {}
    statuses: list[str] = []
    for k in keys:
        cells = (lines.get(k) or {}).get(L.values) or []
        cell = cells[i] if i < len(cells) else None
        v = cell.get(L.value) if isinstance(cell, dict) else cell
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            values[k] = float(v)
            if L.status and isinstance(cell, dict) and cell.get(L.status) not in (None, ""):
                statuses.append(str(cell[L.status]))
    return values, statuses


def _chart(f, names: list[str], worked: list) -> list[dict]:
    """The ratio by year as columns for the screen, when two or more years have a figure: one year alone is a number,
    not a picture. The figures are the results as shown."""
    if len(worked) < 2:
        return []
    shown = {name: round(v, f.decimals) for name, v, _ in worked}
    return [{"id": "ratio", "kind": "columns", "name": f.label, "categories": names,
             "series": [{"key": "value", "values": [shown.get(n) for n in names]}], "unit": f.suffix, "decimals": f.decimals}]


def run(spec, selected: str, data: Any) -> dict:
    """Work out formula `selected` for every period in the host's answer `data`."""
    f = spec.formulas[selected]
    tree = parse(f.expression)
    keys = names(f.expression)
    L, P = spec.lines, spec.periods
    lines = {r.get(L.key): r for r in _rows(data, L.list) if isinstance(r, dict)}
    periods = [p for p in _rows(data, P.list) if isinstance(p, dict)]
    label = {k: str((lines.get(k) or {}).get(L.label) or k.replace("_", " ").capitalize()) for k in keys}
    read = [_period_values(lines, keys, L, i) for i in range(len(periods))]
    fmt = unit(spec.amount, [v for values, _ in read for v in values.values()])
    period_names = [_period_name(P, period, i) for i, period in enumerate(periods)]
    results, worked = [], []  # worked: (period name, result, input values) for each year with a number
    for name, (values, statuses) in zip(period_names, read):
        missing = [label[k] for k in keys if k not in values]
        inputs = "; ".join(f"{label[k]} {_amount(values[k], fmt)}{fmt.suffix}" for k in keys if k in values)
        row = {"period": name, "inputs": inputs}
        if L.status:
            # A year rests on every input it uses: one that is not settled leaves the result not settled either. A year
            # not worked out has no result, so it has no status: "confirmed" beside nothing would read as a figure.
            row["status"] = "" if missing else next((st for st in statuses if st != spec.settled), spec.settled)
        if missing:
            row |= {"working": f"Not worked out: {', '.join(missing)} not on file", "value": ""}
        else:
            # The working is in the exact figures, so it gives the result shown; the inputs beside it are rounded.
            row["working"] = _working(f.expression, {k: operand(values[k]) for k in keys})
            try:
                v = _eval(tree, values)
                row["value"] = _result(v, f)
                worked.append((name, v, values))
            except ZeroDivisionError:
                zero = [_working(ast.unparse(d), label) for d in _divisors(tree) if _safe(d, values) == 0]
                row |= {"working": f"Not worked out: {' and '.join(zero) or 'the divisor'} is zero", "value": ""}
        results.append(row)
    summary = _summary(f, label, keys, len(results), worked)
    if spec.settled is not None:
        # The years whose result rests on a figure that is not settled, named so the answer says so whatever the model writes.
        loose = [r["period"] for r in results if r["value"] and r.get("status") not in (None, "", spec.settled)]
        if loose:
            summary["unconfirmed"] = loose
    return {"ratio": f.label, "formula": f.formula, "results": results, "summary": summary,
            "charts": _chart(f, period_names, worked)}


def _signed(v: float, decimals: int, suffix: str) -> str:
    return f"{v:+,.{decimals}f}{suffix}"


def _pct(new: float, old: float) -> str | None:
    return _signed((new - old) / abs(old) * 100, 1, "%") if old else None


def _moved(new: float, old: float) -> str:
    if new == old:
        return "unchanged"
    return _pct(new, old) or "from nil"


def _summary(f, label: dict[str, str], keys: list[str], periods: int, worked: list) -> dict:
    """The metrics the answer reports, worked out here so the model only has to put them into words."""
    out: dict[str, Any] = {"names": list(f.names), "years_worked_out": f"{len(worked)} of {periods}"}
    if len(worked) < 2:
        return out
    (first, a, a_in), (last, b, b_in) = worked[0], worked[-1]
    change = round(b, f.decimals) - round(a, f.decimals)
    out |= {
        "from": f"{first}: {_result(a, f)}",
        "to": f"{last}: {_result(b, f)}",
        "direction": "unchanged" if change == 0 else ("up" if change > 0 else "down"),
        "change": _signed(change, f.decimals, f.change_suffix if f.change_suffix is not None else f.suffix),
    }
    if (pct := _pct(b, a)) and change:
        out["change_percent"] = pct
    # How each input moved over the same years: what drove the change.
    out["input_changes"] = [f"{label[k]} {_moved(b_in[k], a_in[k])}" for k in keys]
    return out


def _safe(node: ast.expr, values: dict[str, float]) -> float | None:
    try:
        return _eval(node, values)
    except ZeroDivisionError:
        return None
