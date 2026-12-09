"""The memo's review sections (L-29 sections 11 to 16) and its closing register of risks: the cross-checks and how
each was decided, the norms and the deviations with who may approve them, the verifications, the checklist by
stage, the conditions proposed from the data on file, and the findings, deviations, norms not assessed and open
queries the risk rests on."""

from __future__ import annotations

from ...cam import (AREAS, NONE, _facts, _note, _norm_statement, _paragraph, _plural, _t, _table,
                    _unassessed_sentence, finding_evidence, finding_title, norm_evidence, plain, status)
from ...configstore import reader
from ...contracts import CamBlock, CamSummaryItem, CamText, NormResult, XvItem
from ...util import display_date
from ..verification_config import term_text
from .draft import LapDraft, actual, judged

LAP_AREAS = {**AREAS, "income": "Income", "property": "Property"}
SEVERITY = {"serious": "Serious", "moderate": "Moderate", "mild": "Mild"}
OPEN = ("missing", "insufficient", "in_review")
CHECKLIST_STATUS = {"satisfied": "Received", "waived": "Waived", "missing": "Missing", "insufficient": "Insufficient",
                    "in_review": "In review"}


def _found(d: LapDraft) -> list[XvItem]:
    return [i for i in d.board.items if i.finding.outcome == "fail"
            and not (i.decision is not None and i.decision.decision == "dismiss")]


def _incomplete(d: LapDraft) -> list[XvItem]:
    return [i for i in d.board.items if i.finding.outcome == "incomplete"]


# --- 11. Cross-verification ---


def cross_verification(d: LapDraft) -> list[CamBlock]:
    run, found, incomplete = d.board.run, _found(d), _incomplete(d)
    if run is None:
        return [_note("The cross-checks have not run on this case yet.")]
    serious = sum(1 for i in found if i.finding.severity == "serious")
    dismissed = sum(1 for i in d.board.items if i.decision is not None and i.decision.decision == "dismiss")
    opening = (f"Cross-check run {run.id} ran {_plural(run.rules, 'check')} over {run.sources} kinds of document. "
               f"{_plural(len(found), 'check')} found a discrepancy" + (f" ({serious} serious)" if serious else "")
               + (f"; {dismissed} more {'was' if dismissed == 1 else 'were'} found not valid by credit" if dismissed
                  else "") + ".")
    blocks = [_paragraph(opening)]
    if found:
        rows = [[_t(i.finding.ref or i.finding.rule_id), _t(finding_title(i.finding)),
                 _t(LAP_AREAS.get(i.finding.area, i.finding.area)), _t(SEVERITY.get(i.finding.severity, "")),
                 _t(status(i), finding_evidence(i.finding))] for i in found]
        blocks.append(_table(["Ref", "Finding", "Area", "Severity", "Status"], rows, title="Discrepancies"))
        blocks += [_paragraph(f"{i.finding.ref or i.finding.rule_id}. {plain(i.finding.explanation)}",
                              finding_evidence(i.finding)) for i in found if i.finding.explanation]
    if incomplete:
        rows = [[_t(i.finding.rule_id), _t(finding_title(i.finding)),
                 _t(i.finding.request or plain(i.finding.explanation) or NONE)] for i in incomplete]
        blocks.append(_table(["Rule", "Check", "What would complete it"], rows, title="Checks not completed"))
    return blocks


# --- 12. Policy compliance and deviations ---


def _rows(n: NormResult) -> list[list[CamText]]:
    if n.scope != "case" and n.parts:
        return [[_t(f"{n.id} {n.label}"), _t(p.label), _t(p.required or NONE), actual(p), judged(p, False)]
                for p in n.parts]
    return [[_t(f"{n.id} {n.label}"), _t("The case"), _t(n.required or NONE), actual(n), judged(n, False)]]


def _authority_for(d: LapDraft, category: str) -> str:
    a = d.authority
    step = next((s for s in (a.steps if a else []) if s.kind == "deviation" and s.category == category), None)
    return f"; approved by {step.authority.label}" if step else ""


