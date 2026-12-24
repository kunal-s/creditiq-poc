"""Verification fields on the Administration screen: everything a field may be built from, a draft's
problems, a draft tried on a case, and an edit turned into the changes a publish records.

A field is added or edited whole; it is switched off, never removed. Every draft is checked as a
publish from the configuration files is (the models in engine/xv_config.py, then the catalogue check
in engine/xv_catalogue.py), so the screen cannot publish what the command line would refuse.

This module reads the published configuration only; the publish itself is engine/admin_config.py's.
"""

from __future__ import annotations

import re
import typing
from pathlib import Path
from typing import Any, Callable

from pydantic import ValidationError

from . import xv_catalogue
from .configstore import reader
from .configstore.schema import GstLine, StatementsSection
from .contracts.admin import (
    CatalogueColumn,
    CatalogueDerive,
    CatalogueDocumentType,
    CatalogueLine,
    CatalogueRowSelector,
    CatalogueTable,
    CatalogueTolerance,
    FieldDraft,
    FieldTrial,
    VerificationCatalogue,
    VerificationOptions,
)
from .xv_config import (
    DERIVES,
    METHOD_KINDS,
    CaseField,
    CheckArea,
    Combine,
    CompareMethod,
    CompositeKey,
    Coverage,
    DocumentsDiffer,
    Grain,
    KeyPart,
    ListSide,
    PassWhen,
    RowFilter,
    SetReport,
    SnapMode,
    SourceRole,
    VerificationField,
    VerificationFieldsConfig,
    WindowTo,
)

SECTION = "verification_fields"
FIELD_ID = re.compile(r"^[A-Za-z0-9]+(-[A-Za-z0-9]+)*$")
LEGACY = ("The cases run the cross-checks of the crosschecks section (verification_fields: legacy_rules); "
          "switch it off to edit verification fields here.")


def _choices(annotation: Any) -> list[str]:
    """The values a Literal (or an optional Literal) allows."""
    args = typing.get_args(annotation)
    if args and all(isinstance(a, str) for a in args):
        return list(args)
    return [v for a in args for v in _choices(a)]


def _field_choices(model: type, name: str) -> list[str]:
    return _choices(model.model_fields[name].annotation)


def line_name(key: str, line: Any) -> str:
    """A statement line's name: how it is printed (its first wording), else its key in words."""
    if isinstance(line, list):  # a line printed in several places: named as its first place prints it
        line = line[0] if line else None
    wordings = getattr(line, "wordings", None) or []
    text = wordings[0] if wordings else key.replace("_", " ")
    return text[:1].upper() + text[1:]


# --- What a field may be built from ---


def catalogue(root: Path) -> VerificationCatalogue:
    """The published verification fields, and every document field, statement line, computed value,
    tolerance and choice a field may name."""
    config = reader.load_verification_fields(root)
    statements = reader.load_statements(root)
    types = xv_catalogue.build(reader.published_ingestion_sections(root).get("document_types") or {})
    names = {t.id: t.name for t in reader.load_document_types(root).types}
    statement_tables = {line.table for line in statements.lines.values()}
    # An income tax return's line may name several places it is printed (a list): each one's table counts.
    itr_tables = {place.table for line in statements.itr_lines.values()
                  for place in (line if isinstance(line, list) else [line])}

    def families(cat: xv_catalogue.TypeCatalogue) -> list:
        tables = set(cat.tables)
        return [f for f, wanted in (("statement", statement_tables), ("itr", itr_tables)) if tables & wanted]

    documents = [CatalogueDocumentType(
        id=type_id, name=names.get(type_id, cat.name),
        fields=[CatalogueColumn(name=n, kind=k) for n, k in cat.fields.items() if n not in cat.tables],
        tables=[CatalogueTable(name=t, columns=[CatalogueColumn(name=c, kind=k) for c, k in cols.items()])
                for t, cols in cat.tables.items()],
        line_families=families(cat),
    ) for type_id, cat in sorted(types.items(), key=lambda kv: names.get(kv[0], kv[1].name))]
    lines = ([CatalogueLine(id=k, label=line_name(k, v), family="statement") for k, v in statements.lines.items()]
             + [CatalogueLine(id=k, label=line_name(k, None), family="derived") for k in statements.derived]
             + [CatalogueLine(id=k, label=line_name(k, v), family="itr") for k, v in statements.itr_lines.items()])
    selectors = [CatalogueRowSelector(key=name, table=value.table, column=value.column)
                 for name in StatementsSection.model_fields
                 if isinstance(value := getattr(statements, name), GstLine)]
    tolerances = [CatalogueTolerance(key=t.key, label=t.label, value=t.value, unit=t.unit,
                                     percent=t.percent, amount=t.amount, pass_when=t.pass_when)
                  for t in reader.load_tolerances(root).tolerances]
    return VerificationCatalogue(
        version=reader.published_version(root)["version"],
        legacy_rules=config.legacy_rules,
        fields=config.verification_fields,
        filters=config.filters,
        keys=config.keys,
        document_types=documents,
        lines=lines,
        row_selectors=selectors,
        derives=[CatalogueDerive(name=n, label=d.label, kind=d.kind, value_kind=d.value_kind, doc_type=d.doc_type,
                                 coverage=list(d.coverage), member_key=d.member_key, available=d.available)
                 for n, d in DERIVES.items()],
        tolerances=tolerances,
        options=options(),
    )


