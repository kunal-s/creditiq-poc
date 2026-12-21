"""Loan against property: the checks on what the form sends (config/lap_intake.yaml; L-02 to L-04).

`validate` returns the values cleaned (trimmed, PAN, GSTIN and Udyam upper-cased, choices kept once)
or refuses with every problem at once: each required value not given (`missing`) and each value
refused with its reason (`invalid`), as paths like `loan.case_type` and `applicants[0].profile`.

A value is refused when the form has no such field, when its field is not shown for the choices made
(`show_when`), or when it is not of its kind. Only the last four digits of an Aadhaar number are
accepted, so a full number is never stored, and no refusal repeats a value it was given. Empty text
and empty lists count as not given; so does a checkbox that is not ticked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..contracts import FormValue, LapCaseCreate, LapField, LapRow, LapSection
from .config import MAIN_ROLE, LapConfig

TEXT_MAX_CHARS = 200
NAMES_MAX = 6
TENOR_MONTHS = (1, 480)
PAN = re.compile(r"[A-Z]{5}[0-9]{4}[A-Z]")
GSTIN = re.compile(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]")
UDYAM = re.compile(r"UDYAM-[A-Z]{2}-[0-9]{2}-[0-9]{7}")
PIN = re.compile(r"[1-9][0-9]{5}")
AADHAAR_LAST4 = re.compile(r"[0-9]{4}")
SPLIT = ("bt_amount_inr", "topup_amount_inr")

# Why a value is refused, as the screen shows it beside the field.
UNKNOWN = "is not a field of this form"
HIDDEN = "is not asked for with the choices made"
PAN_AND_FORM60 = "give either the PAN or Form 60, not both"
NOT_A_CHOICE = "is not one of the choices"
SPLIT_SUM = "the BT and top-up amounts must add up to the loan amount"
FIRST_IS_MAIN = "the first applicant row is the applicant"
ONLY_FIRST_IS_MAIN = "only the first applicant row can be the applicant"
NOT_AN_APPLICANT = "names someone who is not an applicant row on this form"
KEY_TWICE = "is used by another row"


#: Refusal codes, as business banking's intake codes its refusals (engine/contracts/intake.py IntakeRefusal):
#: a required value not given, or only values that are not acceptable.
MINIMUM_MISSING = "minimum_missing"
CASE_INVALID = "case_invalid"


class LapRefused(ValueError):
    """The form cannot create a case: values missing, values refused, or both. `code` is `minimum_missing`
    when any required value is missing, else `case_invalid`."""

    def __init__(self, missing: list[str], invalid: list[dict[str, str]]) -> None:
        self.missing = missing
        self.invalid = invalid
        self.code = MINIMUM_MISSING if missing else CASE_INVALID
        parts = [f"{len(missing)} required value{'s' if len(missing) != 1 else ''} missing"] if missing else []
        parts += [f"{len(invalid)} value{'s' if len(invalid) != 1 else ''} refused"] if invalid else []
        self.message = "the case cannot be created: " + " and ".join(parts)
        super().__init__(self.message)


@dataclass(frozen=True)
class Clean:
    """What the form sent, checked: given values only, each in its clean form."""

    loan: dict[str, FormValue]
    applicants: tuple[LapRow, ...]
    properties: tuple[LapRow, ...]


class _Bad(ValueError):
    pass


class _Problems:
    """Missing and refused values in the order found, one reason per field (the first)."""

    def __init__(self) -> None:
        self.missing: list[str] = []
        self.invalid: dict[str, str] = {}

    def miss(self, path: str) -> None:
        if path not in self.missing and path not in self.invalid:
            self.missing.append(path)

    def refuse(self, path: str, reason: str) -> None:
        self.invalid.setdefault(path, reason)


def validate(config: LapConfig, body: LapCaseCreate) -> Clean:
    problems = _Problems()
    loan = _values(config, config.section("loan"), "loan", body.loan, 0, problems)
    applicants = _with_main_role(body.applicants)
    _check_pan_or_form60(applicants, problems)
    people = _rows(config, "applicants", applicants, problems)
    places = _rows(config, "properties", body.properties, problems)
    _check_split(loan, problems)
    _check_roles(people, problems)
    _check_owners(places, {row.key for row in applicants}, problems)
    if problems.missing or problems.invalid:
        raise LapRefused(problems.missing, [{"field": f, "reason": r} for f, r in problems.invalid.items()])
    return Clean(loan=loan, applicants=people, properties=places)


def _given(value: FormValue, kind: str) -> bool:
    if value is None or (kind == "checkbox" and value is False):
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return value != []


def _with_main_role(rows: list[LapRow]) -> list[LapRow]:
    """The first applicant row is the applicant: its role is fixed, so it may be left out."""
    if not rows or _given(rows[0].values.get("role"), "select"):
        return list(rows)
    first = rows[0].model_copy(update={"values": {**rows[0].values, "role": MAIN_ROLE}})
    return [first, *rows[1:]]


def _check_pan_or_form60(rows: list[LapRow], problems: _Problems) -> None:
    for index, row in enumerate(rows):
        if _given(row.values.get("pan"), "pan") and row.values.get("form60") is True:
            problems.refuse(f"applicants[{index}].pan", PAN_AND_FORM60)


def _rows(config: LapConfig, section_id: str, rows: list[LapRow], problems: _Problems) -> tuple[LapRow, ...]:
    section = config.section(section_id)
    if not section.min_rows <= len(rows) <= section.max_rows:
        problems.refuse(section_id, f"needs {section.min_rows} to {section.max_rows} rows")
    seen: set[str] = set()
    out = []
    kinds = {f.id: f.kind for f in section.fields}
    for index, row in enumerate(rows):
        prefix = f"{section_id}[{index}]"
        if row.key in seen:
            problems.refuse(f"{prefix}.key", KEY_TWICE)
        seen.add(row.key)
        out.append(LapRow(key=row.key, values=_values(config, section, prefix, row.values, index, problems)))
        # One of `required_any` on this row: every row, or the first only (`required_any_rows`).
        needs_one = section.required_any and (section.required_any_rows == "all" or index == 0)
        if needs_one and not any(_given(row.values.get(name), kinds[name]) for name in section.required_any):
            problems.miss(f"{prefix}." + "_or_".join(section.required_any))
    return tuple(out)


def _values(config: LapConfig, section: LapSection, prefix: str, values: dict[str, FormValue], index: int,
            problems: _Problems) -> dict[str, FormValue]:
    """One section's values (or one row's): unknown, hidden, malformed and missing values found."""
    fields = {f.id: f for f in section.fields}
    for name in values:
        if name not in fields:
            problems.refuse(f"{prefix}.{name}", UNKNOWN)
    cleaned, bad = {}, {}
    for field in section.fields:
        if _given(values.get(field.id), field.kind):
            try:
                cleaned[field.id] = _clean(config, field, values[field.id])
            except _Bad as e:
                bad[field.id] = str(e)
    out = {}
    for field in section.fields:
        path = f"{prefix}.{field.id}"
        shown = _shown(field, fields, cleaned, index)
        if field.id in bad or field.id in cleaned:
            if not shown:
                problems.refuse(path, HIDDEN)
            elif field.id in bad:
                problems.refuse(path, bad[field.id])
            else:
                out[field.id] = cleaned[field.id]
        elif shown and (field.required == "all" or (field.required == "first" and index == 0)):
            problems.miss(path)
    return out


def _shown(field: LapField, fields: dict[str, LapField], cleaned: dict[str, FormValue], index: int) -> bool:
    """Every show_when key matches: the row's position, or a field's clean value (a box not ticked is
    false; an empty or refused value matches nothing)."""
    for key, allowed in field.show_when.items():
        if key == "row":
            value: FormValue = "first" if index == 0 else "others"
        elif fields[key].kind == "checkbox":
            value = cleaned.get(key) is True
        else:
            value = cleaned.get(key)
            if value is None:
                return False
        if not any(value is a if isinstance(a, bool) else value == a for a in allowed):
            return False
    return True


def _clean(config: LapConfig, field: LapField, value: FormValue) -> FormValue:
    kind = field.kind
    if kind in ("select", "checks"):
        return _choice(value, config.option_ids(field.options or ""), several=kind == "checks")
    if kind in ("amount", "months"):
        return _whole(value, kind, zero=field.zero_allowed)
    if kind == "checkbox":
        if value is not True:
            raise _Bad("must be ticked or left empty")
        return True
    if kind == "owners":
        if not isinstance(value, list):
            raise _Bad(NOT_AN_APPLICANT)
        return list(dict.fromkeys(value))
    if kind == "names":
        return _names(value)
    return _text(value, kind)


def _names(value: FormValue) -> list[str]:
    """A list of people's names (an owner who is not an applicant): each trimmed, none empty, each once
    (without regard to case), at most NAMES_MAX of them."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _Bad("must be a list of names")
    names = list({v.strip().casefold(): v.strip() for v in value if v.strip()}.values())
    if len(names) != len([v for v in value if v.strip()]):
        raise _Bad("names a person more than once")
    if any(len(n) > TEXT_MAX_CHARS for n in names):
        raise _Bad(f"each name must be at most {TEXT_MAX_CHARS} characters")
    if len(names) > NAMES_MAX:
        raise _Bad(f"at most {NAMES_MAX} names")
    return names


