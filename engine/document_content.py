"""One document's content for the case assistant (board task 5): what the document is, or that it is not identified;
its fields with their pages and whether each is confirmed; its extra data; its figures as statement lines by year; and
its page text.

The engine keeps no copy of page text: it is read from the document service's own page store (ingest_client
`page_text`), up to the pages and characters set in config/app.yaml `document_content`. The figures of an identified
statement are its statement lines (engine/statements.py, as the spread reads them); a document that is not identified,
or whose tables gave none, has its lines matched in that page text by the same configured wordings, and every figure
found that way is not confirmed. A line with no amount in any year is left out. A section total the ratios use
(current assets, current liabilities) is the one the document prints; else the sum of all its parts, as the spread has
it; else the sum of the parts read, not confirmed and labelled as added from its parts. A bank statement also has its
entries added up month by month (credits, debits, the balance on each month's last entry and, for a reader who may see
the bank conduct analysis, the cheques returned). Read-only: nothing here is stored and no check uses it.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from . import config, facts, reads, statements
from .configstore import reader
from .contracts.common import Evidence
from .contracts.document_content import (
    ContentField,
    ContentPage,
    ContentPair,
    ContentStatus,
    ContentTable,
    DocumentContent,
    DocumentFigures,
    DocumentMonths,
    FigureCell,
    FigureColumn,
    FigureRow,
    MonthFlow,
)
from .ingest_client import IngestError, get_client
from .util import month_label

#: The statement's comparative column (config/statements.yaml `column` is its own year).
COMPARATIVE = "previous_period"
#: Used when config/app.yaml names no limits.
DEFAULT_MAX_PAGES = 15
DEFAULT_MAX_CHARS = 24000
#: After a line's label when a year's amount is a section total the engine added up from the parts read.
ADDED_FROM_PARTS = "added from its parts"

_CELL = re.compile(r"^(\w+)\[(\d+)\]\.(\w+)$")
_LABEL_COLUMNS = ("particulars", "description", "label", "item", "name", "head")
_AMOUNT = re.compile(r"^\(?-?[₹]?\d[\d,]*(?:\.\d+)?\)?$")
_NIL = {"-", "–", "—", "nil"}
_UNIT = re.compile(r"\b(?:in|rs\.?|inr|₹)\s+(?:in\s+)?(lakhs?|lacs?|crores?|thousands?|millions?)\b", re.IGNORECASE)


def limits() -> tuple[int, int]:
    """The most pages and characters of page text one read returns (config/app.yaml `document_content`)."""
    cfg = config.load_app_config().get("document_content") or {}
    return int(cfg.get("max_pages", DEFAULT_MAX_PAGES)), int(cfg.get("max_chars", DEFAULT_MAX_CHARS))


def build(conn: sqlite3.Connection, root: Path, case_id: str, document_id: str, client=None, *,
          returns: bool = False) -> DocumentContent | None:
    """The document's content, or None when the case has no such document (or its file was taken off the case).
    `returns`: the reader may see the bank conduct analysis, so a bank statement's months count its returned cheques."""
    from . import case_types
    from .pipeline import effective_types

    row = conn.execute(
        """SELECT d.*, f.original_name, f.sha256 FROM documents d JOIN files f ON f.id = d.file_id
           WHERE d.id = ? AND d.case_id = ? AND f.status <> 'removed'""", (document_id, case_id)).fetchone()
    if row is None:
        return None
    names = {t.id: t.name for t in reader.load_document_types(root).types}
    names.update(case_types.names(conn, case_id))
    types = effective_types(row)
    type_names = [names.get(t, t.replace("_", " ")) for t in types]
    identified = bool(types)
    page_nos = sorted({int(p["n"]) for p in json.loads(row["pages"] or "[]") if "n" in p}) or list(
        range(row["page_from"], row["page_to"] + 1))
    pages, page_text = _page_text(client or get_client(), case_id, row["sha256"], page_nos)
    extra = json.loads(row["extra"]) if row["extra"] else {}
    return DocumentContent(
        case_id=case_id, document_id=document_id,
        document=f"{' + '.join(type_names) or 'Not identified'} ({row['original_name']})",
        identified=identified, types=types, type_names=type_names, file_id=row["file_id"],
        file_name=row["original_name"], page_from=row["page_from"], page_to=row["page_to"], status=row["status"],
        fields=_fields(conn, case_id, document_id, identified),
        pairs=[ContentPair(label=p["label"], value=" | ".join(p["values"]), page=p["page"])
               for p in sorted(extra.get("pairs") or [], key=lambda p: p["page"])],
        tables=[ContentTable(page=t["page"], description=t.get("description"), columns=list(t.get("columns") or []),
                             rows=[list(r) for r in t["rows"]])
                for t in sorted(extra.get("tables") or [], key=lambda t: t["page"])],
        figures=_figures(conn, root, case_id, document_id, identified, pages),
        months=_months(conn, root, case_id, document_id, returns) if "bank_statement" in types else DocumentMonths(),
        pages=pages, page_text=page_text,
    )


