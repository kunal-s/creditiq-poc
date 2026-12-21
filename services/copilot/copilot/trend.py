"""How the host's figures moved over periods, worked out here and never by the model.

A tool with a `trend` block reads its source as any read tool does, then lays the figures out for the answer:

  series  periods as rows (a bank statement's months): each row's amounts in the configured unit and its counts, as the
          host gave them; over the rows, each amount's total and average (when it adds up), its highest and lowest row
          and, for one that does not add up (a closing balance), how it moved from the first row to the last.
  lines   lines across periods (statements year on year): for each configured line, its earliest and its latest year
          with an amount, the change and the change as a percentage, with the working.

A change is worked out on the amounts as shown (rounded to the configured unit), so the working always adds up on the
page. Every row carries its page and status as the host gave them. A source with neither gives no rows.
"""

from __future__ import annotations

import string
from typing import Any

from .compute import _rows


def run(spec, data: Any) -> dict:
    """The trend of the host's answer `data`: {"results": rows, "summary": key figures}; no rows when it has none."""
    if spec.series is not None:
        rows = [r for r in _rows(data, spec.series.list) if isinstance(r, dict)]
        if rows:
            return _series(spec.series, rows)
    if spec.lines is not None:
        found = _lines(spec.lines, data)
        if found["results"]:
            return found
    return {"results": [], "summary": {}}


# --- Numbers as shown ---