def policy(d: LapDraft) -> list[CamBlock]:
    norms = d.assessment.norms
    if not norms:
        return [_note("No loan against property norm is in the published configuration.")]
    blocks = [_table(["Norm", "Applies to", "Requirement", "Actual", "Result"], [r for n in norms for r in _rows(n)])]
    by_category: dict[str, list[NormResult]] = {}
    for n in d.deviations():
        by_category.setdefault(n.category, []).append(n)
    for category, found in by_category.items():
        words = "; ".join(_norm_statement(n) for n in found)
        blocks.append(_paragraph(f"{found[0].category_label} deviation{'s' if len(found) > 1 else ''}: {words}"
                                 f"{_authority_for(d, category)}.", [e for n in found for e in norm_evidence(n)]))
    unassessed = [n for n in norms if n.outcome == "cannot_evaluate"]
    if unassessed:
        blocks.append(_paragraph("Not assessed: " + " ".join(_unassessed_sentence(n) for n in unassessed)))
    if any(n.provisional for n in norms):
        blocks.append(_note("The norms and their thresholds are provisional until RBL's LAP policy is confirmed."))
    return blocks


# --- 13. Verification and PD observations ---


def task_name(v, t) -> str:
    """A verification as the screens name it: "Technical (valuation) · Valuer 2" where its kind has several."""
    kind = next((k for k in v.kinds if k.id == t.kind), None)
    if kind is None:
        return t.kind
    name = term_text(kind.label)
    several = sum(1 for x in v.tasks if x.kind == t.kind and x.scope == t.scope and x.needed) > 1
    if kind.slot_label and several:
        return term_text("lap.verifications.slotted").format(kind=name, slot=term_text(kind.slot_label).format(n=t.slot))
    return name


def _labels(items) -> dict[str, str]:
    return {i.id: term_text(i.label) for i in items}


def verification(d: LapDraft) -> list[CamBlock]:
    v = d.verifications
    tasks = [t for t in (v.tasks if v else []) if t.needed]
    if v is None or not tasks:
        return [_note("No verification is initiated on this case yet."),
                _note("No personal discussion is recorded on this case yet.")]
    statuses, outcomes = _labels(v.statuses), _labels(v.outcomes)
    remarks = any(t.remarks for t in tasks)
    rows = [[_t(task_name(v, t)), _t(t.scope_label or "The case"),
             _t(t.vendor or NONE), _t(statuses.get(t.status, t.status)),
             _t(display_date(t.date_report_received) if t.date_report_received else NONE),
             _t(outcomes.get(t.outcome or "", t.outcome or NONE)), *([_t(t.remarks or "")] if remarks else [])]
            for t in tasks]
    awaited = sum(1 for t in tasks if not t.outcome)
    opening = (f"{_plural(len(tasks), 'verification')} {'is' if len(tasks) == 1 else 'are'} needed; "
               + (f"{awaited} still {'awaits its' if awaited == 1 else 'await their'} outcome." if awaited
                  else "every outcome is recorded."))
    return [_paragraph(opening),
            _table(["Verification", "For", "Agency", "Status", "Report received", "Outcome",
                    *(["Remarks"] if remarks else [])], rows),
            _note("No personal discussion is recorded on this case yet.")]


# --- 14. Documentation status ---


def _stage_labels(d: LapDraft) -> dict[str, str]:
    lap = reader.load_checklist_taxonomy(d.root).lap
    return {s.id: s.label for s in (lap.stages if lap else [])}


def documentation(d: LapDraft) -> list[CamBlock]:
    r, stages = d.readiness, _stage_labels(d)
    if not r.items:
        return [_note("No checklist applies to this case yet.")]
    rows = []
    for stage, label in stages.items():
        items = [i for i in r.items if i.stage == stage]
        if items:
            rows.append([_t(label), _t(str(len(items))), _t(str(sum(i.status == "satisfied" for i in items))),
                         _t(str(sum(i.status == "waived" for i in items))),
                         _t(str(sum(i.status in OPEN for i in items)))])
    facts = [("Login checklist", _t(f"{r.score_pct:.0f}% received; the review gate is "
                                    f"{'met' if r.gate_met else 'not met'} ({r.gate_pct}%)")),
             ("Blocking items open", _t(str(r.blocking_open)))]
    blocks = [_facts(facts), _table(["Stage", "Items", "Received", "Waived", "Open"], rows, numeric=[1, 2, 3, 4])]
    open_items = [i for i in r.items if i.status in OPEN]
    if open_items:
        blocks.append(_table(["Item", "For", "Stage", "Status", "What is needed"],
                             [[_t(i.name + (" (blocking)" if i.blocking else "")), _t(i.section),
                               _t(stages.get(i.stage or "", i.stage or NONE)), _t(CHECKLIST_STATUS.get(i.status, "")),
                               _t(i.request or i.deficiency or NONE)] for i in open_items], title="Open items"))
    if r.not_applicable:
        blocks.append(_note(f"{_plural(len(r.not_applicable), 'item')} of the LAP checklist "
                            f"{'does' if len(r.not_applicable) == 1 else 'do'} not apply to this case."))
    return blocks