# --- Page text ---


def _page_text(client, case_id: str, sha256: str, page_nos: list[int]) -> tuple[list[ContentPage], str]:
    """The document's pages from the document service, cut to the configured limits."""
    max_pages, max_chars = limits()
    wanted = page_nos[:max_pages]
    try:
        got = client.page_text(case_id, sha256, wanted[0], wanted[-1]) if wanted else []
    except IngestError:
        return [], "unavailable"
    by_no = {int(p["page"]): str(p.get("text") or "") for p in got}
    out: list[ContentPage] = []
    cut, used = len(page_nos) > len(wanted), 0
    for no in wanted:
        if no not in by_no:
            continue
        text = by_no[no]
        room = max_chars - used
        if room <= 0:
            cut = True
            break
        if len(text) > room:
            text, cut = text[:room], True
        out.append(ContentPage(page=no, text=text))
        used += len(text)
    if not out:
        return [], "none"
    return out, "cut" if cut else "complete"


# --- Fields ---


def _words(name: str) -> str:
    return name.replace("_", " ").strip().capitalize()


def _printed(v) -> str:
    """A value as the document prints it: a person's correction, else the printed text, else the value read."""
    value = v.corrected_value if v.status == "corrected" and v.corrected_value is not None else None
    if value is None and v.raw not in (None, ""):
        return str(v.raw)
    value = v.value if value is None else value
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value)


def _status(statuses, identified: bool) -> ContentStatus:
    return "confirmed" if identified and all(s in ("accepted", "corrected") for s in statuses) else "not_confirmed"


def _fields(conn: sqlite3.Connection, case_id: str, document_id: str, identified: bool) -> list[ContentField]:
    """Each field read from the document, and each row of its tables as one line, in the order they were read."""
    values = [v for v in reads.field_values(conn, case_id, document_id) if v.status not in ("missing", "rejected")]
    out: list[ContentField] = []
    rows: dict[tuple[str, int], dict[str, object]] = {}
    for v in values:
        m = _CELL.match(v.field)
        if m:
            rows.setdefault((m[1], int(m[2])), {})[m[3]] = v
            continue
        out.append(ContentField(field=v.field, label=v.label or _words(v.field), value=_printed(v),
                                page=v.evidence.page if v.evidence else None,
                                line=v.evidence.line if v.evidence else None, status=_status([v.status], identified)))
    for (table, n), cells in sorted(rows.items()):
        label_col = next((c for c in _LABEL_COLUMNS if c in cells), None) or next(
            (c for c, v in cells.items() if isinstance(v.value, str) and not _AMOUNT.match(v.value.strip())), None)
        first = next(iter(cells.values()))
        out.append(ContentField(
            field=f"{table}[{n}]", table=_words(table),
            label=_printed(cells[label_col]) if label_col else _words(table),
            value="; ".join(f"{_words(c)}: {_printed(v)}" for c, v in cells.items() if c != label_col),
            page=first.evidence.page if first.evidence else None, line=first.evidence.line if first.evidence else None,
            status=_status([v.status for v in cells.values()], identified)))
    return out


# --- A bank statement's months ---


def _statement_rows(conn: sqlite3.Connection, root: Path, case_id: str, document_id: str,
                    returns: bool) -> list[tuple[facts.Txn, str | None]]:
    """The document's statement entries as the case's bank figures read them, each with its label's category when
    `returns` (the reader may see the conduct analysis), else None."""
    from . import cases

    case = cases.get_case(conn, case_id)
    if case is None:
        return []
    if returns:
        inputs, finals, _, _ = facts.labelled_statement(conn, root, case)
        categories: list[str | None] = [f.category for f in finals]
    else:
        inputs = facts.statement_inputs(conn, root, case)
        categories = [None] * len(inputs.txns)
    return [(t, c) for t, c in zip(inputs.txns, categories) if t.doc.id == document_id]


