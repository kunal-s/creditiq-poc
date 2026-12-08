"""Field investigation (L-24.1 XL-19, L-15): what an applicant's field investigation report found, against what the
application and the documents say.

- who: an applicant who is proposed a field investigation (config/lap_verifications.yaml, the kinds whose report is
  an `fi_report`), or who has a report on file; a report is an applicant's by the name it gives;
- a residence visit: the PIN code of the address visited against the residence PIN code of the application form,
  the Aadhaar and the address proof; an office visit: against the business address of the registration documents;
- the occupation found fits the profile declared (an employer the documents name, a business the registrations
  name, or the words of config/app.yaml `lap_crosschecks` for the profile);
- a negative or refer outcome is itself a finding."""

from __future__ import annotations

import re

from ...configstore.schema import CrossCheckRule
from ...contracts import Finding
from ...crosschecks import Context, _finding, _side
from ...names import same_by_parts, similarity
from ..policy import load_policy
from ..verification_config import load_verification_config
from .identity import _form_pin, _pins
from .view import LapView, absent, configured_words, declared_side, join, mentions, text, view

FI = "fi_report"
RESIDENCE_DOCS = ("aadhaar_masked", "address_proof", "identity_proof")
BUSINESS_DOCS = ("udyam_registration", "gst_registration")
FIELDS = ("pin", "address_verified", "outcome", "occupation")
MIN_WORD = 4
LEGAL_WORDS = {"private", "limited", "pvt", "ltd", "llp", "company", "services", "solutions", "and", "the"}


def _asked(a, kinds) -> bool:
    income = load_policy().income
    return any(a.profile not in k.who.not_profiles and (not k.who.profiles or a.profile in k.who.profiles)
               and (not k.who.income or (a.role in income.roles and a.profile not in income.excluded_profiles))
               for k in kinds)


def _fi_kinds() -> list:
    return [k for k in load_verification_config().kinds if k.scope == "applicant" and FI in k.report.types]


def _is_mine(v: LapView, d, a) -> bool:
    named = d.get("applicant_name")
    if named is None:
        return d in v.of(a.key)
    return similarity(text(named.value), a.name) >= 0.85 or same_by_parts(text(named.value), a.name)


def _report_pins(d) -> list[str]:
    stored = d.get("pin")
    return _pins(text(stored.value)) if stored is not None else _pins(text(d.get("address_verified").value)
                                                                      if d.get("address_verified") else "")


def _residence_pins(v: LapView, a) -> list[str]:
    pins = []
    for d in v.everyones("application_form"):
        stored = _form_pin(d, a, v.applicants)
        pins += _pins(text(stored.value)) if stored is not None else []
    for d in v.of(a.key, *RESIDENCE_DOCS):
        stored = d.get("pin_code", "address", "residence_address")
        pins += _pins(text(stored.value)) if stored is not None else []
    return list(dict.fromkeys(pins))


def _business_pins(v: LapView, a) -> list[str]:
    pins = []
    for d in v.of(a.key, *BUSINESS_DOCS):
        stored = d.get("address")
        pins += _pins(text(stored.value)) if stored is not None else []
    return list(dict.fromkeys(pins))


def _names_known(v: LapView, a) -> list[str]:
    found = [text(s.value) for d in v.of(a.key, "salary_slip", "form_16", "salary_certificate")
             if (s := d.get("employer_name")) is not None]
    found += [text(s.value) for d in v.of(a.key, "gst_registration", "gstr_3b") if (s := d.get("trade_name")) is not None]
    found += [text(s.value) for d in v.of(a.key, "udyam_registration") if (s := d.get("major_activity")) is not None]
    return [f for f in found if f]


def _significant(name: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", name.lower()) if len(w) >= MIN_WORD and w not in LEGAL_WORDS}


def _occupation_fits(v: LapView, a, occupation: str) -> bool | None:
    """Whether the occupation found fits the profile; None when the profile gives nothing to hold it against."""
    if a.profile == "salaried":
        words = configured_words("occupation_salaried_words")
    elif a.profile in ("sep", "senp"):
        words = configured_words("occupation_business_words")
    else:
        return None
    mine = _significant(occupation)
    return mentions(words, occupation) or any(mine & _significant(n) for n in _names_known(v, a))


def _outcome_bad(d) -> bool:
    stored = d.get("outcome")
    return stored is not None and mentions(configured_words("negative_outcome_words"), text(stored.value))


def _summary(d, pins: list[str]) -> str:
    kind, outcome, occupation = (text(d.get(n).value) if d.get(n) else "" for n in ("fi_type", "outcome", "occupation"))
    return " · ".join(p for p in (kind, f"PIN {', '.join(pins)}" if pins else "", occupation, outcome) if p)


def _check(v: LapView, a, d) -> list[str]:
    """What this report finds that the application or the documents do not bear out."""
    items = []
    stored = d.get("fi_type")
    office = bool(stored) and mentions(configured_words("office_visit_words"), text(stored.value))
    pins = _report_pins(d)
    reference = _business_pins(v, a) if office else _residence_pins(v, a)
    if pins and reference and not set(pins) & set(reference):
        where = "business address" if office else "residence"
        items.append(f"the {'office' if office else 'residence'} visit found PIN {', '.join(pins)}, not the {where} "
                     f"PIN {', '.join(reference)}")
    occupation = text(d.get("occupation").value) if d.get("occupation") else ""
    if occupation and _occupation_fits(v, a, occupation) is False:
        items.append(f"the occupation found, {occupation}, does not fit the declared profile "
                     f"{(a.profile_label or '').lower() or 'of the applicant'}")
    if _outcome_bad(d):
        items.append(f"the outcome of the visit is {text(d.get('outcome').value).lower()}")
    return items


def field_visit(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    kinds = _fi_kinds()
    for a in v.applicants:
        reports = [d for d in v.everyones(FI) if _is_mine(v, d, a)]
        if not reports and not _asked(a, kinds):
            continue
        if not reports:
            out.append(absent(v, rule, a.name, a.key, types=[FI],
                              na=f"No field investigation report of {a.name} has been read yet."))
            continue
        read = [d for d in reports if d.get(*FIELDS) is not None]
        if not read:
            out.append(_finding(ctx, rule, "incomplete", [], a.name,
                                note=f"The field investigation report of {a.name} is not read yet."))
            continue
        found = {id(d): _check(v, a, d) for d in read}
        sides = [declared_side(join([*_residence_pins(v, a)[:1], a.profile_label or ""]) or None)]
        sides += [_side(v.label(d), _summary(d, _report_pins(d)), d.evidence(d.get(*FIELDS)), False,
                        awaiting=any(s.pending for s in d.fields.values()), differs=bool(found[id(d)]),
                        sources=d.types[:1]) for d in read[:4]]
        items = [i for d in read for i in found[id(d)]]
        if items:
            out.append(_finding(ctx, rule, "fail", sides, a.name, name=a.name, items="; ".join(items),
                                files=join(v.file(d) for d in read if found[id(d)])))
        else:
            out.append(_finding(ctx, rule, "pass", sides, a.name,
                                note=f"The field investigation of {a.name} agrees with the application and the documents."))
    return out