def options() -> VerificationOptions:
    """Every value each choice allows, read from the models the engine validates against."""
    return VerificationOptions(
        areas=_choices(CheckArea),
        kinds=_field_choices(VerificationField, "kind"),
        severities=_field_choices(VerificationField, "severity"),
        grains=_choices(Grain),
        combines=_choices(Combine),
        methods=_choices(CompareMethod),
        method_kinds={m: sorted(kinds) for m, kinds in METHOD_KINDS.items()},
        roles=_choices(SourceRole),
        coverage=_choices(Coverage),
        documents_differ=_choices(DocumentsDiffer),
        set_reports=_choices(SetReport),
        case_fields=_choices(CaseField),
        window_to=_choices(WindowTo),
        snap=_choices(SnapMode),
        filter_match=_field_choices(RowFilter, "match"),
        normalise=_field_choices(KeyPart, "normalise"),
        list_sides=_choices(ListSide),
        pass_when=_choices(PassWhen),
    )


# --- Applying edits ---


# The parts of a rule a problem can sit in, as the editor names them (a list's position counts from 1).
_NUMBERED = {"sources": "Source", "lists": "List", "parts": "Part"}
_NAMED = {"members": None, "windows": None, "attributes": None, "compare": "comparison",
          "completed_years": "completed years", "year_to_date": "year to date"}


def _where(loc: tuple) -> str:
    """Where in a rule a problem sits, in the editor's words: "Source 2 · grain", "List 1"."""
    words: list[str] = []
    parts = [p for p in loc if p not in ("function-after", "function-before")]
    i = 0
    while i < len(parts):
        part = parts[i]
        nxt = parts[i + 1] if i + 1 < len(parts) else None
        if part in _NUMBERED and isinstance(nxt, int):
            words.append(f"{_NUMBERED[part]} {nxt + 1}")
            i += 2
            continue
        if part in _NAMED:
            if _NAMED[part]:
                words.append(_NAMED[part])
        else:
            words.append(str(part).replace("_", " "))
        i += 1
    return " · ".join(words)


def _errors(where: str, e: ValidationError) -> list[str]:
    """Pydantic's errors in words, each saying where."""
    out = []
    for err in e.errors():
        loc = _where(tuple(err["loc"]))
        msg = err["msg"].removeprefix("Value error, ")
        out.append(f"{where}{(' · ' + loc) if loc else ''}: {msg}")
    return out


