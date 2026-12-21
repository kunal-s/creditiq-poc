"""What the documents are read for, as a verification field names it: each document type's extracted
fields, tables and their columns, with the kind of value each is (identifier, name, amount ...).

Built from the published document types of the document-processing service
(config/ingestion/document_types.json) and statements.yaml's lines. Used to check a field's paths and
comparisons when a version is published, by the dry run, and by anything that offers the fields to
choose from.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .xv_config import DERIVES, LINE_PATH, METHOD_KINDS, SourceSpec, VerificationField, VerificationFieldsConfig

if TYPE_CHECKING:
    from .configstore.schema import StatementsSection

CASE_DOCUMENTS = "case_documents"
"""Documents of the types people make on an appraisal: their fields are not known in advance."""

DEFAULT_KIND = {"number": "amount", "date": "date", "boolean": "flag", "array": "list", "string": "text"}


def kind_of(defn: dict) -> str:
    """A field's or column's kind: as the catalogue says, or what its type implies."""
    return defn.get("kind") or DEFAULT_KIND.get(defn.get("type") or "string", "text")


@dataclass
class TypeCatalogue:
    name: str
    fields: dict[str, str] = field(default_factory=dict)
    """Field name → kind."""
    tables: dict[str, dict[str, str]] = field(default_factory=dict)
    """Table (or list-of-records field) → column → kind."""


def build(ingestion_document_types: dict) -> dict[str, TypeCatalogue]:
    """Document type id → what it is read for."""
    out: dict[str, TypeCatalogue] = {}
    for d in ingestion_document_types.get("documents", []):
        schema = d.get("schema") or {}
        cat = TypeCatalogue(name=d.get("display_name") or d["document_type"])
        for f in schema.get("fields", []):
            cat.fields[f["name"]] = kind_of(f)
            items = f.get("items") or {}
            if items.get("type") == "object" and items.get("fields"):
                cat.tables[f["name"]] = {s["name"]: kind_of(s) for s in items["fields"]}
        for t in schema.get("tables", []):
            cat.tables[t["name"]] = {c["name"]: kind_of(c) for c in t.get("columns", [])}
        out[d["document_type"]] = cat
    return out


@dataclass
class Resolved:
    kind: str | None
    """The kind of value the path reads; None when it cannot be known (case_documents)."""
    problem: str | None = None
    table: str | None = None
    columns: dict[str, str] = field(default_factory=dict)
    """The other columns of the row the path reads, for a table path."""


def resolve(path: str, catalogue: dict[str, TypeCatalogue], statements: "StatementsSection | None") -> Resolved:
    """What a `from` path reads, or why it reads nothing."""
    m = LINE_PATH.match(path)
    if m:
        doc_type, form, line = m[1], m[2], m[3]
        if doc_type not in catalogue:
            return Resolved(None, f"{path!r}: no document type {doc_type!r}")
        if statements is not None:
            itr = form == "line_itr" or doc_type == "income_tax_return"
            known = set(statements.itr_lines) if itr else set(statements.lines) | set(statements.derived)
            if line not in known:
                return Resolved(None, f"{path!r} names no line in statements.{'itr_lines' if itr else 'lines'}")
        return Resolved("amount")
    parts = path.split(".")
    doc_type = parts[0]
    if doc_type == CASE_DOCUMENTS:
        return Resolved(None)
    cat = catalogue.get(doc_type)
    if cat is None:
        return Resolved(None, f"{path!r}: no document type {doc_type!r}")
    if len(parts) == 2:
        if parts[1] in cat.fields:
            return Resolved(cat.fields[parts[1]])
        return Resolved(None, f"{path!r}: {cat.name} is not read for {parts[1]!r} "
                              f"(its fields: {', '.join(sorted(cat.fields)) or 'none'})")
    if len(parts) == 3:
        table = cat.tables.get(parts[1])
        if table is None:
            return Resolved(None, f"{path!r}: {cat.name} has no table {parts[1]!r} "
                                  f"(its tables: {', '.join(sorted(cat.tables)) or 'none'})")
        if parts[2] not in table:
            return Resolved(None, f"{path!r}: table {parts[1]!r} has no column {parts[2]!r} "
                                  f"(its columns: {', '.join(table)})")
        return Resolved(table[parts[2]], table=parts[1], columns=table)
    return Resolved(None, f"{path!r}: a path is type.field, type.table.column or type.line:line_id")


def source_kind(spec: SourceSpec, catalogue: dict[str, TypeCatalogue],
                statements: "StatementsSection | None") -> Resolved:
    """The kind of value a source gives: its derive's, or what its path reads."""
    resolved = resolve(spec.from_, catalogue, statements) if spec.from_ else Resolved(None)
    if resolved.problem:
        return resolved
    if spec.derive:
        return Resolved(DERIVES[spec.derive].value_kind, table=resolved.table, columns=resolved.columns)
    return resolved


