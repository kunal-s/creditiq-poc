"""The memo's first sections (L-29 sections 1 to 4): the proposal at a glance, the applicants, their business or
employment, and their bureau reports. Each opens with what a reader needs first, then the table it rests on."""

from __future__ import annotations

from ...cam import NONE, _count, _facts, _join, _note, _paragraph, _plural, _t, _table, _unique
from ...contracts import CamBlock, CamText, LapApplicant
from .. import labels, norm_income
from ..norm_inputs import rupees
from .draft import NOT_ON_FILE, RESULT, LapDraft, actual, evidence_of, judged, missing_words, read_of
from ..crosschecks.obligations import TAKEN_OVER
from .eligible import documented

LIMIT = {"requested": "Requested", "foir": "FOIR", "ltv": "Loan to value", "loan_to_income": "Loan to income",
         "product": "Product maximum"}
EARNING_DOCS = ("salary_slip", "salary_certificate")
REGISTRATIONS = ("gst_registration", "udyam_registration", "professional_registration")


# --- 1. Proposal at a glance ---


def _ref(d: LapDraft, kind: str) -> str:
    """Where a key fact is worked out, after it: " · see section 10"; nothing when the memo has no such section."""
    return f" · see section {d.numbers[kind]}" if kind in d.numbers else ""


def _case_type(d: LapDraft) -> str:
    kind = d.loan("case_type")
    words = d.option("case_types", kind) or NONE
    bt, top_up = d.env.v.loan.get("bt_amount_inr"), d.env.v.loan.get("topup_amount_inr")
    if isinstance(bt, int) and isinstance(top_up, int):
        words += f" (BT {rupees(bt)}, top-up {rupees(top_up)})"
    lender = d.loan("existing_lender")
    if lender:
        owed = d.env.v.loan.get("existing_outstanding_inr")
        how = "taking over" if kind in TAKEN_OVER else "existing loan with"
        words += f"; {how} {lender}" + (f", {rupees(owed)} outstanding as declared" if isinstance(owed, int) else "")
    return words


def nearest(r):
    """The lowest limit the policy sets (the request aside): what binds once the request reaches it."""
    found = [lim for lim in r.limits if lim.id != "requested" and lim.limit_inr is not None]
    return min(found, key=lambda lim: lim.limit_inr) if found else None


def allowed_words(r) -> str:
    """What the documents allow, in a phrase: "INR 1,86,75,000, bound by loan to value", or, when every limit
    allows the request, "the INR 1,60,00,000 requested; the nearest limit is loan to value at INR 1,86,75,000"."""
    if r.binding != "requested":
        return f"{rupees(r.eligible_inr)}, bound by {labels.in_sentence(LIMIT.get(r.binding, r.binding))}"
    near = nearest(r)
    tail = (f"; the nearest limit is {labels.in_sentence(LIMIT.get(near.id, near.id))} at {rupees(near.limit_inr)}"
            if near else "")
    return f"the {rupees(r.requested_inr)} requested{tail}"


def _eligible_line(d: LapDraft) -> CamText:
    e = documented(d)
    if not e.complete:
        return _t(f"Not yet worked out; still needed: {missing_words(e.missing) or 'a limit'}"
                  f"{_ref(d, 'lap_eligibility')}")
    return _t(_upper_first(allowed_words(e.result)) + _ref(d, "lap_eligibility"))


def _upper_first(text_: str) -> str:
    return text_[:1].upper() + text_[1:]


def _norm_line(d: LapDraft, test_input: str, kind: str) -> CamText:
    n = d.norm(test_input)
    if n is None:
        return _t(NONE)
    shown = actual(n)
    if n.outcome == "cannot_evaluate":
        why = missing_words(n.missing or n.reason_inputs)
        return _t(f"Not assessed{'; still needed: ' + why if why else ''}{_ref(d, kind)}", shown.citations)
    return _t(f"{shown.text} · {judged(n).text}{_ref(d, kind)}", shown.citations)


