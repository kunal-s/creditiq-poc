"""Loan against property: whose business a document is (L-03.8), for a self-employed applicant's own
documents, which carry the trade name rather than the person (a current-account statement, the financial
statements, the Udyam certificate; a doctor's clinic).

Applied by engine/lap/checklist.py `owners_for` after a document's PAN, Aadhaar last four digits and
name have not matched an applicant, and before it is said to name someone else:

1. its GSTIN or Udyam number is an applicant's on the form, or its PAN is the PAN inside an applicant's GSTIN
   (characters 3 to 12), or the PAN inside its own GSTIN is the applicant's PAN;
2. its name is the trade name of an applicant's business, read from another document of the case already
   attributed to that applicant (a GSTR-3B's trade name, a Udyam certificate's enterprise name);
3. its name is an organisation's (config/app.yaml `lap_business`, `proposal`): it then names no
   one, and counts for the single applicant whose items take a document of its type.

A document of a type that names its parties rather than one person (a rent agreement's landlord and tenant:
`lap_business.party_fields`) is read by each party's name in turn (`party_names`).

Vocabulary and field names are configuration (config/app.yaml `lap_business`). Read-only, pure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from ..config import load_app_config
from ..names import similarity

PAN_IN_GSTIN = slice(2, 12)


@dataclass(frozen=True)
class BusinessVocabulary:
    name_fields: tuple[str, ...]
    gstin_fields: tuple[str, ...]
    udyam_fields: tuple[str, ...]
    organisation: re.Pattern[str]
    party_fields: dict[str, tuple[str, ...]]
    """Document type -> the fields that name its parties, in the order they are tried."""


def _pattern(words: list[str]) -> re.Pattern[str]:
    alternatives = "|".join(re.escape(w.lower()) for w in sorted(set(words), key=len, reverse=True))
    return re.compile(rf"(?<![a-z0-9])(?:{alternatives})(?![a-z0-9])" if alternatives else r"(?!)")


@lru_cache
def vocabulary() -> BusinessVocabulary:
    app = load_app_config()
    cfg = app.get("lap_business") or {}
    proposal = app.get("proposal") or {}
    words = [*cfg.get("organisation_words", []), *proposal.get("company_suffixes", []),
             *proposal.get("firm_suffixes", [])]
    return BusinessVocabulary(
        name_fields=tuple(cfg.get("name_fields", [])),
        gstin_fields=tuple(cfg.get("gstin_fields", [])),
        udyam_fields=tuple(cfg.get("udyam_fields", [])),
        organisation=_pattern([str(w) for w in words]),
        party_fields={str(t): tuple(str(f) for f in fields) for t, fields in (cfg.get("party_fields") or {}).items()},
    )


def is_organisation(name: object, voc: BusinessVocabulary | None = None) -> bool:
    """Whether a name is an organisation's rather than a person's (a word marking one is in it)."""
    voc = voc or vocabulary()
    return bool(voc.organisation.search(str(name or "").lower()))


def _compact(value: object) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def _pan_of_gstin(gstin: str) -> str:
    return gstin[PAN_IN_GSTIN] if len(gstin) == 15 else ""


def _applicant_value(applicant, key: str) -> str:
    return _compact(applicant.values.get(key))


def business_owner(applicants: list, gstin: object, udyam: object, pan: object) -> str | None:
    """Rule 1: the key of the applicant whose business carries this GSTIN, Udyam number or PAN."""
    g, u, p = _compact(gstin), _compact(udyam), _compact(pan)
    for a in applicants:
        a_gstin = _applicant_value(a, "gstin")
        a_pan = _compact(a.values.get("pan")) or _pan_of_gstin(a_gstin)
        if (g and g == a_gstin) or (u and u == _applicant_value(a, "udyam")):
            return a.key
        if p and p == _pan_of_gstin(a_gstin):
            return a.key
        if a_pan and _pan_of_gstin(g) == a_pan:
            return a.key
    return None


def trade_name_owner(applicants: list, trade_names: dict[str, list[str]], name: object, tolerance: float) -> str | None:
    """Rule 2: the applicant one of whose known trade names this name is, within the name tolerance."""
    scored = sorted(((max((similarity(str(name), t) for t in trade_names.get(a.key, [])), default=0.0), a.seq, a.key)
                     for a in applicants), key=lambda s: (-s[0], s[1]))
    return scored[0][2] if scored and scored[0][0] >= tolerance else None


def party_names(doc, voc: BusinessVocabulary | None = None) -> list[str]:
    """The names of the parties a document of its type names (a rent agreement's landlord, then its tenant), in the
    configured order; empty for a type that names no parties."""
    voc = voc or vocabulary()
    fields = [f for t in doc.types for f in voc.party_fields.get(t, ())]
    return [str(v) for f in dict.fromkeys(fields) if (v := doc.value(f))]


def trade_names_of(doc, voc: BusinessVocabulary | None = None) -> list[str]:
    """The business names a document carries."""
    voc = voc or vocabulary()
    return [str(v) for f in voc.name_fields if (v := doc.value(f))]
