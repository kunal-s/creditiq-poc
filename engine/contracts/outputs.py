"""Outputs: the spread, the draft CAM and the PD note (FRD F-22 to F-24)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .common import Evidence


CellState = Literal["printed", "nil", "not_printed", "edited", "derived", "ratio", "missing"]
"""How a figure came about: printed on the statement; nil (the statement prints a dash); not printed (the
statement has no such row and the configuration reads that as nil); edited by a person; summed from other
lines; a ratio of lines; or missing."""


class CellSource(BaseModel):
    """Where a figure the statement prints was read, and in what unit."""

    document_id: str
    document: str
    page: int | None = None
    row_label: str | None = None
    """The row as the statement prints it."""
    printed: str | None = None
    """The amount as printed ("3,586", "-")."""
    printed_value: float | None = None
    """The amount in the statement's own unit."""
    unit_label: str | None = None
    """"INR thousands" when the statement prints its amounts in thousands; absent for rupees."""
    scale: float = 1.0
    """What the printed amount is multiplied by to give rupees."""
    column: str
    file_name: str | None = None
    """The file the statement was read from."""
    line: str | None = None
    """The printed line the figure was read from ("Inventories 12,631.51 10,593.90")."""
    bbox: tuple[float, float, float, float] | None = None
    """Where on the page, as normalised page coordinates, to open the page at."""
    field_id: str | None = None
    """The extracted value behind the figure, as the Extractions tab lists it: where the figure is changed."""
    changed: bool = False
    """The figure in force is a person's approved change to what the statement printed (on the Extractions tab)."""
    document_value: float | None = None
    """For a changed figure, what the statement printed, in its own unit."""


class CellEdit(BaseModel):
    """A person's figure standing in place of the statement's (the printed one stays beside it)."""

    id: str
    original: float | None = None
    """The statement's own figure, in its own unit; absent when it was unread or not printed."""
    value: float
    """The figure entered, in the statement's own unit."""
    reason: str
    edited_by: str
    edited_at: str


class EditTarget(BaseModel):
    """What an edit of this figure names."""

    document_id: str
    line: str
    column: str


class CellInput(BaseModel):
    """One figure a derived figure or ratio rests on, with the figures it rests on in turn."""

    key: str
    label: str
    value: float | None = None
    sign: int = 1
    unit: Literal["inr", "x", "%", "days"] = "inr"
    state: CellState = "printed"
    parts: list["CellInput"] = Field(default_factory=list)
    source: CellSource | None = None
    edit: CellEdit | None = None
    target: EditTarget | None = None
    """Not given: a statement figure is changed on the Extractions tab, where a second person checks the change."""


class CellWorking(BaseModel):
    """How one spread figure was arrived at (F-22.3): where it was read, or what it was worked out from."""

    state: CellState
    formula: str | None = None
    """For a derived figure or ratio, the working in words."""
    substituted: str | None = None
    """The same working with the figures in it."""
    inputs: list[CellInput] = Field(default_factory=list)
    source: CellSource | None = None
    edit: CellEdit | None = None
    target: EditTarget | None = None
    """Not given: a statement figure is changed on the Extractions tab (see CellSource.field_id), where a second
    person checks the change; derived figures and ratios follow from their lines."""


class StatementEditRequest(BaseModel):
    """Set a statement line to a person's figure, entered in the unit the statement prints."""

    document_id: str
    line: str
    column: str = "current_period"
    value: float
    reason: str


class StatementRevertRequest(BaseModel):
    reason: str


class SpreadCell(BaseModel):
    value: float | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    relies_on_manual: bool = False
    working: CellWorking | None = None


class SpreadColumn(BaseModel):
    """One year of one kind of statement."""

    key: str
    fy: str
    period_end: str
    basis: Literal["audited", "provisional", "projected"]


class SpreadRow(BaseModel):
    key: str
    label: str
    section: Literal["profit_and_loss", "balance_sheet", "ratios"]
    kind: Literal["line", "derived", "ratio"]
    unit: Literal["inr", "x", "%", "days"]
    formula: str | None = None
    """For derived lines and ratios: the working, in words (F-22.3)."""
    cells: list[SpreadCell]
    """One per column, in column order."""


class Working(BaseModel):
    """One step of the working-capital assessment (F-22.2)."""

    label: str
    value: float | None
    unit: Literal["inr", "%"] = "inr"
    basis: str | None = None
    """How the step is computed, in words."""
    evidence: list[Evidence] = Field(default_factory=list)


