"""Identity checks (docs/lap-functional-requirements.md L-24.1 XL-01 to XL-03, and the PAN and Aadhaar checks XL-20,
XL-21): for each applicant, what their own documents state against the application form or against each other.

A document counts for an applicant as the checklist attributes it (engine/lap/attribution.py), and only the
document types the rule lists are read. A value waiting for review makes the check incomplete (F-17.2)."""

from __future__ import annotations

import re
from collections import Counter

from ...configstore.schema import CrossCheckRule
from ...contracts import Finding
from ...crosschecks import Context, _finding
from ...names import same_by_parts, similarity
from ...util import display_date, parse_date
from ..business import is_organisation
from ..checklist import AADHAAR_FIELDS
from .view import Reading, absent, declared_side, doc_side, files_of, join, readings, sides_of, text, view

NAME_FIELDS = ("person_name", "name", "taxpayer_name", "account_holder_name", "holder_name", "employee_name")
PAN_FIELDS = ("pan", "employee_pan")
PIN = re.compile(r"(?<!\d)([1-9]\d{5})(?!\d)")


def _no_readings(v, rule: CrossCheckRule, a, what: str, declared=None) -> Finding:
    sides = [declared_side(declared)] if declared else []
    return absent(v, rule, a.name, a.key, sides=sides, na=f"No document of {a.name} states {what}.",
                  unread=f"No document of {a.name} states {what} yet.")


