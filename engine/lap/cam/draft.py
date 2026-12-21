"""What the loan against property memo is drafted from (docs/lap-functional-requirements.md L-29), each read once.

One norm environment serves the whole memo: the norms are judged on it (engine/lap/norms.py `assess_env`), and the
income, the obligations, the values used and the eligibility read the same readings, so a figure in one section is
the figure in another and on the screens. The memo reads no clock: the same case gives the same memo.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from ... import approval, completeness, reads, xv
from ...cam import NONE, _unique
from ...configstore import reader
from ...configstore.schema import LapCamLayout
from ...util import display_date, parse_date
from ...contracts import (ApprovingAuthority, CamText, CaseDetail, CrossVerificationView, Evidence,
                          LapVerifications, NormInput, NormPart, NormResult, PolicyAssessment, QueryItem, Readiness)
from ...contracts.lap_income import LapIncomeAssessment
from ...contracts import LapApplicant, LapProperty
from .. import labels, norm_income, norm_inputs as ni, norms as lap_norms, verifications as lap_verifications
from ..config import LapConfig, load_lap_config
from ..norm_inputs import Env
from ..policy import load_policy

RESULT = {"pass": "Met", "deviation": "Deviation", "cannot_evaluate": "Not assessed", "not_applicable": "Not applicable"}
NOT_ON_FILE = "Not on file"
AWAITS_REVIEW = "Awaits review"


@dataclass
class LapDraft:
    conn: sqlite3.Connection
    root: Path
    case: CaseDetail
    layout: LapCamLayout
    lap: LapConfig
    env: Env
    assessment: PolicyAssessment
    income: LapIncomeAssessment | None
    board: CrossVerificationView
    readiness: Readiness
    queries: list[QueryItem]
    verifications: LapVerifications | None
    authority: ApprovingAuthority | None
    by_input: dict[str, str]
    """Each norm's id by the input it tests (bureau_score -> LN-03): the memo finds a norm by what it measures."""
    numbers: dict[str, int] = field(default_factory=dict)
    """Each part's kind by the number of the section it sits in."""

    # --- The case ---

    @property
    def applicants(self) -> list[LapApplicant]:
        return self.env.v.applicants

    @property
    def properties(self) -> list[LapProperty]:
        return self.env.v.properties

    def loan(self, key: str) -> str:
        return labels.text(self.env.v.loan.get(key))

    def option(self, key: str, option_id: str | None) -> str:
        return (self.lap.label(key, option_id) or option_id or "") if option_id else ""

    def property_label(self, p: LapProperty) -> str:
        return labels.property_label(self.lap, p.seq, p.values)

    def who(self, a: LapApplicant) -> str:
        """An applicant with their role and profile: "Meera Joshi (Applicant, salaried)"."""
        profile = labels.profile_label(self.lap, a.profile)
        role = labels.role_label(self.lap, a.role)
        return f"{a.name} ({role}{', ' + labels.in_sentence(profile) if profile else ''})"

    def see(self, kind: str) -> str:
        """Where the memo's section drafted from this kind is: " (see section 10)"; nothing when it has none."""
        return f" (see section {self.numbers[kind]})" if kind in self.numbers else ""

    # --- The norms ---

    def norm(self, test_input: str) -> NormResult | None:
        norm_id = self.by_input.get(test_input)
        return next((n for n in self.assessment.norms if n.id == norm_id), None)

    def part(self, test_input: str, key: str) -> NormPart | None:
        n = self.norm(test_input)
        return next((p for p in n.parts if p.key == key), None) if n else None

    def deviations(self) -> list[NormResult]:
        return [n for n in self.assessment.norms if n.outcome == "deviation"]


# --- Reading a norm's figure into the memo ---


def evidence_of(inputs: list[NormInput]) -> list[Evidence]:
    return _unique(e for i in inputs for e in i.evidence)


def actual(found: NormResult | NormPart | None) -> CamText:
    """A norm's (or a part's) actual as the memo states it, with the pages it was read from; what is missing when it
    has none."""
    if found is None:
        return CamText(text=NONE)
    cited = evidence_of(found.inputs)
    if found.outcome == "not_applicable":
        return CamText(text="Not applicable")
    if found.actual_text:
        return CamText(text=found.actual_text, citations=cited)
    if found.reason == "awaiting_review":
        return CamText(text=AWAITS_REVIEW, citations=cited)
    return CamText(text=NOT_ON_FILE, citations=cited)


def read_of(docs: list, *names: str) -> CamText | None:
    """The first of these fields a document gives, with the page it was read from: "Kestrel Systems Pvt Ltd"."""
    for d in docs:
        for name in names:
            stored = d.get(name)
            words = labels.text(stored.value) if stored is not None else ""
            when = parse_date(words) if words and ("date" in name or name.startswith("period_")) else None
            words = display_date(when) if when else words
            if words:
                return CamText(text=words, citations=d.evidence(stored))
    return None


def missing_words(items: list[str]) -> str:
    """What is not on file, as a list inside a sentence: "the combined eligible monthly income; Property 1's
    value"."""
    def one(item: str) -> str:
        head, sep, tail = item.partition(": ")
        return f"{head}: {labels.in_sentence(tail)}" if sep else labels.in_sentence(item)
    return "; ".join(one(i) for i in dict.fromkeys(items) if i)


def judged(found: NormResult | NormPart | None, required: bool = True) -> CamText:
    """The result, with the requirement where the line does not state it beside: "Met (at least 21 years)"."""
    if found is None:
        return CamText(text=NONE)
    word = RESULT.get(found.outcome, found.outcome)
    shown = required and found.required and found.outcome != "not_applicable"
    return CamText(text=f"{word} ({found.required})" if shown else word)


# --- Loading ---


def _by_input(root: Path) -> dict[str, str]:
    config = reader.load_policy(root).lap
    return {t.input: n.id for n in (config.norms if config else []) for t in n.tests}


def _verifications(conn: sqlite3.Connection, case_id: str) -> LapVerifications | None:
    try:
        return lap_verifications.list_tasks(conn, case_id)
    except (LookupError, ValueError):
        return None


def load(conn: sqlite3.Connection, root: Path, case: CaseDetail) -> LapDraft:
    """Everything the memo states, read once. Raises NoPublishedConfig when the published version has no loan
    against property memo layout or norms (published before them)."""
    layout = reader.load_cam(root).lap
    policy = reader.load_policy(root)
    if layout is None or policy.lap is None:
        raise reader.NoPublishedConfig(
            "The published configuration has no loan against property memo; publish config/cam.yaml and "
            "config/policy.yaml.")
    env = ni.build_env(conn, root, case, policy.lap, load_policy(root))
    version = reader.published_version(root)["version"]
    assessment = lap_norms.assess_env(env, policy, version, reader.load_statements(root).display_unit)
    readiness, _ = completeness.evaluate(conn, root, case)
    try:
        authority = approval.from_assessment(reader.load_approval_matrix(root), policy, case, assessment)
    except (LookupError, ValueError):
        authority = None
    draft = LapDraft(
        conn=conn, root=root, case=case, layout=layout, lap=load_lap_config(), env=env, assessment=assessment,
        income=norm_income.income_assessment(env), board=xv.view(conn, root, case), readiness=readiness,
        queries=[q for q in reads.query_items(conn, case.id) if not q.resolved],
        verifications=_verifications(conn, case.id), authority=authority, by_input=_by_input(root))
    for number, s in enumerate(layout.sections, start=1):
        for p in s.drafted_from():
            draft.numbers.setdefault(p.kind, number)
    return draft