def _deviation_line(d: LapDraft) -> CamText:
    found = d.deviations()
    if not found:
        return _t(f"None{_ref(d, 'lap_policy')}")
    return _t(f"{len(found)}: {_join([n.label for n in found])}{_ref(d, 'lap_policy')}",
              [e for n in found for e in evidence_of(n.inputs)])


def _board_line(d: LapDraft) -> CamText:
    items = d.board.items
    found = [i for i in items if i.finding.outcome == "fail" and not (i.decision and i.decision.decision == "dismiss")]
    still = [i for i in found if i.decision is None]
    incomplete = [i for i in items if i.finding.outcome == "incomplete"]
    if not items:
        return _t(f"No cross-check run on file{_ref(d, 'lap_cross_verification')}")
    words = (f"{_plural(len(found), 'discrepancy', 'discrepancies')}, {len(still)} open" if found
             else "No discrepancy")
    if incomplete:
        words += f"; {_plural(len(incomplete), 'check')} not completed"
    return _t(words + _ref(d, "lap_cross_verification"))


def _authority_line(d: LapDraft) -> CamText:
    a = d.authority
    if a is None or a.outcome != "determined" or a.required is None:
        return _t("Cannot be determined from the approval matrix")
    return _t(a.required.label + (" (could rise once every norm is assessed)" if a.lower_bound else ""))


def _opening(d: LapDraft) -> str:
    people = _join([a.name for a in d.applicants]) or "The applicant"
    kind = d.option("case_types", d.loan("case_type"))
    count = len(d.properties)
    security = f"{_count(count)} propert{'y' if count == 1 else 'ies'}"
    use = d.option("end_uses", d.loan("end_use"))
    counts = {o: sum(1 for n in d.assessment.norms if n.outcome == o) for o in RESULT}
    e = documented(d)
    allowed = (f"On the documents on file the policy allows {allowed_words(e.result)}." if e.complete
               else "The loan the policy allows cannot be worked out yet; still needed: "
                    + missing_words(e.missing) + ".")
    spare = counts["not_applicable"]
    unassessed = [f"{counts['cannot_evaluate']} could not be assessed"] if counts["cannot_evaluate"] else []
    unassessed += [f"{spare} {'does' if spare == 1 else 'do'} not apply"] if spare else []
    deviations = {0: "none is a deviation", 1: "one is a deviation"}.get(counts["deviation"],
                                                                     f"{counts['deviation']} are deviations")
    loan = f"as {labels.with_article(labels.in_sentence(kind) + ' loan')}" if kind else "as a loan"
    return (f"{people} {'seek' if len(d.applicants) > 1 else 'seeks'} {rupees(d.env.loan_inr)} {loan} against "
            f"{security} for {d.env.tenor_months} months{', for ' + labels.in_sentence(use) if use else ''}. "
            f"{allowed} Of the {len(d.assessment.norms)} norms, "
            f"{_join([str(counts['pass']) + ' are met', deviations, *unassessed])}.")


def glance(d: LapDraft) -> list[CamBlock]:
    emi = norm_income.proposed_emi(d.env)
    roi = d.env.grids.roi.annual_pct
    use = d.option("end_uses", d.loan("end_use"))
    branch = d.option("branches", d.loan("branch")) or d.case.branch or ""
    rows = [
        ("Case type", _t(_case_type(d))),
        ("Loan requested", _t(rupees(d.env.loan_inr))),
        ("Tenor", _t(f"{d.env.tenor_months} months")),
        ("Rate for the computation", _t(f"{roi:g}% a year (configuration)")),
        ("Proposed instalment", _t(f"{rupees(round(emi))} a month{_ref(d, 'lap_obligations')}")),
        ("End use", _t(use or NONE)),
        *([("Branch", _t(branch))] if branch else []),
        ("Eligible loan", _eligible_line(d)),
        ("FOIR", _norm_line(d, "foir", "lap_obligations")),
        ("Loan to value", _norm_line(d, "ltv", "lap_valuation")),
        ("Loan to income", _norm_line(d, "loan_to_income", "lap_eligibility")),
        ("Deviations", _deviation_line(d)),
        ("Cross-verification", _board_line(d)),
        ("Documentation", _t(f"{d.readiness.score_pct:.0f}% of the checklist; "
                             f"{_plural(d.readiness.blocking_open, 'blocking item')} open{_ref(d, 'lap_documentation')}")),
        ("Approving authority", _authority_line(d)),
        ("Recommendation", _t(f"For credit (section {len(d.layout.sections) + 2})")),
    ]
    return [_paragraph(_opening(d)), _facts(rows)]