def _choice(value: FormValue, ids: set[str], *, several: bool) -> FormValue:
    if several:
        if not isinstance(value, list) or any(v not in ids for v in value):
            raise _Bad(NOT_A_CHOICE)
        return list(dict.fromkeys(value))
    if not isinstance(value, str) or value.strip() not in ids:
        raise _Bad(NOT_A_CHOICE)
    return value.strip()


def _whole(value: FormValue, kind: str, *, zero: bool = False) -> int:
    whole = isinstance(value, int) and not isinstance(value, bool)
    if kind == "amount" and not (whole and (value > 0 or (zero and value == 0))):
        raise _Bad("must be a whole number of rupees" + (" (0 or more)" if zero else " above zero"))
    low, high = TENOR_MONTHS
    if kind == "months" and not (whole and low <= value <= high):
        raise _Bad(f"must be a whole number of months from {low} to {high}")
    return value


# Each identifier's pattern (after trimming and upper-casing) and why it is refused.
_FORMATS = {
    "pan": (PAN, "is not a valid PAN"),
    "gstin": (GSTIN, "is not a valid GSTIN"),
    "udyam": (UDYAM, "is not a valid Udyam registration number"),
    "pin": (PIN, "must be a six-digit PIN code"),
    "aadhaar_last4": (AADHAAR_LAST4, "must be the last four digits of the Aadhaar number only"),
}


