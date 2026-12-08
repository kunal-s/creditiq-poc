"""Loan against property: the document checklist, made after the case is created
(docs/lap-functional-requirements.md L-06; config/checklist_taxonomy.yaml `lap`).

- Derived from what the case's form stored (lap_applicants, lap_properties and the case type), every
  time it is read, so a change to those rows re-derives it with nothing else to do (L-06.7).
- An item's `scope` says whom it is for: the case once, each applicant it applies to, or each
  property (L-06.3). An applicant's item is named `<item>: <applicant>` with the id
  `<item id>:<applicant key>`; a property's `<item>: Property <n>, <place>` with `<item id>:<property key>`.
- Every item, applicant or property an item does not apply to is listed as not applicable with the
  reason, in the words of config/lap_intake.yaml `checklist` and its option labels (L-06.5).
- Status, deficiency, coverage, age and defects are completeness's own Evaluator. Its candidates are
  the case's documents of a type the item names (`satisfied_by`, any one of them: L-06.6) and, for an
  applicant's item, those attributed to that applicant (L-03.8): by PAN, then Aadhaar last four
  digits, then normalised name within the `name_match` tolerance (a rent agreement: its landlord's name,
  then its tenant's; config/app.yaml `lap_business.party_fields`). A document that matches no applicant
  counts only when a single applicant has any item taking a document of its type; otherwise it waits
  for a person and the item is in review while nothing attributed is on file. A property's items take every document of their type: telling
  one property's papers from another's comes with the property documents themselves (L-07).
- The review gate counts only the items of `review_gate_stages` (L-06.4): the score is their satisfied
  or waived weight over their whole weight, and only their blocking items are blocking. Items of later
  stages are listed with their stage and hold nothing up.

Read-only: it never writes, and never imports the configuration writer (CLAUDE.md rule 4).
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

from .. import completeness
from ..completeness import USABLE, CaseData, Doc, Evaluator, ItemResult
from ..configstore import reader
from ..configstore.schema import ChecklistItemDef, LapChecklist, LapItemDef
from ..contracts import (
    CaseDetail,
    ChecklistItemState,
    FormValue,
    LapApplicant,
    LapCaseDetail,
    LapProperty,
    NotApplicableItem,
    Readiness,
)
from ..names import similarity
from ..parties import name_tolerance
from ..util import stable_id
from .business import business_owner, is_organisation, party_names, trade_name_owner, trade_names_of, vocabulary
from .config import MAIN_ROLE, LapConfig, load_lap_config
from .labels import in_sentence, place, property_label, property_name, role_label, text, with_article
from .read import lap_case

DONE = ("satisfied", "waived")
# Where a document's Aadhaar number may be read, after its identity (only the last four digits are compared).
AADHAAR_FIELDS = ("aadhaar_last4", "aadhaar_number", "aadhaar", "id_number")
AADHAAR_LAST4 = 4


@dataclass(frozen=True)
class Instance:
    """An item as it applies to the case, to one applicant or to one property."""

    defn: LapItemDef
    item: ChecklistItemDef
    """What completeness's Evaluator reads: the instance's id, name, request, coverage and weight."""
    group: str
    applicant: LapApplicant | None = None
    property: LapProperty | None = None
    owner: str | None = None
    """For an owner item: the name of the owner who is not an applicant."""


@dataclass(frozen=True)
class Derived:
    instances: list[Instance]
    not_applicable: list[NotApplicableItem]
    groups: list[str]
    """Each applicant, each property, then the case, as the items' sections name them."""


# --- Which items apply, and why not ---


def _choice(config: LapConfig, key: str, option_id: str | None) -> dict[str, str]:
    """The placeholders a reason names a choice by: as listed, inside a sentence, and after "a"/"an"."""
    label = config.label(key, option_id) or (option_id or "")
    value = in_sentence(label)
    return {"label": label, "value": value, "a_value": with_article(value)}


def _choices(config: LapConfig, key: str, option_ids: list[str]) -> dict[str, str]:
    labels = [config.label(key, i) or i for i in option_ids]
    label = " or ".join(labels)
    value = " or ".join(in_sentence(x) for x in labels)
    return {"label": label, "value": value, "a_value": with_article(value)}


