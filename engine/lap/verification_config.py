"""Loan against property: the verifications a case is checked by (config/lap_verifications.yaml; L-15).

Bootstrap configuration like config/lap_intake.yaml: checked when first read, so a kind with no scope, a
band that does not rise, an outcome status that is not a status or a label that is not a key of
terminology/rbl.yaml stops the engine at start and never reaches a request. Read-only; never the
configuration writer (CLAUDE.md rule 4).
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..config import REPO_ROOT

PATH = REPO_ROOT / "config" / "lap_verifications.yaml"
TERMINOLOGY = REPO_ROOT / "terminology" / "rbl.yaml"
VALUERS = "valuers"
"""A kind's `count` that takes the number of valuers from the loan amount's band."""
FIELD_PREFIX = "lap.verifications.field."
TABLE_PREFIX = "lap.verifications.table."
COLUMN_PREFIX = "lap.verifications.column."
RELATED_PREFIX = "lap.verifications.related."
"""The terminology keys that name a report's fields, tables, columns and related documents are these prefixes
and the field's, table's, column's or document type's id."""
MAX_TASKS = 5
"""The most tasks of one kind a scope may take."""


class VerificationConfigError(ValueError):
    """config/lap_verifications.yaml does not hold together."""


class _Item(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    label: str = Field(min_length=1)


class Who(BaseModel):
    """Which applicants an `applicant` kind is proposed for."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    income: bool = False
    """Only applicants whose income is counted (config/lap_grids.yaml `income`)."""
    profiles: list[str] = Field(default_factory=list)
    """When given, only applicants of these profiles."""
    not_profiles: list[str] = Field(default_factory=list)
    """Never applicants of these profiles."""


