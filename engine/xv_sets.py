"""XV Phase 6: Set field evaluator.

Evaluates set-kind verification fields (VF-09 directors, VF-10 accounts,
VF-11 obligations). The main steps:

  1. Collect member lists from each list spec.
  2. Build the person/entity universe: for each document, extract one member
     per row (identified by match_on keys).
  3. Match across sources:
     - Exact key match (DIN or account number) wins first.
     - Name fallback uses global best-pairing (Hungarian algorithm if scipy
       is available, greedy otherwise) so "Alok Raj" and "Lehen Zehra" are
       never matched to each other.
  4. For matched members, compare each attribute (DIN, PAN, name, amount)
     using the attribute's CompareSpec.
  5. Report discrepancies per the field's report spec.

Returns a SetResult with the matched universe and per-attribute compare results.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .xv_config import CompositeKey, RowFilter, VerificationField

if TYPE_CHECKING:
    from .configstore.schema import StatementsSection, Tolerance
    from .facts import Doc
    from .xv_collect import CollectedValue
    from .xv_compare import CompareResult


# ---------------------------------------------------------------------------
# Member representation
# ---------------------------------------------------------------------------

@dataclass
class MemberValue:
    """One extracted value for a member (key or attribute)."""
    source_index: int
    list_index: int
    doc_type: str
    doc_id: str
    value: object
    manual: bool = False
    pending: bool = False
    evidence: list = field(default_factory=list)


@dataclass
class Member:
    """One entity (director, account, lender) matched across sources."""
    canonical_name: str
    """The best name for display: the first value found across all sources."""
    keys: dict[str, list[MemberValue]] = field(default_factory=dict)
    """Key values by key name (din, pan, account_number, lender)."""
    attributes: dict[str, list[MemberValue]] = field(default_factory=dict)
    """Attribute values by attribute name, across all sources."""
    list_sources: set[int] = field(default_factory=set)
    """Which list specs this member appeared in (by list index)."""
    rows: list["MemberRow"] = field(default_factory=list)
    """The document rows (or documents) this member was read from."""


@dataclass
class MemberRow:
    """One entry of a member list: a table row, or a document when the list is a document's field."""
    list_index: int
    doc_type: str
    doc_id: str
    keys: dict[str, object]
    table: str | None = None
    row: int | None = None
    evidence: list = field(default_factory=list)
    values: dict[str, object] = field(default_factory=dict)
    """Attribute values a derived row brings, by derive name (no document to read them from)."""


@dataclass
class AttributeCompare:
    attribute: str
    outcome: str
    """'pass', 'fail', 'missing', 'skip'."""
    values: list[tuple[str, object]] = field(default_factory=list)
    """(source_label, value) pairs."""
    gap_pct: float | None = None
    result: "CompareResult | None" = None
    """The comparison itself: each source's value, its evidence and whether it differs."""


@dataclass
class MemberResult:
    member: Member
    attributes: list[AttributeCompare] = field(default_factory=list)
    missing_from: list[int] = field(default_factory=list)
    """List indices where this member is absent."""
    is_gap: bool = False


@dataclass
class SetResult:
    field_id: str
    members: list[MemberResult] = field(default_factory=list)
    outcome: str = "pass"
    """'pass', 'fail', 'missing'."""
    lists_on_file: list[int] = field(default_factory=list)
    """The lists (by index) whose documents are on file, in configured order."""


_HONORIFIC = re.compile(r"\s*(?:mr|mrs|ms|miss|shri|sri|smt|kumari|dr|late)\b\.?\s", re.IGNORECASE)


def _same_identifier(a: str, b: str) -> bool:
    """One identifier however it is printed: "6020 1088 4731" is account 602010884731."""
    def bare(s: str) -> str:
        return re.sub(r"[^0-9A-Z]", "", s.upper())

    return bool(bare(a)) and bare(a) == bare(b)


def _number(value: object) -> float | None:
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Name similarity helper
# ---------------------------------------------------------------------------

def _sim(a: str, b: str) -> float:
    from .names import similarity
    return similarity(str(a or ""), str(b or ""))


# ---------------------------------------------------------------------------
# Global best-pairing (Hungarian algorithm / greedy fallback)
# ---------------------------------------------------------------------------