def _month(key: tuple[int, int], entries: list[tuple[facts.Txn, str | None]], pending: set[int], descending: bool,
           returns: bool) -> MonthFlow:
    from .bank_conduct import RETURN_DEBIT

    pages = [e.page for t, _ in entries for e in t.evidence[:1] if e.page]
    # The month's last entry in the statement's own order: a statement printed newest first lists a day's last entry first.
    printed = [t for t, _ in entries if t.balance is not None]
    last = max(printed, key=lambda t: (t.date, -t.seq if descending else t.seq), default=None)
    return MonthFlow(
        month=f"{key[0]}-{key[1]:02d}", label=month_label(key),
        credits=round(sum(t.credit for t, _ in entries), 2), credit_count=sum(1 for t, _ in entries if t.credit),
        debits=round(sum(t.debit for t, _ in entries), 2), debit_count=sum(1 for t, _ in entries if t.debit),
        closing_balance=last.balance if last else None, closing_date=last.date.isoformat() if last else None,
        closing_page=last.evidence[0].page if last and last.evidence else None,
        first_page=min(pages, default=None), last_page=max(pages, default=None),
        returned_cheques=sum(1 for _, c in entries if c == RETURN_DEBIT) if returns else None,
        status="not_confirmed" if any(t.seq in pending for t, _ in entries) else "confirmed",
    )


def _months(conn: sqlite3.Connection, root: Path, case_id: str, document_id: str, returns: bool) -> DocumentMonths:
    """A bank statement's entries month by month, oldest first: the sum and the count of its credits and of its debits,
    the balance printed on each month's last entry with its page, and (when `returns`) the cheques returned unpaid. A
    month is confirmed only when no cell of its entries is still waiting for review."""
    rows = _statement_rows(conn, root, case_id, document_id, returns)
    dated = [(t, c) for t, c in rows if t.date]
    if not dated:
        return DocumentMonths(undated=len(rows))
    table = rows[0][0].doc.rows("transactions")
    pending = {i for i, cells in enumerate(table) if any(v.pending for v in cells.values())}
    by_month: dict[tuple[int, int], list[tuple[facts.Txn, str | None]]] = {}
    for t, c in dated:
        by_month.setdefault((t.date.year, t.date.month), []).append((t, c))
    in_order = [t.date for t, _ in sorted(dated, key=lambda e: e[0].seq)]
    descending = in_order[0] > in_order[-1]
    return DocumentMonths(source="transactions", undated=len(rows) - len(dated),
                          rows=[_month(k, by_month[k], pending, descending, returns) for k in sorted(by_month)])


# --- Figures ---


def _row_order(cfg) -> list[str]:
    from .spread import BALANCE_SHEET, PROFIT_AND_LOSS

    return list(dict.fromkeys(PROFIT_AND_LOSS + BALANCE_SHEET + list(cfg.lines) + list(cfg.derived)))


def _label(key: str) -> str:
    from .policy import INPUT_LABELS

    return INPUT_LABELS.get(key) or _words(key)


def _cell(line: statements.Line | None, period: str, confirmed: bool, note: str | None = None) -> FigureCell:
    if line is None:
        return FigureCell(period=period)
    ev = line.evidence[0] if line.evidence else None
    value = round(line.value, 4)
    return FigureCell(period=period, value=int(value) if float(value).is_integer() else value, printed=line.raw, page=ev.page if ev else None,
                      line=ev.line if ev else None,
                      status="confirmed" if confirmed and not line.pending else "not_confirmed", note=note)


def _has_amount(line: statements.Line | None) -> bool:
    """Whether the line gives an amount from the document: not missing, not a nil standing for a line the document does
    not print (absent_is_nil), and, for a sum, with at least one part that gives one."""
    if line is None or line.not_printed:
        return False
    return any(_has_amount(p.line) for p in line.parts) if line.parts else True


def _rows(columns: list[dict[str, statements.Line]], periods: list[FigureColumn], cfg, confirmed: bool,
          notes: list[dict[str, str]] | None = None) -> list[FigureRow]:
    """A row for each line with an amount in at least one year; a line no year gives an amount for is left out."""
    notes = notes or [{} for _ in columns]
    out: list[FigureRow] = []
    for k in _row_order(cfg):
        if not any(_has_amount(c.get(k)) for c in columns):
            continue
        cells = [_cell(c.get(k), p.label, confirmed, n.get(k)) for c, p, n in zip(columns, periods, notes)]
        label = f"{_label(k)} ({ADDED_FROM_PARTS})" if any(cell.note for cell in cells) else _label(k)
        out.append(FigureRow(key=k, label=label, cells=cells))
    return out