class OutcomeWords(BaseModel):
    """The words of a report's read field that mean an outcome."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: str = Field(min_length=1)
    words: list[str] = Field(min_length=1)


class Read(BaseModel):
    """How the outcome is read from a report: the field, and the words that mean each outcome. The words are
    tried longest first, whole words only, so "not clear" is never read as "clear"."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    field: str = Field(min_length=1)
    outcomes: list[OutcomeWords] = Field(min_length=1)

    def ranked(self) -> list[tuple[str, re.Pattern[str]]]:
        """(outcome, pattern) for every word, the longest word first."""
        pairs = sorted(((w.casefold(), o.outcome) for o in self.outcomes for w in o.words),
                       key=lambda p: (-len(p[0]), p[0]))
        return [(outcome, re.compile(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])")) for word, outcome in pairs]

    def outcome_of(self, said: str | None) -> str | None:
        """The outcome a report's words mean, or None when they mean none (nothing is guessed)."""
        text = (said or "").casefold()
        return next((outcome for outcome, pattern in self.ranked() if pattern.search(text)), None)


ShowFormat = Literal["text", "inr", "number"]


class ShowField(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    field: str = Field(min_length=1)
    format: ShowFormat = "text"
    optional: bool = False
    """Shown only when the report has it."""


class ShowTable(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    table: str = Field(min_length=1)
    columns: list[str] = Field(min_length=1)


class Show(BaseModel):
    """What of a report the screen shows: fields and tables, in this order."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fields: list[ShowField] = Field(default_factory=list)
    tables: list[ShowTable] = Field(default_factory=list)


class Related(Show):
    """Another document of the case shown beside the report (a title search shows the encumbrance certificate
    and the CERSAI search)."""

    types: list[str] = Field(min_length=1)


class Report(BaseModel):
    """The report that answers a task: which documents on the case are offered for it (L-15.4), how its outcome
    is read and what is shown of it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    types: list[str] = Field(min_length=1)
    read: Read | None = None
    show: Show | None = None
    related: list[Related] = Field(default_factory=list)
    kind_field: str | None = None
    contains: str | None = None
    name_field: str | None = None
    place_field: str | None = None

    @model_validator(mode="after")
    def _together(self) -> "Report":
        if (self.kind_field is None) != (self.contains is None):
            raise ValueError("kind_field and contains go together")
        return self


class Kind(_Item):
    scope: Literal["property", "case", "applicant"]
    count: int | Literal["valuers"]
    slot_label: str | None = None
    outcomes: list[str] = Field(min_length=1)
    """The outcomes this kind of report may carry (ids of the file's `outcomes`)."""
    pack_types: list[str] = Field(default_factory=list)
    """The document types of the case that go in this kind's pack (L-15.3); risk containment's pack is the
    documents its sampling chose, so it names none."""
    who: Who | None = None
    occupancy: list[str] | None = None
    report: Report | None = None

    @model_validator(mode="after")
    def _count(self) -> "Kind":
        if (self.scope == "applicant") != (self.who is not None):
            raise ValueError("an applicant kind, and only one, has a `who` rule")
        if self.occupancy is not None and self.scope != "property":
            raise ValueError("only a property kind has an `occupancy`")
        if self.report and self.report.name_field and self.scope != "applicant":
            raise ValueError("only an applicant kind has a report `name_field`")
        if self.report and self.report.place_field and self.scope != "property":
            raise ValueError("only a property kind has a report `place_field`")
        if isinstance(self.count, int) and not 1 <= self.count <= MAX_TASKS:
            raise ValueError(f"count must be 1 to {MAX_TASKS}, or {VALUERS}")
        if self.count != 1 and self.slot_label is None:
            raise ValueError("a kind with more than one task needs a slot_label to name each")
        return self


class Band(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    up_to_inr: Annotated[int, Field(gt=0)] | None
    count: int = Field(ge=1, le=MAX_TASKS)


class RcuRule(BaseModel):
    """Risk containment sampling by rule: a share of the case's documents of these types."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    types: list[str] = Field(min_length=1)
    share: float = Field(gt=0, le=1)
    minimum: int = Field(ge=0, default=0)
    over_inr: int | None = Field(default=None, gt=0)
    up_to_inr: int | None = Field(default=None, gt=0)

    def applies(self, amount_inr: int | None) -> bool:
        if self.over_inr is None and self.up_to_inr is None:
            return True
        if amount_inr is None:
            return False
        return (self.over_inr is None or amount_inr > self.over_inr) and (
            self.up_to_inr is None or amount_inr <= self.up_to_inr)


class RcuRisk(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    integrity: list[str] = Field(default_factory=list)
    label_mismatch: bool = True
    failed_finding: bool = True


class Rcu(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["provisional", "confirmed"]
    rules: list[RcuRule] = Field(min_length=1)
    risk: RcuRisk = Field(default_factory=RcuRisk)


class Valuers(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["provisional", "confirmed"]
    bands: list[Band] = Field(min_length=1)

    @model_validator(mode="after")
    def _rising(self) -> "Valuers":
        limits = [b.up_to_inr for b in self.bands]
        if limits[-1] is not None or None in limits[:-1]:
            raise ValueError("only the last band has no upper limit (up_to_inr: null), and it must")
        bounded = [x for x in limits if x is not None]
        if bounded != sorted(set(bounded)):
            raise ValueError("the bands' up_to_inr must rise, each once")
        return self

    def count_for(self, amount_inr: int | None) -> int:
        """The number of valuers for a loan amount: the first band it does not exceed. With no amount, the
        first band's."""
        if amount_inr is None:
            return self.bands[0].count
        return next(b.count for b in self.bands if b.up_to_inr is None or amount_inr <= b.up_to_inr)


class VerificationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kinds: list[Kind] = Field(min_length=1)
    valuers: Valuers
    statuses: list[_Item] = Field(min_length=2)
    outcome_from: str
    outcomes: list[_Item] = Field(min_length=1)
    review_outcomes: list[str] = Field(default_factory=list)
    rcu: Rcu | None = None

    @model_validator(mode="after")
    def _together(self) -> "VerificationConfig":
        for name, items in (("kinds", self.kinds), ("statuses", self.statuses), ("outcomes", self.outcomes)):
            ids = [i.id for i in items]
            if len(ids) != len(set(ids)):
                raise ValueError(f"{name} must list each id once")
        ids = self.status_ids()
        if self.outcome_from not in ids or self.outcome_from == ids[0]:
            raise ValueError(f"outcome_from {self.outcome_from!r} must be a status after the first")
        for needed in ("initiated", "report_received", "read", "reviewed"):
            if needed not in ids:
                raise ValueError(f"statuses must include {needed!r}")
        known = set(self.outcome_ids())
        problems = [f"review_outcomes: {o!r} is not an outcome" for o in self.review_outcomes if o not in known]
        for kind in self.kinds:
            problems += [f"kinds.{kind.id}.outcomes: {o!r} is not an outcome" for o in kind.outcomes
                         if o not in known]
            read = kind.report.read if kind.report else None
            if read:
                problems += [f"kinds.{kind.id}.report.read: {o.outcome!r} is not one of the kind's outcomes"
                             for o in read.outcomes if o.outcome not in kind.outcomes]
        if problems:
            raise ValueError("; ".join(problems))
        return self

    def status_ids(self) -> list[str]:
        return [s.id for s in self.statuses]

    def outcome_ids(self) -> list[str]:
        return [o.id for o in self.outcomes]

    def kind(self, kind_id: str) -> Kind | None:
        return next((k for k in self.kinds if k.id == kind_id), None)

    def tasks_of(self, kind: Kind, amount_inr: int | None) -> int:
        """How many tasks of the kind each scope takes, for the loan amount."""
        return self.valuers.count_for(amount_inr) if kind.count == VALUERS else int(kind.count)

    def kind_outcomes(self, kind_id: str) -> list[str]:
        kind = self.kind(kind_id)
        return list(kind.outcomes) if kind else self.outcome_ids()

    def flags(self, outcome: str | None) -> bool:
        """Whether this outcome raises a review item (L-15.6)."""
        return outcome is not None and outcome in self.review_outcomes

    def allows_outcome(self, status: str) -> bool:
        """Whether a task at this status may carry an outcome: its report has been received."""
        ids = self.status_ids()
        return status in ids and ids.index(status) >= ids.index(self.outcome_from)

    def labels(self) -> list[tuple[str, str]]:
        """Every terminology key the file names, with where."""
        found = [(f"kinds.{k.id}.label", k.label) for k in self.kinds]
        found += [(f"kinds.{k.id}.slot_label", k.slot_label) for k in self.kinds if k.slot_label]
        found += [(f"statuses.{s.id}.label", s.label) for s in self.statuses]
        found += [(f"outcomes.{o.id}.label", o.label) for o in self.outcomes]
        found += [(f"rcu.rules.{r.id}.label", r.label) for r in (self.rcu.rules if self.rcu else [])]
        for kind in self.kinds:
            for spec in ([kind.report.show] if kind.report and kind.report.show else []) + \
                    list(kind.report.related if kind.report else []):
                found += [(f"kinds.{kind.id}.field.{f.field}", FIELD_PREFIX + f.field) for f in spec.fields]
                for table in spec.tables:
                    found.append((f"kinds.{kind.id}.table.{table.table}", TABLE_PREFIX + table.table))
                    found += [(f"kinds.{kind.id}.column.{c}", COLUMN_PREFIX + c) for c in table.columns]
        found += [(f"related.{t}", RELATED_PREFIX + t) for kind in self.kinds
                  for rel in (kind.report.related if kind.report else []) for t in rel.types]
        return found


def _defined(terms: dict, key: str) -> bool:
    node: object = terms
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return isinstance(node, str)


@lru_cache
def _terms() -> dict:
    terms = yaml.safe_load(TERMINOLOGY.read_text(encoding="utf-8"))
    return terms if isinstance(terms, dict) else {}


def term_text(key: str) -> str:
    """The words terminology/rbl.yaml gives a key (the key itself when it gives none)."""
    node: object = _terms()
    for part in key.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node if isinstance(node, str) else key


def parse(raw: object, terms: dict) -> VerificationConfig:
    """The configuration, checked; VerificationConfigError naming the problem found."""
    try:
        config = VerificationConfig.model_validate(raw)
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        raise VerificationConfigError(f"config/lap_verifications.yaml: {where}: {first['msg']}") from e
    missing = [f"{where} {key!r}" for where, key in config.labels() if not _defined(terms, key)]
    if missing:
        raise VerificationConfigError("config/lap_verifications.yaml: not a key of terminology/rbl.yaml: "
                                      + "; ".join(missing))
    return config


def check_against_form(config: VerificationConfig, profiles: set[str], occupancies: set[str]) -> None:
    """Every profile and occupancy a kind names is one of the loan against property form's."""
    problems = []
    for kind in config.kinds:
        if kind.who:
            problems += [f"kinds.{kind.id}.who: {p!r} is not a profile of the form"
                         for p in (*kind.who.profiles, *kind.who.not_profiles) if p not in profiles]
        problems += [f"kinds.{kind.id}.occupancy: {o!r} is not an occupancy of the form"
                     for o in kind.occupancy or [] if o not in occupancies]
    if problems:
        raise VerificationConfigError("config/lap_verifications.yaml: " + "; ".join(problems))


@lru_cache
def load_verification_config() -> VerificationConfig:
    from .config import load_lap_config

    raw = yaml.safe_load(PATH.read_text(encoding="utf-8"))
    terms = yaml.safe_load(TERMINOLOGY.read_text(encoding="utf-8"))
    config = parse(raw, terms if isinstance(terms, dict) else {})
    form = load_lap_config()
    check_against_form(config, set(form.option_ids("profiles")), set(form.option_ids("occupancies")))
    return config