def _best_pairing(a_names: list[str], b_names: list[str], threshold: float) -> list[tuple[int, int]]:
    """Return index pairs (i, j) such that a_names[i] ~ b_names[j] >= threshold.

    Attempts the Hungarian algorithm for optimal assignment; falls back to
    greedy (sort by similarity desc, assign greedily) when scipy is absent.
    The Hungarian algorithm ensures "Alok Raj" maps to "Alok Raj" and
    "Lehen Zehra" maps to "Lehen Zehra", never cross-matched.
    """
    if not a_names or not b_names:
        return []
    # Build similarity matrix
    matrix = [[_sim(a, b) for b in b_names] for a in a_names]
    try:
        from scipy.optimize import linear_sum_assignment
        import numpy as np
        cost = np.array([[-matrix[i][j] for j in range(len(b_names))]
                         for i in range(len(a_names))])
        row_ind, col_ind = linear_sum_assignment(cost)
        return [(int(i), int(j)) for i, j in zip(row_ind, col_ind)
                if matrix[i][j] >= threshold]
    except ImportError:
        # Greedy: sort all (i,j) pairs by similarity descending
        pairs = sorted(
            ((i, j, matrix[i][j]) for i in range(len(a_names)) for j in range(len(b_names))),
            key=lambda t: -t[2],
        )
        used_a: set[int] = set()
        used_b: set[int] = set()
        result = []
        for i, j, sim in pairs:
            if sim < threshold:
                break
            if i not in used_a and j not in used_b:
                result.append((i, j))
                used_a.add(i)
                used_b.add(j)
        return result


# ---------------------------------------------------------------------------
# Column → match_on key resolution
# ---------------------------------------------------------------------------

def _col_to_match_key(col: str, match_on: list[str]) -> str:
    """Map a document field/column name to the appropriate match_on key.

    Rules (first match wins):
      1. Exact match (e.g. 'name' → 'name', 'lender' → 'lender').
      2. col ends with '_name' and 'name' is in match_on → 'name'
         (handles 'person_name', 'company_name', etc.)
      3. Any match_on key that col contains or that contains col
         (handles 'lender_name' → 'lender' because 'lender' ⊂ 'lender_name').
      4. Fallback: return col unchanged.
    """
    if col in match_on:
        return col
    if col.endswith("_name") and "name" in match_on:
        return "name"
    for key in match_on:
        if key in col or col in key:
            return key
    return col


# ---------------------------------------------------------------------------
# Collecting member rows from documents
# ---------------------------------------------------------------------------

def composite_value(key: CompositeKey, read: "Callable[[str], object]") -> str | None:
    """A composite key's value from a row (or a document): each part from the first of its columns
    present, normalised, the parts joined; None when a part is missing."""
    from .names import normalise_name
    parts = []
    for part in key.parts:
        raw = next((v for c in part.columns if (v := read(c)) not in (None, "")), None)
        if raw is None:
            return None
        if part.normalise == "name":
            text = normalise_name(str(raw)).upper()
        else:
            text = re.sub(r"[^0-9A-Z]", "", str(raw).upper())
        if part.last:
            text = re.sub(r"[^0-9A-Z]", "", text)[-part.last:]
        if not text:
            return None
        parts.append(text)
    return "|".join(parts)


def _collect_member_rows(
    spec: "VerificationField",
    docs: "list[Doc]",
    cfg: "StatementsSection",
    filters: "dict[str, RowFilter] | None" = None,
    keys: "dict[str, CompositeKey] | None" = None,
) -> list[MemberRow]:
    """One MemberRow per table row (or document) of each enabled list: the rows a list's `only`
    filter keeps, each with its match keys, composite keys (`keys`) made from their parts."""
    rows = []
    if spec.members is None:
        return rows
    composite = {k: v for k, v in (keys or {}).items() if k in spec.members.match_on}

    def cell_value(c) -> object:
        return c.value if c is not None else None
    for list_idx, lst in enumerate(spec.members.lists):
        if not lst.enabled:
            continue
        if lst.from_ is None:
            continue  # complex derive — injected by Phase 7

        # Parse: "doc_type.table.column" or "doc_type.field"
        parts = lst.from_.split(".")
        if len(parts) == 3:
            doc_type, table, col = parts
        elif len(parts) == 2:
            doc_type, col = parts
            table = None
        else:
            continue

        from .xv_collect import docs_by_type as _dbt
        match_on = [k for k in spec.members.match_on if k not in composite]
        only = (filters or {}).get(lst.only) if lst.only else None
        if lst.only and only is None:
            raise ValueError(f"list {lst.from_}: only: {lst.only!r} names no filter")
        for doc in _dbt(docs).get(doc_type, []):
            if table:
                for row_index, row in enumerate(doc.rows(table)):
                    cell = row.get(col)
                    if cell is None or cell.value in (None, ""):
                        continue
                    if only is not None and not only.keeps(cell_value(row.get(only.column))):
                        continue
                    member_row: dict[str, object] = {}
                    # Collect any match_on keys present in this table row
                    for key in match_on:
                        kv = row.get(key)
                        if kv and kv.value not in (None, ""):
                            member_row[key] = kv.value
                    # A composite key from the row's columns, else the document's fields.
                    for name, ck in composite.items():
                        value = composite_value(ck, lambda c, row=row, doc=doc: cell_value(row.get(c))
                                                if row.get(c) is not None else cell_value(doc.fields.get(c)))
                        if value:
                            member_row[name] = value
                    # Add the target column under its resolved match_on key
                    mk = _col_to_match_key(col, match_on)
                    if mk not in member_row and cell.value not in (None, ""):
                        member_row[mk] = cell.value
                    rows.append(MemberRow(list_idx, doc_type, doc.id, member_row, table, row_index,
                                          doc.evidence(cell)))
            else:
                # Document-level field (e.g. sanction_letter.lender_name)
                v = doc.fields.get(col)
                if v is None or v.value in (None, ""):
                    continue
                mk = _col_to_match_key(col, match_on)
                member_row = {mk: v.value}
                for key in match_on:
                    if key == mk:
                        continue
                    kv = doc.fields.get(key)
                    if kv and kv.value not in (None, ""):
                        member_row[key] = kv.value
                for name, ck in composite.items():
                    value = composite_value(ck, lambda c, doc=doc: cell_value(doc.fields.get(c)))
                    if value:
                        member_row[name] = value
                rows.append(MemberRow(list_idx, doc_type, doc.id, member_row, evidence=doc.evidence(v)))
    return rows


