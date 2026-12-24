"""Pydantic models and loader for config/verification_fields.yaml.

The verification fields are the declarative definitions the XV engine evaluates. This module
parses and validates their structure; what needs other sections (the document types' extracted
fields, statements.yaml's lines and row selectors, tolerances) is checked when a version is
published (configstore.schema.cross_check). The engine modules (xv_collect, xv_combine, etc.)
import the models from here.

  Collect  → source.from / derive / rows / only / column / period_offset / optional / role / label
  Combine  → source.grain / combine / coverage / documents_differ
  Window   → field.windows: completed_years / year_to_date
  Compare  → window.compare / field.compare: method, tolerance, base (+ source.tolerance per leg)

Sets (kind: 'set') replace sources/windows/compare with members/attributes.

Every model forbids keys it does not know: a misspelt key is an error, never silently ignored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

# ---------------------------------------------------------------------------
# Closed-list types
# ---------------------------------------------------------------------------

Grain = Literal["document", "year", "month", "return_period"]
Combine = Literal["each", "as_is", "sum", "latest"]
CompareMethod = Literal["exact", "name", "name_parts", "amount", "nil", "none"]
SourceRole = Literal["judged", "reference"]
Coverage = Literal["every_account", "any_account"]
DocumentsDiffer = Literal["review", "first", "latest"]
SnapMode = Literal["coarsest_grain"]
WindowTo = Literal["last_full_month"]
CheckArea = Literal["identity", "authority", "turnover", "tax", "financials", "accounts", "obligations"]
FieldKind = Literal["identifier", "name", "amount", "number", "date", "period", "text", "flag", "list"]
SetReport = Literal["missing_from_a_list", "declared_without_statement", "statement_not_declared"]
CaseField = Literal["pan", "gstin", "cin", "udyam"]
ListSide = Literal["declared", "evidenced"]
"""What a list of a set stands for, where the report weighs one against the other: members declared by the
borrower, or members evidenced by a document of their own (a statement of the account)."""
"""The case header's identifiers a field's agreed value can be recorded onto."""

# Which kinds of value each comparison suits (checked against the extracted field's kind at publish).
METHOD_KINDS: dict[str, frozenset[str]] = {
    "exact": frozenset({"identifier", "text", "date", "period", "flag", "number"}),
    "name": frozenset({"name"}),
    "name_parts": frozenset({"name"}),
    "amount": frozenset({"amount", "number"}),
    "nil": frozenset({"amount", "number", "text", "flag"}),
    "none": frozenset(FieldKind.__args__),  # type: ignore[attr-defined]
}


# ---------------------------------------------------------------------------
# Derives: the one place a derived value is declared
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Derive:
    label: str
    """How the source is named where it has no document type of its own."""
    kind: Literal["transform", "case_facts"]
    """transform: applied to the value read by `from`. case_facts: computed from the case's facts
    (bank transactions) and supplied by the runner; such a source has no `from`."""
    value_kind: str
    """The kind of value it gives (FieldKind), for the method check."""
    doc_type: str | None = None
    """The document type a case_facts derive is computed from (for 'not on file' messages)."""
    coverage: tuple[str, ...] = ()
    """The coverage rules it accepts; the first is the default."""
    member_key: str | None = None
    """For a set list: the match key its rows carry."""
    available: bool = True
    """False: declared but not computed yet; a field may name it only while switched off."""


DERIVES: dict[str, Derive] = {
    "pan_from_gstin": Derive("PAN within the GSTIN", "transform", "identifier"),
    "cleansed_credits": Derive("Business credits in bank statements", "case_facts", "amount",
                               doc_type="bank_statement", coverage=("every_account", "any_account")),
    "recurring_instalments": Derive("Recurring instalments in bank statements", "case_facts", "name",
                                    doc_type="bank_statement", member_key="lender"),
    "recurring_instalments.typical_amount": Derive("Typical instalment in bank statements", "case_facts", "amount",
                                                   doc_type="bank_statement"),
    "own_accounts_in_narration": Derive("Own accounts named in bank narrations", "case_facts", "identifier",
                                        doc_type="bank_statement", available=False),
}
KNOWN_DERIVES: frozenset[str] = frozenset(DERIVES)

LINE_PATH = re.compile(r"^(.+)\.(line_itr|line):(.+)$")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


def _check_derive(name: str | None, enabled: bool, has_from: bool, where: str) -> None:
    if name is None:
        return
    d = DERIVES.get(name)
    if d is None:
        raise ValueError(f"{where}: unknown derive {name!r}; the derives are {', '.join(sorted(DERIVES))}")
    if enabled and not d.available:
        raise ValueError(f"{where}: derive {name!r} is not computed yet; keep the source switched off (enabled: false)")
    if d.kind == "transform" and not has_from:
        raise ValueError(f"{where}: derive {name!r} transforms a value read by 'from'; give it a 'from'")
    if d.kind == "case_facts" and has_from:
        raise ValueError(f"{where}: derive {name!r} is computed from the case's bank statements; it takes no 'from'")


# ---------------------------------------------------------------------------
# Compare spec (used in both scalar windows and set attributes)
# ---------------------------------------------------------------------------

PassWhen = Literal["either", "both"]


class Limit(Strict):
    """A limit stated on the rule itself: how far apart amounts may be (a percentage, a rupee amount, or
    both), or how alike two names must be. A rule may instead name a shared limit (`tolerance`)."""

    percent: float | None = Field(None, ge=0)
    """The largest gap as a percentage of the value measured against."""
    amount: float | None = Field(None, ge=0)
    """The largest gap in rupees."""
    pass_when: PassWhen = "either"
    """With both a percentage and an amount: agree within either of them, or within both."""
    similarity: float | None = Field(None, gt=0, le=1)
    """Names: how alike two names must be, 0.9 for 90%."""

    @model_validator(mode="after")
    def _check(self) -> "Limit":
        if self.percent is None and self.amount is None and self.similarity is None:
            raise ValueError("a limit needs a percentage, a rupee amount, or a similarity for names")
        if self.similarity is not None and (self.percent is not None or self.amount is not None):
            raise ValueError("a limit is either for amounts (a percentage or rupees) or for names (a similarity)")
        return self

    @property
    def for_amounts(self) -> bool:
        return self.percent is not None or self.amount is not None


def _check_limit(method: str, tolerance: str | None, limit: Limit | None, where: str) -> None:
    if tolerance is not None and limit is not None:
        raise ValueError(f"{where}: give a limit of its own or a shared limit, not both")
    if limit is None:
        return
    if method == "amount" and not limit.for_amounts:
        raise ValueError(f"{where}: an amount comparison is limited by a percentage or a rupee amount")
    if method in ("name", "name_parts") and limit.similarity is None:
        raise ValueError(f"{where}: a name comparison is limited by how alike the names must be")
    if method in ("exact", "nil", "none"):
        raise ValueError(f"{where}: this comparison takes no limit")


class CompareSpec(Strict):
    method: CompareMethod = "exact"
    tolerance: str | None = None
    """A shared limit: a key into config/tolerances.yaml. Or the rule states its own (`limit`); an
    'amount', 'name' or 'name_parts' comparison needs one of the two."""
    limit: Limit | None = None
    """The rule's own limit, in place of a shared one."""
    base: str | None = None
    """amount only: the source every other source is measured against (its label, or its document
    type), each leg with that source's own tolerance or this one. Without a base, every source must be
    within the tolerance of the largest."""
    adverse: list[str] = Field(default_factory=list)
    """nil only: patterns (regular expressions, case ignored) that make a stated text adverse ("SMA",
    "suit filed"). A nil comparison holds each source on its own: an amount above zero, or a text one of
    these patterns finds, fails."""

    @model_validator(mode="after")
    def _check(self) -> "CompareSpec":
        _check_limit(self.method, self.tolerance, self.limit, "the comparison")
        if self.adverse and self.method != "nil":
            raise ValueError("adverse patterns are for a nil comparison")
        for p in self.adverse:
            try:
                re.compile(p)
            except re.error as e:
                raise ValueError(f"adverse pattern {p!r} does not compile: {e}") from e
        if self.method == "amount" and self.tolerance is None and self.limit is None:
            raise ValueError("an amount comparison needs a limit: a percentage, a rupee amount, or a shared limit")
        if self.method in ("name", "name_parts") and self.tolerance is None and self.limit is None:
            raise ValueError("a name comparison needs a limit: how alike the names must be, or a shared limit")
        if self.base is not None and self.method != "amount":
            raise ValueError("a base source is for an amount comparison")
        return self


