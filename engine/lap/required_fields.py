"""Loan against property: the bare minimum each applicant and each property must show before the case goes to
credit review (config/lap_required_fields.yaml; docs/lap-functional-requirements.md L-11, L-12).

Business banking's required fields are config/ingestion/fields.yaml `required_fields`, read by engine/pending.py
(F-13.6); this list is loan against property's alone, so that one and the code that reads it are unchanged. The
meaning is the same: a field is missing for an applicant (or a property) only when a document of that applicant
(or property) of a type that should supply it is on file and none of those documents shows a value. A document
not received is the checklist's business, not this one's.

Whose a document is (L-07.5):
- an applicant's, as the checklist attributes it (engine/lap/checklist.py): by PAN, then the last four digits of
  the Aadhaar number, then name; a document naming no one counts for the only applicant with an item taking it;
- a property's, by the owners' names it shows, then the property's PIN code or city; with one property, every
  property document is that property's.
A document that cannot be told apart counts for no one: it waits for a person, as its party flag asks.

Bootstrap configuration like config/lap_intake.yaml: checked when first read, so a source that is not a field of
a document type, a waiver that is not a checkbox of the form, or a check that is not a loan against property
cross-check stops the engine at start. Read-only; never the configuration writer (CLAUDE.md rule 4).
"""

from __future__ import annotations

import re
import sqlite3
import string
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .. import completeness
from ..completeness import USABLE, Doc
from ..config import REPO_ROOT
from ..configstore import reader
from ..contracts import CaseDetail, LapCaseDetail
from . import PRODUCT
from . import attribution
from .config import LapConfig, load_lap_config
from .labels import place, property_name, text
from .read import lap_case

PATH = REPO_ROOT / "config" / "lap_required_fields.yaml"
FIELDS = REPO_ROOT / "config" / "ingestion" / "fields.yaml"
CROSSCHECKS = REPO_ROOT / "config" / "crosschecks.yaml"
SECTION_OF = {"applicant": "applicants", "property": "properties"}
"""The form section (config/lap_intake.yaml) whose rows each scope's requirements are for."""
SOURCE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
WORDING_PLACEHOLDERS: dict[str, set[str]] = {
    "applicant_gap": {"name", "field"},
    "property_gap": {"property", "field"},
    "query": {"field", "subject", "stops"},
    "query_stops": {"stops"},
}


class RequiredFieldsError(ValueError):
    """config/lap_required_fields.yaml does not hold together."""


class Requirement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1)
    sources: list[str] = Field(alias="from", min_length=1)
    unless: str | None = None
    stops: list[str] = Field(default_factory=list)
    match: Literal["owners", "place"] | None = None

    def pairs(self) -> list[tuple[str, str]]:
        """Each source as (document type, field)."""
        return [(s.split(".", 1)[0], s.split(".", 1)[1]) for s in self.sources]

    def types(self) -> set[str]:
        return {t for t, _ in self.pairs()}