# ---------------------------------------------------------------------------
# Member universe: group rows into Member objects
# ---------------------------------------------------------------------------

def _build_universe(
    spec: "VerificationField",
    rows: list[MemberRow],
    threshold: float,
    same: "dict[str, Callable[[str, str], bool]] | None" = None,
) -> list[Member]:
    """Group raw rows into a universe of matched Member objects. `same` names the keys matched by
    a rule rather than exactly ("TIDEWATER FIN" is "Tidewater Finance Limited" as a lender)."""
    members: list[Member] = []
    match_on = spec.members.match_on if spec.members else []

    for entry in rows:
        list_idx, doc_type, doc_id, row = entry.list_index, entry.doc_type, entry.doc_id, entry.keys
        # Try to find an existing member this row belongs to
        matched_member = None

        # 1. Exact key match (non-name keys first)
        for key in match_on:
            if key == "name":
                continue
            val = row.get(key)
            if val is None:
                continue
            matches = (same or {}).get(key) or _same_identifier
            for m in members:
                existing = m.keys.get(key, [])
                if any(matches(str(e.value or ""), str(val)) for e in existing):
                    matched_member = m
                    break
            if matched_member:
                break

        # 2. Name fallback using best-pairing
        if matched_member is None and "name" in match_on:
            row_name = str(row.get("name") or "")
            if row_name:
                # Compare against all existing members' canonical names
                existing_names = [m.canonical_name for m in members]
                pairs = _best_pairing([row_name], existing_names, threshold)
                if pairs:
                    matched_member = members[pairs[0][1]]

        if matched_member is None:
            # Create a new member
            canonical = str(row.get("name") or next(iter(row.values()), ""))
            matched_member = Member(canonical_name=canonical)
            members.append(matched_member)

        # Populate keys
        for key in match_on:
            val = row.get(key)
            if val is not None:
                mv = MemberValue(
                    source_index=list_idx, list_index=list_idx,
                    doc_type=doc_type, doc_id=doc_id, value=val,
                )
                matched_member.keys.setdefault(key, []).append(mv)
        name = row.get("name")
        if name and _HONORIFIC.match(matched_member.canonical_name) and not _HONORIFIC.match(str(name)):
            # A spelling without "Mr." or "Smt." names the member, wherever it was read first.
            matched_member.canonical_name = str(name)

        matched_member.list_sources.add(list_idx)
        matched_member.rows.append(entry)

    return members


# ---------------------------------------------------------------------------
# Attribute comparison per member
# ---------------------------------------------------------------------------