def _given(values: dict[str, FormValue], name: str) -> bool:
    return bool(text(values.get(name)))


def _case_reason(defn: LapItemDef, config: LapConfig, case_type: str | None) -> str | None:
    rule = defn.applies_to
    if rule.case_types is not None and case_type not in rule.case_types:
        return config.checklist.not_applicable.case_types.format(**_choice(config, "case_types", case_type))
    return None


def _has_reason(defn: LapItemDef, config: LapConfig, values: dict[str, FormValue], name: str) -> str | None:
    for field in defn.applies_to.has or []:
        if not _given(values, field):
            label = config.checklist.fields.get(field, field)
            choice = {"label": label, "value": in_sentence(label), "a_value": with_article(in_sentence(label))}
            return config.checklist.not_applicable.has.format(name=name, **choice)
    return None


def applicant_reason(defn: LapItemDef, config: LapConfig, case_type: str | None, a: LapApplicant) -> str | None:
    """Why the item does not apply to this applicant, or None when it does. The first rule that fails
    is the reason: the case type, the profile, the role, the other income declared, then a field given."""
    words, rule = config.checklist.not_applicable, defn.applies_to
    reason = _case_reason(defn, config, case_type)
    if reason is None and rule.profiles is not None and a.profile not in rule.profiles:
        reason = (words.profiles.format(name=a.name, **_choice(config, "profiles", a.profile)) if a.profile
                  else words.no_profile.format(name=a.name))
    if reason is None and rule.roles is not None and a.role not in rule.roles:
        reason = words.roles.format(name=a.name, **_choice(config, "roles", a.role))
    declared = a.values.get("other_income") or []
    if reason is None and rule.other_income is not None and not set(rule.other_income) & set(declared):
        reason = words.other_income.format(name=a.name, **_choices(config, "other_income", rule.other_income))
    return reason if reason is not None else _has_reason(defn, config, a.values, a.name)


def property_reason(defn: LapItemDef, config: LapConfig, case_type: str | None, p: LapProperty) -> str | None:
    """Why the item does not apply to this property, or None when it does."""
    words, rule = config.checklist.not_applicable, defn.applies_to
    name = property_name(config, p.seq)
    reason = _case_reason(defn, config, case_type)
    kind = text(p.values.get("property_type")) or None
    if reason is None and rule.property_types is not None and kind not in rule.property_types:
        reason = (words.property_types.format(property=name, **_choice(config, "property_types", kind)) if kind
                  else words.no_property_type.format(property=name))
    return reason if reason is not None else _has_reason(defn, config, p.values, name)


def other_owners(p: LapProperty) -> list[str]:
    """The names of a property's owners who are not applicants, as typed (L-03.4)."""
    value = p.values.get("other_owners")
    return [n for n in value if isinstance(n, str) and n.strip()] if isinstance(value, list) else []


def _same_person(a: str, b: str) -> bool:
    return " ".join(a.casefold().split()) == " ".join(b.casefold().split())


def owner_reason(defn: LapItemDef, config: LapConfig, case_type: str | None, owner: str,
                 applicants: list[LapApplicant]) -> str | None:
    """Why the item does not apply to this owner: the case type, or the owner now being an applicant."""
    reason = _case_reason(defn, config, case_type)
    if reason is None and any(_same_person(owner, a.name) for a in applicants):
        reason = config.checklist.not_applicable.owner_joined.format(owner=owner)
    return reason


# --- Naming the instances and their groups ---


def _unique(labels: list[str]) -> list[str]:
    """Group headings, each once: a heading already used gets its position after it."""
    seen: Counter[str] = Counter()
    out = []
    for label in labels:
        seen[label] += 1
        out.append(label if seen[label] == 1 else f"{label} ({seen[label]})")
    return out


