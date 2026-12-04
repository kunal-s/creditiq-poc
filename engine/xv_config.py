"""Pydantic models and loader for config/verification_fields.yaml.

The verification fields (VF-01 … VF-11) are the declarative definitions the
XV engine evaluates.  This module only parses and validates the YAML; it does
not evaluate any fields.  The engine modules (xv_collect, xv_combine, etc.)
import the models from here.

Design note — docs/cross-verification-schema.md:
  Collect  → source.from_ / derive / only / optional / role
  Combine  → source.grain / combine / coverage
  Window   → field.windows: completed_years / year_to_date
  Compare  → window.compare / field.compare (for scalar fields)

Sets (kind: 'set') replace sources/windows/compare with members/attributes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, model_validator

# ---------------------------------------------------------------------------
# Closed-list types
# ---------------------------------------------------------------------------

Grain = Literal["document", "year", "month", "return_period"]
Combine = Literal["each", "as_is", "sum", "latest"]
CompareMethod = Literal["exact", "name", "name_parts", "amount", "none"]
SourceRole = Literal["judged", "reference"]
CoverageRequirement = Literal["every_account"]
SnapMode = Literal["coarsest_grain"]
WindowTo = Literal["last_full_month"]
CheckArea = Literal["identity", "authority", "turnover", "tax", "financials", "accounts", "obligations"]

# Derives are named resolvers implemented in xv_collect.py.
KNOWN_DERIVES: frozenset[str] = frozenset({
    "pan_from_gstin",          # chars 3-12 of GSTIN
    "cleansed_credits",        # bank credits after alignment exclusions
    "own_accounts_in_narration",
    "recurring_instalments",
    "recurring_instalments.typical_amount",
})


# ---------------------------------------------------------------------------
# Compare spec (used in both scalar windows and set attributes)
# ---------------------------------------------------------------------------

class CompareSpec(BaseModel):
    method: CompareMethod = "exact"
    tolerance: str | None = None
    """Key into config/tolerances.yaml; required when method is 'amount' or 'name'/'name_parts'."""

    @model_validator(mode="after")
    def _tolerance_required_for_amount_and_name(self) -> "CompareSpec":
        if self.method in ("amount", "name", "name_parts") and self.tolerance is None:
            raise ValueError(f"compare method '{self.method}' requires a tolerance key")
        return self


# ---------------------------------------------------------------------------
# Source spec (Collect + Combine steps)
# ---------------------------------------------------------------------------

class SourceSpec(BaseModel):
    from_: str | None = Field(None, alias="from")
    """'doc_type.field' or 'doc_type.table.column' or 'doc_type.line:line_id'."""
    derive: str | None = None
    """Named resolver from KNOWN_DERIVES; used when 'from' is absent or alongside it."""
    grain: Grain = "document"
    combine: Combine = "each"
    rows: str | None = None
    """Statement row selector key (e.g. 'gst_outward') for table sources."""
    column: str | None = None
    """Column override for multi-column table sources."""
    only: str | None = None
    """Filter tag: restricts which rows from a document are collected."""
    optional: bool = False
    """Missing document is not a gap; silently excluded."""
    role: SourceRole = "judged"
    side: str | None = None
    """Side label for set list sources (e.g. 'evidenced', 'declared')."""
    enabled: bool = True

    model_config = {"populate_by_name": True}

    @model_validator(mode="after")
    def _must_have_from_or_derive(self) -> "SourceSpec":
        if self.from_ is None and self.derive is None:
            raise ValueError("a source must have 'from' or 'derive'")
        if self.derive is not None and self.derive.split(".")[0] not in KNOWN_DERIVES:
            # allow dotted sub-paths like recurring_instalments.typical_amount
            if self.derive not in KNOWN_DERIVES:
                raise ValueError(f"unknown derive '{self.derive}'; add it to KNOWN_DERIVES")
        return self


# ---------------------------------------------------------------------------
# Window specs
# ---------------------------------------------------------------------------

class CompletedYearsWindow(BaseModel):
    count: int = Field(ge=1)
    """How many most-recent completed financial years to compare."""
    compare: CompareSpec = Field(default_factory=CompareSpec)


class YearToDateWindow(BaseModel):
    to: WindowTo = "last_full_month"
    snap: SnapMode | None = None
    """Align the window end to the coarsest grain among the uploaded returns."""
    compare: CompareSpec = Field(default_factory=CompareSpec)


class WindowsSpec(BaseModel):
    completed_years: CompletedYearsWindow | None = None
    year_to_date: YearToDateWindow | None = None


# ---------------------------------------------------------------------------
# Set field sub-models
# ---------------------------------------------------------------------------

class MemberListSpec(BaseModel):
    from_: str | None = Field(None, alias="from")
    derive: str | None = None
    only: str | None = None
    side: str | None = None
    enabled: bool = True
    complete: bool = True
    """False: a member this list does not name is not a gap (its members still join the set)."""

    model_config = {"populate_by_name": True}

    @model_validator(mode="after")
    def _must_have_from_or_derive(self) -> "MemberListSpec":
        if self.from_ is None and self.derive is None:
            raise ValueError("a member list must have 'from' or 'derive'")
        return self


class MembersSpec(BaseModel):
    match_on: list[str] = Field(min_length=1)
    lists: list[MemberListSpec] = Field(min_length=1)
    report: str | list[str]
    """What discrepancies to report: 'missing_from_a_list' or a list of named gap types."""
    per_member: bool = False
    """A finding per member (and per compared attribute) instead of one for the whole set."""


class AttributeSpec(BaseModel):
    sources: list[str | dict[str, Any]] = Field(default_factory=list)
    combine: Combine = "each"
    compare: CompareSpec = Field(default_factory=CompareSpec)


# ---------------------------------------------------------------------------
# Top-level verification field
# ---------------------------------------------------------------------------

class VerificationField(BaseModel):
    id: str
    title: str
    area: CheckArea
    enabled: bool = True
    kind: Literal["scalar", "set"] = "scalar"
    severity: Literal["serious", "moderate", "mild"] = "moderate"
    blocking: bool = False

    # Scalar fields
    sources: list[SourceSpec] = Field(default_factory=list)
    windows: WindowsSpec = Field(default_factory=WindowsSpec)
    compare: CompareSpec = Field(default_factory=CompareSpec)
    lines: list[str] = Field(default_factory=list)
    """Line IDs for multi-line fields like VF-08 (one window per line)."""

    # Set fields
    members: MembersSpec | None = None
    attributes: dict[str, AttributeSpec] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_kind(self) -> "VerificationField":
        if self.kind == "set":
            if self.members is None:
                raise ValueError(f"{self.id}: set field must have 'members'")
        else:
            if self.members is not None:
                raise ValueError(f"{self.id}: scalar field must not have 'members'")
        return self


class VerificationFieldsConfig(BaseModel):
    legacy_rules: bool = False
    """Also run the rules in crosschecks.yaml."""
    verification_fields: list[VerificationField]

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