class Wording(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    applicant_gap: str
    property_gap: str
    query: str
    query_stops: str


class RequiredFields(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    applicant: list[Requirement] = Field(min_length=1)
    property: list[Requirement] = Field(min_length=1)
    wording: Wording

    def matching(self, kind: str) -> Requirement | None:
        return next((r for r in self.property if r.match == kind), None)


# --- The configuration, checked ---


def _placeholders(value: str) -> set[str]:
    try:
        return {f for _, f, _, _ in string.Formatter().parse(value) if f is not None}
    except ValueError:
        return {"{"}


def _problems(config: RequiredFields, types: dict, checks: set[str], lap: LapConfig) -> list[str]:
    problems = []
    for scope in ("applicant", "property"):
        requirements: list[Requirement] = getattr(config, scope)
        ids = [r.id for r in requirements]
        problems += [f"{scope}.{i}: listed twice" for i in sorted({i for i in ids if ids.count(i) > 1})]
        checkboxes = {f.id for f in lap.section(SECTION_OF[scope]).fields if f.kind == "checkbox"}
        for r in requirements:
            where = f"{scope}.{r.id}"
            for source in r.sources:
                kind, _, field = source.partition(".")
                spec = types.get(kind)
                fields = (spec.get("fields") or {}) if isinstance(spec, dict) else {}
                if not SOURCE.match(source):
                    problems.append(f"{where}: {source!r} is not <document type>.<field>")
                elif kind not in types:
                    problems.append(f"{where}: {kind!r} is not a document type of config/ingestion/fields.yaml")
                elif field not in fields:
                    problems.append(f"{where}: {field!r} is not a field of {kind}")
            if r.unless is not None and r.unless not in checkboxes:
                problems.append(f"{where}: unless {r.unless!r} is not a checkbox of the form's {SECTION_OF[scope]}")
            problems += [f"{where}: stops {s!r} is not a rule of config/crosschecks.yaml lap_rules"
                         for s in r.stops if s not in checks]
            if r.match is not None and scope != "property":
                problems.append(f"{where}: only a property requirement tells documents apart (match)")
        for kind in ("owners", "place"):
            if sum(1 for r in requirements if r.match == kind) > 1:
                problems.append(f"{scope}: only one requirement may match by {kind}")
    for key, allowed in WORDING_PLACEHOLDERS.items():
        if _placeholders(getattr(config.wording, key)) - allowed:
            problems.append(f"wording.{key} may use only {sorted(allowed)}")
    return problems


def parse(raw: object, types: dict, checks: set[str], lap: LapConfig) -> RequiredFields:
    """The configuration, checked against the document fields (`types` of config/ingestion/fields.yaml), the loan
    against property cross-checks and the form; RequiredFieldsError naming every problem found."""
    try:
        config = RequiredFields.model_validate(raw)
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        raise RequiredFieldsError(f"config/lap_required_fields.yaml: {where}: {first['msg']}") from e
    problems = _problems(config, types if isinstance(types, dict) else {}, checks, lap)
    if problems:
        raise RequiredFieldsError("config/lap_required_fields.yaml: " + "; ".join(problems))
    return config


def _yaml(path: Path) -> dict:
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, dict) else {}


@lru_cache
def load_required_fields() -> RequiredFields:
    checks = {r.get("id") for r in _yaml(CROSSCHECKS).get("lap_rules") or [] if isinstance(r, dict)}
    return parse(yaml.safe_load(PATH.read_text(encoding="utf-8")), _yaml(FIELDS).get("types") or {},
                 {c for c in checks if c}, load_lap_config())


# --- The gaps of a case ---


@dataclass(frozen=True)
class LapGap:
    """A requirement an applicant's or a property's documents on file do not show (the gate's
    `required_fields`, as business banking's engine/pending.Gap)."""

    field: str
    """The requirement's id and the applicant's or property's key ("pan:a1")."""
    label: str
    stops: tuple[str, ...]
    query: str
    """How the query list asks for it."""


def _shown(d: Doc, requirement: Requirement) -> bool:
    return any(attribution.values(d, f) for t, f in requirement.pairs() if t in d.types)


def _missing(requirement: Requirement, docs: list[Doc]) -> bool:
    """On file and shown by none: the requirement's documents of this applicant or property show no value."""
    relevant = [d for d in docs if requirement.types() & set(d.types)]
    return bool(relevant) and not any(_shown(d, requirement) for d in relevant)


def _applicant_documents(root: Path, case: CaseDetail, detail: LapCaseDetail,
                         docs: list[Doc]) -> dict[str, list[Doc]]:
    """Each applicant's documents, as the checklist attributes them (engine/lap/attribution.py)."""
    return attribution.applicant_documents(root, case, detail, docs)


def _property_documents(root: Path, detail: LapCaseDetail, docs: list[Doc],
                        config: RequiredFields) -> dict[str, list[Doc]]:
    """Each property's documents: every one with a single property, otherwise those told apart."""
    types = {t for r in config.property for t in r.types()}
    by_names, by_place = config.matching("owners"), config.matching("place")
    return attribution.property_documents(root, detail, docs, types, by_names.pairs() if by_names else [],
                                          by_place.pairs() if by_place else [])


def _join(items: list[str]) -> str:
    items = list(dict.fromkeys(i for i in items if i))
    if len(items) <= 1:
        return items[0] if items else ""
    return ", ".join(items[:-1]) + " and " + items[-1]


def _gap(config: RequiredFields, r: Requirement, key: str, label: str, subject: str,
         titles: dict[str, str]) -> LapGap:
    stops = tuple(titles[s] for s in r.stops if s in titles)
    words = config.wording
    stopped = words.query_stops.format(stops=_join(list(stops))) if stops else ""
    return LapGap(field=f"{r.id}:{key}", label=label, stops=stops,
                  query=words.query.format(field=r.label, subject=subject, stops=stopped))


def _applies(r: Requirement, values: dict) -> bool:
    return not (r.unless and values.get(r.unless) is True)


def applicable(conn: sqlite3.Connection, case_id: str) -> set[str]:
    """The gaps the case's applicants and properties may have now (`<requirement>:<key>`): a gap that left the
    query list while still among them was met; one that is not was taken off with its applicant, property or
    requirement."""
    detail = lap_case(conn, case_id)
    if detail is None:
        return set()
    config = load_required_fields()
    return ({f"{r.id}:{a.key}" for a in detail.applicants for r in config.applicant if _applies(r, a.values)}
            | {f"{r.id}:{p.key}" for p in detail.properties for r in config.property if _applies(r, p.values)})


def gaps(conn: sqlite3.Connection, root: Path, case: CaseDetail) -> list[LapGap]:
    """Each requirement an applicant or a property is missing, applicants first, in the form's order; none for
    a case with no form."""
    detail = lap_case(conn, case.id)
    if detail is None or not case.as_of or case.product != PRODUCT:
        return []
    config, lap = load_required_fields(), load_lap_config()
    docs = [d for d in completeness.load_case_data(conn, case).docs if d.status in USABLE]
    titles = {r.id: r.title for r in reader.load_crosschecks(root).rules_for(PRODUCT)}
    mine = _applicant_documents(root, case, detail, docs)
    out: list[LapGap] = []
    for a in detail.applicants:
        for r in config.applicant:
            if _applies(r, a.values) and _missing(r, mine.get(a.key, [])):
                label = config.wording.applicant_gap.format(name=a.name, field=r.label)
                out.append(_gap(config, r, a.key, label, a.name, titles))
    theirs = _property_documents(root, detail, docs, config)
    for p in detail.properties:
        where, own = place(p.values), property_name(lap, p.seq)
        subject = f"{own} ({where})" if where else own
        for r in config.property:
            if _applies(r, p.values) and _missing(r, theirs.get(p.key, [])):
                label = config.wording.property_gap.format(property=subject, field=r.label)
                out.append(_gap(config, r, p.key, label, subject, titles))
    return out