# --- 2. Applicant profiles ---


def _income_of(d: LapDraft, a: LapApplicant) -> CamText:
    if d.income is None:
        return _t(NONE)
    left = next((x for x in d.income.not_counted if x.key == a.key), None)
    if left is not None:
        return _t(f"Not counted ({labels.in_sentence(left.reason)})")
    mine = next((x for x in d.income.applicants if x.key == a.key), None)
    if mine is None:
        return _t(NONE)
    if mine.applied == "not_considered":
        return _t("Set aside by the analyst")
    program = next((p for p in mine.programs if p.id == mine.applied), None)
    cited = [e for f in program.figures for e in f.evidence] if program else []
    if mine.monthly_text:
        named = f" ({labels.in_sentence(program.label)})" if program else ""
        return _t(f"{mine.monthly_text} a month{named}", cited)
    missing = mine.missing or (program.missing if program else [])
    return _t("Not worked out" + (f"; still needed: {missing_words(missing)}" if missing else ""))


def _checklist_of(d: LapDraft, a: LapApplicant) -> CamText:
    heading = labels.applicant_label(d.lap, a.name, a.role)
    mine = [i for i in d.readiness.items if i.section == heading]
    if not mine:
        return _t(NONE)
    done = sum(1 for i in mine if i.status in ("satisfied", "waived"))
    return _t(f"{done} of {len(mine)} received")


def _identity(a: LapApplicant) -> str:
    pan = labels.text(a.values.get("pan"))
    aadhaar = labels.text(a.values.get("aadhaar_last4"))
    parts = [f"PAN {labels.mask_identifier(pan)}" if pan else "", "Form 60" if a.values.get("form60") else "",
             f"Aadhaar ending {aadhaar}" if aadhaar else ""]
    return ", ".join(p for p in parts if p) or NONE


def applicants(d: LapDraft) -> list[CamBlock]:
    who, about = [], []
    for a in d.applicants:
        relation = d.option("relationships", labels.text(a.values.get("relationship")) or None)
        who.append([_t(a.name), _t(labels.role_label(d.lap, a.role) + (f" ({labels.in_sentence(relation)})"
                                                                        if relation else "")),
                    _t(labels.profile_label(d.lap, a.profile) or NONE), _income_of(d, a)])
        about.append([_t(a.name), actual(d.part("age_at_application", a.key)),
                      actual(d.part("age_at_maturity", a.key)), _t(_identity(a)), _checklist_of(d, a)])
    blocks = [_table(["Applicant", "Role", "Profile", "Income considered (a month)"], who),
              _table(["Applicant", "Age at application", "Age at maturity", "Identity", "Their documents"], about,
                     title="Age and identity",
                     note=f"Ages are worked out to the case's date from the date of birth on the identity documents, "
                          f"and to the end of the {d.env.tenor_months}-month tenor.")]
    if d.income and d.income.combined_text:
        blocks.append(_paragraph(f"Combined eligible monthly income: {d.income.combined_text}{d.see('lap_income')}."))
    return blocks


# --- 3. Business or employment ---


def _earning(d: LapDraft) -> list[LapApplicant]:
    return [a for a in d.applicants if a.profile and a.profile != "non_earning"]


