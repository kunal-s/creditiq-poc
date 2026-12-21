"""The processing job (F-02): send registered files to the document-processing
service (AD-2a) and store what comes back.

For each file, in its own transaction: the logical documents (F-08), their
status per the state diagram (FRD section 7), the field values with
confidence (F-17.1), the review items (type, field, quality, split) and the
stage timings (F-02.4). A file is marked processed in the same transaction,
so a job killed part-way resumes with only the files not yet stored, and a
re-run stores nothing twice (document and review ids are deterministic).

The service answers per file (contract version 2). This module maps that answer onto the
engine's own tables: one row per logical document, one `field_values` row per scalar, per
list element ("name[i]" or "name[i].key") and per table cell ("table[row].column"). Boxes arrive in
page points and are stored normalised to 0..1 (top-left origin) for the evidence viewer.

After storing, the derived state is refreshed: parties and attribution
(F-10), the query list (F-14), and the case stage (FRD §7, engine/progress.py).
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

from .configstore import reader
from .configstore.schema import DocumentTypeDef
from .contracts import Candidate, Classification, IngestFile, IngestFileResult, IngestRequest, IngestResult, PageInfo
from .contracts.ingest import IngestDocument, IngestField
from . import case_types
from .db import log_decision, transaction
from .ingest_client import IngestError
from .pages import sheet_range_box
from .review_items import close_item, raise_item
from .store import case_files_dir
from .util import dumps, now_iso, stable_id

GRADE_ORDER = {"A": 0, "B": 1, "C": 2, "U": 3}
ROUTE = {"text_layer": "text", "ocr": "ocr", "sheet": "sheet"}
# How the service read a value, as the engine records it. "rules" is the service's fill reading a value by its rules
# (services/ingestion/ingestion/fill.py), the same kind of reading as an identifier, alias or pattern.
METHOD = {"identifier": "deterministic", "alias": "deterministic", "pattern": "deterministic", "rules": "deterministic",
          "model": "model"}


@dataclass
class Context:
    root: Path
    version: str
    types: dict[str, DocumentTypeDef]

    @classmethod
    def load(cls, root: Path) -> "Context":
        return cls(root=root, version=reader.published_version(root)["version"],
                   types={t.id: t for t in reader.load_document_types(root).types})

    def type_name(self, type_id: str) -> str:
        t = self.types.get(type_id)
        return t.name if t else type_id


# --- The service's answer, as the engine stores it ---


@dataclass
class Flat:
    field: str
    value: object
    raw: str | None
    page: int | None
    bbox: list[float] | None
    method: str
    confidence: float | None
    components: dict[str, float]
    status: str
    missing_reason: str | None = None
    check_note: str | None = None
    """Why a value is held for review when a validation check on it failed (not only a low confidence)."""
    line: str | None = None
    """The printed line the value was read from."""
    origin: str = "configured"
    """configured, named or discovered (F-15.8)."""
    label: str | None = None


@dataclass
class Unit:
    """One logical document as stored."""

    doc_key: str
    page_from: int
    page_to: int
    pages: list[PageInfo]
    classification: Classification
    instance_key: str | None = None
    identity: dict[str, str] = field(default_factory=dict)
    defects: list[dict] = field(default_factory=list)
    fields: list[Flat] = field(default_factory=list)
    origin: str = "classified"
    """classified: the file's own type. sibling: another document of its category found in the file (F-08.1)."""
    period: dict | None = None
    """The period the service read from the document's own pages, with its status and where (decision 14)."""
    extra: dict | None = None
    """What the document prints that no field and no table claimed (Story 6.4)."""


def document_grade(pages: list[PageInfo]) -> str:
    """F-07.3: the worst grade among non-blank pages (all blank: U)."""
    grades = [p.grade for p in pages if "blank" not in p.reasons]
    if not grades:
        return "U"
    return max(grades, key=lambda g: GRADE_ORDER[g])


def _reasons(pages: list[PageInfo], grades: tuple[str, ...]) -> list[str]:
    codes: list[str] = []
    for p in pages:
        if p.grade in grades:
            for r in p.reasons:
                if r not in codes:
                    codes.append(r)
    return codes


def _pages_label(nos: list[int]) -> str:
    """Page numbers as a person writes them: "page 3", "pages 3-8", "pages 2, 5"."""
    if len(nos) == 1:
        return f"page {nos[0]}"
    if nos == list(range(nos[0], nos[-1] + 1)):
        return f"pages {nos[0]}-{nos[-1]}"
    return "pages " + ", ".join(map(str, nos))


def _file_label(file_row: sqlite3.Row) -> str:
    return file_row["archive_path"] or file_row["original_name"]


def _norm_bbox(bbox: list[float] | None, dims: tuple[float, float] | None) -> list[float] | None:
    if not bbox or not dims or dims[0] <= 0 or dims[1] <= 0:
        return None
    w, h = dims
    x0, y0, x1, y1 = (min(max(v, 0.0), 1.0) for v in (bbox[0] / w, bbox[1] / h, bbox[2] / w, bbox[3] / h))
    return [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)]


