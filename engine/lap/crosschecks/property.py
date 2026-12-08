"""Property checks (L-24.1 XL-13 to XL-15): who owns each property and where it is, across the documents attributed
to it (engine/lap/attribution.py: by the owners' names they show, then the PIN code or city of their address).

- the current title: a property's title document is its latest deed: the one whose buyers are no other deed's
  sellers, else the latest registered; its buyers own the property now;
- names match when they are within the name tolerance, or are the same person by their parts (an initial)."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date

from ...configstore.schema import CrossCheckRule
from ...contracts import Finding
from ...crosschecks import Context, _finding, _side
from ...names import same_by_parts, similarity
from ...util import parse_date
from .. import attribution
from .view import CHARGE_TYPES, LapView, absent, declared_side, join, text, view

TITLE = "property_title"
PIN = re.compile(r"(?<!\d)([1-9]\d{5})(?!\d)")
# A list of names and an address's unit numbers are read as the attribution reads them.
_split = attribution.split_names
_units = attribution.units


def _same(a: str, b: str, threshold: float) -> bool:
    return similarity(a, b) >= threshold or same_by_parts(a, b)


def _names(d, field: str) -> list:
    """The values a document gives for a list field (or a single value), as stored values."""
    found = d.list(field)
    single = d.get(field)
    return found or ([single] if single is not None and single.value not in (None, "", "[]") else [])


def buyers(d) -> list[tuple[str, object]]:
    found = [(n, s) for s in _names(d, "buyer_names") for n in _split(text(s.value))]
    return found


def sellers(d) -> list[str]:
    return [n for s in _names(d, "seller_names") for n in _split(text(s.value))]


def current_title(deeds: list, threshold: float):
    """The deed that holds the property now, or None without a deed."""
    if len(deeds) <= 1:
        return deeds[0] if deeds else None
    last = [d for d in deeds if not any(
        _same(b, s, threshold) for other in deeds if other is not d for s in sellers(other) for b, _ in buyers(d))]
    return max(last or deeds, key=lambda d: parse_date(text(d.get("registration_date").value)
                                                       if d.get("registration_date") else "") or date.min)


def _owners(v: LapView, p) -> list[str]:
    return attribution.owner_names(p, v.applicants)


def deed_owners(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    """XL-13: the buyers on the current title document are the owners the application names: a buyer who is not on
    the application, or an owner declared who is not a buyer, fails."""
    v, out = view(ctx), []
    threshold = ctx.tol(rule.tolerance, 0.85)
    for p in v.properties:
        scope = v.property_scope(p)
        declared = _owners(v, p)
        form = declared_side(join(declared))
        deed = current_title(v.of(p.key, TITLE), threshold)
        if deed is None:
            out.append(absent(v, rule, scope, p.key, types=[TITLE], sides=[form],
                              na=f"No title document of {scope} has been read yet."))
            continue
        found = buyers(deed)
        if not found:
            out.append(absent(v, rule, scope, p.key, types=[TITLE], sides=[form],
                              na=f"The title document of {scope} is not read for its buyers.",
                              unread=f"The buyers on the title document of {scope} are not read yet."))
            continue
        everyone = declared + [a.name for a in v.applicants]
        strangers = [n for n, _ in found if not any(_same(n, o, threshold) for o in everyone)]
        absent_owners = [o for o in declared if not any(_same(n, o, threshold) for n, _ in found)]
        deed_side = _side(f"{v.label(deed)}: buyers", "; ".join(n for n, _ in found),
                          deed.evidence(*[s for _, s in found][:1]), awaiting=any(s.pending for _, s in found),
                          differs=bool(strangers or absent_owners), field_ids=[s.field_id for _, s in found],
                          sources=[TITLE])
        form.differs = bool(strangers or absent_owners)
        if strangers or absent_owners:
            items = [f"{n} is a buyer on the deed and is not on the application" for n in strangers]
            items += [f"{o} is declared an owner and is not a buyer on the deed" for o in absent_owners]
            out.append(_finding(ctx, rule, "fail", [deed_side, form], scope, property=scope, items="; ".join(items),
                                names=join(strangers + absent_owners)))
        else:
            out.append(_finding(ctx, rule, "pass", [deed_side, form], scope,
                                note="Every buyer on the title document is an owner on the application, and every owner is a buyer."))
    return out


def owner_names(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    """XL-14: the owner's name on the tax receipt, the society's no-objection certificate and the valuation
    report, against the current deed's buyers (else the owners declared)."""
    v, out = view(ctx), []
    threshold = ctx.tol(rule.tolerance, 0.85)
    for p in v.properties:
        scope = v.property_scope(p)
        deed = current_title(v.of(p.key, TITLE), threshold)
        reference = [n for n, _ in buyers(deed)] if deed is not None else []
        origin = "the title document" if reference else "the application"
        reference = reference or _owners(v, p)
        sources = []
        for d in v.of(p.key, "property_tax_receipt", "society_noc", "valuation_report"):
            for field in ("assessee_name", "member_names", "owner_names"):
                stored = _names(d, field)
                if stored:
                    sources.append((d, stored, [n for s in stored for n in _split(text(s.value))]))
        if not sources or not reference:
            out.append(absent(v, rule, scope, p.key, types=["property_tax_receipt", "valuation_report", "society_noc"],
                              na=f"No document of {scope} that names its owner has been read for the name yet.",
                              unread=f"The documents of {scope} that name its owner are not read for the name yet."))
            continue
        off = [(d, stored, names) for d, stored, names in sources
               if any(not any(_same(n, r, threshold) for r in reference) for n in names)]
        sides = [_side(f"{'Title document' if deed is not None else 'Application form'}: owners", "; ".join(reference),
                       deed.evidence(*[s for _, s in buyers(deed)][:1]) if deed is not None else [],
                       manual=deed is None, differs=bool(off), sources=[TITLE] if deed is not None else [])]
        sides += [_side(v.label(d), "; ".join(names), d.evidence(stored[0]), stored[0].manual,
                        awaiting=any(s.pending for s in stored), differs=(d, stored, names) in off,
                        field_ids=[s.field_id for s in stored], sources=d.types[:1])
                  for d, stored, names in sources[:5]]
        if off:
            items = "; ".join(f"{join(names)} in the {v.ctx.type_names.get(d.types[0], 'document').lower()}"
                              for d, _, names in off)
            out.append(_finding(ctx, rule, "fail", sides, scope, property=scope, items=items,
                                reference=join(reference), origin=origin,
                                files=join(v.file(d) for d, *_ in off)))
        else:
            out.append(_finding(ctx, rule, "pass", sides, scope,
                                note=f"Every document of {scope} that names its owner agrees with {origin}."))
    return out