def _text(value: FormValue, kind: str) -> str:
    if kind in _FORMATS:
        pattern, reason = _FORMATS[kind]
        if not isinstance(value, str) or not pattern.fullmatch(value.strip().upper()):
            raise _Bad(reason)
        return value.strip().upper()
    if not isinstance(value, str):
        raise _Bad("must be text")
    if len(value.strip()) > TEXT_MAX_CHARS:
        raise _Bad(f"must be at most {TEXT_MAX_CHARS} characters")
    return value.strip()


def _check_split(loan: dict[str, FormValue], problems: _Problems) -> None:
    """BT plus top-up: either part given needs the other, and the two add up to the loan amount."""
    given = [name for name in SPLIT if name in loan]
    if not given:
        return
    for name in SPLIT:
        if name not in loan:
            problems.miss(f"loan.{name}")
    amount = loan.get("loan_amount_inr")
    if len(given) == len(SPLIT) and amount is not None and sum(loan[n] for n in SPLIT) != amount:
        problems.refuse("loan.bt_amount_inr", SPLIT_SUM)


def _check_roles(rows: tuple[LapRow, ...], problems: _Problems) -> None:
    """Exactly one main applicant, on the first row (L-03.1)."""
    for index, row in enumerate(rows):
        role = row.values.get("role")
        if index == 0 and role is not None and role != MAIN_ROLE:
            problems.refuse("applicants[0].role", FIRST_IS_MAIN)
        if index > 0 and role == MAIN_ROLE:
            problems.refuse(f"applicants[{index}].role", ONLY_FIRST_IS_MAIN)


def _check_owners(rows: tuple[LapRow, ...], applicant_keys: set[str], problems: _Problems) -> None:
    for index, row in enumerate(rows):
        owners = row.values.get("owners") or []
        if any(key not in applicant_keys for key in owners):
            problems.refuse(f"properties[{index}].owners", NOT_AN_APPLICANT)
