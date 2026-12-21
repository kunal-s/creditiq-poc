"""A table printed as a statutory form's rows (fields.yaml table_keywords.<table>.form; config KwForm).

A form such as an income tax return prints its balance sheet and profit and loss account without column headings:
each row is one line, "[index] label [item code] amount" ("iv  Other loans and advances  iv  5,03,800"), the item code
being the number the form gives the row. A label too long for its box wraps around the line of figures, half above it
and half below ("Surplus i.e. Balance in profit and loss account" / "viii  Bviii  2,89,901" / "(Debit balance ...)").

A reading opens at a title line naming the table's part (keywords.yaml) or one of its `opens` titles, and runs on,
across pages, until a title line opens another table of the document, holds one of the table's `end_words`, or opens
this table again: a form that prints the schedule twice (once for each set of accounting standards, only one of them
filled in) gives two readings, and the table's contract keeps the one that holds the figures. Running headers and
footers (furniture.py) are not rows. A line with an amount but no item code is not one of the form's rows when the
form says every row has one (`code_required`): it belongs to a small table printed within the schedule."""

from __future__ import annotations

import re

from ...config.models import ColumnDef, IngestionConfig, KwTable
from ...pageindex import Line, Page
from .. import furniture
from .. import keywords as K
from .normalise import to_number
from .tables import NUM_RX, TableResult, segments, union_bbox
from ...util import collapse_ws

_DASH = ("-", "–", "—")


def _openers(kw, spec: KwTable) -> list[str]:
    part = kw.parts.get(spec.part) if spec.part else None
    return [e.phrase for e in (part.title if part else []) if e.phrase] + list(spec.form.opens if spec.form else [])


def _names(kw, line: Line, phrases: list[str]) -> str | None:
    """The first phrase the line holds, as keywords match a title (folded, near spellings for long phrases)."""
    from ...config.models import KwEntry

    z = K.Zones(line.text, "", "", confused=kw.settings.matching.confused_digits)
    return next((p for p in phrases if K._found(kw, KwEntry(phrase=p), z, "title")), None)


def _capitals(text: str) -> bool:
    """Most of the line's letters are capitals."""
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 4 and sum(c.isupper() for c in letters) >= 0.8 * len(letters)


def _row(line: Line, gap: float, index_rx: re.Pattern, code_rx: re.Pattern) -> tuple[str, str | None, str] | None:
    """(label, item code, amount) of a line that ends in an amount, or None."""
    segs = segments(line, gap)
    if len(segs) < 2 or not NUM_RX.match(segs[-1].text.strip()) or " " in segs[-1].text.strip():
        return None
    amount = segs[-1].text.strip()
    middle = [s.text.strip() for s in segs[:-1]]
    code = None
    if middle and " " not in middle[-1] and code_rx.match(middle[-1]):
        code = middle.pop()
    index = middle.pop(0) if len(middle) > 0 and " " not in middle[0] and index_rx.match(middle[0]) and (middle[1:] or code) else None
    if code is None and middle and index:
        # A label set close against its code ("Unpaid matured deposits and interest accrued thereon viii"): the form
        # prints the row's own index as its code.
        words = middle[-1].split()
        if len(words) > 1 and words[-1] == index:
            middle[-1], code = " ".join(words[:-1]), words[-1]
    return collapse_ws(" ".join(middle)), code, amount