def _number(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _shown(v: float, fmt) -> float:
    """The amount in the configured unit, rounded as it is shown: the working uses these, so it adds up on the page."""
    return round(v / fmt.divisor, fmt.decimals)


def _text(v: float, fmt) -> str:
    return f"{v:,.{fmt.decimals}f}".replace("-", "−") + fmt.suffix


def _operand(v: float, fmt) -> str:
    return f"({_text(v, fmt)})" if v < 0 else _text(v, fmt)


def _signed(v: float, decimals: int, suffix: str) -> str:
    return f"{v:+,.{decimals}f}".replace("-", "−") + suffix


def _change(a: float, b: float, fmt) -> tuple[str, str | None, float | None]:
    """The change from shown amount a to shown amount b, its percentage of a (None when a is nil) and that percentage."""
    diff = round(b - a, fmt.decimals)
    if diff == 0:
        return "unchanged", ("0.0%" if a else None), (0.0 if a else None)
    pct = diff / abs(a) * 100 if a else None
    return _signed(diff, fmt.decimals, fmt.suffix), (_signed(pct, 1, "%") if pct is not None else None), pct


def _fill(template: str, row: dict) -> str:
    """The template over the row's own keys; empty when it names a key the row does not give."""
    keys = [name for _, name, _, _ in string.Formatter().parse(template) if name]
    if any(row.get(k) in (None, "") for k in keys):
        return ""
    return template.format(**{k: row[k] for k in keys})


# --- Periods as rows ---


def _series(s, rows: list[dict]) -> dict:
    out = []
    for r in rows:
        row = {s.title: str(r.get(s.period) or "")}
        for k in s.amounts:
            v = _number(r.get(k))
            row[k] = _text(_shown(v, s.amount), s.amount) if v is not None else ""
        for k in s.counts:
            v = _number(r.get(k))
            row[k] = str(int(v)) if v is not None else ""
        if s.working:
            row["working"] = _fill(s.working, r)
        if s.page:
            row["page"] = "" if r.get(s.page) in (None, "") else str(r[s.page])
        if s.status:
            row["status"] = str(r.get(s.status) or "")
        out.append(row)
    names = [str(r.get(s.period) or "") for r in rows]
    # One period is named as it is: "{count} months" would read "1 months".
    span = s.span.format(count=len(rows), first=names[0], last=names[-1]) if len(rows) > 1 else names[0]
    summary: dict[str, Any] = {"span": span}
    for k in s.amounts:
        summary |= _amount_summary(s, k, [(n, _number(r.get(k))) for n, r in zip(names, rows)])
    for k in s.counts:
        given = [(n, int(v)) for n, r in zip(names, rows) if (v := _number(r.get(k))) is not None]
        if given:
            summary[f"{k}_total"] = str(sum(v for _, v in given))
            summary[f"{k}_periods"] = [f"{n}: {v}" for n, v in given if v]
    if s.settled is not None:
        summary |= _unconfirmed([(row[s.title], row.get("status")) for row in out], s.settled)
    return {"results": out, "summary": summary}


def _unconfirmed(rows: list[tuple[str, str | None]], settled: str) -> dict:
    """The rows (months, lines) whose figures are not settled, named so the answer says so whatever the model writes."""
    names = [name for name, status in rows if status not in (None, "", settled)]
    return {"unconfirmed": names} if names else {}


def _amount_summary(s, key: str, values: list[tuple[str, float | None]]) -> dict:
    """One amount's key figures over the rows: total and average when it adds up, highest and lowest, else its move."""
    given = [(n, _shown(v, s.amount)) for n, v in values if v is not None]
    if not given:
        return {}
    fmt, out = s.amount, {}
    if key in s.totals:
        total = round(sum(v for _, v in given), fmt.decimals)
        out[f"{key}_total"] = _text(total, fmt)
        out[f"{key}_average"] = _text(round(total / len(given), fmt.decimals), fmt)
    if len(given) >= 2:
        high, low = max(given, key=lambda g: g[1]), min(given, key=lambda g: g[1])
        out[f"{key}_highest"] = f"{high[0]}: {_text(high[1], fmt)}"
        out[f"{key}_lowest"] = f"{low[0]}: {_text(low[1], fmt)}"
        if key not in s.totals:
            (n1, a), (n2, b) = given[0], given[-1]
            change, pct, _ = _change(a, b, fmt)
            out[f"{key}_change"] = f"{n1}: {_text(a, fmt)} to {n2}: {_text(b, fmt)}, {change}" + (f" ({pct})" if pct and change != "unchanged" else "")
    return out


# --- Lines across periods ---


def _period_names(P, periods: list[dict]) -> list[str]:
    names = []
    for i, p in enumerate(periods):
        try:
            names.append(P.label.format(**p))
        except (KeyError, IndexError, ValueError):
            names.append(f"Period {i + 1}")
    return names


def _cell_value(cell: Any, L) -> float | None:
    return _number(cell.get(L.value) if isinstance(cell, dict) else cell)


def _status(cells: list, L, settled: str | None) -> str | None:
    if not L.status:
        return None
    statuses = [str(c[L.status]) for c in cells if isinstance(c, dict) and c.get(L.status) not in (None, "")]
    return next((st for st in statuses if st != settled), settled)


def _lines(spec, data: Any) -> dict:
    L, fmt = spec.lines, spec.amount
    by_key = {r.get(L.key): r for r in _rows(data, L.list) if isinstance(r, dict)}
    names = _period_names(spec.periods, [p for p in _rows(data, spec.periods.list) if isinstance(p, dict)])
    out, moves, spans = [], [], []
    for key in spec.keys:
        line = by_key.get(key)
        cells = (line or {}).get(L.values) or []
        given = [(names[i], c) for i, c in enumerate(cells[:len(names)]) if _cell_value(c, L) is not None]
        if not given:
            continue
        label = str(line.get(L.label) or key.replace("_", " ").capitalize())
        (n1, c1), (n2, c2) = given[0], given[-1]
        b = _shown(_cell_value(c2, L), fmt)
        row = {"label": label, "earlier": "", "later": f"{n2}: {_text(b, fmt)}", "change": "", "change_percent": ""}
        if len(given) < 2:
            row["working"] = f"Only {n2} is given: there is no earlier year to compare it with"
        else:
            a = _shown(_cell_value(c1, L), fmt)
            change, pct, pct_value = _change(a, b, fmt)
            row |= {"earlier": f"{n1}: {_text(a, fmt)}", "change": change, "change_percent": pct or ""}
            row["working"] = f"{_operand(b, fmt)} − {_operand(a, fmt)} = {change if change != 'unchanged' else _text(0, fmt)}"
            row["working"] += (f"; {change} ÷ {_operand(a, fmt)} × 100 = {pct}" if pct and change != "unchanged"
                               else "" if pct else "; no percentage: the earlier year is nil")
            spans.append((n1, n2))
            if pct_value is not None:
                moves.append((label, pct_value, pct))
        if L.page:
            page = c2.get(L.page) if isinstance(c2, dict) else None
            row["page"] = "" if page in (None, "") else str(page)
        if (status := _status([c for _, c in given[:1] + given[-1:]], L, spec.settled)) is not None:
            row["status"] = status
        out.append(row)
    return {"results": out, "summary": _lines_summary(spec, out, moves, spans)}


def _lines_summary(spec, rows: list[dict], moves: list[tuple[str, float, str]], spans: list[tuple[str, str]]) -> dict:
    if not rows:
        return {}
    summary: dict[str, Any] = {"lines_compared": f"{len(spans)} of {len(rows)}"}
    if spans:
        summary["span"] = spec.span.format(count=len(spans), first=spans[0][0], last=spans[0][1])
    rises = sorted((m for m in moves if m[1] > 0), key=lambda m: -m[1])
    falls = sorted((m for m in moves if m[1] < 0), key=lambda m: m[1])
    if rises:
        summary["largest_rise"] = f"{rises[0][0]} {rises[0][2]}"
        summary["rose"] = [f"{label} {pct}" for label, _, pct in rises]
    if falls:
        summary["largest_fall"] = f"{falls[0][0]} {falls[0][2]}"
        summary["fell"] = [f"{label} {pct}" for label, _, pct in falls]
    if spec.settled is not None:
        summary |= _unconfirmed([(row["label"], row.get("status")) for row in rows], spec.settled)
    return summary
