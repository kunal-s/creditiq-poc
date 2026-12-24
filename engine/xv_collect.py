"""XV Phase 2: Collector — reads raw values from documents for each source spec.

One CollectedValue per value extracted from one document (or one derive result).
The Combiner (xv_combine.py) groups these by period and applies the combine operation.

Design — docs/cross-verification-schema.md §2.1–§2.2:
  accept_values rule (§3.1): only accepted/in_review/extracted/classified field statuses
    count; `to_confirm` status (pending) values are still carried but flagged so the
    Comparator marks the finding incomplete.
  source_label rule (§3.2): the label shown on the finding is the printed document
    type, not the internal document type id.

`from_` path formats:
  doc_type.field_name            → simple field lookup
  doc_type.line:line_id          → financial statement line (statements.lines())
  doc_type.line_itr:line_id      → ITR computation line (statements.itr_lines())
  doc_type.table_name.col_name   → table row column; `rows` selector filters which rows
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .contracts import Evidence
from .xv_config import DERIVES, Combine, DocumentsDiffer, Grain, RowFilter, SourceRole, SourceSpec, VerificationField

ITR = "income_tax_return"

CASE_DOCUMENTS = "case_documents"
"""The source name for documents of the types people made on an appraisal (facts.CASE_DOCUMENTS)."""

if TYPE_CHECKING:
    from .contracts import CaseFacts
    from .configstore.schema import StatementsSection
    from .facts import Doc

# ---------------------------------------------------------------------------
# Output type
# ---------------------------------------------------------------------------

@dataclass
class CollectedValue:
    source_index: int
    """Index into VerificationField.sources (or members.lists)."""
    doc_type: str
    """Document type id — the source label rule uses this."""
    doc_id: str
    value: object
    """The raw value: float, str, or None."""
    evidence: list[Evidence] = field(default_factory=list)
    manual: bool = False
    """A person corrected this value."""
    pending: bool = False
    """Still waiting for review; the check using it is incomplete."""
    grain: Grain = "document"
    combine: Combine = "each"
    role: SourceRole = "judged"
    optional: bool = False
    period_key: str | None = None
    """Period this value covers: fiscal year end ('2024-03-31'), month ('2024-01'),
    return_period ('2024-03'), or None for grain=document."""
    label: str | None = None
    """The source's own label (SourceSpec.label); the document type's name when None."""
    documents_differ: DocumentsDiffer = "review"


# ---------------------------------------------------------------------------
# Path parsing
# ---------------------------------------------------------------------------

_LINE_RE = re.compile(r"^(.+)\.(line_itr|line):(.+)$")
_TABLE_COL_RE = re.compile(r"^(.+)\.([^.]+)\.([^.]+)$")
_FIELD_RE = re.compile(r"^(.+)\.([^.]+)$")


def _parse_from(path: str) -> tuple[str, str, str | None, str | None, bool]:
    """Return (doc_type, field_or_col, table, line_id, is_itr_line)."""
    m = _LINE_RE.match(path)
    if m:
        # An income tax return's lines are its computation's (statements.yaml itr_lines), however written.
        return m[1], m[3], None, m[3], m[2] == "line_itr" or m[1] == ITR
    m = _TABLE_COL_RE.match(path)
    if m:
        return m[1], m[3], m[2], None, False
    m = _FIELD_RE.match(path)
    if m:
        return m[1], m[2], None, None, False
    raise ValueError(f"cannot parse source path {path!r}")


# ---------------------------------------------------------------------------
# Period key helpers
# ---------------------------------------------------------------------------

def _period_key_year(doc: "Doc") -> str | None:
    """Financial year end for a statement or ITR document. A return is for the year before its
    assessment year (AY 2024-25: the year to 31 March 2024), as the facts place it."""
    from datetime import date

    from .statements import period_end
    from .util import assessment_year_start

    if ITR in doc.types and not getattr(doc, "period_key", None):
        ay = doc.fields.get("assessment_year")
        start = assessment_year_start(ay.value) if ay is not None else None
        if start:
            return date(start, 3, 31).isoformat()
    d = period_end(doc)
    return d.isoformat() if d else None


def _period_key_return_period(doc: "Doc") -> str | None:
    """The months a GSTR return covers: 'YYYY-MM', or 'YYYY-MM_YYYY-MM' for a quarter. A month named
    without its year ("Sep") is placed by the return's financial year."""
    from .util import period_months
    tp, fy = doc.fields.get("tax_period"), doc.fields.get("financial_year")
    if tp is None or tp.value is None:
        return None
    months = period_months(tp.value, fy.value if fy is not None else None)
    if not months:
        return None
    (y0, m0), (y1, m1) = months[0], months[-1]
    first = f"{y0:04d}-{m0:02d}"
    return first if len(months) == 1 else f"{first}_{y1:04d}-{m1:02d}"


