"""Administration and audit views (FRD §6), and the settings an Administrator edits (F-00.6)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ..xv_config import CompositeKey, RowFilter, VerificationField


class ConfigVersion(BaseModel):
    version: str
    author: str
    note: str
    published_at: str
    prior_version: str | None
    sections_changed: list[str]
    """Sections whose content differs from the prior version; every section for the first."""
    current: bool
    origin: Literal["cli", "app"] = "cli"
    """Where it was published: from the configuration files on the command line, or edited on the
    Administration screen (F-00.6)."""


class DirectoryUser(BaseModel):
    id: str
    name: str
    role: str
    roleLabel: str
    email: str
    branch: str
    permissions: list[str]


class AuditEntry(BaseModel):
    seq: int
    at: str
    actor: str
    actor_name: str
    case_id: str | None
    action: str
    detail: dict


class AuditPage(BaseModel):
    entries: list[AuditEntry]
    next_before: int | None
    """Pass as `before` to read the next, older page; null at the end."""
    actors: list[str]
    actions: list[str]


class CaseTrail(BaseModel):
    """What happened on one appraisal, newest first: the audit entries that name it, without sign-ins."""

    entries: list[AuditEntry]
    next_before: int | None
    """Pass as `before` to read the next, older page; null at the end."""


# --- Settings an Administrator edits on the screen (F-00.6) ---

SettingsSection = Literal["tolerances", "policy", "crosschecks", "verification_fields", "approval_matrix",
                          "statements"]
Severity = Literal["serious", "moderate", "mild"]
SettingValue = float | int | bool | str | None


class EditableTolerance(BaseModel):
    key: str
    label: str
    value: float
    unit: Literal["%", "inr", "days", "ratio"]
    source: str
    rules: list[str]
    """The cross-verification rules that use it (the ones the cases run), in configured order."""


class EditableRatio(BaseModel):
    """A financial-ratio norm's thresholds: acceptable is the norm; marginal is shown beside it."""

    key: str
    label: str
    unit: Literal["x", "%", "days"]
    kind: Literal["min", "max"]
    acceptable: float
    marginal: float
    norms: list[str]
    """The policy norms that take their threshold from it (FR-01 …)."""


class EditableNorm(BaseModel):
    """A norm with its own threshold (eligibility, documentation, security cover)."""

    id: str
    family: Literal["eligibility", "ratios", "security_cover", "documentation"]
    label: str
    unit: Literal["x", "%", "days", "years", "inr", "count", "rank"] | None
    kind: Literal["min", "max"]
    threshold: float


class EditableRule(BaseModel):
    id: str
    title: str
    area: str
    severity: Severity
    blocking: bool
    enabled: bool


class EditableAuthority(BaseModel):
    key: str
    level: int
    label: str


class EditableBand(BaseModel):
    up_to_inr: int | None = Field(default=None, gt=0)
    """Inclusive upper bound; None for the last, open band."""
    authority: str


class EditableProduct(BaseModel):
    key: str
    label: str
    bands: list[EditableBand]


class EditableDeviation(BaseModel):
    category: str
    label: str
    levels_above: int = Field(ge=0)
    at_least: str | None
    """The lowest authority that may approve a deviation of this category, if any."""


class EditableMatrix(BaseModel):
    status: str
    authorities: list[EditableAuthority]
    products: list[EditableProduct]
    deviations: list[EditableDeviation]


class DisplayUnitOption(BaseModel):
    id: Literal["rupee", "thousand", "lakh", "crore"]
    label: str
    example: str
    """A figure of 4.2 crore written in the unit."""


class EditableDisplay(BaseModel):
    """The unit financial figures are written in."""

    unit: Literal["rupee", "thousand", "lakh", "crore"]
    options: list[DisplayUnitOption]