def _section_totals(cfg) -> list[str]:
    """The sections whose total is itself a statement line (current assets, current liabilities): config/statements.yaml
    `sections` that are also `lines` or `derived`."""
    return [name for secs in (cfg.sections or {}).values() for name in secs if name in cfg.lines or name in cfg.derived]


def _parts_note(read: list[str], unread: list[str]) -> str:
    note = f"Added up from the parts read: {', '.join(_label(k) for k in read)}."
    if unread:
        note += f" Not read: {', '.join(_label(k) for k in unread)}."
    return note + " The document's own total was not read, so it is not confirmed."


def _with_section_totals(doc, cfg, column: str, out: dict[str, statements.Line],
                         printed: dict[str, statements.Line]) -> tuple[dict[str, statements.Line], dict[str, str]]:
    """The lines with each section total the ratios use: the total the document prints wins; else the sum of all its
    parts (config/statements.yaml `derived`), as the spread has it; else, when some of the parts read give an amount,
    their sum, not confirmed and noted as added from its parts. Lines summed from a total added here follow it."""
    added, notes = dict(printed), {}
    for name in _section_totals(cfg):
        if name in printed or name in out or name not in cfg.derived:
            continue
        terms = statements._terms(cfg.derived[name])
        read = [(sign, key) for sign, key in terms if key in out]
        if not any(_has_amount(out[key]) for _, key in read):
            continue
        added[name] = statements.Line(
            sum(sign * out[key].value for sign, key in read), [], any(out[key].manual for _, key in read),
            [i for _, key in read for i in out[key].field_ids], pending=True,
            parts=[statements.LinePart(key, sign, out[key].value, out[key].evidence[:1], out[key].not_printed, out[key])
                   for sign, key in read],
            state="derived", key=name, column=column, document_id=doc.id, scale=statements.unit_scale(doc))
        notes[name] = _parts_note([key for _, key in read if _has_amount(out[key])],
                                  [key for _, key in terms if key not in out])
    if not added:
        return out, notes
    return {**statements._derive(doc, cfg, column, {**out, **added}), **added}, notes


def _figures(conn: sqlite3.Connection, root: Path, case_id: str, document_id: str, identified: bool,
             pages: list[ContentPage]) -> DocumentFigures:
    cfg = reader.load_statements(root)
    if identified:
        doc = next((d for d in facts.load_documents(conn, root, case_id) if d.id == document_id), None)
        found = _statement_figures(root, doc, cfg) if doc is not None else None
        if found is not None:
            return found
        # Identified, with no statement figures. Its page text is searched only when it has a statement's tables that
        # gave none: any other kind of document (a return's acknowledgement) has no statement lines to find, and a
        # "Total" matched in it would be shown as a balance sheet's.
        if doc is None or not (doc.rows("balance_sheet") or doc.rows("profit_and_loss")):
            return DocumentFigures(source="none")
    return _text_figures(cfg, document_id, pages)


def _years(root: Path, doc) -> tuple[str, str]:
    end = statements.period_end(doc)
    if end is None:
        return "Current year", "Previous year"
    start = reader.load_alignment(root).financial_year_start_month
    fy = facts.fy_of(end.year, end.month, start)
    return facts.fy_name(fy, start), facts.fy_name(fy - 1, start)


def _statement_column(doc, cfg, column: str) -> tuple[dict[str, statements.Line], dict[str, str]]:
    """The statement's lines for one column, with the section totals it prints or that are added from their parts."""
    out = statements.lines(doc, cfg, column=column)
    printed = {name: total for name in _section_totals(cfg)
               if (total := statements.section_total(doc, cfg, name, column=column)) is not None}
    return _with_section_totals(doc, cfg, column, out, printed)


def _statement_figures(root: Path, doc, cfg) -> DocumentFigures | None:
    """An identified statement's lines for the comparative year and its own year, oldest first as the spread has them;
    an income tax return's for its year. A year whose lines give no amount has no column."""
    current, notes = _statement_column(doc, cfg, cfg.column)
    this_year, last_year = _years(root, doc)
    if any(_has_amount(line) for line in current.values()):
        previous, previous_notes = _statement_column(doc, cfg, COMPARATIVE)
        columns = [FigureColumn(key=cfg.column, label=this_year)]
        lines, column_notes = [current], [notes]
        if any(_has_amount(line) for line in previous.values()):
            columns.insert(0, FigureColumn(key=COMPARATIVE, label=last_year))
            lines.insert(0, previous)
            column_notes.insert(0, previous_notes)
        return DocumentFigures(source="statement", columns=columns, rows=_rows(lines, columns, cfg, True, column_notes))
    itr = statements.itr_lines(doc, cfg)
    if itr:
        columns = [FigureColumn(key=cfg.column, label=this_year)]
        return DocumentFigures(source="statement", columns=columns, rows=_rows([itr], columns, cfg, True))
    return None


