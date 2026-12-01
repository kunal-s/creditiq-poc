"""Loan against property: the form a case is created from (config/lap_intake.yaml; L-01 to L-04).

Bootstrap configuration, read directly like config/app.yaml and checked when first read: a form that
names a list, a field, a kind or a row position the engine does not know is refused there, so a
mistake stops the engine at start and never reaches a request. Read-only; never the configuration
writer (CLAUDE.md rule 4).
"""

from __future__ import annotations

import string
from dataclasses import dataclass
from functools import lru_cache

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from ..config import REPO_ROOT, option_ids, option_list
from ..contracts import LapField, LapOption, LapSection

PATH = REPO_ROOT / "config" / "lap_intake.yaml"
TOP_KEYS = {"case_id", "channel", "options", "form", "checklist"}
SECTIONS = ("loan", "applicants", "properties")
ROW_POSITIONS = {"first", "others"}
CHOICE_KINDS = {"select", "checks"}
APP_LISTS = {"branches"}
"""Lists a field may name that come from config/app.yaml, not from this file."""
MAIN_ROLE = "applicant"
NON_INDIVIDUAL = "non_individual"

# The fields the engine itself reads to build the case (engine/lap/intake.py and create.py): each must
# be on the form with this kind, and those marked True must stay required.
ENGINE_FIELDS: dict[tuple[str, str], tuple[str, bool]] = {
    ("loan", "case_type"): ("select", True),
    ("loan", "loan_amount_inr"): ("amount", True),
    ("loan", "bt_amount_inr"): ("amount", False),
    ("loan", "topup_amount_inr"): ("amount", False),
    ("loan", "branch"): ("select", False),
    ("loan", "application_id"): ("text", False),
    ("applicants", "name"): ("text", True),
    ("applicants", "role"): ("select", True),
    ("applicants", "profile"): ("select", False),
    ("applicants", "pan"): ("pan", False),
    ("applicants", "form60"): ("checkbox", False),
    ("applicants", "constitution"): ("select", False),
    ("applicants", "gstin"): ("gstin", False),
    ("applicants", "udyam"): ("udyam", False),
    ("properties", "owners"): ("owners", False),
    ("properties", "other_owners"): ("names", False),
}


# The placeholders each wording of the checklist may use (config/lap_intake.yaml `checklist`).
CHOICE = {"label", "value", "a_value"}
WORDING_PLACEHOLDERS: dict[str, set[str]] = {
    "property": {"n"},
    "applicant_heading": {"name", "role"},
    "property_heading": {"property", "place"},
    "case_heading": set(),
    "applicant_item": {"item", "name"},
    "property_item": {"item", "property", "place"},
    "owner_item": {"item", "name"},
}
REASON_PLACEHOLDERS: dict[str, set[str]] = {
    "case_types": CHOICE,
    "profiles": {"name"} | CHOICE,
    "no_profile": {"name"},
    "roles": {"name"} | CHOICE,
    "other_income": {"name"} | CHOICE,
    "property_types": {"property"} | CHOICE,
    "no_property_type": {"property"},
    "has": {"name"} | CHOICE,
    "owner_joined": {"owner"},
}


class LapConfigError(ValueError):
    """config/lap_intake.yaml does not hold together."""


class NotApplicableWording(BaseModel):
    """Why an item does not apply, by the key of `applies_to` that decided it (L-06.5)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    case_types: str
    profiles: str
    no_profile: str
    roles: str
    other_income: str
    property_types: str
    no_property_type: str
    has: str
    owner_joined: str


class ChecklistWording(BaseModel):
    """How the checklist made after creation names the form's people and properties (L-06.3)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    property: str
    applicant_heading: str
    property_heading: str
    case_heading: str
    applicant_item: str
    property_item: str
    owner_item: str
    """An owner's item names the owner: it sits under the property, not under a person."""
    fields: dict[str, str]
    """The label of each field an item's `has` may test."""
    not_applicable: NotApplicableWording


@dataclass(frozen=True)
class LapConfig:
    case_id_format: str
    channel: str
    options: dict[str, list[LapOption]]
    """Every list a field names, `branches` (config/app.yaml) included."""
    sections: tuple[LapSection, ...]
    checklist: ChecklistWording

    def label(self, key: str, option_id: str | None) -> str | None:
        """The label of an option of the list `key`, or None for an id it does not hold."""
        return next((o.label for o in self.options.get(key, []) if o.id == option_id), None)

    def section(self, section_id: str) -> LapSection:
        return next(s for s in self.sections if s.id == section_id)

    def option_ids(self, key: str) -> set[str]:
        return {o.id for o in self.options[key]}