def _instance(defn: LapItemDef, group: str, gated: set[str], *, item_id: str, name: str,
              request: str) -> ChecklistItemDef:
    """An instance as completeness reads it. Blocking only at a stage the review gate counts, so a
    blocking item of a later stage never holds up credit review (L-06.4)."""
    return ChecklistItemDef(
        id=item_id, name=name, category=group, constitutions=[], why=defn.why, basis=defn.basis,
        source=defn.source, blocking=defn.blocking and defn.stage in gated, weight=defn.weight,
        coverage=defn.coverage, request=request,
    )


def _for_applicant(defn: LapItemDef, config: LapConfig, a: LapApplicant, group: str, gated: set[str]) -> Instance:
    name = config.checklist.applicant_item.format(item=defn.name, name=a.name)
    item = _instance(defn, group, gated, item_id=f"{defn.id}:{a.key}", name=name,
                     request=defn.request.format(applicant=a.name))
    return Instance(defn, item, group, applicant=a)


def _for_property(defn: LapItemDef, config: LapConfig, p: LapProperty, group: str, gated: set[str]) -> Instance:
    where, own = place(p.values), property_name(config, p.seq)
    name = config.checklist.property_item.format(item=defn.name, property=own, place=where).rstrip(", ·")
    request = defn.request.format(property=f"{own} ({where})" if where else own)
    item = _instance(defn, group, gated, item_id=f"{defn.id}:{p.key}", name=name, request=request)
    return Instance(defn, item, group, property=p)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-") or "owner"


def _for_owner(defn: LapItemDef, config: LapConfig, p: LapProperty, owner: str, group: str,
               gated: set[str]) -> Instance:
    where, own = place(p.values), property_name(config, p.seq)
    name = config.checklist.owner_item.format(item=defn.name, name=owner)
    request = defn.request.format(owner=owner, property=f"{own} ({where})" if where else own)
    item = _instance(defn, group, gated, item_id=f"{defn.id}:{p.key}:{_slug(owner)}", name=name, request=request)
    return Instance(defn, item, group, property=p, owner=owner)


def derive(lap: LapChecklist, config: LapConfig, case_type: str | None, detail: LapCaseDetail) -> Derived:
    """Every item for the case, each applicant and each property, and every one that does not apply."""
    words = config.checklist
    headings = _unique(
        [words.applicant_heading.format(name=a.name, role=role_label(config, a.role)) for a in detail.applicants]
        + [property_label(config, p.seq, p.values) for p in detail.properties]
        + [words.case_heading]
    )
    applicant_groups = dict(zip((a.key for a in detail.applicants), headings))
    property_groups = dict(zip((p.key for p in detail.properties), headings[len(detail.applicants):]))
    case_group = headings[-1]
    gated = set(lap.review_gate_stages)
    instances: list[Instance] = []
    absent: list[Instance] = []
    reasons: dict[str, str] = {}

    def skip(defn: LapItemDef, item_id: str, group: str, reason: str, *, name: str | None = None) -> None:
        item = _instance(defn, group, gated, item_id=item_id, name=name or defn.name, request=defn.request)
        absent.append(Instance(defn, item, group))
        reasons[item_id] = reason

    for defn in lap.items:
        if defn.scope == "case":
            reason = _case_reason(defn, config, case_type)
            if reason is None:
                item = _instance(defn, case_group, gated, item_id=defn.id, name=defn.name, request=defn.request)
                instances.append(Instance(defn, item, case_group))
            else:
                skip(defn, defn.id, case_group, reason)
        for a in detail.applicants if defn.scope == "applicant" else []:
            reason = applicant_reason(defn, config, case_type, a)
            if reason is None:
                instances.append(_for_applicant(defn, config, a, applicant_groups[a.key], gated))
            else:
                skip(defn, f"{defn.id}:{a.key}", applicant_groups[a.key], reason)
        for p in detail.properties if defn.scope == "property" else []:
            reason = property_reason(defn, config, case_type, p)
            if reason is None:
                instances.append(_for_property(defn, config, p, property_groups[p.key], gated))
            else:
                skip(defn, f"{defn.id}:{p.key}", property_groups[p.key], reason)
        for p in detail.properties if defn.scope == "owner" else []:
            for owner in other_owners(p):
                reason = owner_reason(defn, config, case_type, owner, detail.applicants)
                if reason is None:
                    instances.append(_for_owner(defn, config, p, owner, property_groups[p.key], gated))
                else:
                    item_id = f"{defn.id}:{p.key}:{_slug(owner)}"
                    skip(defn, item_id, property_groups[p.key], reason, name=f"{defn.name}: {owner}")
    not_applicable = [NotApplicableItem(item_id=i.item.id, name=i.item.name, group=i.group, reason=reasons[i.item.id])
                      for i in _ordered(absent, lap, headings)]
    return Derived(_ordered(instances, lap, headings), not_applicable, headings)


