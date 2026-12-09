"""The loan against property Credit Appraisal Memo (docs/lap-functional-requirements.md L-29).

A LAP case's memo follows its own layout (config/cam.yaml `lap`), the interim layout of L-29 until RBL's LAP CAM
format arrives: the proposal at a glance, the applicants, their business or employment, bureau, banking, income,
obligations and FOIR, property and legal, valuation and LTV, eligibility, cross-verification, policy, verification,
documentation and the proposed conditions; then the risks and mitigants and the recommendation left to credit with
its sign-off (L-29 sections 1 to 17; the risks close the memo as business banking's risk assessment does).

It is the same memo object as business banking's (engine/cam.py), so the screen, the review (a person's words, a
figure overridden, data asked for), the copilot and the Word, PDF and Excel downloads all serve it unchanged. Every
statement is composed from the facts, not written by a model, and cites the pages it rests on (L-29.2).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Callable

from ... import cam_copilot, cam_review, output_sources
from ...cam import _join, _subheading, _t, config_label
from ...configstore import reader
from ...contracts import Cam, CamBlock, CamFact, CamPart, CamSection, CamSignOff, CaseDetail
from . import checks, money, people, security
from .draft import LapDraft, load

DRAFTERS: dict[str, Callable[[LapDraft], list[CamBlock]]] = {
    "lap_glance": people.glance, "lap_applicants": people.applicants, "lap_business": people.business,
    "lap_bureau": people.bureau, "lap_banking": money.banking, "lap_income": money.income,
    "lap_obligations": money.obligations, "lap_property": security.property_, "lap_valuation": security.valuation,
    "lap_eligibility": money.eligibility, "lap_cross_verification": checks.cross_verification,
    "lap_policy": checks.policy, "lap_verification": checks.verification, "lap_documentation": checks.documentation,
    "lap_conditions": checks.conditions,
}
TEMPLATE_ID = "lap"
DRAFT_STATUS = "Draft"


def _header(d: LapDraft) -> list[CamFact]:
    """The memo's header lines (L-29.4); the case ID, the data date and the configuration follow them."""
    words = d.layout.labels
    application = d.loan("application_id") or d.case.application_id or ""
    rows = [(words.get("product", "Product"), d.layout.product_label),
            (words.get("case_type", "Case type"), d.option("case_types", d.loan("case_type"))),
            (words.get("application_id", "Application ID"), application),
            (words.get("applicants", "Applicants"), "; ".join(d.who(a) for a in d.applicants)),
            (words.get("case_id", "Case ID"), d.case.id),
            (words.get("status", "Status"), DRAFT_STATUS)]
    return [CamFact(label=label, value=_t(value)) for label, value in rows if value]


def _sections(d: LapDraft) -> list[CamSection]:
    sections = []
    for number, s in enumerate(d.layout.sections, start=1):
        defs = s.drafted_from()
        parts = [CamPart(id=p.id, kind=p.kind, title=p.title, blocks=DRAFTERS[p.kind](d)) for p in defs]
        blocks = (parts[0].blocks if len(parts) == 1 else
                  [b for p in parts if p.blocks for b in [_subheading(p.title), *p.blocks]])
        empty = None if blocks else ("For the analyst to write." if not defs else "Nothing on file yet.")
        sections.append(CamSection(id=s.id, number=number, title=s.title, purpose=s.purpose, blocks=blocks,
                                   parts=parts, empty=empty, blank=not defs))
    return sections


def build(conn: sqlite3.Connection, root: Path, case: CaseDetail) -> Cam:
    d = load(conn, root, case)
    layout, sections = d.layout, _sections(d)
    cam = Cam(
        case_id=case.id, title=layout.title, borrower=_join([a.name for a in d.applicants]) or case.borrower,
        as_of=case.as_of, product="lap", header=_header(d),
        config_version=reader.published_version(root)["version"], config_label=config_label(root),
        run_id=d.board.run.id if d.board.run else None, interim_template=layout.interim_template,
        template_note=layout.template_note, sections=sections, summary_number=len(sections) + 1,
        summary_title=layout.summary_title, summary_purpose=layout.summary_purpose, summary=checks.summary(d),
        recommendation_number=len(sections) + 2, recommendation_title=layout.recommendation_title,
        recommendation_purpose=layout.recommendation_purpose, recommendation_prompts=layout.recommendation_prompts,
        sign_off=[CamSignOff(role=r) for r in layout.sign_off], labels=dict(layout.labels),
        template_id=TEMPLATE_ID, template_name=layout.title,
    )
    # A person's words, the copilot's redrafts, the figures overridden and the data asked for.
    cam_review.apply(conn, cam)
    cam.copilot = cam_copilot.available(reader.load_cam(root).copilot)
    cam.sources = output_sources.sources(conn, root, case.id, output_sources.cam_citations(cam))
    return cam