# ---------------------------------------------------------------------------
# Source spec (Collect + Combine steps)
# ---------------------------------------------------------------------------

RETIRED_SOURCE_KEYS = ("side",)
"""Keys a source no longer has. Versions published before they were retired wrote them out empty, and a
published version is never rewritten, so an empty one is passed over; one that is set is still refused."""


class SourceSpec(Strict):
    @model_validator(mode="before")
    @classmethod
    def _pass_over_retired_keys(cls, data):
        if isinstance(data, dict) and any(k in data and data[k] is None for k in RETIRED_SOURCE_KEYS):
            return {k: v for k, v in data.items() if not (k in RETIRED_SOURCE_KEYS and v is None)}
        return data

    from_: str | None = Field(None, alias="from")
    """'doc_type.field', 'doc_type.table.column' or 'doc_type.line:line_id' ({line} in a field with lines)."""
    derive: str | None = None
    """A name from DERIVES: a transform of the value read by 'from', or a value computed from the case."""
    label: str | None = None
    """How the source is named on the finding; the document type's name when absent. Two sources of one
    type with the same label are one source; give them different labels to show them apart."""
    grain: Grain = "document"
    combine: Combine = "each"
    rows: str | None = None
    """Statement row selector key (statements.yaml, e.g. 'gst_outward') for table sources."""
    column: str | None = None
    """Which column of a statement line: current_period (default) or previous_period."""
    period_offset: int = 0
    """Years to move the value's period by: -1 for a previous-year column, so it is compared with that year."""
    only: str | None = None
    """A row filter named in `filters`: only the table rows it keeps are read."""
    optional: bool = False
    """Missing document is not a gap; silently excluded."""
    role: SourceRole = "judged"
    tolerance: str | None = None
    """A shared limit (a key in tolerances.yaml) for this source's gap against the compare's base."""
    limit: Limit | None = None
    """This source's own limit for its gap against the compare's base, in place of a shared one."""
    coverage: Coverage | None = None
    """A bank figure's months: every_account (only months every account's statements cover) or
    any_account (every month some account covers). Only for a derive that accepts it."""
    documents_differ: DocumentsDiffer = "review"
    """When documents of this source state different values for one period: review (the check waits
    for a person, naming both), first or latest (the one read first or last is used)."""
    enabled: bool = True

    @model_validator(mode="after")
    def _check(self) -> "SourceSpec":
        if self.from_ is None and self.derive is None:
            raise ValueError("choose what the source reads: a document's value or a computed one")
        _check_derive(self.derive, self.enabled, self.from_ is not None, f"source {self.from_ or self.derive}")
        if self.coverage is not None:
            accepted = DERIVES[self.derive].coverage if self.derive else ()
            if self.coverage not in accepted:
                raise ValueError(f"source {self.from_ or self.derive}: coverage is for a bank figure (derive cleansed_credits)")
        if self.period_offset and self.grain != "year":
            raise ValueError(f"source {self.from_}: period_offset moves a year; give it grain: year")
        if self.tolerance is not None and self.limit is not None:
            raise ValueError(f"source {self.from_ or self.derive}: give a limit of its own or a shared limit, not both")
        if self.limit is not None and not self.limit.for_amounts:
            raise ValueError(f"source {self.from_ or self.derive}: its own limit is for amounts (a percentage or rupees)")
        if self.column is not None and not LINE_PATH.match(self.from_ or ""):
            raise ValueError(f"source {self.from_}: column picks a statement line's column; use a 'line:' path")
        return self

    @property
    def doc_type(self) -> str | None:
        """The document type the source reads, or that its derive is computed from."""
        if self.from_:
            return self.from_.split(".")[0]
        return DERIVES[self.derive].doc_type if self.derive else None

    def names(self, name: str) -> bool:
        """Whether `name` (a compare's base) is this source: its label or its document type."""
        return name in {self.label, self.doc_type}