def raw_lap_config() -> dict:
    return yaml.safe_load(PATH.read_text(encoding="utf-8"))


@lru_cache
def load_lap_config() -> LapConfig:
    return parse(raw_lap_config())


def parse(raw: dict) -> LapConfig:
    """The configuration, checked; LapConfigError naming every problem found."""
    if not isinstance(raw, dict) or set(raw) != TOP_KEYS:
        keys = sorted(set(raw) ^ TOP_KEYS) if isinstance(raw, dict) else []
        raise LapConfigError(f"config/lap_intake.yaml: expected exactly the keys {sorted(TOP_KEYS)}; check {keys}")
    options = _options(raw["options"])
    sections = _sections(raw["form"])
    wording = _wording(raw["checklist"])
    problems = [*_check_top(raw), *_check_sections(sections, options), *_check_engine_fields(sections, options),
                *_check_wording(wording)]
    if problems:
        raise LapConfigError("config/lap_intake.yaml: " + "; ".join(problems))
    return LapConfig(case_id_format=raw["case_id"]["format"], channel=raw["channel"], options=options,
                     sections=sections, checklist=wording)


def _wording(raw: dict) -> ChecklistWording:
    try:
        return ChecklistWording.model_validate(raw)
    except ValidationError as e:
        raise LapConfigError(f"config/lap_intake.yaml: checklist: {e}") from e


def _placeholders(text: str) -> set[str]:
    try:
        return {f for _, f, _, _ in string.Formatter().parse(text) if f is not None}
    except ValueError:
        return {"{"}


def _check_wording(wording: ChecklistWording) -> list[str]:
    """Each wording uses only the placeholders it is given, so naming an item never fails."""
    texts = [(f"checklist.{k}", getattr(wording, k), allowed) for k, allowed in WORDING_PLACEHOLDERS.items()]
    texts += [(f"checklist.not_applicable.{k}", getattr(wording.not_applicable, k), allowed)
              for k, allowed in REASON_PLACEHOLDERS.items()]
    return [f"{where} may use only {sorted(allowed) or 'no placeholder'}"
            for where, text, allowed in texts if _placeholders(text) - allowed]


def _options(raw: dict) -> dict[str, list[LapOption]]:
    if not isinstance(raw, dict):
        raise LapConfigError("config/lap_intake.yaml: options must map each list's key to its options")
    clash = APP_LISTS & set(raw)
    if clash:
        raise LapConfigError(f"config/lap_intake.yaml: options {sorted(clash)} come from config/app.yaml")
    try:
        lists = {key: [LapOption.model_validate(o) for o in items] for key, items in raw.items()}
    except (ValidationError, TypeError, AttributeError) as e:
        raise LapConfigError(f"config/lap_intake.yaml: options: {e}") from e
    for key, items in lists.items():
        ids = [o.id for o in items]
        if not ids or len(ids) != len(set(ids)):
            raise LapConfigError(f"config/lap_intake.yaml: options {key!r} must list each id once")
    branches = [LapOption(id=b["id"], label=b["label"]) for b in option_list("branches")]
    return {**lists, "branches": branches}


def _sections(raw: list) -> tuple[LapSection, ...]:
    """Each section, its fields checked one by one so a mistake is named by the field it is in."""
    if not isinstance(raw, list) or not all(isinstance(s, dict) for s in raw):
        raise LapConfigError("config/lap_intake.yaml: form must be a list of sections")
    sections = []
    for section in raw:
        where = section.get("id", "a section")
        for field in section.get("fields") or []:
            try:
                LapField.model_validate(field)
            except ValidationError as e:
                name = field.get("id") if isinstance(field, dict) else field
                raise LapConfigError(f"config/lap_intake.yaml: {where}.{name}: {e.errors()[0]['msg']}") from e
        try:
            sections.append(LapSection.model_validate(section))
        except ValidationError as e:
            raise LapConfigError(f"config/lap_intake.yaml: {where}: {e}") from e
    return tuple(sections)