def _address_sources(v: LapView, p) -> list[tuple[str, str, object, object]]:
    """(label, text, document, stored value) for each document of the property that gives its address."""
    out = []
    for d in (d for d in v.of(p.key) if not set(d.types) & CHARGE_TYPES):
        for field in ("property_description", "property_address"):
            stored = d.get(field)
            if stored is not None:
                out.append((v.label(d), text(stored.value), d, stored))
        flat = d.get("flat_number")
        if flat is not None:
            out.append((v.label(d), f"Flat No. {text(flat.value)}", d, flat))
    pin, city = text(p.values.get("pin")), text(p.values.get("city")).lower()
    single = len(v.properties) == 1
    for d in v.everyones("application_form"):
        stored = d.get("property_address")
        if stored is not None and (single or (pin and pin in text(stored.value)) or (city and city in text(stored.value).lower())):
            out.append((v.label(d), text(stored.value), d, stored))
    return out


def property_address(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    """XL-15: the PIN code decides; a flat, shop, plot, survey or CTS number is held against another document's
    only when both print the same kind of number."""
    v, out = view(ctx), []
    for p in v.properties:
        scope = v.property_scope(p)
        sources = _address_sources(v, p)
        form_pin = text(p.values.get("pin"))
        stated = [(label, value, d, s, list(dict.fromkeys(PIN.findall(value))), _units(value))
                  for label, value, d, s in sources]
        stated = [x for x in stated if x[4] or x[5]]
        if len(stated) + (1 if form_pin else 0) < 2:
            out.append(absent(v, rule, scope, p.key, types=rule.sources, sides=[declared_side(form_pin)] if form_pin else [],
                              na=f"Fewer than two documents of {scope} state its address.",
                              unread=f"Fewer than two documents of {scope} state its address yet."))
            continue
        counts = Counter(pin for *_, pins, _ in stated for pin in pins)
        reference = form_pin or (counts.most_common(1)[0][0] if counts else "")
        bad_pin = [x for x in stated if x[4] and reference and reference not in x[4]]
        labels: dict[str, dict[str, list[str]]] = {}
        for label, _, d, _, _, units in stated:
            for kind, number in units.items():
                labels.setdefault(kind, {}).setdefault(number, []).append(label)
        clash = {k: n for k, n in labels.items() if len(n) > 1}
        sides = [declared_side(f"{text(p.values.get('city'))} {form_pin}".strip())] if form_pin else []
        bad_ids = {id(x) for x in bad_pin}
        sides += [_side(label, value[:160], d.evidence(s), s.manual, awaiting=s.pending,
                        differs=id(x) in bad_ids or any(u in clash and len(clash[u]) > 1 for u in units),
                        field_ids=[s.field_id], sources=d.types[:1])
                  for x in stated[:6] for label, value, d, s, _, units in [x]]
        if bad_pin or clash:
            items = [f"PIN {', '.join(pins)} in the {label.split(' (')[0].lower()}, not {reference}"
                     for label, _, _, _, pins, _ in bad_pin]
            items += [f"{kind} number {' or '.join(numbers)} between the documents" for kind, numbers in clash.items()]
            out.append(_finding(ctx, rule, "fail", sides, scope, property=scope, items="; ".join(items),
                                files=join(x[0].split(" (")[-1].rstrip(")") for x in bad_pin)))
        else:
            out.append(_finding(ctx, rule, "pass", sides, scope,
                                note=f"The address of {scope} agrees across its documents."))
    return out