class EditableSettings(BaseModel):
    """What the Administration screen edits, as the published version has it."""

    version: str
    published_at: str
    author: str
    origin: Literal["cli", "app"]
    tolerances: list[EditableTolerance]
    ratios: list[EditableRatio]
    norms: list[EditableNorm]
    rules: list[EditableRule]
    matrix: EditableMatrix
    display: EditableDisplay


class RatioChange(BaseModel):
    acceptable: float | None = None
    marginal: float | None = None


class RuleChange(BaseModel):
    enabled: bool | None = None
    severity: Severity | None = None
    blocking: bool | None = None


class DeviationChange(BaseModel):
    levels_above: int | None = Field(default=None, ge=0)
    at_least: str | None = None
    """Set to an authority key, or to "" for no minimum authority; left out, it stays as it is."""


class SettingsChanges(BaseModel):
    """Only what changes; anything left out stays as published."""

    tolerances: dict[str, float] = Field(default_factory=dict)
    ratios: dict[str, RatioChange] = Field(default_factory=dict)
    norms: dict[str, float] = Field(default_factory=dict)
    """Norm id to its new threshold (a norm with its own threshold; ratio norms change through `ratios`)."""
    rules: dict[str, RuleChange] = Field(default_factory=dict)
    bands: dict[str, list[EditableBand]] = Field(default_factory=dict)
    """Product key to its bands, as many as it has now, lowest first."""
    deviations: dict[str, DeviationChange] = Field(default_factory=dict)
    display_unit: Literal["rupee", "thousand", "lakh", "crore"] | None = None
    """The unit financial figures are written in; left out, it stays as published."""
    verification_fields: dict[str, dict] = Field(default_factory=dict)
    """Field id to the whole verification field: a new one, or the published one as edited. Fields are
    switched off, never removed."""
    filters: dict[str, dict] = Field(default_factory=dict)
    """Row filter name to the filter, new or edited (verification fields' `only`)."""
    keys: dict[str, dict] = Field(default_factory=dict)
    """Composite key name to the key, new or edited (list checks' `match_on`)."""


class SettingsPublishRequest(BaseModel):
    note: str
    """Why: recorded with the version and in the audit trail (at least 3 characters)."""
    changes: SettingsChanges


class SettingChange(BaseModel):
    """One value that changes: where it is, its label, and before and after as raw values."""

    section: SettingsSection
    item: str
    """The tolerance key, ratio key, norm id, rule id, product key or deviation category."""
    label: str
    field: str
    """value, acceptable, marginal, threshold, enabled, severity, blocking, up_to_inr, authority,
    levels_above, at_least or display_unit; for a verification field, row filter or key, "added" or
    the path of the part that changed (sources[2].from, windows.completed_years.compare.tolerance)."""
    unit: str | None = None
    before: SettingValue
    after: SettingValue


class SettingsPreview(BaseModel):
    changes: list[SettingChange]
    problems: list[str]
    """Why the changes cannot be published; empty when they can."""


class SettingsPublished(BaseModel):
    version: str
    published_at: str
    changes: list[SettingChange]
    cases_rerun: int
    cases_failed: list[str]


# --- Verification fields on the Administration screen: what they read, and what may be chosen ---


class CatalogueColumn(BaseModel):
    name: str
    kind: str
    """identifier, name, period, number, amount, date, flag, list or text."""


class CatalogueTable(BaseModel):
    name: str
    columns: list[CatalogueColumn]


class CatalogueDocumentType(BaseModel):
    """A document type and what it is read for: a source's `from` is `<id>.<field>`,
    `<id>.<table>.<column>` or `<id>.line:<line>`."""

    id: str
    name: str
    fields: list[CatalogueColumn]
    tables: list[CatalogueTable]
    line_families: list[Literal["statement", "itr"]]
    """Which statement lines it can be read for: those of the financial statements (`<id>.line:<line>`,
    the derived lines too) and those of the income tax return (`<id>.line_itr:<line>`)."""