def _leaves(value: Any, path: str = "") -> dict[str, Any]:
    """A dump as path → value: objects and lists of objects opened up, a list of plain values kept whole."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            out.update(_leaves(v, f"{path}.{k}" if path else str(k)))
        return out
    if isinstance(value, list) and any(isinstance(v, (dict, list)) for v in value):
        out = {}
        for i, v in enumerate(value):
            out.update(_leaves(v, f"{path}[{i}]"))
        return out
    if isinstance(value, list):
        return {path: ", ".join(str(v) for v in value)}
    return {path: value}


def diff(before: Any, after: Any) -> list[tuple[str, Any, Any]]:
    """Each part that differs between two dumps: (path, before, after), in the order the after reads."""
    a, b = _leaves(before), _leaves(after)
    return [(p, a.get(p), b.get(p)) for p in list(dict.fromkeys([*b, *a])) if a.get(p) != b.get(p)]


def _dump(model: Any) -> Any:
    return model.model_dump(mode="json", by_alias=True, exclude_defaults=True)


Change = Callable[[str, str, str, Any, Any], None]
"""record(item, label, field, before, after): one change, in the verification_fields section."""


def apply(config: VerificationFieldsConfig, fields: dict[str, dict], filters: dict[str, dict],
          keys: dict[str, dict], record: Change, problems: list[str]) -> None:
    """Put the edited filters, keys and fields into `config` (changed in place), recording each change
    and each reason one cannot be made. Fields are added or replaced whole, never removed."""
    if not (fields or filters or keys):
        return
    if config.legacy_rules:
        problems.append(LEGACY)
        return
    for kind, edits, model, held in (("Row filter", filters, RowFilter, config.filters),
                                     ("Key", keys, CompositeKey, config.keys)):
        for name, raw in edits.items():
            if not name.replace("_", "").isalnum():
                problems.append(f"{kind} {name!r}: give a name of letters, digits and underscores.")
                continue
            try:
                new = model.model_validate(raw)
            except ValidationError as e:
                problems += _errors(f"{kind} {name}", e)
                continue
            old = held.get(name)
            label = f"{kind}: {name}"
            item = f"{'filters' if model is RowFilter else 'keys'}.{name}"
            if old is None:
                record(item, label, "added", None, name)
            else:
                for path, before, after in diff(_dump(old), _dump(new)):
                    record(item, label, path, before, after)
            held[name] = new
    by_id = {f.id: i for i, f in enumerate(config.verification_fields)}
    for field_id, raw in fields.items():
        where = f"{field_id} {raw.get('title') or ''}".strip()
        if raw.get("id") != field_id:
            problems.append(f"{where}: the field's id must be {field_id!r}.")
            continue
        if not FIELD_ID.match(field_id):
            problems.append(f"{where}: give an id of letters, digits and hyphens (VF-12).")
            continue
        try:
            new = VerificationField.model_validate(raw)
        except ValidationError as e:
            problems += _errors(where, e)
            continue
        label = f"{new.id} {new.title}"
        if field_id not in by_id:
            record(field_id, label, "added", None, new.title)
            config.verification_fields.append(new)
            by_id[field_id] = len(config.verification_fields) - 1
            continue
        old = config.verification_fields[by_id[field_id]]
        for path, before, after in diff(_dump(old), _dump(new)):
            record(field_id, label, path, before, after)
        config.verification_fields[by_id[field_id]] = new


# --- A draft's problems, and a draft tried on a case ---


def _draft(root: Path, draft: FieldDraft) -> tuple[VerificationFieldsConfig | None, VerificationField | None, list[str]]:
    """The published fields with the draft in them, the draft field, and its problems."""
    config = reader.load_verification_fields(root).model_copy(deep=True)
    problems: list[str] = []
    field_id = str(draft.field.get("id") or "")
    if not field_id:
        return None, None, ["Give the field an id."]
    apply(config, {field_id: draft.field}, draft.filters, draft.keys, lambda *_: None, problems)
    if problems:
        return None, None, problems
    try:
        config = VerificationFieldsConfig.model_validate(config.model_dump(mode="json", by_alias=True))
    except ValidationError as e:
        return None, None, _errors(SECTION, e)
    statements = reader.load_statements(root)
    types = xv_catalogue.build(reader.published_ingestion_sections(root).get("document_types") or {})
    prefix = f"verification_fields.{field_id}"
    found = [p.removeprefix("verification_fields.") for p in xv_catalogue.problems(config, types, statements)
             if p.startswith(prefix + ":") or p.startswith(prefix + ".")]
    return config, config.by_id(field_id), found


def check(root: Path, draft: FieldDraft) -> list[str]:
    """Why the draft could not be published; empty when it could."""
    return _draft(root, draft)[2]


def try_on_case(root: Path, case: Any, facts: Any, docs: list, draft: FieldDraft) -> FieldTrial:
    """What the draft makes of the case, step by step; nothing is recorded."""
    from . import xv_runner

    config, field, problems = _draft(root, draft)
    if problems or config is None or field is None:
        return FieldTrial(problems=problems, case=case.id, as_of=case.as_of)
    names = {d.id: (d.file_name or (d.type_names[0] if d.type_names else d.id)) for d in docs}
    out = xv_runner.trial(root, case, facts, docs, field, config, paths=False)
    for step in out["steps"]:
        for v in step["collected"]:
            v["document_name"] = names.get(v["document"])
        for c in step["combined"]:
            for d in c["documents_differ"]:
                d["document_name"] = names.get(d["document"])
    return FieldTrial.model_validate({"problems": [], **out})
