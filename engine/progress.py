"""The case's stage progress (FRD §5 to §7).

Each of the six processing stages gets its own status and counts; the
case's stage is the first stage not yet done (§7). Everything is derived
from the document register, the review items and the checklist, so a late
document moves the stage back without special handling.

Cross-verification, policy and outputs report `not_started` until F-18 to
F-24 exist.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import completeness
from .config import feature_enabled, product_tabs
from .configstore import reader
from .contracts import AssessmentGate, CaseDetail, CaseProgress, Readiness, Stage, StageKey, StageProgress
from .contracts.case import RequiredFieldGap
from .lap import PRODUCT as LAP_PRODUCT
from .store import MESSAGE_FILE_NAME

_IN_FLIGHT = {"received", "graded", "split"}
_CLASSIFIED = {"classified", "extracted", "accepted", "in_review"}
_OUT_OF_SCOPE = {"superseded", "duplicate"}

_STAGE_OF: dict[StageKey, Stage] = {
    "documents": "Documents",
    "extraction": "Extraction",
    "completeness": "Completeness",
    "cross_verification": "CrossVerification",
    "policy": "Policy",
    "outputs": "Outputs",
}


# A stage's tab, where its key is not the tab's (src/components/shell/nav.ts).
_TAB_OF_STAGE: dict[StageKey, str] = {"cross_verification": "crossVerification"}


def _shown_stages(case: CaseDetail, stages: list[StageProgress]) -> list[StageProgress]:
    """The stages the case's product has a tab for: a product with a tab list (config/app.yaml `products`)
    neither counts nor points at the stages of the tabs it hides. Business banking has none: all six."""
    tabs = product_tabs(case.product)
    if tabs is None:
        return stages
    return [s for s in stages if _TAB_OF_STAGE.get(s.key, s.key) in tabs]


def _open_items(conn: sqlite3.Connection, case_id: str, kinds: tuple[str, ...]) -> int:
    marks = ",".join("?" * len(kinds))
    return conn.execute(
        f"SELECT COUNT(*) FROM review_items WHERE case_id = ? AND status = 'open' AND kind IN ({marks})",
        (case_id, *kinds),
    ).fetchone()[0]


def open_exceptions(conn: sqlite3.Connection, case_id: str) -> int:
    """Files that could not be read and have not been superseded (F-05.7)."""
    return conn.execute(
        "SELECT COUNT(*) FROM files WHERE case_id = ? AND status = 'exception'", (case_id,)
    ).fetchone()[0]


def _gate(conn: sqlite3.Connection, root: Path, case: CaseDetail, readiness: Readiness) -> AssessmentGate:
    """The F-13 gate. `can_open` says the case may be created now; `open` says it has been.
    The blockers are keys, not sentences: the screens word them from the terminology."""
    from datetime import date

    from . import pending

    exceptions = open_exceptions(conn, case.id)
    # The required fields: business banking's (config/ingestion/fields.yaml, F-13.6), or a loan against
    # property case's own, per applicant and per property (config/lap_required_fields.yaml, L-11, L-12).
    if case.product == LAP_PRODUCT:
        from .lap import required_fields as lap_required

        gaps = lap_required.gaps(conn, root, case)
    else:
        gaps = (pending.required_gaps(conn, root, case.id, date.fromisoformat(case.as_of[:10]))
                if case.as_of else [])
    blockers: list[str] = []
    if not readiness.gate_met:
        blockers.append("review_gate")
    if readiness.blocking_open:
        blockers.append("blocking_items")
    if exceptions:
        blockers.append("open_exceptions")
    if gaps:
        blockers.append("required_fields")
    anyway = conn.execute(
        "SELECT detail FROM decision_log WHERE case_id = ? AND action = 'case.created_anyway' ORDER BY seq DESC LIMIT 1",
        (case.id,)).fetchone()
    return AssessmentGate(
        open=bool(case.assessment_opened_at),
        can_open=not blockers,
        opened_at=case.assessment_opened_at,
        opened_by=case.assessment_opened_by,
        blockers=blockers,
        score_pct=readiness.score_pct,
        gate_pct=readiness.gate_pct,
        blocking_open=readiness.blocking_open,
        open_exceptions=exceptions,
        required_fields=[RequiredFieldGap(field=g.field, label=g.label, stops=list(g.stops)) for g in gaps],
        opened_anyway=json.loads(anyway["detail"]).get("reason") if anyway else None,
    )


def compute(conn: sqlite3.Connection, root: Path, case: CaseDetail, *, running_job: str | None = None) -> CaseProgress:
    case_id = case.id
    # A file that could not be read (exception) was still submitted: it holds
    # the stage with its quality item rather than looking like no upload.
    submitted = conn.execute(
        "SELECT COUNT(*) FROM files WHERE case_id = ? AND status IN ('registered', 'exception')"
        " AND original_name <> ?",
        (case_id, MESSAGE_FILE_NAME),
    ).fetchone()[0]
    pending_files = conn.execute(
        "SELECT COUNT(*) FROM files WHERE case_id = ? AND status = 'registered' AND processed_at IS NULL"
        " AND original_name <> ?",
        (case_id, MESSAGE_FILE_NAME),
    ).fetchone()[0]
    pending_jobs = conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE case_id = ? AND status IN ('queued', 'running') AND id <> ?",
        (case_id, running_job or ""),
    ).fetchone()[0]
    statuses = [
        r["status"]
        for r in conn.execute("SELECT status FROM documents WHERE case_id = ?", (case_id,))
        if r["status"] not in _OUT_OF_SCOPE
    ]

    # 1. Quality and classification (F-07 to F-11).
    busy = bool(pending_files or pending_jobs or any(s in _IN_FLIGHT for s in statuses))
    docs = StageProgress(
        key="documents",
        status="not_started",
        done=sum(1 for s in statuses if s in _CLASSIFIED),
        total=len(statuses),
        # One unit per open decision: an unclassified document (type), an
        # unreadable or poor page or file (quality), a split or a party flag.
        # A grade C document is accepted yet still waits on its quality item,
        # and a file whose own structure contradicts itself on its integrity item.
        # With the integrity checks switched off (config/app.yaml), their items wait on no one.
        attention=_open_items(conn, case_id, ("type", "quality", "split", "party")
                              + (("integrity",) if feature_enabled("integrity_checks") else ())),
    )
    if submitted:
        docs.status = "in_progress" if busy else "needs_attention" if docs.attention else "done"

    # 2. Extraction (F-15 to F-17).
    classified = [s for s in statuses if s in _CLASSIFIED]
    extraction = StageProgress(
        key="extraction",
        status="not_started",
        done=sum(1 for s in classified if s == "accepted"),
        total=len(classified),
        attention=_open_items(conn, case_id, ("field", "manual_entry")),
    )
    if classified:
        if any(s in ("classified", "extracted") for s in classified):
            extraction.status = "in_progress"
        elif extraction.attention or any(s == "in_review" for s in classified):
            extraction.status = "needs_attention"
        else:
            extraction.status = "done"

    # 3. Validation and completeness (F-12 to F-14). Missing items show as
    # soon as classification has run (§5); the stage is done at the gate.
    readiness, _ = completeness.evaluate(conn, root, case)
    items = readiness.items
    complete = StageProgress(
        key="completeness",
        status="not_started",
        done=sum(1 for i in items if i.status in ("satisfied", "waived")),
        total=len(items),
        attention=sum(1 for i in items if i.status in ("missing", "insufficient")),
    )
    if docs.status != "not_started":
        if "in_progress" in (docs.status, extraction.status):
            complete.status = "in_progress"
        elif readiness.gate_met:
            complete.status = "done"
        else:
            complete.status = "needs_attention"

    # The gate between intake and assessment (F-13). Cross-verification, policy checks and the
    # outputs stay unstarted until a person creates the case, which they may do once the review
    # gate is met, nothing blocking is open and no file is still an exception. The gate is
    # written once: a late document moves the stage back, but the case stays created.
    gate = _gate(conn, root, case, readiness)

    # 4. Cross-verification (F-18, F-19): starts once a check has compared
    # two sources; done when every failed check has a person's decision.
    # Checks waiting for a document count towards the total, not the start.
    outcomes = [r["outcome"] for r in conn.execute("SELECT outcome FROM findings WHERE case_id = ?", (case_id,))]
    applicable = [o for o in outcomes if o != "not_applicable"] if {"pass", "fail"} & set(outcomes) else []
    open_findings = _open_items(conn, case_id, ("finding",))
    cross = StageProgress(
        key="cross_verification",
        status="not_started",
        done=sum(1 for o in applicable if o == "pass"),
        total=len(applicable),
        attention=open_findings,
    )
    if gate.open and applicable and docs.status != "not_started":
        if "in_progress" in (docs.status, extraction.status):
            cross.status = "in_progress"
        else:
            cross.status = "needs_attention" if open_findings else "done"

    # 5. Policy checks (F-20): needs attention while a norm cannot be
    # evaluated for want of an input; deviations are listed, not blocking.
    policy_stage = StageProgress(key="policy", status="not_started")
    if cross.status != "not_started":
        try:
            from . import policy as policy_module

            norms = [n for n in policy_module.assess(conn, root, case).norms if n.outcome != "not_applicable"]
        except reader.NoPublishedConfig:
            norms = []
        if norms:
            policy_stage.done = sum(1 for n in norms if n.outcome == "pass")
            policy_stage.total = len(norms)
            policy_stage.attention = sum(1 for n in norms if n.outcome == "cannot_evaluate")
            if "in_progress" in (docs.status, extraction.status):
                policy_stage.status = "in_progress"
            else:
                policy_stage.status = "needs_attention" if policy_stage.attention else "done"

    # 6. Outputs (F-22 to F-24): the CAM and PD note are always drafted; the
    # spread needs financial statements to lay out.
    outputs = StageProgress(key="outputs", status="not_started", total=3)
    if policy_stage.status != "not_started":
        try:
            from . import spread as spread_module

            columns = len(spread_module.build(conn, root, case).columns)
        except reader.NoPublishedConfig:
            columns = 0
        outputs.done = 3 if columns else 2
        outputs.attention = 0 if columns else 1
        if "in_progress" in (docs.status, extraction.status):
            outputs.status = "in_progress"
        else:
            outputs.status = "done" if columns else "needs_attention"

    stages = [
        docs,
        extraction,
        complete,
        cross,
        policy_stage,
        outputs,
    ]
    if not gate.open:
        # Nothing of the assessment has started, so it reports no counts rather than
        # the figures of a run that the screens will not let anyone open.
        for locked in (cross, policy_stage, outputs):
            locked.status = "not_started"
            locked.done = locked.total = locked.attention = 0
    stage: Stage = "Intake"
    if submitted:
        # Completed needs the comparison with RBL's record (F-25, §7), which is
        # not built: a case with every stage done stays at Outputs.
        shown = _shown_stages(case, stages)
        last = _STAGE_OF[shown[-1].key] if shown else "Outputs"
        stage = next((_STAGE_OF[s.key] for s in shown if s.status != "done"), last)
    return CaseProgress(case_id=case_id, stage=stage, stages=_shown_stages(case, stages), gate=gate)