class CatalogueLine(BaseModel):
    id: str
    label: str
    family: Literal["statement", "derived", "itr"]
    """statement and derived lines read as `.line:<id>`; income tax return lines as `.line_itr:<id>`."""


class CatalogueRowSelector(BaseModel):
    key: str
    table: str
    column: str


class CatalogueDerive(BaseModel):
    name: str
    label: str
    kind: Literal["transform", "case_facts"]
    value_kind: str
    doc_type: str | None
    coverage: list[str]
    member_key: str | None
    available: bool


class CatalogueTolerance(BaseModel):
    """A shared limit a rule may name instead of stating its own."""

    key: str
    label: str
    value: float
    unit: str
    percent: float | None = None
    amount: float | None = None
    """In rupees."""
    pass_when: Literal["either", "both"] | None = None


class VerificationOptions(BaseModel):
    """Every value the engine accepts for each choice, read from its definitions: the screen offers
    these and nothing else."""

    areas: list[str]
    kinds: list[str]
    severities: list[str]
    grains: list[str]
    combines: list[str]
    methods: list[str]
    method_kinds: dict[str, list[str]]
    """The kinds of value each comparison method suits."""
    roles: list[str]
    coverage: list[str]
    documents_differ: list[str]
    set_reports: list[str]
    case_fields: list[str]
    window_to: list[str]
    snap: list[str]
    filter_match: list[str]
    normalise: list[str]
    list_sides: list[str]
    pass_when: list[str]
    """With both a percentage and a rupee amount: agree within either, or within both."""


class VerificationCatalogue(BaseModel):
    """The verification fields as published, and everything a field may be built from."""

    version: str
    legacy_rules: bool
    """When on, the cases run the crosschecks section's rules and these fields cannot be edited here."""
    fields: list[VerificationField]
    filters: dict[str, RowFilter]
    keys: dict[str, CompositeKey]
    document_types: list[CatalogueDocumentType]
    lines: list[CatalogueLine]
    row_selectors: list[CatalogueRowSelector]
    derives: list[CatalogueDerive]
    tolerances: list[CatalogueTolerance]
    options: VerificationOptions


class FieldDraft(BaseModel):
    """A verification field as edited, with any row filters and keys edited alongside it. Taken as
    plain data so that a draft that is not yet whole is answered with its problems."""

    field: dict
    filters: dict[str, dict] = Field(default_factory=dict)
    keys: dict[str, dict] = Field(default_factory=dict)


class FieldCheck(BaseModel):
    problems: list[str]


class FieldTrialRequest(FieldDraft):
    case_id: str


class TrialValue(BaseModel):
    source: str
    document: str | None = None
    document_name: str | None = None
    period: str | None = None
    value: SettingValue | list | dict = None
    awaiting_review: bool = False
    corrected: bool = False


class TrialDisagreement(BaseModel):
    document: str
    document_name: str | None = None
    value: SettingValue | list | dict = None


class TrialCombined(BaseModel):
    source: str
    period: str | None = None
    value: SettingValue | list | dict = None
    documents: int
    documents_differ: list[TrialDisagreement]


class TrialStep(BaseModel):
    line: str | None = None
    collected: list[TrialValue]
    combined: list[TrialCombined]


class TrialSide(BaseModel):
    source: str
    value: SettingValue | list | dict = None
    differs: bool


class TrialGap(BaseModel):
    leg: str
    amount: float | None = None
    pct: float | None = None
    breached: bool
    limit: str | None = None


class TrialFinding(BaseModel):
    title: str
    scope: str | None = None
    outcome: str
    explanation: str
    sides: list[TrialSide]
    gaps: list[TrialGap]
    missing: list[str]


class FieldTrial(BaseModel):
    """What a verification field (draft or published) makes of one case; nothing is recorded."""

    problems: list[str]
    """Why the draft cannot be tried; empty when it was."""
    case: str
    as_of: str | None = None
    steps: list[TrialStep] = Field(default_factory=list)
    findings: list[TrialFinding] = Field(default_factory=list)
