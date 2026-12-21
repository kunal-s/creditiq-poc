"""Loan against property: how the case names its applicants and properties (config/lap_intake.yaml
`options` and `checklist`), on the case's own record and on its checklist (L-03, L-04, L-06.3)."""

from __future__ import annotations

from ..contracts import FormValue
from .config import LapConfig


def text(value: FormValue | None) -> str:
    """A form value as one line: a list joined, nothing given as empty."""
    if value is None or value is False:
        return ""
    return ", ".join(value) if isinstance(value, list) else str(value).strip()


def place(values: dict[str, FormValue]) -> str:
    """A property's city and PIN code, whichever were given ("Pune 411038")."""
    return " ".join(p for p in (text(values.get("city")), text(values.get("pin"))) if p)


def property_name(config: LapConfig, seq: int) -> str:
    """A property by its position on the form ("Property 1")."""
    return config.checklist.property.format(n=seq)


def property_label(config: LapConfig, seq: int, values: dict[str, FormValue]) -> str:
    """A property with where it is ("Property 1 · Pune 411038"), or its position alone."""
    where = place(values)
    name = property_name(config, seq)
    return config.checklist.property_heading.format(property=name, place=where) if where else name


def applicant_label(config: LapConfig, name: str, role: str) -> str:
    """An applicant with who they are on the application ("Meera Joshi · Applicant")."""
    return f"{name} · {role_label(config, role)}"


def role_label(config: LapConfig, role: str) -> str:
    return config.label("roles", role) or role


def profile_label(config: LapConfig, profile: str | None) -> str | None:
    return config.label("profiles", profile) if profile else None


def in_sentence(label: str) -> str:
    """A label as it reads inside a sentence: its first letter in lower case, unless it opens an acronym."""
    return label[:1].lower() + label[1:] if label[1:2].islower() else label


def with_article(text_: str) -> str:
    """The text after "a" or "an", by its first letter."""
    return f"{'an' if text_[:1].lower() in 'aeiou' else 'a'} {text_}"


MASK_KEEP = 2
"""Characters kept at each end of a masked identifier."""


def mask_identifier(value: str) -> str:
    """A PAN (or any identifier) with its middle hidden: "ABCDE1234F" is "AB******4F". The screens and the
    decision log show it this way; short values (the last four digits of an Aadhaar number) are hidden whole."""
    if len(value) <= 2 * MASK_KEEP + 2:
        return "*" * len(value)
    return value[:MASK_KEEP] + "*" * (len(value) - 2 * MASK_KEEP) + value[-MASK_KEEP:]