def problems(config: VerificationFieldsConfig, catalogue: dict[str, TypeCatalogue],
             statements: "StatementsSection | None") -> list[str]:
    """Every path that reads nothing, every comparison that does not suit the values it compares, and
    every row filter, row selector or match key that names nothing: what a publish must not let through."""
    out: list[str] = []
    from .xv_evaluate import line_labels as _line_labels

    line_labels = _line_labels(statements)
    for f in config.verification_fields:
        where = f"verification_fields.{f.id}"
        for vf in f.expand(line_labels):
            out += _scalar_problems(vf, where, config, catalogue, statements) if vf.kind == "scalar" else []
        if f.kind == "set":
            out += _set_problems(f, where, config, catalogue, statements)
    return list(dict.fromkeys(out))


def _scalar_problems(f: VerificationField, where: str, config: VerificationFieldsConfig,
                     catalogue: dict[str, TypeCatalogue], statements: "StatementsSection | None") -> list[str]:
    out: list[str] = []
    # A field with windows is compared as each window says; one without, as its own compare says.
    methods = [c.method for c in f.compares()[1:]] if f.windows.any else [f.compare.method]
    for s in f.sources:
        r = source_kind(s, catalogue, statements)
        if r.problem:
            out.append(f"{where}: {r.problem}")
            continue
        if s.rows is not None:
            selector = getattr(statements, s.rows, None) if statements is not None else None
            # A row selector names the table and the row wordings it keeps (statements.yaml gst_outward).
            if statements is not None and not (hasattr(selector, "table") and hasattr(selector, "wordings")):
                out.append(f"{where}: rows: {s.rows!r} names no row selector in statements.yaml")
            if r.table is None:
                out.append(f"{where}: rows: {s.rows!r} selects a table's rows; {s.from_!r} is not a table column")
        if s.only is not None:
            flt = config.filters[s.only]
            if r.table is None:
                out.append(f"{where}: only: {s.only!r} filters a table's rows; {s.from_!r} is not a table column")
            elif flt.column not in r.columns:
                out.append(f"{where}: filter {s.only!r} reads column {flt.column!r}, which table {r.table!r} lacks")
        if r.kind is None or s.role == "reference":
            continue
        for method in methods:
            if r.kind not in METHOD_KINDS[method]:
                out.append(f"{where}: {s.from_ or s.derive} is a {r.kind}, which a {method!r} comparison does not suit")
    return out


def _set_problems(f: VerificationField, where: str, config: VerificationFieldsConfig,
                  catalogue: dict[str, TypeCatalogue], statements: "StatementsSection | None") -> list[str]:
    out: list[str] = []
    assert f.members is not None
    composite = {k: v for k, v in config.keys.items() if k in f.members.match_on}
    for lst in f.members.lists:
        if lst.from_ is None:
            key = DERIVES[lst.derive].member_key if lst.derive else None
            if key and key not in f.members.match_on:
                out.append(f"{where}: {lst.derive} gives members by {key!r}, which match_on does not list")
            continue
        r = resolve(lst.from_, catalogue, statements)
        if r.problem:
            out.append(f"{where}: {r.problem}")
            continue
        doc_type = lst.from_.split(".")[0]
        if doc_type == CASE_DOCUMENTS:
            continue
        # Where the list's other values are read: the row's columns, or the document's fields.
        available = set(r.columns) if r.table else set(catalogue[doc_type].fields)
        if lst.only is not None:
            flt = config.filters[lst.only]
            if r.table is None or flt.column not in r.columns:
                out.append(f"{where}: filter {lst.only!r} reads column {flt.column!r}, which {lst.from_!r} has no row of")
        for name, key in composite.items():
            for part in key.parts:
                if not set(part.columns) & available:
                    out.append(f"{where}: key {name!r} reads one of {part.columns} from {lst.from_!r}, "
                               "which states none of them")
    for name, attr in f.attributes.items():
        for path in attr.paths():
            if path in DERIVES:
                kind = DERIVES[path].value_kind
            else:
                r = resolve(path, catalogue, statements)
                if r.problem:
                    out.append(f"{where}.attributes.{name}: {r.problem}")
                    continue
                kind = r.kind
            if kind and kind not in METHOD_KINDS[attr.compare.method]:
                out.append(f"{where}.attributes.{name}: {path} is a {kind}, which a "
                           f"{attr.compare.method!r} comparison does not suit")
    for key in f.members.match_on:
        if key in config.keys:
            continue
        lists = [lst for lst in f.members.lists if lst.enabled and lst.from_ and not lst.from_.startswith(CASE_DOCUMENTS)]
        readable = False
        for lst in lists:
            r = resolve(lst.from_ or "", catalogue, statements)
            cols = set(r.columns) if r.table else set(catalogue.get(lst.from_.split(".")[0], TypeCatalogue("")).fields)
            last = (lst.from_ or "").split(".")[-1]
            if key in cols or key == last or (last.endswith("_name") and key == "name") or key in last:
                readable = True
        if not readable and lists:
            out.append(f"{where}: match_on {key!r} is read by none of the lists, and no key in 'keys' is named so")
    return out


def describe(catalogue: dict[str, TypeCatalogue]) -> dict[str, Any]:
    """The catalogue as plain data (for a screen offering the fields to choose from)."""
    return {t: {"name": c.name, "fields": c.fields, "tables": c.tables} for t, c in sorted(catalogue.items())}