# ---------------------------------------------------------------------------
# Window specs
# ---------------------------------------------------------------------------

class CompletedYearsWindow(Strict):
    count: int = Field(ge=1)
    """How many most-recent completed financial years to compare."""
    compare: CompareSpec = Field(default_factory=CompareSpec)


class YearToDateWindow(Strict):
    to: WindowTo = "last_full_month"
    snap: SnapMode | None = None
    """Align the window end to the coarsest grain among the uploaded returns."""
    compare: CompareSpec = Field(default_factory=CompareSpec)


class WindowsSpec(Strict):
    completed_years: CompletedYearsWindow | None = None
    year_to_date: YearToDateWindow | None = None

    @property
    def any(self) -> bool:
        return self.completed_years is not None or self.year_to_date is not None


# ---------------------------------------------------------------------------
# Row filters and composite keys (named once, used by any field)
# ---------------------------------------------------------------------------

class RowFilter(Strict):
    """Keeps the table rows whose `column` matches one of `values` (case ignored); with `exclude`, the rows
    whose column does not match (a row with the column empty is then kept)."""
    column: str
    values: list[str] = Field(min_length=1)
    match: Literal["equals", "contains"] = "contains"
    exclude: bool = False

    def keeps(self, cell: object) -> bool:
        text = str(cell or "").strip().lower()
        wanted = [v.strip().lower() for v in self.values]
        matched = bool(text) and (text in wanted if self.match == "equals" else any(w in text for w in wanted))
        return not matched if self.exclude else matched