def _source_box(bbox: list[float] | None, cell_range: str | None) -> list[float] | None:
    """The evidence box in the page's own units: as read, or, for a spreadsheet value
    (evidence is a cell, not a box), the cell's place on the sheet as drawn."""
    return bbox or sheet_range_box(cell_range)


def _flatten(doc: IngestDocument, dims: dict[int, tuple[float, float]]) -> list[Flat]:
    out: list[Flat] = []
    # A value named by a check that failed (a malformed DIN, a total above its gross) is held for review, whatever its confidence.
    failed: dict[str, str] = {}
    for c in doc.validation:
        if c.outcome == "fail" and c.severity == "fail" and c.id != "required_present":
            for fname in c.fields:
                failed.setdefault(fname, c.detail)

    def field_row(name: str, f: IngestField) -> None:
        page = f.source.page if f.source else None
        bbox = _norm_bbox(_source_box(f.source.bbox, f.source.range), dims.get(page)) if f.source and page else None
        if f.status == "missing" or f.value is None:
            out.append(Flat(name, None, f.raw_text, page, None, METHOD.get(f.method or "pattern", "deterministic"), None, {}, "missing",
                            f.reason or "not_found", origin=f.origin, label=f.label))
            return
        status = "in_review" if (f.needs_review or name in failed) else "accepted"
        method = METHOD[f.method] if f.method else "deterministic"
        note = failed.get(name) or f.correction

        line = f.source.line if f.source else None

        def add(fname: str, value: object, raw: str | None) -> None:
            out.append(Flat(fname, value, raw, page, bbox, method, f.confidence, dict(f.components), status, None, note,
                            line, origin=f.origin, label=f.label))

        if isinstance(f.value, list):
            for i, el in enumerate(f.value):
                if isinstance(el, dict):
                    for k, v in el.items():
                        if v is not None:
                            add(f"{name}[{i}].{k}", v, str(v))
                else:
                    add(f"{name}[{i}]", el, str(el))
        else:
            add(name, f.value, f.raw_text)

    for name, f in doc.fields.items():
        field_row(name, f)
    for tname, t in doc.tables.items():
        if t.status != "found":
            out.append(Flat(tname, None, None, None, None, "deterministic", None, {}, "missing", t.reason or "table_not_found"))
            continue
        for i, row in enumerate(t.rows):
            page = row.source.get("page")
            bbox = _norm_bbox(_source_box(row.source.get("bbox"), row.source.get("range")), dims.get(page))
            line = row.source.get("line")
            # A table the model mapped (no layout found it) keeps that: its figures were still read from the page.
            method = "model" if t.method == "model" else "deterministic"
            for col, v in row.cells.items():
                if v is not None:
                    out.append(Flat(f"{tname}[{i}].{col}", v, row.raw.get(col), page, bbox, method, t.confidence, {},
                                    "accepted", line=line))
    return out


def _page_infos(fr: IngestFileResult, lo: int, hi: int, only: list[int] | None = None) -> list[PageInfo]:
    """The pages lo..hi, or exactly `only` when the service named them (a part found inside a file)."""
    keep = set(only) if only else None
    return [PageInfo(n=p.page, route=ROUTE[p.source], grade=p.grade, reasons=list(p.reasons), ocr_confidence=p.ocr_conf)
            for p in fr.pages if (p.page in keep if keep is not None else lo <= p.page <= hi)]


def _classification(fr: IngestFileResult) -> Classification:
    return _classification_of(fr.classification)


def _classification_of(c) -> Classification:
    if c is None:
        return Classification(types=[], confidence=0.0, exit_tier="none")
    sig = c.signals or {}
    return Classification(
        types=[c.type] if c.type else [],
        confidence=c.confidence,
        exit_tier=c.tier,
        signals=[*sig.get("required", []), *sig.get("supporting", [])],
        candidates=[Candidate(type_id=x.type, confidence=x.score) for x in c.candidates[:3]],
        why_unclassified=None if c.type else _why_unclassified(c),
    )


def _why_unclassified(c) -> str:
    """The classifier's reason, as one of the cases a reader is told about."""
    reason = c.reason or ""
    if c.model_error:
        return "model_unavailable"
    if "no model configured" in reason:
        return "no_model"
    if reason.startswith("the model found none"):
        return "model_found_none"
    if reason.startswith("the model suggested"):
        return "model_blocked"
    return "signals_weak"