def _employer(d: LapDraft, a: LapApplicant) -> CamText:
    docs = d.env.v.of(a.key, *EARNING_DOCS)
    if a.profile == "salaried":
        found = read_of(docs, "employer_name")
        role = read_of(docs, "designation")
        if found:
            return _t(found.text + (f", {role.text}" if role else ""), [*found.citations, *(role.citations if role
                                                                                            else [])])
        return _t(NOT_ON_FILE_SLIP)
    regs = d.env.v.of(a.key, *REGISTRATIONS)
    found = read_of(regs, "trade_name", "enterprise_name", "legal_name")
    activity = read_of(regs, "major_activity", "constitution_of_business", "qualification")
    if found:
        return _t(found.text + (f" ({labels.in_sentence(activity.text)})" if activity else ""),
                  [*found.citations, *(activity.citations if activity else [])])
    return _t(a.name if a.profile == "non_individual" else NONE)


NOT_ON_FILE_SLIP = "Not on file (no salary slip or certificate)"


def _registrations(d: LapDraft, a: LapApplicant) -> CamText:
    found = []
    for key, label in (("gstin", "GSTIN"), ("udyam", "Udyam")):
        value = labels.text(a.values.get(key))
        if value:
            found.append(f"{label} {value}")
    regs = d.env.v.of(a.key, *REGISTRATIONS)
    cited = _unique(e for r in regs for e in r.evidence()[:1])
    names = sorted({t for r in regs for t in r.type_names})
    words = "; ".join(found + ([f"on file: {_join(names)}"] if names else []))
    return _t(words or NONE, cited)


def _vintage(d: LapDraft, a: LapApplicant) -> CamText:
    """The vintage with its result against the norm: "17 years 9 months · met (at least 3 years)"."""
    part = d.part("vintage_years", a.key)
    shown = actual(part)
    if part is None or part.outcome == "not_applicable":
        return shown
    return _t(f"{shown.text} · {judged(part).text[:1].lower()}{judged(part).text[1:]}", shown.citations)


def business(d: LapDraft) -> list[CamBlock]:
    earning = _earning(d)
    if not earning:
        return [_note("No applicant earns: none is salaried, self-employed or a business.")]
    rows = [[_t(a.name), _t(labels.profile_label(d.lap, a.profile) or NONE), _employer(d, a),
             _vintage(d, a), _registrations(d, a)] for a in earning]
    return [_table(["Applicant", "Profile", "Employer or business", "Vintage", "Registrations"],
                   rows, note="Vintage is counted to the case's date from the joining or registration date on file.")]


# --- 4. Bureau summary ---

BUREAU = (("bureau_score", "Score"), ("max_dpd_12m", "Worst DPD, 12 months"),
          ("adverse_accounts_36m", "Written off or settled, 36 months"),
          ("unsecured_enquiries_3m", "Unsecured enquiries, 3 months"))


def _worst(parts) -> str:
    outcomes = [p.outcome for p in parts if p is not None]
    for o in ("deviation", "cannot_evaluate", "pass"):
        if o in outcomes:
            return RESULT[o]
    return NONE


def bureau(d: LapDraft) -> list[CamBlock]:
    from ..crosschecks.obligations import bureau_loans

    rows, notes = [], []
    for a in d.applicants:
        parts = [d.part(test_input, a.key) for test_input, _ in BUREAU]
        if all(p is None or p.outcome == "not_applicable" for p in parts):
            continue
        loans = bureau_loans(d.env.v, a.key)
        live = (f"{len(loans.live) + len(loans.unreadable)} live of {loans.rows}" if loans.present else NOT_ON_FILE)
        rows.append([_t(a.name), *[actual(p) for p in parts], _t(live), _t(_worst(parts))])
        notes += [f"{a.name}'s {labels.in_sentence(label)} is {actual(p).text}, against {p.required}"
                  for p, (_, label) in zip(parts, BUREAU) if p is not None and p.outcome == "deviation"]
    if not rows:
        return [_note("No applicant's bureau report is tested.")]
    blocks = [_table(["Applicant", *[label for _, label in BUREAU], "Live accounts", "Result"], rows)]
    if notes:
        blocks.append(_paragraph("Outside the bureau norms: " + "; ".join(notes) + "."))
    return blocks

