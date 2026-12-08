"""A table printed as blocks of "label value" pairs, one block per record (fields.yaml `table_keywords` with
`block_labels`): a credit report's accounts, each printed as a small form with its labels in two or three columns.

The region runs from a line holding one of `start_words` to one holding one of `end_words`. Within it every line is
split into segments; a segment that opens with a configured label names its column, and its value is what follows the
label in the segment or, when the label stands alone, the next segment on the line if that is not itself a label. A
record ends where a column it already holds comes round again. Labels are configuration, never fixed names."""

from __future__ import annotations

import re

from ...config.models import ColumnDef, IngestionConfig, KwTable
from ...pageindex import Line, Page, union_bbox
from ...util import collapse_ws
from .normalise import to_number
from .tables import TableResult, segments


def _fold(text: str) -> str:
    return collapse_ws(re.sub(r"[^0-9a-z]+", " ", text.lower()))


def _label_of(text: str, labels: dict[str, str | None]) -> tuple[str | None, str] | None:
    """(column, the rest of the segment) when the segment opens with a label (column None: a label that belongs to no
    column); the longest label wins."""
    tokens = text.split()
    best = None
    for k in range(1, len(tokens) + 1):
        folded = _fold(" ".join(tokens[:k]))
        if folded in labels:
            best = (labels[folded], " ".join(tokens[k:]))
    return best


def _region(pages: list[Page], spec: KwTable) -> list[Line]:
    starts = [_fold(w) for w in spec.start_words]
    ends = [_fold(w) for w in spec.end_words]
    out: list[Line] = []
    on = not starts
    for p in pages:
        for line in p.content_lines():
            folded = _fold(line.text)
            if not on:
                on = any(s in folded for s in starts)
                continue
            if any(e in folded for e in ends):
                return out
            out.append(line)
    return out if on else []


def _records(lines: list[Line], labels: dict[str, str | None], patterns: dict, gap: float) -> list[dict]:
    records: list[dict] = []
    current: dict | None = None
    for line in lines:
        segs = segments(line, gap)
        i = 0
        while i < len(segs):
            hit = _label_of(segs[i].text, labels)
            i += 1
            if hit is None:
                continue
            col, value = hit
            if not value and i < len(segs) and _label_of(segs[i].text, labels) is None:
                value = segs[i].text
                i += 1
            if col is None:
                continue
            if current is None or col in current["raw"]:
                current = {"raw": {}, "lines": [], "page": line.page, "boxes": []}
                records.append(current)
            if col in patterns and value:
                m = patterns[col].search(value)
                value = m.group(1) if m else ""
            current["raw"][col] = collapse_ws(value)
            if line.id not in current["lines"]:
                current["lines"].append(line.id)
                if (b := line.bbox()):
                    current["boxes"].append(tuple(b))
    return records


def read(cfg: IngestionConfig, spec: KwTable, defs: list[ColumnDef], pages: list[Page]) -> TableResult | None:
    """The records of a block table, or None when the region holds none."""
    columns = {d.name for d in defs}
    labels: dict[str, str | None] = {_fold(p): None for p in spec.block_ignore}
    labels.update({_fold(p): col for col, phrases in spec.block_labels.items() if col in columns for p in phrases})
    patterns = {col: re.compile(rx) for col, rx in spec.block_patterns.items()}
    records = _records(_region(pages, spec), labels, patterns, cfg.routing.reading.column_gap)
    rows, unparsed, claimed = [], 0, []
    for rec in records:
        cells: dict[str, object] = {}
        for d in defs:
            r = rec["raw"].get(d.name)
            if not r:
                cells[d.name] = None
            elif d.type == "number":
                v = to_number(r)
                unparsed += v is None
                cells[d.name] = v
            else:
                cells[d.name] = r
        if sum(v not in (None, "") for v in cells.values()) < spec.block_min:
            continue
        claimed += rec["lines"]
        rows.append({"cells": cells, "raw": dict(rec["raw"]),
                     "source": {"page": rec["page"], "bbox": union_bbox(rec["boxes"]), "line_ids": rec["lines"],
                                "line": collapse_ws(" | ".join(f"{k} {v}" for k, v in rec["raw"].items()))[:400]}})
    if not rows:
        return None
    pages_used = [r["source"]["page"] for r in rows]
    return TableResult([d.name for d in defs], rows, min(pages_used), max(pages_used),
                       union_bbox(tuple(r["source"]["bbox"]) for r in rows if r["source"].get("bbox")),
                       None, [], unparsed, method="keywords", claimed=claimed)