def _ordered(instances: list[Instance], lap: LapChecklist, groups: list[str]) -> list[Instance]:
    """By group, then by the LAP section order, then as configured."""
    section = {s: n for n, s in enumerate(lap.sections)}
    position = {defn.id: n for n, defn in enumerate(lap.items)}
    return sorted(instances, key=lambda i: (groups.index(i.group), section.get(i.defn.section, len(section)),
                                            position[i.defn.id]))


# --- Whose document it is (L-03.8) ---


def _last4(value: object) -> str | None:
    digits = re.sub(r"\D", "", str(value or ""))
    return digits[-AADHAAR_LAST4:] if len(digits) >= AADHAAR_LAST4 else None


# A document that names a person (a PAN, Aadhaar digits or a name) who is not an applicant: it never
# counts for an applicant; it waits for a person, as its party flag asks whose it is.
NAMES_SOMEONE_ELSE = "~names-someone-else"
# A document a person has said belongs to no one on the case: it is left out.
NOT_AN_APPLICANTS = "~not-an-applicants"


def _owner(d: Doc, applicants: list[LapApplicant], tolerance: float,
           trade_names: dict[str, list[str]] | None = None) -> str | None:
    """The key of the applicant the document belongs to: a person's decision on its party first, then by
    PAN, then Aadhaar last four digits, then name, then the applicant's business (engine/lap/business.py:
    GSTIN, Udyam number, a trade name known from the applicant's other documents). A document whose reading
    names no one person but whose type names its parties (a rent agreement's landlord, then its tenant:
    business.party_names) is read by each of those names in turn. SOMEONE_ELSE when it names a person who
    matches no applicant (NAMES_SOMEONE_ELSE, or NOT_AN_APPLICANTS once a person says so); None when it
    names no one, or only organisations (it may then count for the one applicant it can be)."""
    override = d.row["party_override"] if "party_override" in d.row.keys() else None
    if override:
        if override == "none":
            return NOT_AN_APPLICANTS
        by_party = {stable_id("PTY", d.row["case_id"], a.key): a.key for a in applicants}
        if override in by_party:
            return by_party[override]
    identity = json.loads(d.row["identity"] or "{}")
    pan = str(identity.get("pan") or d.value("pan") or "").strip().upper()
    if pan:
        match = next((a for a in applicants if text(a.values.get("pan")).upper() == pan), None)
        if match is not None:
            return match.key
    last4 = _last4(identity.get("aadhaar") or d.value(*AADHAAR_FIELDS))
    if last4:
        match = next((a for a in applicants if text(a.values.get("aadhaar_last4")) == last4), None)
        if match is not None:
            return match.key
    name = identity.get("name") or d.value("person_name")
    names = [str(name)] if name else party_names(d)
    for n in names:
        scored = sorted(((similarity(n, a.name), a.seq, a.key) for a in applicants), key=lambda s: (-s[0], s[1]))
        if scored and scored[0][0] >= tolerance:
            return scored[0][2]
    return _business_owner(d, applicants, tolerance, trade_names or {}, bool(pan or last4), names)