def _check_top(raw: dict) -> list[str]:
    problems = []
    case_id = raw.get("case_id")
    fmt = case_id.get("format") if isinstance(case_id, dict) else None
    try:
        if not isinstance(fmt, str) or "{year}" not in fmt or "{seq" not in fmt:
            raise ValueError
        fmt.format(year=2000, seq=1)
    except (ValueError, KeyError, IndexError):
        problems.append(f"case_id.format {fmt!r} must use {{year}} and {{seq}}")
    if raw.get("channel") not in option_ids("channels"):
        problems.append(f"channel {raw.get('channel')!r} is not a channel of config/app.yaml")
    return problems


def _check_sections(sections: tuple[LapSection, ...], options: dict[str, list[LapOption]]) -> list[str]:
    if tuple(s.id for s in sections) != SECTIONS:
        return [f"form must have the sections {list(SECTIONS)} in that order, not {[s.id for s in sections]}"]
    problems = []
    for section in sections:
        problems += _check_rows(section)
        ids = [f.id for f in section.fields]
        problems += [f"{section.id}.{i}: listed twice" for i in sorted({i for i in ids if ids.count(i) > 1})]
        problems += [f"{section.id}.required_any: {i!r} is not a field of the section"
                     for i in section.required_any if i not in ids]
        for field in section.fields:
            problems += _check_field(section, field, options)
    return problems


def _check_rows(section: LapSection) -> list[str]:
    if section.id == "loan":
        ok = not section.repeating and section.min_rows == section.max_rows == 1
        return [] if ok else ["loan: must not repeat"]
    ok = section.repeating and 1 <= section.min_rows <= section.max_rows
    return [] if ok else [f"{section.id}: must repeat, with 1 <= min_rows <= max_rows"]


def _check_field(section: LapSection, field: LapField, options: dict[str, list[LapOption]]) -> list[str]:
    where = f"{section.id}.{field.id}"
    problems = []
    if field.kind in CHOICE_KINDS and field.options not in options:
        problems.append(f"{where}: options {field.options!r} is not a list of options")
    if field.kind not in CHOICE_KINDS and field.options is not None:
        problems.append(f"{where}: a {field.kind} field offers no options")
    fields = {f.id: f for f in section.fields}
    for key, allowed in field.show_when.items():
        problems += [f"{where}: show_when {key!r} {p}" for p in _show_when_problems(section, field, key, allowed,
                                                                                    fields, options)]
    return problems


def _show_when_problems(section: LapSection, field: LapField, key: str, allowed: list[str | bool],
                        fields: dict[str, LapField], options: dict[str, list[LapOption]]) -> list[str]:
    if not allowed:
        return ["lists no values"]
    if key == "row":
        if not section.repeating:
            return ["tests a row position in a section without rows"]
        return [f"names {v!r}, not first or others" for v in allowed if v not in ROW_POSITIONS]
    target = fields.get(key)
    if target is None or target.id == field.id:
        return [f"is not another field of the {section.id} section"]
    if target.kind == "checkbox":
        return [f"value {v!r} is not true or false" for v in allowed if not isinstance(v, bool)]
    if target.kind == "select":
        ids = {o.id for o in options.get(target.options or "", [])}
        return [f"value {v!r} is not one of its options" for v in allowed if v not in ids]
    return [f"is a {target.kind} field; only select and checkbox fields can show another"]


def _check_engine_fields(sections: tuple[LapSection, ...], options: dict[str, list[LapOption]]) -> list[str]:
    by_id = {(s.id, f.id): f for s in sections for f in s.fields}
    problems = []
    for (section_id, field_id), (kind, required) in ENGINE_FIELDS.items():
        field = by_id.get((section_id, field_id))
        if field is None or field.kind != kind or (required and field.required is None):
            need = "a required " if required else "a "
            problems.append(f"{section_id}.{field_id}: the engine reads it; it must be {need}{kind} field")
    choices = {("applicants", "role"): MAIN_ROLE, ("applicants", "profile"): NON_INDIVIDUAL}
    for (section_id, field_id), choice in choices.items():
        field = by_id.get((section_id, field_id))
        if field is not None and choice not in {o.id for o in options.get(field.options or "", [])}:
            problems.append(f"{section_id}.{field_id}: its options must include {choice!r}")
    branch = by_id.get(("loan", "branch"))
    if branch is not None and branch.options != "branches":
        problems.append("loan.branch: must offer the branches of config/app.yaml")
    return problems