def units_of(fr: IngestFileResult) -> list[Unit]:
    dims = {p.page: (p.width, p.height) for p in fr.pages}
    cls = _classification(fr)
    if fr.documents:
        units = []
        for d in fr.documents:
            key = hashlib.sha256(f"{fr.sha256}|{d.document_type}|{d.instance_no}|{d.page_from}-{d.page_to}".encode()).hexdigest()[:16]
            # A document carries its own classification and pages when the service gives them: a part found inside a
            # file, or every document of a file typed page by page (a page may then belong to two documents).
            dcls = _classification_of(d.classification) if d.classification else cls
            units.append(Unit(key, d.page_from, d.page_to, _page_infos(fr, d.page_from, d.page_to, d.pages or None),
                              dcls, d.instance_key, dict(d.identity), [x.model_dump() for x in d.defects], _flatten(d, dims), d.origin,
                              {"range": d.period, "status": d.period_status, **(d.period_source or {})} if d.period_status else None,
                              d.extra))
        units += _unplaced_units(fr)
        return units
    if fr.unplaced:
        return _unplaced_units(fr)
    if not fr.pages:
        return []
    last = max(p.page for p in fr.pages)
    key = hashlib.sha256(f"{fr.sha256}|-|1|1-{last}".encode()).hexdigest()[:16]
    return [Unit(key, 1, last, _page_infos(fr, 1, last), cls)]


def _unplaced_units(fr: IngestFileResult) -> list[Unit]:
    """Each run of pages the service could not place: an unclassified document, with its best guesses, for a person to
    assign (F-09.5)."""
    out = []
    for u in fr.unplaced:
        nos = sorted(int(n) for n in u.get("pages", []))
        if not nos:
            continue
        key = hashlib.sha256(f"{fr.sha256}|-|unplaced|{nos[0]}-{nos[-1]}".encode()).hexdigest()[:16]
        cands = [Candidate(type_id=c["type"], confidence=float(c["score"])) for c in u.get("candidates", [])[:3]]
        cls = Classification(types=[], confidence=0.0, exit_tier="none", candidates=cands,
                             why_unclassified="model_found_none" if "model" in str(u.get("note", "")) else "signals_weak")
        out.append(Unit(key, nos[0], nos[-1], _page_infos(fr, nos[0], nos[-1], nos), cls))
    return out


# --- Storing one document ---


def _store_fields(conn: sqlite3.Connection, ctx: Context, case_id: str, doc_id: str, unit: Unit, types: list[str]) -> str:
    """Insert the document's field values; returns the document status
    (accepted, or in_review when a key field is below the threshold)."""
    in_review = False
    own = case_types.names(conn, case_id) if any(case_types.is_case_type(t) for t in types) else {}
    label = ", ".join(own.get(t) or ctx.type_name(t) for t in types)
    for f in unit.fields:
        fv_id = stable_id("FV", doc_id, f.field)
        evidence = ({"document_id": doc_id, "page": f.page, "bbox": f.bbox, **({"line": f.line} if f.line else {})}
                    if f.page and f.status != "missing" else None)
        conn.execute(
            """INSERT INTO field_values (id, case_id, document_id, field, value, raw, evidence, method, confidence,
                   confidence_components, status, missing_reason, origin, label)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO NOTHING""",
            (fv_id, case_id, doc_id, f.field, json.dumps(f.value), f.raw, json.dumps(evidence) if evidence else None, f.method,
             f.confidence, json.dumps(f.components), f.status, f.missing_reason, f.origin, f.label),
        )
        if f.status == "in_review":
            in_review = True
            shown = f.raw if f.raw is not None else f.value
            why = f.check_note or ("proposed by the model, to confirm" if f.origin == "discovered" else
                                   f"confidence {f.confidence:.2f}" if f.confidence is not None else "held for review")
            raise_item(
                conn, case_id=case_id, kind="field", ref=f"field:{fv_id}",
                summary=f"{label}: {f.label or f.field} = {shown} ({why})",
                detail={"document_id": doc_id, "field_value_id": fv_id, "page": f.page},
            )
    return "in_review" if in_review else "accepted"


def _supersede(conn: sqlite3.Connection, case_id: str, doc_id: str, types: list[str], instance_key: str | None) -> None:
    """F-05.7 / F-07.5: a readable copy supersedes an unreadable document of
    the same type and instance."""
    rows = conn.execute(
        "SELECT * FROM documents WHERE case_id = ? AND status = 'in_exception' AND id <> ?", (case_id, doc_id)
    ).fetchall()
    for row in rows:
        old_types = set(effective_types(row))
        if not old_types & set(types) or (row["instance_key"] or None) != (instance_key or None):
            continue
        conn.execute("UPDATE documents SET status = 'superseded' WHERE id = ?", (row["id"],))
        conn.execute("UPDATE documents SET version_of = ? WHERE id = ?", (row["id"], doc_id))
        item = conn.execute(
            "SELECT id FROM review_items WHERE case_id = ? AND kind = 'quality' AND ref = ? AND status = 'open'",
            (case_id, f"document:{row['id']}"),
        ).fetchone()
        if item:
            close_item(
                conn, item_id=item["id"], decision="confirm", reason=f"Superseded by a better copy ({doc_id})",
                decided_by="system",
            )