class KeyPart(Strict):
    columns: list[str] = Field(min_length=1)
    """The field or column the part is read from, the first one present (a statement says bank_name,
    a declaration's table says bank)."""
    last: int | None = Field(None, ge=1)
    """Keep only the last N letters and digits (an account number's last four)."""
    normalise: Literal["identifier", "name"] = "identifier"
    """identifier: letters and digits only, upper case. name: the name's significant words, upper case."""


class CompositeKey(Strict):
    """A match key made of several parts, for a set: bank_and_last4 = the bank's name + the last four
    digits of the account number."""
    parts: list[KeyPart] = Field(min_length=1)


# ---------------------------------------------------------------------------
# Set field sub-models
# ---------------------------------------------------------------------------

class MemberListSpec(Strict):
    from_: str | None = Field(None, alias="from")
    derive: str | None = None
    only: str | None = None
    """A row filter named in `filters`."""
    side: ListSide | None = None
    enabled: bool = True
    complete: bool = True
    """False: a member this list does not name is not a gap (its members still join the set)."""

    @model_validator(mode="after")
    def _check(self) -> "MemberListSpec":
        if self.from_ is None and self.derive is None:
            raise ValueError("choose what the list reads: a document's table or a computed list")
        _check_derive(self.derive, self.enabled, self.from_ is not None, f"list {self.from_ or self.derive}")
        return self


class MembersSpec(Strict):
    match_on: list[str] = Field(min_length=1)
    """Fields or columns the lists' rows carry, or composite keys named in `keys`."""
    lists: list[MemberListSpec] = Field(min_length=1)
    report: SetReport | list[SetReport]
    """What discrepancies to report."""
    per_member: bool = False
    """A finding per member (and per compared attribute) instead of one for the whole set."""


class AttributeSource(Strict):
    from_: str | None = Field(None, alias="from")
    derive: str | None = None

    @model_validator(mode="after")
    def _check(self) -> "AttributeSource":
        if (self.from_ is None) == (self.derive is None):
            raise ValueError("an attribute source has either 'from' or 'derive'")
        _check_derive(self.derive, True, self.from_ is not None, f"attribute source {self.from_ or self.derive}")
        return self


class AttributeSpec(Strict):
    sources: list[str | AttributeSource] = Field(default_factory=list)
    combine: Combine = "each"
    compare: CompareSpec = Field(default_factory=CompareSpec)

    def paths(self) -> list[str]:
        """Each source as the key its values are found under: the path, or the derive's name."""
        return [s if isinstance(s, str) else (s.from_ or s.derive or "") for s in self.sources]


# ---------------------------------------------------------------------------
# Top-level verification field
# ---------------------------------------------------------------------------