def _business_owner(d: Doc, applicants: list[LapApplicant], tolerance: float, trade_names: dict[str, list[str]],
                    names_a_person: bool, names: list[str]) -> str | None:
    """What a document that matched no applicant by PAN, Aadhaar or name is: an applicant's business, no
    one's (only organisations' names), or someone else's."""
    voc = vocabulary()
    gstin = next((v for f in voc.gstin_fields if (v := d.value(f))), None)
    udyam = next((v for f in voc.udyam_fields if (v := d.value(f))), None)
    pan = d.value("pan")
    found = business_owner(applicants, gstin, udyam, pan)
    if found is None:
        found = next((k for n in names if (k := trade_name_owner(applicants, trade_names, n, tolerance))), None)
    if found is not None:
        return found
    if names_a_person or gstin or udyam:
        return NAMES_SOMEONE_ELSE
    if not names:
        return None
    return None if all(is_organisation(n, voc) for n in names) else NAMES_SOMEONE_ELSE


def owners_for(docs: list[Doc], applicants: list[LapApplicant], tolerance: float) -> dict[str, str | None]:
    """Each document's owner (`_owner`). A trade name is learnt from the documents already attributed to
    an applicant, so the documents that carry only the trade name are attributed in a second reading."""
    owners = {d.id: _owner(d, applicants, tolerance) for d in docs}
    keys = {a.key for a in applicants}
    trade_names: dict[str, list[str]] = {}
    for d in docs:
        if owners[d.id] in keys:
            trade_names.setdefault(owners[d.id], []).extend(trade_names_of(d))
    if not any(trade_names.values()):
        return owners
    return {d.id: _owner(d, applicants, tolerance, trade_names) if owners[d.id] in (None, NAMES_SOMEONE_ELSE)
            else owners[d.id] for d in docs}


def claimants(derived: Derived, docs: list[Doc]) -> dict[str, set[str]]:
    """For each document, the applicants with any item that takes a document of its type: a document that
    matches no one counts only when that is a single applicant (a salaried co-applicant's salary account and
    the applicant's business account are both bank statements, so neither is assumed)."""
    return {d.id: {i.applicant.key for i in derived.instances
                   if i.applicant is not None and set(i.defn.satisfied_by) & set(d.types)}
            for d in docs}


def applicant_of(d: Doc, owners: dict[str, str | None], claimed: dict[str, set[str]]) -> str | None:
    """The key of the applicant a document counts for: the one it is attributed to, or, when it names no one,
    the only applicant with an item that takes it. None while it waits for a person."""
    owner = owners.get(d.id)
    if owner is None:
        only = claimed.get(d.id) or set()
        return next(iter(only)) if len(only) == 1 else None
    return None if owner in (NAMES_SOMEONE_ELSE, NOT_AN_APPLICANTS) else owner


def attributed_applicants(conn: sqlite3.Connection, root: Path, case: CaseDetail) -> dict[str, str]:
    """Document id -> the key of the applicant it counts for, exactly as the checklist attributes it, for the
    documents that count for one (the Identity screen's party flags follow this)."""
    taxonomy = reader.load_checklist_taxonomy(root)
    detail = lap_case(conn, case.id)
    if taxonomy.lap is None or detail is None:
        return {}
    derived = derive(taxonomy.lap, load_lap_config(), case.case_type, detail)
    data = completeness.load_case_data(conn, case)
    owners = owners_for(data.docs, detail.applicants, name_tolerance(root))
    claimed = claimants(derived, data.docs)
    found = {d.id: applicant_of(d, owners, claimed) for d in data.docs}
    return {doc_id: key for doc_id, key in found.items() if key is not None}