def _compare_attribute(
    attribute_name: str,
    spec: "VerificationField",
    member: Member,
    docs: "list[Doc]",
    tolerances: "dict[str, Tolerance]",
    cfg: "StatementsSection",
) -> AttributeCompare:
    """Compare one attribute of one member across that member's own sources: the rows it was read
    from, or, where it was read from a document's field, the rows of that document's table."""
    attr_spec = spec.attributes.get(attribute_name)
    if attr_spec is None:
        return AttributeCompare(attribute=attribute_name, outcome="skip")

    by_id = {d.id: d for d in docs}
    cmp_spec = attr_spec.compare
    numeric = cmp_spec.method == "amount" or attr_spec.combine == "sum"
    # (document type, value, evidence) from each source, one value per source when summed.
    values: list[tuple[str, object, list]] = []
    for src in attr_spec.sources:
        found: list[tuple[str, object, list]] = []
        derive = None if isinstance(src, str) else src.derive
        src_path = src if isinstance(src, str) else (src.from_ or "")
        if derive:
            # A derive: the value its derived rows brought (the bank's typical instalment).
            found = [(r.doc_type, r.values[derive], r.evidence) for r in member.rows if derive in r.values]
        else:
            parts = src_path.split(".")
            if len(parts) == 3:
                doc_type, table, col = parts
            elif len(parts) == 2:
                doc_type, col = parts
                table = None
            else:
                continue
            for doc_id in dict.fromkeys(r.doc_id for r in member.rows if r.doc_type == doc_type):
                doc = by_id.get(doc_id)
                if doc is None:
                    continue
                if table is None:
                    v = doc.fields.get(col)
                    if v and v.value not in (None, ""):
                        found.append((doc_type, v.value, doc.evidence(v)))
                    continue
                own = [r.row for r in member.rows if r.doc_id == doc_id and r.table == table and r.row is not None]
                doc_level = any(r.doc_id == doc_id and r.table is None for r in member.rows)
                table_rows = doc.rows(table)
                picked = own if own else (range(len(table_rows)) if doc_level else [])
                for i in picked:
                    cell = table_rows[i].get(col) if i < len(table_rows) else None
                    if cell and cell.value not in (None, ""):
                        found.append((doc_type, cell.value, doc.evidence(cell)))
        if numeric:
            # An amount that cannot be read is left out, not counted as nothing.
            found = [(t, n, e) for t, v, e in found if (n := _number(v)) is not None]
        if attr_spec.combine == "sum" and found:
            found = [(found[0][0], sum(v for _, v, _ in found), [e for _, _, ev in found for e in ev])]
        values += found

    if not values:
        return AttributeCompare(attribute=attribute_name, outcome="missing")

    from .xv_combine import CombinedValue
    from .xv_compare import compare_window
    combined_vals = [
        CombinedValue(source_index=i, doc_type=dt, period_key=None, value=v, evidence=ev, grain="document")
        for i, (dt, v, ev) in enumerate(values)
    ]
    result = compare_window(combined_vals, cmp_spec, tolerances)
    return AttributeCompare(
        attribute=attribute_name,
        outcome=result.outcome,
        values=[(dt, v) for dt, v, _ in values],
        gap_pct=result.gap_pct,
        result=result,
    )


# ---------------------------------------------------------------------------
# Main set evaluator
# ---------------------------------------------------------------------------

def evaluate_set(
    vf: "VerificationField",
    docs: "list[Doc]",
    cfg: "StatementsSection",
    tolerances: "dict[str, Tolerance]",
    name_threshold: float = 0.85,
    injected: "list[MemberRow] | tuple[MemberRow, ...]" = (),
    same: "dict[str, Callable[[str, str], bool]] | None" = None,
    filters: "dict[str, RowFilter] | None" = None,
    keys: "dict[str, CompositeKey] | None" = None,
) -> SetResult:
    """Evaluate a set-kind verification field (VF-09, VF-10, VF-11). `injected`: the rows of the
    lists a derive makes (the bank's recurring instalments), which no document is read for."""
    result = SetResult(field_id=vf.id)
    if not vf.enabled or vf.kind != "set" or vf.members is None:
        return result

    # Collect member rows
    rows = _collect_member_rows(vf, docs, cfg, filters, keys) + list(injected)
    if not rows:
        result.outcome = "missing"
        return result

    # A list whose document is not on file says nothing about who is missing from it.
    with_data = {row.list_index for row in rows}
    result.lists_on_file = sorted(with_data)
    if len(with_data) < 2:
        result.outcome = "missing"
        return result
    members = _build_universe(vf, rows, name_threshold, same)
    # A list that need not name every member (instalments for a cash credit) does not make a gap.
    complete = {i for i in with_data if vf.members.lists[i].complete}

    report = vf.members.report
    if isinstance(report, str):
        report = [report]
    side_of = {i: lst.side for i, lst in enumerate(vf.members.lists)}
    sides_on_file = {side_of[i] for i in with_data}

    any_gap = False
    for member in members:
        mr = MemberResult(member=member)
        missing = sorted(complete - member.list_sources)
        sides = {side_of[i] for i in member.list_sources}
        gap = ("missing_from_a_list" in report and bool(missing)) or (
            "declared_without_statement" in report and "declared" in sides and "evidenced" not in sides) or (
            "statement_not_declared" in report and "evidenced" in sides and "declared" not in sides
            and "declared" in sides_on_file)
        if gap:
            mr.missing_from = missing
            mr.is_gap = True
            any_gap = True

        # Compare attributes
        for attr_name in vf.attributes:
            ac = _compare_attribute(attr_name, vf, member, docs, tolerances, cfg)
            mr.attributes.append(ac)
            if ac.outcome == "fail":
                any_gap = True

        result.members.append(mr)

    result.outcome = "fail" if any_gap else "pass"
    return result