# --- 15. Proposed conditions ---


def _verification_conditions(d: LapDraft) -> list[list[CamText]]:
    v = d.verifications
    if v is None:
        return []
    statuses = _labels(v.statuses)
    return [[_t("Before disbursal"), _t(f"{task_name(v, t)}{' (' + t.scope_label + ')' if t.scope_label else ''}: "
                                        "a positive outcome"),
             _t(f"Verification, {statuses.get(t.status, t.status).lower()}")]
            for t in v.tasks if t.needed and not t.outcome]


def conditions(d: LapDraft) -> list[CamBlock]:
    stages = _stage_labels(d)
    when = {"pre_disbursal": "Before disbursal", "post_disbursal": "After disbursal (PDD)"}
    rows = [[_t(when[i.stage]), _t(f"Obtain {i.name}" + (f" ({i.section})" if i.section else "")),
             _t(f"Checklist, {stages.get(i.stage, i.stage).lower()}")]
            for i in d.readiness.items if i.stage in when and i.status in OPEN]
    rows += _verification_conditions(d)
    for p in d.properties:
        opinion = d.part("title_opinion", p.key)
        if opinion is not None and "condition" in (opinion.actual_text or "").lower():
            rows.append([_t("Before disbursal"), _t(f"Meet the conditions of the title opinion for "
                                                    f"{d.property_label(p)}"), _t("Title opinion", actual(opinion).citations)])
    if not rows:
        return [_note("No condition arises from the data on file.")]
    return [_table(["When", "Condition", "Arises from"], rows),
            _note(f"Proposed from the data on file. The analyst accepts, changes or removes each under the terms "
                  f"and conditions of section {len(d.layout.sections) + 2}.")]


# --- The risks and mitigants (the memo's closing register) ---


def summary(d: LapDraft) -> list[CamSummaryItem]:
    items: list[CamSummaryItem] = []
    found = _found(d)
    for i in sorted(found, key=lambda i: (0 if i.finding.blocking and not i.adjudicated
                                          else 1 if i.finding.severity == "serious" else 2, found.index(i))):
        f = i.finding
        items.append(CamSummaryItem(kind="finding", text="", severity=f.severity, ref=f.ref or f.rule_id,
                                    rule=f.rule_id, title=finding_title(f), status=status(i),
                                    blocking=f.blocking and not i.adjudicated, citations=finding_evidence(f)))
    for i in _incomplete(d):
        f = i.finding
        items.append(CamSummaryItem(kind="incomplete", text="", severity=f.severity, ref=f.rule_id, rule=f.rule_id,
                                    title=plain(f.title), request=f.request))
    for n in d.deviations():
        items.append(CamSummaryItem(kind="deviation", ref=n.id, rule=n.id, title=n.label,
                                    text=f"{n.category_label}: {_norm_statement(n)}.", citations=norm_evidence(n)))
    for n in d.assessment.norms:
        if n.outcome == "cannot_evaluate":
            items.append(CamSummaryItem(kind="unassessed", ref=n.id, rule=n.id, title=n.label,
                                        text=_unassessed_sentence(n), citations=norm_evidence(n)))
    findings = {i.finding.id: i.finding for i in d.board.items}
    for q in d.queries:
        raised = findings.get(q.source_ref.split(":", 1)[-1]) if q.source_kind == "finding" else None
        items.append(CamSummaryItem(kind="query", ref=q.id, group=q.group, text=q.text,
                                    citations=finding_evidence(raised) if raised else list(q.evidence)))
    return items