class WorkingCapitalAssessment(BaseModel):
    method: Literal["turnover", "mpbf", "not_applicable"]
    reason: str
    """Why this method (the configured limit) or why none applies."""
    column: str | None = None
    """The spread column the figures come from."""
    steps: list[Working] = Field(default_factory=list)
    eligible: float | None = None
    requested: float
    missing: list[str] = Field(default_factory=list)


class SpreadCheck(BaseModel):
    """A statement checked against itself or against the next year's report (F-22.3): the balance sheet's two
    totals, or a figure as one year's statements give it and as the following year's give it as its comparative."""

    id: str
    kind: Literal["balance", "comparative"]
    fy: str
    """The year the check is about (for a comparative, the earlier year)."""
    label: str
    outcome: Literal["agrees", "differs"]
    left_label: str
    left: float
    right_label: str
    right: float
    difference: float
    tolerance: float
    """The most the two may differ by and still agree: the rounding of the unit the statements print in."""
    detail: str
    evidence: list[Evidence] = Field(default_factory=list)
    lines: list[str] = Field(default_factory=list)
    """The statement lines it compares, for the screen to mark."""


class Spread(BaseModel):
    case_id: str
    interim: bool = True
    """Laid out before RBL's template arrived (decision C.4-8)."""
    columns: list[SpreadColumn]
    rows: list[SpreadRow]
    working_capital: WorkingCapitalAssessment
    checks: list[SpreadCheck] = Field(default_factory=list)


Severity = Literal["serious", "moderate", "mild"]
PdArea = Literal["identity", "income", "property", "turnover", "accounts", "obligations", "policy"]


class OutputSource(BaseModel):
    """A document the memo or the note cites, numbered in the order it is first cited, so the screen
    and the downloads refer to it the same way (F-23.2, F-24.2)."""

    number: int
    document_id: str
    label: str
    """The document as the case lists it, e.g. "Audited financial statements · FY 2025-26"."""
    file_name: str | None = None
    """The file it was read from."""
    pages: list[int]
    """The pages cited, ascending."""


class PdRef(BaseModel):
    """Another finding a merged question also rests on (F-24.2)."""

    ref: str
    xv_ref: str | None = None
    rule: str
    title: str
    status: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)


class PdQuestion(BaseModel):
    """One question for the personal discussion (F-24)."""

    id: str
    number: int
    """Its number in the note, 1 first, in the order the note asks them."""
    question: str
    """What to ask the promoter, in plain words."""
    context: str
    """Why: the finding, deviation or gap it comes from, in words."""
    text: str
    """The context and the question together, as one paragraph."""
    severity: Severity
    source: Literal["finding", "deviation", "gap", "observation"]
    """observation: a material fact the memo states that needs the promoter's answer (a fall in revenue,
    borrowings no facility on file explains, a loan disbursal no facility matches)."""
    ref: str
    """The finding id, norm id or observation key it comes from (F-24.2)."""
    xv_ref: str | None = None
    """For a finding: its board reference (XV-…)."""
    rule: str
    """The rule or norm id, e.g. OB-02, FR-05."""
    title: str
    """The finding's title (what is wrong) or the norm's label."""
    area: PdArea
    """The topic it is asked under."""
    status: str | None = None
    """For a finding: Accepted as valid, Escalated or Open."""
    evidence: list[Evidence] = Field(default_factory=list)
    target: Literal["cross_verification", "policy", "cam"] = "policy"
    """The tab or view the question links to (cam: the memo section that states the observation)."""
    also: list[PdRef] = Field(default_factory=list)
    """Other findings the same question covers, when one question is asked for several."""


class PdTopic(BaseModel):
    """The questions asked under one topic, in order."""

    area: PdArea
    title: str
    question_ids: list[str]


class PdPerson(BaseModel):
    """Someone to meet: a promoter or director the documents name."""

    name: str
    role: str | None = None
    din: str | None = None
    """Their DIN; where documents differ, each value with the document it comes from."""
    sources: list[str] = Field(default_factory=list)
    """The documents that name them."""
    evidence: list[Evidence] = Field(default_factory=list)
    """The pages that name them and give their DIN."""