def effective_types(row: sqlite3.Row) -> list[str]:
    """A person's type assignment wins over the classification (F-09.5 overlay)."""
    if row["assigned_types"]:
        return json.loads(row["assigned_types"])
    if row["classification"]:
        return json.loads(row["classification"]).get("types", [])
    return []


def _timing(conn: sqlite3.Connection, case_id: str, subject: str, stage: str, started_at: str, ms: int) -> None:
    conn.execute(
        "INSERT INTO stage_timings (case_id, subject, stage, started_at, ms) VALUES (?, ?, ?, ?, ?)",
        (case_id, subject, stage, started_at, int(ms)),
    )


def _store_document(conn: sqlite3.Connection, ctx: Context, case_id: str, file_row: sqlite3.Row, unit: Unit) -> str | None:
    doc_id = stable_id("DOC", case_id, file_row["id"], unit.doc_key)
    if conn.execute("SELECT 1 FROM documents WHERE id = ?", (doc_id,)).fetchone():
        return None
    grade = document_grade(unit.pages)
    types = list(unit.classification.types)
    if grade == "U":
        status = "in_exception"
    elif not types:
        status = "unclassified"
    else:
        status = "extracted"
    conn.execute(
        """INSERT INTO documents (id, case_id, file_id, page_from, page_to, pages, grade, classification, status,
               instance_key, duplicate_of, config_version, doc_key, identity, defects, split_uncertain, created_at, period, extra)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (doc_id, case_id, file_row["id"], unit.page_from, unit.page_to, json.dumps([p.model_dump() for p in unit.pages]), grade,
         unit.classification.model_dump_json(), status, unit.instance_key, None, ctx.version, unit.doc_key, dumps(unit.identity),
         json.dumps(unit.defects), 1 if unit.origin == "sibling" else 0, now_iso(), json.dumps(unit.period) if unit.period else None,
         json.dumps(unit.extra) if unit.extra else None),
    )
    where = f"{_file_label(file_row)} p{unit.page_from}" + (f"-{unit.page_to}" if unit.page_to != unit.page_from else "")
    if status == "in_exception":
        codes = _reasons(unit.pages, ("U",)) or ["ocr_floor"]
        raise_item(conn, case_id=case_id, kind="quality", ref=f"document:{doc_id}", summary=f"{where} grade U: {', '.join(codes)}",
                   detail={"document_id": doc_id, "grade": "U", "reason_codes": codes})
    elif status == "unclassified":
        candidates = ", ".join(f"{ctx.type_name(c.type_id)} {c.confidence:.2f}" for c in unit.classification.candidates)
        raise_item(conn, case_id=case_id, kind="type", ref=f"document:{doc_id}",
                   summary=f"{where}: type not recognised" + (f" (candidates: {candidates})" if candidates else ""),
                   detail={"document_id": doc_id, "candidates": [c.model_dump() for c in unit.classification.candidates]})
    else:
        status = _store_fields(conn, ctx, case_id, doc_id, unit, types)
        conn.execute("UPDATE documents SET status = ? WHERE id = ?", (status, doc_id))
        _supersede(conn, case_id, doc_id, types, unit.instance_key)
        if unit.origin == "sibling":
            # F-08.6: a document found inside a file another type was read as goes to a person, who confirms
            # it as a document of its own or waives it as part of the file's own document.
            nos = [p.n for p in unit.pages]
            raise_item(conn, case_id=case_id, kind="split", ref=f"document:{doc_id}",
                       summary=f"{ctx.type_name(types[0])} found on {_pages_label(nos)} of {_file_label(file_row)}",
                       detail={"document_id": doc_id, "file_id": file_row["id"], "type_id": types[0], "pages": nos})
    if grade == "C":
        codes = _reasons(unit.pages, ("C",)) or ["ocr_floor"]
        raise_item(conn, case_id=case_id, kind="quality", ref=f"document:{doc_id}",
                   summary=f"{where} grade C: {', '.join(codes)} (re-scan recommended)",
                   detail={"document_id": doc_id, "grade": "C", "reason_codes": codes})
    return doc_id


#: Integrity recommendations a reviewer is asked to look at. A single
#: low-impact observation is recorded on the file and shown there, but it does
#: not raise an item of its own: a bank's own system saves a file again, and a
#: portal writes to one on download.
INTEGRITY_RAISES = ("needs_review_priority", "high_risk_indicators")


def _store_integrity(conn: sqlite3.Connection, case_id: str, file_row: sqlite3.Row, fr) -> None:
    """Keep what the integrity stage found, and ask for a person when it matters."""
    found = [f.model_dump(mode="json") for f in fr.integrity]
    facts = fr.integrity_facts.model_dump(mode="json") if fr.integrity_facts else None
    figures = [f.model_dump(mode="json") for f in fr.integrity_figures]
    conn.execute("UPDATE files SET integrity = ?, integrity_recommendation = ?, integrity_facts = ?, "
                 "integrity_figures = ? WHERE id = ?",
                 (json.dumps(found), fr.integrity_recommendation, json.dumps(facts) if facts else None,
                  json.dumps(figures) if figures else None, file_row["id"]))
    if fr.integrity_recommendation not in INTEGRITY_RAISES:
        return
    said = [f.finding for f in fr.integrity
            if f.status in ("warning", "review_required") and not f.context]
    raise_item(conn, case_id=case_id, kind="integrity", ref=f"file:{file_row['id']}",
               summary=f"{_file_label(file_row)}: {said[0] if said else 'the file contradicts itself'}",
               detail={"file_id": file_row["id"], "recommendation": fr.integrity_recommendation,
                       "findings": [f["code"] for f in found
                                    if f["status"] in ("warning", "review_required") and not f["context"]]})


def _store_file_result(conn: sqlite3.Connection, ctx: Context, case_id: str, file_row: sqlite3.Row, result: IngestResult, started_at: str) -> None:
    t0 = time.perf_counter()
    with transaction(conn):
        fr = next((f for f in result.files if f.file_id == file_row["id"]), None)
        if fr is None:
            raise IngestError(f"the service returned nothing for file {file_row['original_name']}")
        # F-07A: what the file's own bytes said about its history, found before
        # anything was extracted. Kept whatever became of the file afterwards:
        # a file that could not be read is one worth saying this about.
        _store_integrity(conn, case_id, file_row, fr)
        if fr.status in ("rejected", "failed"):
            reason = (fr.reject.message if fr.reject else None) or (fr.error or {}).get("message") or "cannot be read"
            code = (fr.reject.code if fr.reject else "corrupt")
            if fr.status == "failed":
                # A step that stopped is not a judgement on the file: say which
                # step, never present the error as the file being damaged.
                err = fr.error or {}
                after = str(err.get("stage", "")).removesuffix("+1").replace("_", " ")
                reason = (f"Processing stopped{f' after the {after} step' if after else ''} "
                          f"({err.get('type', 'error')}); the file itself was not judged. Read it again from its row.")
                code = "processing_failed"
            conn.execute(
                "UPDATE files SET status = ?, reason = ?, reason_code = COALESCE(reason_code, ?) WHERE id = ?",
                ("exception" if fr.status == "failed" or code in ("corrupt", "encrypted", "empty") else "rejected", reason, code, file_row["id"]),
            )
            raise_item(conn, case_id=case_id, kind="quality", ref=f"file:{file_row['id']}", summary=f"{_file_label(file_row)}: {reason}",
                       detail={"file_id": file_row["id"], "reason_code": code, "rescan_request": fr.reject.rescan_request if fr.reject else None})
        else:
            for unit in units_of(fr):
                d0 = time.perf_counter()
                doc_id = _store_document(conn, ctx, case_id, file_row, unit)
                if doc_id:
                    _timing(conn, case_id, doc_id, "store", started_at, (time.perf_counter() - d0) * 1000)
        _timing(conn, case_id, file_row["id"], "store", started_at, (time.perf_counter() - t0) * 1000)
        conn.execute("UPDATE files SET processed_at = ? WHERE id = ?", (now_iso(), file_row["id"]))


def _ingest_file(r: sqlite3.Row, assigned_type: str | None = None) -> IngestFile:
    return IngestFile(file_id=r["id"], sha256=r["sha256"], original_name=r["original_name"], content_type=r["content_type"],
                      label_hint=r["label_hint"], assigned_type=assigned_type)


def case_product(conn: sqlite3.Connection, case_id: str) -> str | None:
    """The case's product, sent with every request to the service, which classifies the case's files among that
    product's document types only (config/ingestion/document_types.json `products`). A case created before products
    were recorded is of the default product."""
    from .config import option_default

    row = conn.execute("SELECT product FROM cases WHERE id = ?", (case_id,)).fetchone()
    return (row["product"] if row is not None else None) or option_default("products")


def _check_version(result: IngestResult, ctx: Context) -> None:
    if result.config.version != ctx.version:
        raise IngestError(f"the service used configuration {result.config.version}, expected {ctx.version}")


def ingest_workers() -> int:
    """Files of one job read at once: config/app.yaml services.ingest_workers (CREDITIQ_INGEST_WORKERS overrides it)."""
    import os

    from .config import load_app_config

    given = os.environ.get("CREDITIQ_INGEST_WORKERS") or (load_app_config().get("services") or {}).get("ingest_workers", 4)
    return max(1, int(given))


def process_files(conn: sqlite3.Connection, root: Path, job_id: str, case_id: str, file_ids: list[str], client) -> None:
    placeholders = ",".join("?" * len(file_ids)) or "''"
    rows = conn.execute(
        f"""SELECT * FROM files WHERE case_id = ? AND id IN ({placeholders})
            AND status = 'registered' AND processed_at IS NULL ORDER BY uploaded_at, rowid""",
        (case_id, *file_ids),
    ).fetchall()
    if rows:
        from .jobs import renew_lease

        ctx = Context.load(root)
        files_dir = case_files_dir(case_id, root)
        product = case_product(conn, case_id)

        def read(r: sqlite3.Row) -> tuple[IngestResult, str, float]:
            """On a worker thread: the service call only. Storing stays on this thread's connection."""
            request = IngestRequest(case_ref=case_id, config_version=ctx.version, files=[_ingest_file(r)], product=product)
            started_at = now_iso()
            t0 = time.perf_counter()
            answer = client.process(request, {r["id"]: (files_dir / r["stored_name"]).read_bytes()})
            return answer, started_at, (time.perf_counter() - t0) * 1000

        result: IngestResult | None = None
        # Up to `ingest_workers` files are read at once, one file per request, and each is stored the moment its
        # answer arrives: the register shows every file as it is done, a resumed job sends only the files not yet
        # stored, and no request waits on the slowest of many files.
        with ThreadPoolExecutor(max_workers=min(ingest_workers(), len(rows)), thread_name_prefix="ingest") as pool:
            futures = {pool.submit(read, r): r for r in rows}
            try:
                for done in as_completed(futures):
                    r = futures[done]
                    result, started_at, ms = done.result()
                    _check_version(result, ctx)
                    _timing(conn, case_id, r["id"], "ingest", started_at, ms)
                    _store_file_result(conn, ctx, case_id, r, result, started_at)
                    renew_lease(conn, job_id)
            except BaseException:
                for f in futures:
                    f.cancel()   # files not yet sent stay for the job's next attempt
                raise
        assert result is not None
        log_decision(
            conn, at=now_iso(), actor="system", case_id=case_id, action="processing.run",
            detail=dumps({"job_id": job_id, "config_version": result.config.version, "config_hash": result.config.hash,
                          "engine_version": result.engine.version, "model": result.engine.model, "files": [r["id"] for r in rows]}),
        )
        # Epic 6: the case's required fields its documents left empty, read from the leftovers and other types' pages.
        from datetime import date

        from . import cases, pending

        case = cases.get_case(conn, case_id)
        if case is not None and case.as_of:
            pending.fill(conn, root, case_id, date.fromisoformat(case.as_of[:10]), client, ctx.version)
    refresh_case(conn, root, case_id, running_job=job_id, client=client)


def reextract_document(conn: sqlite3.Connection, root: Path, job_id: str, case_id: str, document_id: str, client,
                       pages: list[int] | None = None, *, refresh: bool = True) -> None:
    """After a person assigns a type (F-09.5): read the document's own pages again as that type. The document
    keeps its row; further instances the new type finds on those pages become new rows. Never the whole file: in a
    file holding several documents, the others' pages are theirs."""
    doc = conn.execute("SELECT * FROM documents WHERE id = ? AND case_id = ?", (document_id, case_id)).fetchone()
    if doc is None or not doc["assigned_types"]:
        return
    pages = pages or document_pages(doc)
    file_row = conn.execute("SELECT * FROM files WHERE id = ?", (doc["file_id"],)).fetchone()
    ctx = Context.load(root)
    types = json.loads(doc["assigned_types"])
    if case_types.is_case_type(types[0]):
        # F-15.8: a case document type is read by the model as the person described it.
        own = case_types.get(conn, case_id, types[0])
        if own is None:
            raise IngestError(f"no case document type {types[0]} on case {case_id}")
        spec = _ingest_file(file_row).model_copy(update={"case_type": case_types.as_ingest(own)})
    else:
        spec = _ingest_file(file_row, assigned_type=types[0])
    if pages:
        spec = spec.model_copy(update={"pages": sorted(pages)})
    request = IngestRequest(case_ref=case_id, config_version=ctx.version, files=[spec], product=case_product(conn, case_id))
    payloads = {file_row["id"]: (case_files_dir(case_id, root) / file_row["stored_name"]).read_bytes()}
    started_at = now_iso()
    t0 = time.perf_counter()
    result = client.process(request, payloads)
    ms = (time.perf_counter() - t0) * 1000
    _check_version(result, ctx)
    fr = result.files[0]
    units = units_of(fr) if fr.status == "processed" else []
    # The document read as the assigned type, on the same pages; never a part of another type found in the file.
    own = [u for u in units if types[0] in u.classification.types] or units
    mine = next((u for u in own if (u.page_from, u.page_to) == (doc["page_from"], doc["page_to"])), None) \
        or (own[0] if own else None)
    if mine is None:
        raise IngestError(f"the service returned no document for {file_row['original_name']} read as {types[0]}")
    with transaction(conn):
        # The service read the whole file again, integrity included, now with the type a
        # person gave it: keep that, so the integrity shown is the one the type was read under.
        _store_integrity(conn, case_id, file_row, fr)
        conn.execute("DELETE FROM field_values WHERE document_id = ? AND method <> 'manual'", (document_id,))
        status = _store_fields(conn, ctx, case_id, document_id, mine, types)
        conn.execute(
            """UPDATE documents SET status = ?, identity = ?, defects = ?, config_version = ?, page_from = ?, page_to = ?, pages = ?,
                   instance_key = ?, grade = ?, extra = ? WHERE id = ?""",
            (status, dumps(mine.identity), json.dumps(mine.defects), ctx.version, mine.page_from, mine.page_to,
             json.dumps([p.model_dump() for p in mine.pages]), mine.instance_key, document_grade(mine.pages),
             json.dumps(mine.extra) if mine.extra else None, document_id),
        )
        for extra in units:
            if extra is not mine:
                _store_document(conn, ctx, case_id, file_row, extra)
        _timing(conn, case_id, document_id, "extract", started_at, ms)
        log_decision(
            conn, at=now_iso(), actor="system", case_id=case_id, action="processing.reextract",
            detail=dumps({"job_id": job_id, "document_id": document_id, "type_id": types[0], "config_version": result.config.version}),
        )
    if refresh:
        refresh_case(conn, root, case_id, running_job=job_id, client=client)


def document_pages(doc: sqlite3.Row) -> list[int]:
    """The pages a document was read from (its page list, else its range)."""
    nos = [int(p.get("n")) for p in json.loads(doc["pages"] or "[]") if p.get("n")]
    return sorted(set(nos)) or list(range(doc["page_from"], doc["page_to"] + 1))


def retype_document(conn: sqlite3.Connection, root: Path, job_id: str, case_id: str, payload: dict, client) -> None:
    """A person set the types a document's pages are read as (engine/corrections.py apply_types). Each document given
    a new type is read again as it, and the same pages are read as each type added, into a document of its own; then
    the case's checks run once."""
    for document_id in payload.get("reread", []):
        reextract_document(conn, root, job_id, case_id, document_id, client, refresh=False)
    doc = conn.execute("SELECT * FROM documents WHERE id = ? AND case_id = ?", (payload["document_id"], case_id)).fetchone()
    if doc is not None and payload.get("add"):
        file_row = conn.execute("SELECT * FROM files WHERE id = ?", (doc["file_id"],)).fetchone()
        ctx = Context.load(root)
        from .corrections import same_pages

        held = {t for r in same_pages(conn, doc) for t in effective_types(r)[:1]}
        for type_id in payload["add"]:
            # A type the pages hold already (read since the change was asked for) is not read twice.
            if type_id not in held:
                _read_as(conn, root, ctx, job_id, case_id, file_row, payload["pages"], type_id, client)
    refresh_case(conn, root, case_id, running_job=job_id, client=client)


def _read_as(conn: sqlite3.Connection, root: Path, ctx: Context, job_id: str, case_id: str, file_row: sqlite3.Row,
             pages: list[int], type_id: str, client) -> None:
    """Pages of a file read as one type a person gave them, each document found a new row of that type."""
    if case_types.is_case_type(type_id):
        own = case_types.get(conn, case_id, type_id)
        if own is None:
            raise IngestError(f"no case document type {type_id} on case {case_id}")
        spec = _ingest_file(file_row).model_copy(update={"case_type": case_types.as_ingest(own)})
    else:
        spec = _ingest_file(file_row, assigned_type=type_id)
    spec = spec.model_copy(update={"pages": sorted(pages)})
    request = IngestRequest(case_ref=case_id, config_version=ctx.version, files=[spec], product=case_product(conn, case_id))
    payloads = {file_row["id"]: (case_files_dir(case_id, root) / file_row["stored_name"]).read_bytes()}
    started_at = now_iso()
    t0 = time.perf_counter()
    result = client.process(request, payloads)
    ms = (time.perf_counter() - t0) * 1000
    _check_version(result, ctx)
    fr = result.files[0]
    found = units_of(fr) if fr.status == "processed" else []
    # A case document type is read as the person described it, so whatever the service returned is that type.
    units = [u for u in found if type_id in u.classification.types] or (found if case_types.is_case_type(type_id) else [])
    if not units:
        raise IngestError(f"the service returned no document for {_pages_label(sorted(pages))} of {file_row['original_name']} read as {type_id}")
    with transaction(conn):
        for unit in units:
            if conn.execute("SELECT 1 FROM documents WHERE id = ?", (stable_id("DOC", case_id, file_row["id"], unit.doc_key),)).fetchone():
                # The pages were read as this type before (a row set aside, or one since given another type): a row of its own.
                unit.doc_key = hashlib.sha256(f"{unit.doc_key}|{job_id}".encode()).hexdigest()[:16]
            new_id = _store_document(conn, ctx, case_id, file_row, unit)
            if new_id:
                conn.execute("UPDATE documents SET assigned_types = ? WHERE id = ?", (json.dumps([type_id]), new_id))
                _timing(conn, case_id, new_id, "extract", started_at, ms)
        log_decision(conn, at=now_iso(), actor="system", case_id=case_id, action="processing.read_as_type",
                     detail=dumps({"job_id": job_id, "file_id": file_row["id"], "pages": sorted(pages), "type_id": type_id,
                                   "documents": len(units), "config_version": result.config.version}))


def recheck_integrity(conn: sqlite3.Connection, root: Path, job_id: str, case_id: str, file_id: str, client) -> None:
    """Run a file's integrity checks again under the published configuration (F-07A),
    leaving its documents and values as they are: a file read before a check existed,
    or before the configuration naming it was published, gets it. Its documents'
    type is passed when they share one, so the checks that depend on the type run."""
    file_row = conn.execute("SELECT * FROM files WHERE id = ? AND case_id = ?", (file_id, case_id)).fetchone()
    if file_row is None:
        return
    kinds = set()
    for d in conn.execute("SELECT assigned_types, classification FROM documents WHERE file_id = ?", (file_id,)):
        types = json.loads(d["assigned_types"]) if d["assigned_types"] else \
            (json.loads(d["classification"]).get("types", []) if d["classification"] else [])
        kinds.add(types[0] if types else None)
    the_type = next(iter(kinds)) if len(kinds) == 1 else None
    ctx = Context.load(root)
    if the_type not in ctx.types:
        the_type = None  # a type assigned by hand that is not published (loan against property) is not the service's to read
    request = IngestRequest(case_ref=case_id, config_version=ctx.version,
                            files=[_ingest_file(file_row, assigned_type=the_type)], product=case_product(conn, case_id))
    payloads = {file_row["id"]: (case_files_dir(case_id, root) / file_row["stored_name"]).read_bytes()}
    result = client.process(request, payloads)
    _check_version(result, ctx)
    fr = result.files[0]
    with transaction(conn):
        _store_integrity(conn, case_id, file_row, fr)
        log_decision(conn, at=now_iso(), actor="system", case_id=case_id, action="integrity.rechecked",
                     detail=dumps({"job_id": job_id, "file_id": file_id, "config_version": result.config.version,
                                   "recommendation": fr.integrity_recommendation, "checks": len(fr.integrity)}))
    refresh_case(conn, root, case_id, running_job=job_id, client=client)


# --- Derived state ---


def refresh_all_cases(conn: sqlite3.Connection, root: Path) -> tuple[list[str], dict[str, str]]:
    """Re-run the checks of every case in the store, as a new configuration version needs (the
    command line's publish, and a publish from the Administration screen). A case that fails is
    returned with its error and the others still run."""
    ran: list[str] = []
    failed: dict[str, str] = {}
    for (case_id,) in conn.execute("SELECT id FROM cases ORDER BY created_at, id").fetchall():
        try:
            refresh_case(conn, root, case_id)
            ran.append(case_id)
        except Exception as e:  # one case must not stop the others; reported to the caller
            failed[case_id] = str(e)
    return ran, failed


def refresh_case(conn: sqlite3.Connection, root: Path, case_id: str, *, running_job: str | None = None, client=None) -> None:
    from . import bank_txns, cases, crosschecks, parties, queries

    parties.refresh(conn, root, case_id)
    case = cases.get_case(conn, case_id)
    if case is not None:
        try:
            bank_txns.refresh(conn, root, case)
            if client is not None:   # only after documents were processed: the model is asked then, not on every decision
                bank_txns.run_model_pass(conn, root, case, client)
        except reader.NoPublishedConfig:
            pass   # a configuration published before the transaction rules existed: they wait for the next publish
        try:
            crosschecks.run(conn, root, case)
        except reader.NoPublishedConfig:
            # A configuration published before the cross-check sections
            # existed: the checks wait for the next publish.
            pass
    queries.refresh(conn, root, case_id)
    if case is not None and case.product == "lap":
        _sync_verifications(conn, case_id)
    _update_stage(conn, root, case_id, running_job)


def _sync_verifications(conn: sqlite3.Connection, case_id: str) -> None:
    """A loan against property case's verifications: a report that arrived is linked to its task and read (L-15.4).
    A failure here is reported in the log and never stops the case's other checks."""
    from .lap import verifications

    try:
        verifications.sync(conn, case_id)
    except verifications.VerificationError:
        pass   # a case with no loan against property form has no verifications
    except Exception:   # noqa: BLE001 - the verifications are read again on their own screen
        logging.getLogger(__name__).exception("case %s: the verifications could not be synced", case_id)


def _update_stage(conn: sqlite3.Connection, root: Path, case_id: str, running_job: str | None) -> None:
    """The case's stage is the first processing stage not yet done (FRD §7);
    a late document can move it back. Each change is logged."""
    from . import cases, progress

    case = cases.get_case(conn, case_id)
    if case is None:
        return
    stage = progress.compute(conn, root, case, running_job=running_job).stage
    if stage == case.stage:
        return
    with transaction(conn):
        conn.execute("UPDATE cases SET stage = ? WHERE id = ?", (stage, case_id))
        log_decision(
            conn, at=now_iso(), actor="system", case_id=case_id, action="case.stage",
            detail=dumps({"from": case.stage, "to": stage}),
        )
