"""Loan against property: the form a case is created from, and what it stored
(docs/lap-functional-requirements.md L-01 to L-04; config/lap_intake.yaml)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

FormValue = str | int | bool | list[str] | None
"""A value typed or chosen on the form: text, a whole number, a ticked box, several choices."""


class LapOption(BaseModel):
    id: str
    label: str


class LapField(BaseModel):
    id: str
    kind: Literal["select", "text", "amount", "months", "pan", "checkbox", "aadhaar_last4", "gstin", "udyam",
                  "checks", "pin", "owners", "names"]
    options: str | None = None
    """The key of the list it offers, in LapForm.options (select and checks)."""
    required: Literal["all", "first"] | None = None
    """`all`: every row needs it; `first`: the first row only; None: optional."""
    show_when: dict[str, list[str | bool]] = Field(default_factory=dict)
    """Shown only when every key matches: `row` with `first` or `others` tests the row's position; any
    other key names a field of the same row (or of the loan section) and lists the values that show it."""


class LapSection(BaseModel):
    id: Literal["loan", "applicants", "properties"]
    repeating: bool
    min_rows: int = 1
    max_rows: int = 1
    required_any: list[str] = Field(default_factory=list)
    """At least one of these fields on the first row."""
    fields: list[LapField]


class LapForm(BaseModel):
    options: dict[str, list[LapOption]]
    """Every list the fields name, including `branches` (config/app.yaml)."""
    sections: list[LapSection]
    branch_default: str | None
    """The signed-in user's branch: the loan's branch when none is chosen."""


class LapRow(BaseModel):
    key: str = Field(min_length=1, max_length=20)
    """Chosen by the screen, unique within its section; property owners name applicant keys."""
    values: dict[str, FormValue] = Field(default_factory=dict)


class LapCaseCreate(BaseModel):
    loan: dict[str, FormValue]
    applicants: list[LapRow]
    properties: list[LapRow]
    duplicate_override_reason: str | None = None
    """Required when another case has an applicant's PAN or the application ID (L-02.3)."""


class LapApplicant(BaseModel):
    key: str
    seq: int
    name: str
    role: str
    profile: str | None
    values: dict[str, FormValue]
    role_label: str
    """The role as config/lap_intake.yaml labels it."""
    profile_label: str | None = None
    """The profile as config/lap_intake.yaml labels it; None when none was chosen."""


class LapProperty(BaseModel):
    key: str
    seq: int
    values: dict[str, FormValue]


class LapCaseDetail(BaseModel):
    case_id: str
    loan: dict[str, FormValue]
    applicants: list[LapApplicant]
    properties: list[LapProperty]


class ProductOption(BaseModel):
    """A product of config/app.yaml. `form` names the form a product is created from, when it is not
    created from the business-banking proposal."""

    id: str
    label: str
    form: str | None = None
    tabs: list[str] | None = None
    """The case tabs a case of this product shows (the keys of src/components/shell/nav.ts CASE_TABS),
    in the order the tab strip gives them. None: every tab."""


REASON_MAX_CHARS = 500


class LapChange(BaseModel):
    """A change to a case after creation (L-03.7, L-06.7): the reason is kept with it in the decision log."""

    reason: str = Field(min_length=1, max_length=REASON_MAX_CHARS)
    """Why the change is made; blank is refused."""

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("a reason is needed")
        return value.strip()


class LapApplicantChange(LapChange):
    """An applicant's row as it is to be: every value of the row (a value left out is cleared). Used to
    change an applicant (its key is in the path) and to add one (the engine gives the key)."""

    values: dict[str, FormValue]


class LapPropertyChange(LapChange):
    """A property's row as it is to be: every value of the row (a value left out is cleared)."""

    values: dict[str, FormValue]


class LapLoanChange(LapChange):
    """The loan's values as they are to be, the case type among them: every value (one left out is cleared)."""

    loan: dict[str, FormValue]


class LapRemoval(LapChange):
    """Taking a co-applicant or guarantor off the case."""