def _shift_years(period_key: str | None, years: int) -> str | None:
    """A financial year end moved by whole years (a previous-year column read as that year's)."""
    if not period_key or not years:
        return period_key
    import calendar
    from datetime import date
    d = date.fromisoformat(period_key)
    y = d.year + years
    return date(y, d.month, min(d.day, calendar.monthrange(y, d.month)[1])).isoformat()


def _period_key_for(grain: Grain, doc: "Doc", offset: int = 0) -> str | None:
    if grain == "year":
        return _shift_years(_period_key_year(doc), offset)
    if grain == "return_period":
        return _period_key_return_period(doc)
    if grain == "document":
        return None
    # grain == "month": used only for cleansed_credits derive (not from_ lookups)
    return None


# ---------------------------------------------------------------------------
# Value extraction helpers
# ---------------------------------------------------------------------------

def _collect_simple_field(
    doc: "Doc",
    field_name: str,
) -> tuple[object, list[Evidence], bool, bool]:
    """Value + evidence + manual flag + pending flag for a simple field."""
    v = doc.fields.get(field_name)
    if v is None or v.value is None or v.value == "":
        return None, [], False, False
    return v.value, doc.evidence(v), v.manual, bool(getattr(v, "pending", False))


def _collect_statement_line(
    doc: "Doc",
    line_id: str,
    cfg: "StatementsSection",
    column: str | None = None,
) -> tuple[object, list[Evidence], bool, bool]:
    """Value for a canonical financial statement line."""
    from . import statements
    all_lines = statements.lines(doc, cfg, column=column)
    ln = all_lines.get(line_id)
    if ln is None:
        return None, [], False, False
    return ln.value, ln.evidence, ln.manual, ln.pending


def _collect_itr_line(
    doc: "Doc",
    line_id: str,
    cfg: "StatementsSection",
) -> tuple[object, list[Evidence], bool, bool]:
    """Value for an ITR income-computation line."""
    from . import statements
    itr = statements.itr_lines(doc, cfg)
    ln = itr.get(line_id)
    if ln is None:
        return None, [], False, False
    return ln.value, ln.evidence, ln.manual, ln.pending


def _collect_table_rows(
    doc: "Doc",
    table: str,
    col_name: str,
    rows_selector: str | None,
    cfg: "StatementsSection",
    only: RowFilter | None = None,
) -> list[tuple[object, list[Evidence], bool, bool]]:
    """Values from table rows, optionally filtered by a row selector in statements.yaml and by a
    named row filter (verification_fields.yaml `filters`)."""
    from . import statements as stmts
    selector = None
    if rows_selector:
        selector = getattr(cfg, rows_selector, None)
    out = []
    for row in doc.rows(table):
        if only is not None:
            cell = row.get(only.column)
            if not only.keeps(cell.value if cell is not None else None):
                continue
        if selector is not None:
            label_cell = row.get(selector.label or "particulars")
            if label_cell is None or not stmts.matches(selector, str(label_cell.value or "")):
                continue
        cell = row.get(col_name)
        if cell is None or cell.value is None:
            continue
        try:
            val = float(str(cell.value).replace(",", ""))
        except (ValueError, TypeError):
            val = cell.value
        # Apply unit scale once per doc (all rows share the same unit)
        if isinstance(val, float):
            val = val * stmts.unit_scale(doc)
        out.append((val, doc.evidence(cell), cell.manual, bool(getattr(cell, "pending", False))))
    return out


# ---------------------------------------------------------------------------
# Derive implementations
# ---------------------------------------------------------------------------

def _derive_pan_from_gstin(value: object) -> object:
    """Extract PAN from GSTIN: characters 3-12 (1-indexed), i.e. chars [2:12]."""
    if not isinstance(value, str) or len(value) < 12:
        return None
    return value[2:12]


TRANSFORMS = {"pan_from_gstin": _derive_pan_from_gstin}
"""The function of each transform derive (xv_config.DERIVES kind transform)."""