class LapEvaluator(Evaluator):
    """Completeness's Evaluator, with each instance's own documents as its candidates."""

    def __init__(self, root: Path, data: CaseData, derived: Derived, owners: dict[str, str | None]) -> None:
        super().__init__(root, data)
        self.instances = {i.item.id: i for i in derived.instances}
        self.owners = owners
        self.claimants = claimants(derived, data.docs)

    def _of_type(self, inst: Instance) -> list[Doc]:
        wanted = set(inst.defn.satisfied_by)
        return [d for d in self.data.docs if wanted & set(d.types)]

    def _only_claimant(self, d: Doc, inst: Instance) -> bool:
        return inst.applicant is not None and self.claimants.get(d.id) == {inst.applicant.key}

    def candidates(self, item: ChecklistItemDef) -> list[Doc]:
        inst = self.instances[item.id]
        docs = self._of_type(inst)
        if inst.applicant is None:
            return docs
        return [d for d in docs
                if self.owners.get(d.id) == inst.applicant.key
                or (self.owners.get(d.id) is None and self._only_claimant(d, inst))]

    def unattributed(self, item: ChecklistItemDef) -> list[Doc]:
        """Usable documents of the item's types that wait for a person: one naming someone who is not an
        applicant, or one naming no one that could be another applicant's."""
        inst = self.instances[item.id]
        if inst.applicant is None:
            return []
        return [d for d in self._of_type(inst) if d.status in USABLE and (
            self.owners.get(d.id) == NAMES_SOMEONE_ELSE
            or (self.owners.get(d.id) is None and not self._only_claimant(d, inst)))]

    def evaluate(self, item: ChecklistItemDef) -> ItemResult:
        result = super().evaluate(item)
        attributed = [d for d in self.candidates(item) if d.status in USABLE]
        waiting = self.unattributed(item)
        if result.state.status != "waived" and not attributed and waiting:
            n = len(waiting)
            # The documents are listed as the item's evidence, not repeated in its sentence.
            deficiency = f"{n} document{'s' if n != 1 else ''} not yet attributed to an applicant"
            state = result.state.model_copy(update={"status": "in_review", "deficiency": deficiency,
                                                    "document_ids": [d.id for d in waiting]})
            result = ItemResult(item, state, [], None)
        stage = self.instances[item.id].defn.stage
        state = result.state.model_copy(update={"stage": stage, "request": self.missing_request(item)})
        return replace(result, state=state)


# --- The case's checklist ---


def _empty(gate_pct: int) -> Readiness:
    return Readiness(score_pct=0.0, gate_pct=gate_pct, gate_met=False, blocking_open=0, provisional=True, items=[])


def readiness(states: list[ChecklistItemState], lap: LapChecklist, derived: Derived, provisional: bool) -> Readiness:
    """The score and the gate over the review-gate stages alone (L-06.4)."""
    gated = [s for s in states if s.stage in lap.review_gate_stages]
    total = sum(s.weight for s in gated) or 1
    done = sum(s.weight for s in gated if s.status in DONE)
    score_pct = round(100 * done / total, 1)
    blocking_open = sum(1 for s in gated if s.blocking and s.status not in DONE)
    return Readiness(
        score_pct=score_pct,
        gate_pct=lap.review_gate_threshold,
        gate_met=score_pct >= lap.review_gate_threshold and blocking_open == 0,
        blocking_open=blocking_open,
        provisional=provisional,
        items=states,
        ready_for_credit=not provisional and bool(gated) and all(s.status in DONE for s in gated),
        groups=derived.groups,
        not_applicable=derived.not_applicable,
    )


def evaluate(conn: sqlite3.Connection, root: Path, case: CaseDetail) -> tuple[Readiness, list[ItemResult]]:
    """The LAP case's checklist and readiness, as completeness.evaluate gives business banking's.
    Provisional until the main applicant has a profile; empty while no LAP checklist is published or
    the case has no form."""
    taxonomy = reader.load_checklist_taxonomy(root)
    lap = taxonomy.lap
    detail = lap_case(conn, case.id)
    if lap is None or detail is None:
        return _empty(lap.review_gate_threshold if lap else taxonomy.review_gate_threshold), []
    config = load_lap_config()
    derived = derive(lap, config, case.case_type, detail)
    # Accounts declared for business banking (its declaration of existing facilities, the sourcing
    # message) are not asked of a LAP applicant: each applicant's statements cover their own accounts.
    data = replace(completeness.load_case_data(conn, case), declared_accounts=[])
    tolerance = name_tolerance(root)
    owners = owners_for(data.docs, detail.applicants, tolerance)
    evaluator = LapEvaluator(root, data, derived, owners)
    results = [evaluator.evaluate(i.item) for i in derived.instances]
    main = next((a for a in detail.applicants if a.role == MAIN_ROLE), None)
    provisional = main is None or not main.profile
    return readiness([r.state for r in results], lap, derived, provisional), results