class VerificationField(Strict):
    id: str
    title: str
    area: CheckArea
    enabled: bool = True
    kind: Literal["scalar", "set"] = "scalar"
    severity: Literal["serious", "moderate", "mild"] = "moderate"
    blocking: bool = False
    case_field: CaseField | None = None
    """The case header identifier this field's agreed value can be recorded onto (pan, gstin, cin)."""

    # Scalar fields
    sources: list[SourceSpec] = Field(default_factory=list)
    windows: WindowsSpec = Field(default_factory=WindowsSpec)
    compare: CompareSpec = Field(default_factory=CompareSpec)
    lines: list[str] = Field(default_factory=list)
    """Statement line ids: the field is checked once per line, '{line}' in its paths replaced."""

    # Set fields
    members: MembersSpec | None = None
    attributes: dict[str, AttributeSpec] = Field(default_factory=dict)

    _line: str | None = PrivateAttr(default=None)

    @property
    def line(self) -> str | None:
        """The statement line an expanded copy checks (expand)."""
        return self._line

    def compares(self) -> list[CompareSpec]:
        return [self.compare, *(w.compare for w in (self.windows.completed_years, self.windows.year_to_date) if w)]

    @model_validator(mode="after")
    def _validate(self) -> "VerificationField":
        if self.kind == "set":
            if self.members is None:
                raise ValueError(f"{self.id}: set field must have 'members'")
            if self.sources or self.windows.any or self.lines:
                raise ValueError(f"{self.id}: a set field has members and attributes, not sources, windows or lines")
            return self
        if self.members is not None or self.attributes:
            raise ValueError(f"{self.id}: scalar field must not have 'members' or 'attributes'")
        if not self.sources:
            raise ValueError(f"{self.id}: a scalar field needs sources")
        live = [s for s in self.sources if s.enabled]
        if self.windows.any:
            for s in live:
                if s.grain == "document":
                    raise ValueError(f"{self.id}: {s.from_ or s.derive} is compared period by period; give it a "
                                     "grain (year, month or return_period)")
            if self.compare.method != "exact" or self.compare.tolerance:
                raise ValueError(f"{self.id}: a field with windows is compared as each window says; "
                                 "move its compare into the windows")
        elif self.compare.method == "amount":
            raise ValueError(f"{self.id}: an amount is compared period by period, not across every document; "
                             "give the field windows and its sources a grain")
        bases = [c.base for c in self.compares() if c.base]
        for base in bases:
            if not any(s.names(base) and s.role == "judged" for s in live):
                raise ValueError(f"{self.id}: base {base!r} names none of the field's compared sources")
        if not bases:
            for s in live:
                if s.tolerance:
                    raise ValueError(f"{self.id}: {s.from_ or s.derive} has its own tolerance, which applies to its "
                                     "gap against a base source; give the compare a base")
        templated = any("{line}" in (s.from_ or "") for s in self.sources)
        if templated != bool(self.lines):
            raise ValueError(f"{self.id}: a field with lines reads '{{line}}' in its paths, and only such a field does")
        if self.case_field and (self.windows.any or self.compare.method != "exact"):
            raise ValueError(f"{self.id}: a value recorded onto the case is an identifier compared exactly")
        return self

    def expand(self, line_labels: dict[str, str] | None = None) -> list["VerificationField"]:
        """The field once per statement line it lists ('{line}' replaced, the title naming the line),
        or itself."""
        if not self.lines:
            return [self]
        out = []
        for line in self.lines:
            copy = self.model_copy(deep=True)
            copy.lines = []
            copy.title = f"{self.title}: {(line_labels or {}).get(line, line.replace('_', ' '))}"
            for s in copy.sources:
                if s.from_:
                    s.from_ = s.from_.replace("{line}", line)
            copy._line = line
            out.append(copy)
        return out


class VerificationFieldsConfig(Strict):
    legacy_rules: bool = False
    """Also run the rules in crosschecks.yaml."""
    filters: dict[str, RowFilter] = Field(default_factory=dict)
    """Named row filters a source or list uses with `only`."""
    keys: dict[str, CompositeKey] = Field(default_factory=dict)
    """Named composite match keys a set uses in `match_on`."""
    verification_fields: list[VerificationField]

    @model_validator(mode="after")
    def _references(self) -> "VerificationFieldsConfig":
        for f in self.verification_fields:
            onlys = [s.only for s in f.sources] + [lst.only for lst in (f.members.lists if f.members else [])]
            for name in onlys:
                if name and name not in self.filters:
                    raise ValueError(f"{f.id}: only: {name!r} names no filter in 'filters'")
        return self

    @property
    def enabled_fields(self) -> list[VerificationField]:
        return [f for f in self.verification_fields if f.enabled]

    def by_id(self, field_id: str) -> VerificationField | None:
        return next((f for f in self.verification_fields if f.id == field_id), None)


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------

def load_verification_fields(config_root: Path) -> VerificationFieldsConfig:
    """Parse the authored file. A case reads the published section (configstore.reader) instead."""
    path = config_root / "verification_fields.yaml"
    with path.open() as fh:
        raw = yaml.safe_load(fh)
    return VerificationFieldsConfig.model_validate(raw)


def parse(raw: Any) -> VerificationFieldsConfig:
    return VerificationFieldsConfig.model_validate(raw)
