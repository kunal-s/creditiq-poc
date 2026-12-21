"""What every loan against property check reads, loaded once per run and cached on the run's context.

The documents are read twice over: `completeness.Doc` carries a document's row (its identity, its period) and is
what engine/lap/attribution.py attributes; `facts.Doc` carries each value with its evidence, whether a person
entered it and whether it still waits for review (F-17.2, F-19.4), and is what a check's sides are built from.
Both are of the same documents, matched by id.

Also here: the vocabulary the checks read narrations and statuses by (config/app.yaml `lap_crosschecks`), the
helpers that turn a reading into a finding's side, and the outcome of a check that has too little to compare
(`absent`): incomplete when the case's checklist expects a source that is not on file, named; not applicable
otherwise, as business banking's `_absent` does.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import lru_cache

from ... import completeness
from ... import facts as facts_module
from ...config import load_app_config
from ...configstore import reader
from ...configstore.schema import CrossCheckRule
from ...contracts import Evidence, Finding, FindingSide, LapApplicant, LapProperty
from ...crosschecks import Context, _finding, _labels, _side
from ...db import connect
from ...parties import name_tolerance
from .. import attribution
from ..checklist import derive, owners_for
from ..config import load_lap_config
from ..labels import place, property_name
from ..read import lap_case

CASE = "case"
"""The key of the checks and the checklist items that belong to the case, not to an applicant or a property."""
DECLARED = "Application form"
"""The label of a value the applicant gave on the application form."""
PROPERTY_TYPES = {"property_title", "property_tax_receipt", "valuation_report", "society_noc", "property_completion"}
CHARGE_TYPES = {"encumbrance_certificate", "cersai_search_report", "title_search_report"}
"""The documents that list the charges on a property (XL-16): attributed to a property like its other documents, but
not read for its address or its keys."""


@dataclass(frozen=True)
class Vocabulary:
    salary: tuple[str, ...]
    rent: tuple[str, ...]
    revolving: tuple[str, ...]
    closed: tuple[str, ...]
    mandate: tuple[str, ...]
    narration: tuple[str, ...]
    label: tuple[str, ...]

    def has(self, kind: str, text: object) -> bool:
        lowered = str(text or "").lower()
        return any(re.search(rf"(?<![a-z0-9]){re.escape(w.lower())}(?![a-z0-9])", lowered)
                   for w in getattr(self, kind))


@lru_cache
def vocabulary() -> Vocabulary:
    cfg = load_app_config().get("lap_crosschecks") or {}

    def words(key: str) -> tuple[str, ...]:
        return tuple(str(w) for w in cfg.get(key, []))

    return Vocabulary(salary=words("salary_words"), rent=words("rent_words"), revolving=words("revolving_words"),
                      closed=words("closed_words"), mandate=words("mandate_words"),
                      narration=words("narration_words"), label=words("label_words"))


def configured_words(key: str) -> tuple[str, ...]:
    """A word list of config/app.yaml `lap_crosschecks` (empty when it is not given)."""
    return tuple(str(w) for w in (load_app_config().get("lap_crosschecks") or {}).get(key, []))


def mentions(words: Iterable[str], where: object) -> bool:
    """Whether any of these words or phrases is in the text, as whole words, in any case."""
    lowered = str(where or "").lower()
    return any(re.search(rf"(?<![a-z0-9]){re.escape(w.lower())}(?![a-z0-9])", lowered) for w in words)


@dataclass
class LapView:
    ctx: Context
    detail: object
    docs: list[facts_module.Doc]
    plain: dict[str, completeness.Doc]
    owners: dict[str, str | None]
    by_applicant: dict[str, list[facts_module.Doc]]
    by_property: dict[str, list[facts_module.Doc]]
    expected_for: dict[str, list[set[str]]]
    """For each applicant, property or the case: the document types each checklist item takes (any one meets it)."""
    files: dict[str, str] = field(default_factory=dict)

    @property
    def applicants(self) -> list[LapApplicant]:
        return list(self.detail.applicants) if self.detail else []

    @property
    def properties(self) -> list[LapProperty]:
        return list(self.detail.properties) if self.detail else []

    @property
    def loan(self) -> dict:
        return dict(self.detail.loan) if self.detail else {}

    def of(self, key: str, *types: str) -> list[facts_module.Doc]:
        """The documents attributed to an applicant (or a property), of these types (any type when none is named)."""
        return [d for d in self.by_applicant.get(key, self.by_property.get(key, []))
                if not types or set(types) & set(d.types)]

    def everyones(self, *types: str) -> list[facts_module.Doc]:
        return [d for d in self.docs if set(types) & set(d.types)]

    def identity(self, d: facts_module.Doc) -> dict:
        row = self.plain[d.id].row
        return json.loads(row["identity"] or "{}") if "identity" in row.keys() else {}

    def instance_key(self, d: facts_module.Doc) -> str:
        row = self.plain[d.id].row
        return str(row["instance_key"] or "") if "instance_key" in row.keys() else ""

    def file(self, d: facts_module.Doc) -> str:
        return self.files.get(d.id) or d.file_name or d.label

    def label(self, d: facts_module.Doc) -> str:
        kind = next((self.ctx.type_names.get(t, t) for t in d.types), "Document")
        return f"{kind} ({self.file(d)})"

    def property_scope(self, p: LapProperty) -> str:
        name, where = property_name(load_lap_config(), p.seq), place(p.values)
        return f"{name} ({where})" if where else name


def view(ctx: Context) -> LapView:
    cached = getattr(ctx, "_lap_view", None)
    if cached is not None:
        return cached
    conn = connect(ctx.root)
    try:
        detail = lap_case(conn, ctx.case.id)
        data = completeness.load_case_data(conn, ctx.case)
        read = {d.id: d for d in facts_module.load_documents(conn, ctx.root, ctx.case.id)}
    finally:
        conn.close()
    plain = [d for d in data.docs if d.status in completeness.USABLE and d.id in read]
    applicants = detail.applicants if detail else []
    owners = owners_for(plain, applicants, name_tolerance(ctx.root))
    found = LapView(ctx=ctx, detail=detail, docs=[read[d.id] for d in plain], plain={d.id: d for d in plain},
                    owners=owners, by_applicant={}, by_property={}, expected_for={},
                    files={d.id: d.label for d in plain})
    if detail is not None:
        _attribute(found, detail, plain, read)
    ctx._lap_view = found  # type: ignore[attr-defined]
    return found


def _attribute(found: LapView, detail, plain: list, read: dict) -> None:
    from ..required_fields import load_required_fields

    ctx = found.ctx
    mine = attribution.applicant_documents(ctx.root, ctx.case, detail, plain)
    found.by_applicant = {k: [read[d.id] for d in docs] for k, docs in mine.items()}
    config = load_required_fields()
    names, places = config.matching("owners"), config.matching("place")
    by_names = [*(names.pairs() if names else []), ("society_noc", "member_names"), ("title_search_report", "owners")]
    by_place = [*(places.pairs() if places else []), ("encumbrance_certificate", "property_description"),
                ("cersai_search_report", "searched_for"), ("title_search_report", "property_description"),
                ("property_completion", "property_address")]
    theirs = attribution.property_documents(ctx.root, detail, plain, PROPERTY_TYPES | CHARGE_TYPES, by_names, by_place)
    found.by_property = {k: [read[d.id] for d in docs] for k, docs in theirs.items()}
    lap = reader.load_checklist_taxonomy(ctx.root).lap
    if lap is None:
        return
    for i in derive(lap, load_lap_config(), ctx.case.case_type, detail).instances:
        key = i.applicant.key if i.applicant is not None else i.property.key if i.property is not None else CASE
        found.expected_for.setdefault(key, []).append(set(i.defn.satisfied_by))


# --- A reading, and the side it makes ---


@dataclass(frozen=True)
class Reading:
    """One value a document states: the document, the text as a check compares it, the stored value (for its
    evidence, its review state and whether a person entered it)."""

    doc: facts_module.Doc
    value: str
    stored: facts_module.Value | None = None


def text(value: object) -> str:
    return str(value).strip() if value not in (None, "") else ""


def readings(v: LapView, docs: list[facts_module.Doc], types: Iterable[str], fields: Iterable[str], *,
             identity: str | None = None, clean: Callable[[str], str] | None = None) -> list[Reading]:
    """What each document of these types states under one of these fields (or its identity key), in the order of
    `docs`; a document that states nothing gives no reading."""
    types, fields = list(types), list(fields)
    out = []
    for d in docs:
        if types and not set(types) & set(d.types):
            continue
        stored = d.get(*fields)
        value = text(stored.value) if stored is not None else ""
        if identity and not value:
            value = text(v.identity(d).get(identity))
        value = clean(value) if clean and value else value
        if value:
            out.append(Reading(d, value, stored))
    return out


def evidence(r: Reading) -> list[Evidence]:
    return r.doc.evidence(r.stored)


def doc_side(v: LapView, r: Reading, *, differs: bool = False, value: str | float | None = None) -> FindingSide:
    stored = r.stored
    return _side(v.label(r.doc), r.value if value is None else value, evidence(r),
                 bool(stored and stored.manual), awaiting=bool(stored and stored.pending), differs=differs,
                 field_ids=[stored.field_id] if stored is not None and stored.field_id else [],
                 sources=[r.doc.types[0]] if r.doc.types else [])


def declared_side(value: object, label: str = DECLARED) -> FindingSide:
    return _side(label, text(value) or None, [], manual=True)


def sides_of(v: LapView, declared: object | None, found: list[Reading], differs: Callable[[Reading], bool], *,
             limit: int = 6) -> list[FindingSide]:
    head = [declared_side(declared)] if declared is not None else []
    return head + [doc_side(v, r, differs=differs(r)) for r in found[:limit]]


def join(items: Iterable[str]) -> str:
    items = list(dict.fromkeys(i for i in items if i))
    if not items:
        return ""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def files_of(v: LapView, found: Iterable[Reading]) -> str:
    return join(v.file(r.doc) for r in found)


# --- Too little to compare ---


def absent(v: LapView, rule: CrossCheckRule, scope: str, key: str | None, *, types: Iterable[str] | None = None,
           sides: list[FindingSide] | None = None, na: str, unread: str | None = None) -> Finding:
    """Incomplete when a document the checklist expects of this applicant or property (of these types) is not on
    file (it is named), or when a document of these types is on file and states nothing (`unread`); otherwise not
    applicable (`na`)."""
    ctx = v.ctx
    wanted = list(types if types is not None else rule.sources)
    mine = v.docs if key in (None, CASE) else (v.by_applicant.get(key) or v.by_property.get(key) or [])
    on_file = {t for d in mine for t in d.types}
    items = [i for group in v.expected_for.values() for i in group] if key in (None, CASE) else v.expected_for.get(key, [])
    # An item is met by any one of the types it takes: a type is asked for only when none of its item's types is on file.
    unmet = set().union(*[i for i in items if not i & on_file]) if items else set()
    missing = [ctx.type_names.get(t, t) for t in wanted if t in unmet]
    if missing:
        return _finding(ctx, rule, "incomplete", sides or [], scope, note=f"{_labels(missing)} not on file.",
                        missing=missing)
    if unread and any(t in on_file for t in wanted):
        return _finding(ctx, rule, "incomplete", sides or [], scope, note=unread)
    return _finding(ctx, rule, "not_applicable", sides or [], scope, note=na)


def amount(value: object) -> float | None:
    try:
        return float(str(value).replace(",", "").replace("INR", "").strip())
    except (TypeError, ValueError):
        return None
