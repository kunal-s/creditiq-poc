"""How the host's figures moved over periods, worked out here and never by the model.

A tool with a `trend` block reads its source as any read tool does, then lays the figures out for the answer:

  series  periods as rows (a bank statement's months): each row's amounts in the configured unit and its counts, as the
          host gave them; over the rows, each amount's total and average (when it adds up), its highest and lowest row
          and, for one that does not add up (a closing balance), how it moved from the first row to the last.
  lines   lines across periods (statements year on year): for each configured line, its earliest and its latest year
          with an amount, the change and the change as a percentage, with the working.

A change and its percentage are worked out on the exact figures the host gave, and the working is written in those
figures, so it adds up and agrees with the document; the amounts beside it are the same figures rounded to the
configured unit. A percentage is given only of an earlier amount above nil: of a loss or of nothing it would mislead,
so the row says why there is none. Every row carries its page and status as the host gave them. A source with neither gives no
rows. With the rows come the pictures of them for the screen (`charts`): the same figures, never given to the model.
"""

from __future__ import annotations

import string
from typing import Any, NamedTuple

from .compute import _rows, inr, operand, unit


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
    return {"results": [], "summary": {}, "charts": []}


# --- Numbers as shown ---


def _number(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _shown(v: float, fmt) -> float:
    """The amount in the configured unit, rounded as it is shown: the working uses these, so it adds up on the page."""
    return round(v / fmt.divisor, fmt.decimals) + 0.0  # + 0.0: an amount that rounds to nil is 0.00, never −0.00


def _text(v: float, fmt) -> str:
    return f"{v:,.{fmt.decimals}f}".replace("-", "−") + fmt.suffix


def _signed(v: float, decimals: int, suffix: str) -> str:
    return f"{v:+,.{decimals}f}".replace("-", "−") + suffix


def _least(fmt) -> str:
    """The smallest amount the unit shows ("0.01 cr"): a difference under it cannot be shown."""
    return _text(10 ** -fmt.decimals, fmt)


class Change(NamedTuple):
    text: str  # "+0.47 cr", "unchanged", or "under 0.01 cr" for a difference too small for the unit to show
    moved: bool  # the two figures differ
    percent: str | None  # of the earlier figure; None when there is none to give
    value: float | None  # that percentage as a number
    why: str  # with no percentage: the reason, in words


def _change(a: float, b: float, fmt) -> Change:
    """The change from figure a to figure b, worked out on the figures themselves and shown in the configured unit."""
    diff = b - a
    shown = _shown(diff, fmt)
    text = "unchanged" if diff == 0 else f"under {_least(fmt)}" if shown == 0 else _signed(shown, fmt.decimals, fmt.suffix)
    if a > 0:
        pct = diff / a * 100
        return Change(text, diff != 0, "0.0%" if diff == 0 else _signed(pct, 1, "%"), pct, "")
    return Change(text, diff != 0, None, None, "the earlier year is nil" if a == 0 else "the earlier year is negative")


def _signed_inr(v: float) -> str:
    return ("+" if v > 0 else "") + inr(v)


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
        elif s.counts_missing:
            # The host gave no count at all: said as that, so the answer never reads it as none.
            summary[f"{k}_missing"] = s.counts_missing
    for c in s.compare:
        over = [(n, a, b) for n, r in zip(names, rows)
                if (a := _number(r.get(c.of))) is not None and (b := _number(r.get(c.over))) is not None and a > b]
        summary[c.key] = ([f"{n}: {_text(_shown(a, s.amount), s.amount)} against {_text(_shown(b, s.amount), s.amount)}"
                           for n, a, b in over] or c.none)
    if s.settled is not None:
        summary |= _unconfirmed([(row[s.title], row.get("status")) for row in out], s.settled)
    return {"results": out, "summary": summary, "charts": _series_charts(s, names, rows)}


def _series_charts(s, names: list[str], rows: list[dict]) -> list[dict]:
    """The configured pictures of the rows, each of some amounts as shown. One period alone is not drawn."""
    out = []
    for c in s.charts:
        series = [{"key": k, "values": [None if (v := _number(r.get(k))) is None else _shown(v, s.amount) for r in rows]}
                  for k in c.keys]
        drawn = sum(any(x["values"][i] is not None for x in series) for i in range(len(rows)))
        if drawn >= 2:
            out.append({"id": c.id, "kind": c.kind, "categories": names, "series": series,
                        "unit": s.amount.suffix, "decimals": s.amount.decimals})
    return out


def _unconfirmed(rows: list[tuple[str, str | None]], settled: str) -> dict:
    """The rows (months, lines) whose figures are not settled, named so the answer says so whatever the model writes."""
    names = [name for name, status in rows if status not in (None, "", settled)]
    return {"unconfirmed": names} if names else {}


def _amount_summary(s, key: str, values: list[tuple[str, float | None]]) -> dict:
    """One amount's key figures over the rows: total and average when it adds up, highest and lowest, else its move."""
    raw = [(n, v) for n, v in values if v is not None]
    if not raw:
        return {}
    fmt, out = s.amount, {}
    given = [(n, _shown(v, fmt)) for n, v in raw]
    if key in s.totals:
        total = sum(v for _, v in raw)  # of the exact figures, then shown: rounded months need not add up to it
        out[f"{key}_total"] = _text(_shown(total, fmt), fmt)
        out[f"{key}_average"] = _text(_shown(total / len(raw), fmt), fmt)
    if len(given) >= 2:
        high, low = max(given, key=lambda g: g[1]), min(given, key=lambda g: g[1])
        out[f"{key}_highest"] = f"{high[0]}: {_text(high[1], fmt)}"
        out[f"{key}_lowest"] = f"{low[0]}: {_text(low[1], fmt)}"
        if key not in s.totals:
            (n1, a), (n2, b) = given[0], given[-1]
            change = _change(raw[0][1], raw[-1][1], fmt)
            out[f"{key}_change"] = (f"{n1}: {_text(a, fmt)} to {n2}: {_text(b, fmt)}, {change.text}"
                                    + (f" ({change.percent})" if change.percent and change.moved else ""))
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


def _given(line: dict | None, names: list[str], L) -> list[tuple[str, Any]]:
    """The line's cells that hold an amount, each with its period's name; none when the line or its cells are missing."""
    cells = (line or {}).get(L.values)
    cells = cells if isinstance(cells, list) else []
    return [(names[i], c) for i, c in enumerate(cells[:len(names)]) if _cell_value(c, L) is not None]


def _line_row(spec, fmt, key: str, line: dict, given: list[tuple[str, Any]]) -> tuple[dict, dict | None]:
    """One line's row and, when it has two years, how it moved: its years (`span`) and, when the move has a
    percentage, the bar drawn of it (`label`, `value`, `text`, `detail`)."""
    L = spec.lines
    label = str(line.get(L.label) or key.replace("_", " ").capitalize())
    (n1, c1), (n2, c2) = given[0], given[-1]
    b_raw = _cell_value(c2, L)
    b = _shown(b_raw, fmt)
    row = {"label": label, "earlier": "", "later": f"{n2}: {_text(b, fmt)}", "change": "", "change_percent": ""}
    move = None
    if len(given) < 2:
        row["working"] = f"Only {n2} is given: there is no earlier year to compare it with"
    else:
        a_raw = _cell_value(c1, L)
        a, change, diff = _shown(a_raw, fmt), _change(a_raw, b_raw, fmt), b_raw - a_raw
        row |= {"earlier": f"{n1}: {_text(a, fmt)}", "change": change.text, "change_percent": change.percent or ""}
        row["working"] = f"{operand(b_raw)} − {operand(a_raw)} = {_signed_inr(diff) if change.moved else '0'}"
        if change.percent is None:
            row["working"] += f"; no percentage: {change.why}"
        elif change.moved:
            row["working"] += f"; {_signed_inr(diff)} ÷ {inr(a_raw)} × 100 = {change.percent}"
        move = {"span": (n1, n2)}
        if change.value is not None:
            move |= {"label": label, "value": round(change.value, 1), "text": change.percent,
                     "detail": f"{row['earlier']} to {row['later']}"}
    if L.page:
        page = c2.get(L.page) if isinstance(c2, dict) else None
        row["page"] = "" if page in (None, "") else str(page)
    if (status := _status([c for _, c in given[:1] + given[-1:]], L, spec.settled)) is not None:
        row["status"] = status
    return row, move


def _lines(spec, data: Any) -> dict:
    L = spec.lines
    by_key = {r.get(L.key): r for r in _rows(data, L.list) if isinstance(r, dict)}
    names = _period_names(spec.periods, [p for p in _rows(data, spec.periods.list) if isinstance(p, dict)])
    found = {key: given for key in spec.keys if (given := _given(by_key.get(key), names, L))}
    # One unit for the table, chosen on the amounts it shows: each line's earliest and latest year.
    fmt = unit(spec.amount, [_cell_value(c, L) for given in found.values() for _, c in given[:1] + given[-1:]])
    out, moves = [], []
    for key, given in found.items():
        row, move = _line_row(spec, fmt, key, by_key[key], given)
        out.append(row)
        if move is not None:
            moves.append(move)
    bars = [{k: m[k] for k in ("label", "value", "text", "detail")} for m in moves if "value" in m]
    # A picture of how the lines moved needs two of them: one bar alone compares nothing.
    charts = [{"id": "change", "kind": "change", "items": bars, "unit": "%", "decimals": 1}] if len(bars) >= 2 else []
    return {"results": out, "summary": _lines_summary(spec, out, moves), "charts": charts}


def _lines_summary(spec, rows: list[dict], moves: list[dict]) -> dict:
    if not rows:
        return {}
    summary: dict[str, Any] = {"lines_compared": f"{len(moves)} of {len(rows)}"}
    spans = {m["span"] for m in moves}
    if len(spans) == 1:  # lines compared over different years have no one span: each row names its own
        (first, last), = spans
        summary["span"] = spec.span.format(count=len(moves), first=first, last=last)
    rated = [(m["label"], m["value"], m["text"]) for m in moves if "value" in m]
    rises = sorted((m for m in rated if m[1] > 0), key=lambda m: -m[1])
    falls = sorted((m for m in rated if m[1] < 0), key=lambda m: m[1])
    if rises:
        summary["largest_rise"] = f"{rises[0][0]} {rises[0][2]}"
        summary["rose"] = [f"{label} {pct}" for label, _, pct in rises]
    if falls:
        summary["largest_fall"] = f"{falls[0][0]} {falls[0][2]}"
        summary["fell"] = [f"{label} {pct}" for label, _, pct in falls]
    if spec.settled is not None:
        summary |= _unconfirmed([(row["label"], row.get("status")) for row in rows], spec.settled)
    return summary