class PdNote(BaseModel):
    """The PD question note (F-24): ranked questions, each tied to its finding and evidence."""

    case_id: str
    title: str
    borrower: str
    as_of: str
    """The date the case's data is read as of."""
    config_version: str
    config_label: str = ""
    """The configuration version as people know it, e.g. "Version 15 (published 13 Oct 2026)"."""
    header: list[CamFact] = Field(default_factory=list)
    """The note's header facts: borrower, case, constitution, proposal, data as of, configuration."""
    people: list[PdPerson] = Field(default_factory=list)
    questions: list[PdQuestion]
    """Every question, in the order the note asks them."""
    topics: list[PdTopic] = Field(default_factory=list)
    documents_to_collect: list[CamText] = Field(default_factory=list)
    """Documents still to be obtained (the open query list), to collect at the discussion."""
    record_fields: list[str] = Field(default_factory=list)
    """Blank lines for the record of the discussion: its date, place, who attended."""
    sign_off: list[CamSignOff] = Field(default_factory=list)
    """Left blank for whoever holds the discussion."""
    labels: dict[str, str] = Field(default_factory=dict)
    """The wording printed inside the downloads (headings and field labels), from configuration."""
    sources: list[OutputSource] = Field(default_factory=list)


class CamText(BaseModel):
    """A statement in the memo with the pages it rests on (F-23.2)."""

    text: str
    citations: list[Evidence] = Field(default_factory=list)


class CamFact(BaseModel):
    """One labelled value in a block of key facts."""

    label: str
    value: CamText


class CamTable(BaseModel):
    title: str | None = None
    columns: list[str]
    rows: list[list[CamText]]
    numeric: list[int] = Field(default_factory=list)
    """The columns of figures (aligned right), by position."""
    note: str | None = None
    """A line under the table: a basis, a source, what is not yet on file."""


class CamBlock(BaseModel):
    """One block of a section, in reading order."""

    kind: Literal["paragraph", "facts", "table", "subheading", "note"]
    paragraph: CamText | None = None
    facts: list[CamFact] = Field(default_factory=list)
    table: CamTable | None = None
    text: str | None = None
    """A subheading's or a note's words."""


class CamPart(BaseModel):
    """A part of a section, under its subheading: the kind of content it is drafted from."""

    id: str
    kind: str
    title: str
    blocks: list[CamBlock] = Field(default_factory=list)


class CamOverride(BaseModel):
    """A figure a person overrode in a section, with the value drafted and the reason (F-23)."""

    id: str
    figure: str
    original: str
    value: str
    reason: str
    by: str
    by_name: str | None = None
    at: str


class CamRequest(BaseModel):
    """More data a person asked for from a section; it sits on the query list."""

    id: str
    text: str
    by: str
    by_name: str | None = None
    at: str


class CamReview(BaseModel):
    """Where a section's words stand: as the engine drafted them, in a person's words, or redrafted
    by the copilot and kept by a person; with the figures overridden and the data asked for."""

    state: Literal["machine", "edited", "regenerated"] = "machine"
    by: str | None = None
    by_name: str | None = None
    at: str | None = None
    model: str | None = None
    """For a redraft: the model that wrote it."""
    paragraphs: list[str] = Field(default_factory=list)
    """The section's words when not the engine's own: each paragraph keeps the citations of the
    drafted paragraph in its place."""
    overrides: list[CamOverride] = Field(default_factory=list)
    requests: list[CamRequest] = Field(default_factory=list)


class CamSection(BaseModel):
    id: str
    number: int
    """Its number in the memo, 1 first."""
    title: str
    purpose: str | None = None
    blocks: list[CamBlock] = Field(default_factory=list)
    """The section's blocks as the memo shows them: the parts in order, each under its subheading
    where there are several, a person's or the copilot's words in place of the drafted paragraphs."""
    parts: list[CamPart] = Field(default_factory=list)
    empty: str | None = None
    """What is shown when the section has nothing on file yet."""
    review: CamReview = Field(default_factory=CamReview)
    blank: bool = False
    """Drafted from no part: left for the analyst to write (a section of a template)."""
    drafted_at: str | None = None
    """When the engine drafted it: the case data's last change."""


class CamSummaryItem(BaseModel):
    kind: Literal["finding", "incomplete", "deviation", "unassessed", "query"]
    """incomplete: a check that could not be completed, with what would complete it."""
    text: str
    severity: Severity | None = None
    ref: str
    """The finding's board reference (XV-…), the norm id or the query id."""
    rule: str | None = None
    """The rule or norm id."""
    title: str | None = None
    """The finding's title or the norm's label."""
    status: str | None = None
    """For a finding: Accepted as valid, Escalated or Open."""
    blocking: bool = False
    """A finding that blocks submission until it is accepted or dismissed."""
    group: Literal["documents_needed", "documents_to_redo", "clarifications"] | None = None
    """For a query: the query-list group it sits in."""
    request: str | None = None
    """For a check that could not be completed: what would complete it."""
    citations: list[Evidence] = Field(default_factory=list)