def pan(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    for a in v.applicants:
        declared = text(a.values.get("pan")).upper()
        if not declared:
            out.append(_finding(ctx, rule, "not_applicable", [], a.name, note=f"No PAN for {a.name} on the form."))
            continue
        found = readings(v, v.of(a.key), rule.sources, PAN_FIELDS, identity="pan", clean=str.upper)
        if not found:
            out.append(_no_readings(v, rule, a, "a PAN", declared))
            continue
        differ = [r for r in found if r.value != declared]
        sides = sides_of(v, declared, found, lambda r: r.value != declared)
        if differ:
            out.append(_finding(ctx, rule, "fail", sides, a.name, name=a.name, declared=declared,
                                found=join(r.value for r in differ), files=files_of(v, differ)))
        else:
            out.append(_finding(ctx, rule, "pass", sides, a.name, note=f"Every document of {a.name} states this PAN."))
    return out


def _same_person(a: str, b: str, threshold: float) -> bool:
    return similarity(a, b) >= threshold or same_by_parts(a, b)


def name(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    threshold = ctx.tol(rule.tolerance, 0.85)
    for a in v.applicants:
        found = readings(v, v.of(a.key), rule.sources, NAME_FIELDS, identity="name")
        # A document in the name of the applicant's business (attributed to them by its GSTIN, Udyam number or
        # trade name) names the business, not the applicant: only the names of a person are compared.
        found = [r for r in found if not is_organisation(r.value)]
        if not found:
            out.append(_no_readings(v, rule, a, "a name", a.name))
            continue
        differ = [r for r in found if not _same_person(r.value, a.name, threshold)]
        sides = sides_of(v, a.name, found, lambda r: r in differ)
        if differ:
            out.append(_finding(ctx, rule, "fail", sides, a.name, name=a.name, found=join(r.value for r in differ),
                                files=files_of(v, differ)))
        else:
            out.append(_finding(ctx, rule, "pass", sides, a.name, note=f"Every document of {a.name} names them alike."))
    return out


def _birth(value: str) -> str:
    """A date of birth as a check compares it: the ISO date, or the year alone where only that is printed."""
    if re.fullmatch(r"\d{4}", value):
        return value
    parsed = parse_date(value)
    return parsed.isoformat() if parsed else ""


def _birth_shown(value: str) -> str:
    parsed = parse_date(value) if len(value) > 4 else None
    return display_date(parsed) if parsed else value


def dob(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    for a in v.applicants:
        found = readings(v, v.of(a.key), rule.sources, ("date_of_birth",), identity="dob", clean=_birth)
        if len(found) < 2:
            out.append(absent(v, rule, a.name, a.key, sides=[doc_side(v, r) for r in found],
                              na=f"Fewer than two documents of {a.name} state a date of birth.",
                              unread=f"Fewer than two documents of {a.name} state a date of birth yet."))
            continue
        full = Counter(r.value for r in found if len(r.value) > 4)
        # The date most documents print is the reference; a year alone agrees with it when it is that year.
        reference = full.most_common(1)[0][0] if full else Counter(r.value for r in found).most_common(1)[0][0]
        tied = len(full) > 1 and list(full.values()).count(max(full.values())) > 1

        def differs(r: Reading) -> bool:
            if len(r.value) == 4:
                return r.value != reference[:4]
            return r.value != reference

        sides = [doc_side(v, r, differs=differs(r), value=_birth_shown(r.value)) for r in found[:6]]
        differ = [r for r in found if differs(r)]
        if differ or tied:
            groups: dict[str, list[Reading]] = {}
            for r in found:
                groups.setdefault(r.value, []).append(r)
            items = "; ".join(f"{_birth_shown(k)} in the {join(v.ctx.type_names.get(r.doc.types[0], 'document').lower() for r in g)}"
                              for k, g in groups.items())
            out.append(_finding(ctx, rule, "fail", sides, a.name, name=a.name, items=items,
                                files=files_of(v, differ or found)))
        else:
            out.append(_finding(ctx, rule, "pass", sides, a.name,
                                note=f"Every document of {a.name} states the same date of birth."))
    return out


def _last4(value: object) -> str:
    digits = "".join(ch for ch in text(value) if ch.isdigit())
    return digits[-4:] if len(digits) >= 4 else ""


def aadhaar(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    for a in v.applicants:
        declared = _last4(a.values.get("aadhaar_last4"))
        if not declared:
            out.append(_finding(ctx, rule, "not_applicable", [], a.name,
                                note=f"No Aadhaar digits for {a.name} on the form."))
            continue
        shown = f"·{declared}"
        found = [Reading(r.doc, f"·{_last4(r.value)}", r.stored)
                 for r in readings(v, v.of(a.key), rule.sources, AADHAAR_FIELDS, identity="aadhaar")
                 if _last4(r.value)]
        if not found:
            out.append(_no_readings(v, rule, a, "Aadhaar digits", shown))
            continue
        differ = [r for r in found if r.value != shown]
        sides = sides_of(v, shown, found, lambda r: r.value != shown)
        if differ:
            out.append(_finding(ctx, rule, "fail", sides, a.name, name=a.name, declared=declared,
                                found=join(r.value.lstrip("·") for r in differ), files=files_of(v, differ)))
        else:
            out.append(_finding(ctx, rule, "pass", sides, a.name,
                                note=f"Every document of {a.name} shows the same last four digits."))
    return out


def _pins(value: str) -> list[str]:
    return list(dict.fromkeys(PIN.findall(value)))


def _form_pin(d, a, applicants=()):
    """The residence PIN code the application form gives this applicant: the form lists each person in turn, so it
    is the one at the position of their PAN among the form's PANs, else at their position on the case when the form gives one
    PIN for each applicant (the only one, for a form with one person)."""
    pins = d.list("residence_pin")
    pans = [text(v.value).upper() for v in d.list("applicant_pan")]
    mine = text(a.values.get("pan")).upper()
    if mine in pans and pans.index(mine) < len(pins):
        return pins[pans.index(mine)]
    # The form's PANs may not all be read: with one PIN per applicant, the form's order is the case's.
    keys = [x.key for x in applicants]
    if len(pins) == len(keys) and a.key in keys:
        return pins[keys.index(a.key)]
    return pins[0] if len(pins) == 1 else None


def residence(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    """The PIN code of an applicant's residence across their identity and address documents and the bureau's
    addresses. A source counts only when it states a six-digit PIN; the bureau lists the addresses it has had, so
    it agrees when any of them has the PIN. The branch address on a bank statement is not read."""
    v, out = view(ctx), []
    for a in v.applicants:
        sources: list[tuple[Reading, list[str]]] = []
        # The application form is the case's, not an applicant's: it lists each person in turn.
        for d in [*v.of(a.key), *(f for f in v.everyones("application_form") if f not in v.of(a.key))]:
            if not set(rule.sources) & set(d.types):
                continue
            if "application_form" in d.types:
                stored = _form_pin(d, a, v.applicants)
                if stored is not None:
                    sources.append((Reading(d, text(stored.value), stored), _pins(text(stored.value))))
                continue
            stored = d.get("pin_code", "address", "residence_address")
            shown = [text(stored.value)] if stored is not None else []
            shown += [text(r["address"].value) for r in d.rows("addresses") if r.get("address")]
            pins = list(dict.fromkeys(p for s in shown for p in _pins(s)))
            if pins:
                sources.append((Reading(d, ", ".join(pins), stored), pins))
        if len(sources) < 2:
            out.append(absent(v, rule, a.name, a.key, sides=[doc_side(v, r) for r, _ in sources],
                              na=f"Fewer than two documents of {a.name} state a PIN code.",
                              unread=f"Fewer than two documents of {a.name} state a PIN code yet."))
            continue
        counts = Counter(p for _, pins in sources for p in pins)
        reference = max(counts, key=lambda p: (counts[p], -min(i for i, (_, ps) in enumerate(sources) if p in ps)))
        off = [(r, pins) for r, pins in sources if reference not in pins]
        sides = [doc_side(v, r, differs=reference not in pins) for r, pins in sources[:6]]
        if off:
            items = f"{reference} in {len(sources) - len(off)} of {len(sources)} documents; " + "; ".join(
                f"{', '.join(pins)} in the {v.ctx.type_names.get(r.doc.types[0], 'document').lower()}" for r, pins in off)
            out.append(_finding(ctx, rule, "fail", sides, a.name, name=a.name, items=items,
                                files=files_of(v, [r for r, _ in off])))
        else:
            out.append(_finding(ctx, rule, "pass", sides, a.name,
                                note=f"Every document of {a.name} that states a PIN code gives {reference}."))
    return out