def _amount(token: str) -> float | None:
    t = token.strip().replace("₹", "")
    if t.lower() in _NIL:
        return 0.0
    if not _AMOUNT.match(t):
        return None
    negative = t.startswith("(") and t.endswith(")") or t.startswith("-")
    number = float(t.strip("()-").replace(",", ""))
    return -number if negative else number


def _split(text: str) -> tuple[str, list[str]] | None:
    """A printed line as its label and the amounts after it ("Inventories 7 12,631.51 10,593.90")."""
    tokens = text.split()
    amounts: list[str] = []
    while tokens and _amount(tokens[-1]) is not None:
        amounts.insert(0, tokens.pop())
    label = " ".join(tokens).strip(" :.")
    if not label or not amounts or not re.search(r"[A-Za-z]", label):
        return None
    return label, amounts


def _text_figures(cfg, document_id: str, pages: list[ContentPage]) -> DocumentFigures:
    """Statement lines matched in the page text by their configured wordings: the last two amounts on a line are its
    year and the year before (a note number before them is left out); the columns are oldest first. Every figure
    found here is not confirmed."""
    text = "\n".join(p.text for p in pages)
    unit = _UNIT.search(text)
    scale = statements.UNIT_SCALE.get(unit[1].lower().rstrip("s"), 1.0) if unit else 1.0
    headings = {statements.fold_label(h): name for secs in (cfg.sections or {}).values() for name, s in secs.items()
                for h in s.headings}
    totals = {name: s.total for secs in (cfg.sections or {}).values() for name, s in secs.items()
              if name in cfg.lines or name in cfg.derived}
    columns: list[dict[str, statements.Line]] = [{}, {}]
    seen_sections: set[str] = set()
    for page in pages:
        section = None
        for raw in page.text.splitlines():
            folded = statements.fold_label(raw)
            if folded in headings:
                section = headings[folded]
                seen_sections.add(section)
                continue
            split = _split(raw)
            if split is None:
                continue
            label, amounts = split
            folded = statements.fold_label(label)
            key = next((name for name, wordings in totals.items()
                        if any(folded == statements.fold_label(w) for w in wordings)), None)
            if key is None:
                key = next((k for k, spec in cfg.lines.items()
                            if not (spec.section and section and spec.section != section) and statements.matches(spec, label)),
                           None)
            if key is None:
                continue
            years = amounts[-2:] if len(amounts) >= 2 else amounts[-1:]
            for i, token in enumerate(years):
                if key in columns[i]:
                    continue
                columns[i][key] = statements.Line(
                    _amount(token) * scale, [Evidence(document_id=document_id, page=page.page, line=raw.strip())],
                    pending=True, key=key, label=label, raw=token, scale=scale, document_id=document_id)
    for key in cfg.absent_is_nil:
        spec = cfg.lines.get(key)
        if spec is not None and spec.section in seen_sections:
            for col in columns:
                if col and key not in col:
                    col[key] = statements.Line(0.0, [], pending=True, not_printed=True, state="not_printed", key=key)
    doc = SimpleNamespace(id=document_id, get=lambda *_: None)
    notes: list[dict[str, str]] = [{}, {}]
    for i, col in enumerate(columns):
        if col:
            printed = {k: v for k, v in col.items() if k in totals}
            columns[i], notes[i] = _with_section_totals(doc, cfg, cfg.column, statements._derive(doc, cfg, cfg.column, dict(col)),
                                                        printed)
    labels = [FigureColumn(key="current", label="Current year"), FigureColumn(key="previous", label="Previous year")]
    # Oldest first, as the spread has them; a year that gives no amount has no column.
    used = [(label, c, n) for label, c, n in zip(labels, columns, notes) if any(_has_amount(line) for line in c.values())][::-1]
    if not used:
        return DocumentFigures(source="none")
    periods = [label for label, _, _ in used]
    return DocumentFigures(source="page_text", columns=periods,
                           rows=_rows([c for _, c, _ in used], periods, cfg, False, [n for _, _, n in used]))