class CamSignOff(BaseModel):
    """A line of the sign-off block, left for the people who sign."""

    role: str


class Cam(BaseModel):
    """The draft Credit Approval Memo (F-23)."""

    case_id: str
    title: str
    borrower: str
    as_of: str
    """The date the case's data is read as of: the memo says what was on file then."""
    product: Literal["bbg", "lap"] = "bbg"
    """The product whose memo this is: a loan against property memo has its own layout (L-29) and no templates."""
    header: list[CamFact] = Field(default_factory=list)
    """The memo's header lines where its product names them (L-29.4: product, case type, application, applicants,
    status); none for business banking, whose header is the borrower and the case."""
    config_version: str
    config_label: str = ""
    """The configuration version as people know it, e.g. "Version 15 (published 13 Oct 2026)"."""
    run_id: str | None = None
    """The cross-check run the memo reports (XR-…)."""
    interim_template: bool
    """Sections from the assumed layout until RBL's template arrives (F-23.1)."""
    template_note: str | None = None
    """Said on the memo while the layout is assumed."""
    sections: list[CamSection]
    summary_number: int
    summary_title: str
    summary_purpose: str | None = None
    summary: list[CamSummaryItem]
    """Findings, deviations and open queries (F-23.3)."""
    summary_review: CamReview = Field(default_factory=CamReview)
    """A person's or the copilot's words on the risks, shown above the findings."""
    rating_note: str | None = None
    """Where a rating would be, while no rating model is configured."""
    recommendation_number: int
    recommendation_title: str
    recommendation_purpose: str | None = None
    recommendation: str = ""
    """Left empty for credit to complete (F-23.4); a person's words once written."""
    recommendation_review: CamReview = Field(default_factory=CamReview)
    copilot: bool = False
    """Whether a section can be redrafted by the copilot: configured, and its key present."""
    template_id: str = "default"
    template_name: str = ""
    """The template the memo follows (FRD decision C.4-12)."""
    recommendation_prompts: list[str] = Field(default_factory=list)
    """The headings credit completes under the recommendation, each left blank."""
    sign_off: list[CamSignOff] = Field(default_factory=list)
    labels: dict[str, str] = Field(default_factory=dict)
    """The wording printed inside the downloads (headings and field labels), from configuration."""
    sources: list[OutputSource] = Field(default_factory=list)


class CamWordsRequest(BaseModel):
    """A section's paragraphs in a person's words, or a copilot redraft a person keeps."""

    paragraphs: list[str]
    source: Literal["person", "copilot"] = "person"
    model: str | None = None


class CamRegenerateRequest(BaseModel):
    instruction: str = ""


class CamRegenerateResult(BaseModel):
    """A copilot redraft, not yet kept: a person reads it, then keeps or discards it."""

    paragraphs: list[str]
    model: str
    recorded: bool
    """The answer was the one recorded for this same request (replayed, not asked again)."""


class CamOverrideRequest(BaseModel):
    figure: str
    original: str
    value: str
    reason: str


class CamDataRequest(BaseModel):
    text: str


class CamTemplateSection(BaseModel):
    id: str = ""
    title: str
    purpose: str | None = None
    parts: list[str] = Field(default_factory=list)
    """The kinds of part it is drafted from, in order; none leaves it for the analyst to write."""


class CamTemplate(BaseModel):
    """A layout a draft CAM can follow: the configured default, or one an analyst made."""

    id: str
    name: str
    description: str | None = None
    default: bool = False
    created_by: str | None = None
    created_by_name: str | None = None
    created_at: str | None = None
    sections: list[CamTemplateSection]


class CamPartOption(BaseModel):
    kind: str
    id: str
    title: str


class CamTemplates(BaseModel):
    templates: list[CamTemplate]
    parts: list[CamPartOption]
    """Every part a template may draw on, each at most once."""
    closing: list[str]
    """The sections every memo closes with (the risk assessment, the recommendation)."""


class CamTemplateCreate(BaseModel):
    name: str
    description: str = ""
    sections: list[CamTemplateSection]


class CamTemplateChoice(BaseModel):
    template_id: str