def readings(cfg: IngestionConfig, spec: KwTable, defs: list[ColumnDef], pages: list[Page],
             others: list[KwTable] | None = None) -> list[TableResult]:
    form = spec.form
    kw = cfg.keywords
    if form is None or kw is None:
        return []
    gap = cfg.routing.reading.column_gap
    value_col = form.value or (spec.periods[0] if spec.periods else None)
    if value_col is None or value_col not in {d.name for d in defs}:
        return []
    index_rx, code_rx = re.compile(form.index), re.compile(form.code)
    mine = _openers(kw, spec)
    closers = [p for o in (others or []) if o is not spec and o.part != spec.part for p in _openers(kw, o)]
    closers += list(spec.end_words)

    # The runs of lines each reading covers: (page, line) in order. A title line naming the table opens a run, or
    # carries the open one on (the profit and loss account after its trading account); it opens a new one when the
    # same title comes again after rows were read under it (the schedule printed a second time). A line that ends in
    # an amount is a row, whatever its zone. A title line of another table, or a section heading that does not name
    # this table, ends the run.
    section = re.compile(form.sections) if form.sections else None
    runs: list[list[tuple[Page, Line]]] = []
    current: list[tuple[Page, Line]] | None = None
    seen: dict[str, int] = {}             # each title in the open run: the rows read when it was last seen
    count = 0
    for page in pages:
        for line, zone in K.line_zones(kw, page):
            if furniture.is_furniture(page, line):
                continue
            is_row = _row(line, gap, index_rx, code_rx) is not None
            if zone == "title" and not is_row and (form.headings == "title" or _capitals(line.text)):
                opened = _names(kw, line, mine)
                if opened and (current is None or seen.get(opened, count) < count):
                    current, seen = [], {}
                    runs.append(current)
                if opened:
                    seen[opened] = count
                    continue
                if current is not None and (_names(kw, line, closers) or section and section.search(line.text)):
                    current = None
                    continue
            if current is not None:
                current.append((page, line))
                count += is_row

    out: list[TableResult] = []
    for run in runs:
        res = _build(run, spec, defs, value_col, gap, index_rx, code_rx, form.code_required)
        if res is not None:
            out.append(res)
    return out


def _build(run, spec: KwTable, defs: list[ColumnDef], value_col: str, gap: float, index_rx, code_rx,
           code_required: bool) -> TableResult | None:
    parsed = [(page, line, _row(line, gap, index_rx, code_rx)) for page, line in run]
    rows: list[dict] = []
    used: list[str] = []
    unparsed = 0
    above: list[tuple[Page, Line]] = []      # label-only lines since the last row
    taken: set[int] = set()                   # label-only lines a wrapped row took from below it
    for k, (page, line, r) in enumerate(parsed):
        if r is None:
            if k not in taken and collapse_ws(line.text):
                above.append((page, line))
            continue
        label, code, amount = r
        if code is None and code_required:
            above = []
            continue
        lines = [line]
        if not label:
            # A wrapped label: its first half is the line just above, its second the line just below.
            parts = []
            if above:
                parts.append(above[-1][1])
            nxt = k + 1
            if nxt < len(parsed) and parsed[nxt][2] is None and collapse_ws(parsed[nxt][1].text):
                parts.append(parsed[nxt][1])
                taken.add(nxt)
            label = collapse_ws(" ".join(x.text for x in parts))
            lines = parts[:1] + [line] + parts[1:]
        above = []
        if not label:
            continue
        number = 0 if spec.dash_is_zero and amount in _DASH else to_number(amount)
        if number is None:
            unparsed += 1
        cells: dict[str, object] = {d.name: None for d in defs}
        cells[spec.label], cells[value_col] = label, number
        boxes = [tuple(b) for x in lines if (b := x.bbox())]
        used += [x.id for x in lines]
        rows.append({"cells": cells, "raw": {spec.label: label, value_col: amount},
                     "source": {"page": page.no, "bbox": union_bbox(boxes) if boxes else None,
                                "line_ids": [x.id for x in lines],
                                "line": collapse_ws(" ".join(x.text for x in lines))[:400]}})
    if not rows:
        return None
    first, last = run[0][0], run[-1][0]
    allbox = union_bbox(tuple(r["source"]["bbox"]) for r in rows if r["source"].get("bbox"))
    return TableResult([d.name for d in defs], rows, first.no, last.no, allbox, None, [], unparsed,
                       method="keywords", claimed=used)   # method is a published enum: a reading by the keywords configuration