def _apply_derive(derive: str, value: object) -> object:
    """Apply a named transform to a collected value."""
    return TRANSFORMS[derive](value)


# ---------------------------------------------------------------------------
# Main collection function
# ---------------------------------------------------------------------------

def collect_source(
    spec: SourceSpec,
    source_index: int,
    docs_by_type: "dict[str, list[Doc]]",
    cfg: "StatementsSection",
    filters: "dict[str, RowFilter] | None" = None,
) -> list[CollectedValue]:
    """Collect all values for one SourceSpec from the available documents.

    A derive computed from the case's facts (DERIVES kind case_facts: bank credits, recurring
    instalments) gives nothing here: the runner supplies its values.
    """
    if not spec.enabled:
        return []
    if spec.derive and DERIVES[spec.derive].kind == "case_facts":
        return []

    # --- from_ sources ---
    if spec.from_ is None:
        return []

    doc_type, field_or_col, table, line_id, is_itr = _parse_from(spec.from_)
    docs = docs_by_type.get(doc_type, [])
    results: list[CollectedValue] = []
    only = (filters or {}).get(spec.only) if spec.only else None
    if spec.only and only is None:
        raise ValueError(f"source {spec.from_}: only: {spec.only!r} names no filter")
    tags = {"label": spec.label, "documents_differ": spec.documents_differ}

    for doc in docs:
        # A document of a type made on the appraisal answers to case_documents under its own type.
        seen_as = doc.types[0] if doc.case_type else doc_type
        if line_id is not None:
            # Statement line or ITR line
            if is_itr:
                val, evid, manual, pending = _collect_itr_line(doc, line_id, cfg)
            else:
                val, evid, manual, pending = _collect_statement_line(
                    doc, line_id, cfg, column=spec.column
                )
            if val is None:
                continue
            if spec.derive:
                val = _apply_derive(spec.derive, val)
                if val is None:
                    continue
            period = _period_key_for(spec.grain, doc, spec.period_offset)
            results.append(CollectedValue(
                source_index=source_index, doc_type=seen_as, doc_id=doc.id,
                value=val, evidence=evid, manual=manual, pending=pending,
                grain=spec.grain, combine=spec.combine, role=spec.role,
                optional=spec.optional, period_key=period, **tags,
            ))

        elif table is not None:
            # Table column, optionally filtered by rows selector
            rows = _collect_table_rows(doc, table, field_or_col, spec.rows, cfg, only)
            period = _period_key_for(spec.grain, doc, spec.period_offset)
            for val, evid, manual, pending in rows:
                if val is None:
                    continue
                if spec.derive:
                    val = _apply_derive(spec.derive, val)
                    if val is None:
                        continue
                results.append(CollectedValue(
                    source_index=source_index, doc_type=seen_as, doc_id=doc.id,
                    value=val, evidence=evid, manual=manual, pending=pending,
                    grain=spec.grain, combine=spec.combine, role=spec.role,
                    optional=spec.optional, period_key=period, **tags,
                ))

        else:
            # Simple field
            val, evid, manual, pending = _collect_simple_field(doc, field_or_col)
            if val is None:
                continue
            if spec.derive:
                val = _apply_derive(spec.derive, val)
                if val is None:
                    continue
            period = _period_key_for(spec.grain, doc, spec.period_offset)
            results.append(CollectedValue(
                source_index=source_index, doc_type=seen_as, doc_id=doc.id,
                value=val, evidence=evid, manual=manual, pending=pending,
                grain=spec.grain, combine=spec.combine, role=spec.role,
                optional=spec.optional, period_key=period, **tags,
            ))

    return results


def collect_field(
    vf: VerificationField,
    docs_by_type: "dict[str, list[Doc]]",
    cfg: "StatementsSection",
    filters: "dict[str, RowFilter] | None" = None,
) -> list[CollectedValue]:
    """Collect values for all sources of a scalar verification field."""
    out: list[CollectedValue] = []
    for i, spec in enumerate(vf.sources):
        out.extend(collect_source(spec, i, docs_by_type, cfg, filters))
    return out


def docs_by_type(docs: "list[Doc]") -> "dict[str, list[Doc]]":
    """Index documents by each of their types, and those of types made on the appraisal by case_documents."""
    index: dict[str, list] = {}
    for doc in docs:
        for t in doc.types:
            index.setdefault(t, []).append(doc)
        if doc.case_type:
            index.setdefault(CASE_DOCUMENTS, []).append(doc)
    return index
