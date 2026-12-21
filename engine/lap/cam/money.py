"""The memo's money sections (L-29 sections 5, 6, 7 and 10): the banking on file, the income by program, the
obligations with the FOIR, and the eligibility. Every figure is the one the Income section and the norms show, with
the document and page it was read from; every derived figure shows its sum."""

from __future__ import annotations

from ...cam import NONE, _facts, _join, _note, _paragraph, _plural, _subheading, _t, _table, _unique
from ...config import find_user_by_id
from ...facts import same_lender
from ...contracts import CamBlock, CamText, NormResult
from ...contracts.lap_income import ApplicantIncome, IncomeProgram
from ...util import display_date, parse_date
from .. import labels, norm_income
from ..crosschecks.obligations import bank_emis, bt_lender, bureau_loans, lender_of
from ..norm_inputs import rupees
from .draft import NOT_ON_FILE, LapDraft, actual, judged, missing_words
from .eligible import documented
from .people import LIMIT, allowed_words, nearest

# --- 5. Banking ---


def _owners(d: LapDraft) -> dict[str, str]:
    """Each bank statement's holder among the applicants, by its document id."""
    names = {a.key: a.name for a in d.applicants}
    return {doc.id: names.get(key, "") for key, docs in d.env.v.by_applicant.items() for doc in docs
            if "bank_statement" in doc.types}


def _instalments(d: LapDraft, account: str) -> CamText:
    # The instalments the obligations count: standing instructions that are investments (a SIP) are not loans.
    paid = [o for o in bank_emis(d.env.v.ctx, d.env.v) if o.account == account]
    if not paid:
        return _t("None seen")
    words = "; ".join(f"{lender_of(o.lender).title()} {rupees(o.typical_amount)}" for o in paid)
    return _t(words, [e for o in paid for e in o.evidence[:1]])


def banking(d: LapDraft) -> list[CamBlock]:
    owners = _owners(d)
    rows = []
    for acct in d.env.v.ctx.facts.credits:
        cited = _unique(e for m in acct.by_month for e in m.evidence)
        holder = next((owners[e.document_id] for e in cited if owners.get(e.document_id)), "")
        months = len(acct.months)
        average = acct.net / months if months else None
        net = rupees(acct.net) + (f" (of {rupees(acct.gross)}; {rupees(acct.excluded)} left out)" if acct.excluded
                                  else "")
        rows.append([_t(acct.account, cited[:1]), _t(holder or NONE),
                     _t(f"{months} ({acct.months[0]} to {acct.months[-1]})" if months else NONE), _t(net, cited),
                     _t(rupees(average) if average is not None else NONE), _instalments(d, acct.account)])
    if not rows:
        return [_note("No bank statement is on file.")]
    return [_table(["Account", "Holder", "Months", "Business credits", "Average a month on file", "Instalments paid"],
                   rows, numeric=[3, 4],
                   note="Credits left out are those the configuration removes (own transfers, loan disbursals, "
                        f"reversals). The banking-surrogate figures are in the income assessment{d.see('lap_income')}.")]


# --- 6. Income assessment ---


def _program_words(p: IncomeProgram) -> str:
    if p.monthly_text:
        return f"{p.label} {p.monthly_text} a month"
    return p.label + (f" (still needed: {missing_words(p.missing)})" if p.missing else "")


def _choice_words(x: ApplicantIncome) -> str:
    applied = next((p for p in x.programs if p.id == x.applied), None)
    if x.applied == "not_considered":
        return "The analyst set this applicant's income aside" + (f": {x.choice.reason}" if x.choice else "") + "."
    if applied is None:
        return "No program is applied: none is worked out from the documents on file."
    if x.chosen and x.choice:
        user = find_user_by_id(x.choice.by) or {}
        when = parse_date(x.choice.at[:10])
        by = user.get("name") or "the analyst"
        return (f"Applied: {labels.in_sentence(applied.label)}, chosen by {by}"
                f"{' on ' + display_date(when) if when else ''}: {x.choice.reason}.")
    return (f"Applied: {labels.in_sentence(applied.label)}, proposed as the highest documented income; "
            "no one has chosen a program yet.")


def _working(p: IncomeProgram) -> list[CamBlock]:
    rows = [[_t(f.label), _t(f.text + (" (awaits review)" if f.awaiting_review else ""), f.evidence),
             _t(f.document or NONE, f.evidence[:1])] for f in p.figures]
    rows += [[_t(f.label), _t(f.text), _t(f"Configuration{' (provisional)' if f.provisional else ''}")]
             for f in p.factors]
    rows += [[_t(s.label), _t(s.text), _t("Working")] for s in p.steps]
    if not rows:
        return []
    return [_table(["Line", "Figure", "From"], rows, numeric=[1], title=f"{p.label}: {p.formula}")]


def _other_income(x: ApplicantIncome) -> list[CamBlock]:
    if not x.other_income:
        return []
    rows = [[_t(o.program.label), _t(o.program.monthly_text or "Not worked out"),
             _t(("Included" if o.included else "Left out") + (" (proposed)" if o.proposed else "")),
             _t(o.counted_text or NONE)] for o in x.other_income]
    return [_table(["Other income", "Worked out a month", "Decision", "Counted"], rows, numeric=[1, 3])]


def _applicant_income(x: ApplicantIncome) -> list[CamBlock]:
    profile = f", {labels.in_sentence(x.profile_label)}" if x.profile_label else ""
    done = [p for p in x.programs if p.monthly_text]
    open_ = [p for p in x.programs if not p.monthly_text]
    words = []
    if done:
        words.append("Worked out: " + "; ".join(_program_words(p) for p in done) + ".")
    if open_:
        words.append("Not worked out: " + "; ".join(_program_words(p) for p in open_) + ".")
    words.append(_choice_words(x))
    applied = next((p for p in x.programs if p.id == x.applied), None)
    blocks = [_subheading(f"{x.name} · {x.role_label}{profile}"), _paragraph(" ".join(words))]
    blocks += _working(applied) if applied else []
    blocks += _other_income(x)
    if x.monthly_text:
        blocks.append(_paragraph(f"Eligible monthly income: {x.monthly_text}."))
    return blocks


def income(d: LapDraft) -> list[CamBlock]:
    view = d.income
    if view is None:
        return [_note("The income could not be worked out from the documents on file.")]
    blocks: list[CamBlock] = []
    for x in view.applicants:
        blocks += _applicant_income(x)
    if view.not_counted:
        blocks.append(_note("Not counted: " + "; ".join(f"{n.name} ({labels.in_sentence(n.reason)})"
                                                        for n in view.not_counted) + "."))
    combined = view.combined_text or f"not yet worked out (still needed: {missing_words(view.missing)})"
    tail = f" Instalment capacity on the average balance: {view.instalment_capacity_text}." \
        if view.instalment_capacity_text else ""
    blocks.append(_paragraph(f"Combined eligible monthly income: {combined}.{tail}"))
    if view.provisional:
        blocks.append(_note("A factor of a program applied is provisional until RBL's income policy is confirmed."))
    return blocks


# --- 7. Obligations, exposure and FOIR ---


def _loans_table(d: LapDraft) -> list[CamBlock]:
    owed = norm_income.continuing_obligations(d.env)
    rows = []
    for s in owed.steps:
        rows += [[_t(f.label), _t(f.text, f.evidence), _t(f.document or NONE, f.evidence[:1])] for f in s.figures]
        for under in s.steps:
            rows += [[_t(f"{f.label} (left out: taken over by this loan)"), _t(f.text, f.evidence),
                      _t(f.document or NONE, f.evidence[:1])] for f in under.figures]
    if not rows:
        return [_note("Continuing obligations: " + (_join(owed.missing) + " not on file." if owed.missing
                                                    else "none."))]
    note = ("Live loans on the bureau reports and instalments paid from the bank statements that no bureau loan "
            "explains; a loan this case takes over ends at disbursal.")
    return [_table(["Loan", "Instalment a month", "From"], rows, numeric=[1], title="Continuing obligations",
                   note=note)]


def _same_lender(d: LapDraft, a: str, b: str) -> bool:
    """Two lenders as a bureau and a form name them, matched as the obligations match them."""
    ctx = d.env.v.ctx
    a, b = lender_of(a), lender_of(b)
    return bool(a and b) and same_lender(a, b, ctx.noise, ctx.threshold)


def _taken_over(d: LapDraft) -> tuple[str, float | None]:
    """The lender whose loan this case takes over and the amount, as the norms read them (engine/lap/norm_inputs.py
    `topup_pct`): a balance transfer's outstanding, or the BT part of a BT plus top-up; none for any other case."""
    lender = bt_lender(d.env.v)
    if not lender:
        return "", None
    key = "bt_amount_inr" if d.loan("case_type") == "bt_top_up" else "existing_outstanding_inr"
    value = d.env.v.loan.get(key)
    return lender, float(value) if isinstance(value, int) and not isinstance(value, bool) else None


def _exposure(d: LapDraft) -> list[CamBlock]:
    """The live loans on the bureau reports (the one this case takes over left out, as the obligations leave it out),
    the proposed loan, and the two together after disbursal."""
    lender, amount = _taken_over(d)
    outstanding, live = 0.0, 0
    for a in norm_income.counted(d.env):
        loans = bureau_loans(d.env.v, a.key)
        kept = [x for x in [*loans.live, *loans.unreadable] if not (lender and _same_lender(d, x.lender, lender))]
        live += len(kept)
        outstanding += sum(x.balance or 0 for x in kept)
    rows = [("Live loans that continue", _t(f"{_plural(live, 'loan')}, {rupees(outstanding)} outstanding")),
            ("Proposed loan", _t(rupees(d.env.loan_inr)))]
    if lender:
        rows.append(("Taken over by this loan", _t(f"{lender}" + (f", {rupees(amount)} (declared)" if amount else ""))))
    rows.append(("After disbursal", _t(rupees(outstanding + d.env.loan_inr))))
    return [_subheading("Exposure"), _facts(rows)]


def norm_working(n: NormResult | None) -> list[CamBlock]:
    """A norm's working as the memo shows it: the formula, the sum with this case's figures, what it is held to and
    why, and the steps with the document each figure was read from."""
    if n is None:
        return []
    if n.outcome == "cannot_evaluate" and not n.sum_text:
        why = missing_words(n.missing or n.reason_inputs)
        return [_subheading(n.label), _facts([("Result", _t(f"Not assessed{'; still needed: ' + why if why else ''}",
                                                           actual(n).citations))])]
    rows = [("Formula", _t(n.formula or NONE))]
    if n.sum_text:
        rows.append(("With this case's figures", _t(f"{n.sum_text} = {actual(n).text}", actual(n).citations)))
    if n.required:
        rows.append(("Held to", _t(n.required + (f" ({n.threshold_basis})" if n.threshold_basis else ""))))
    rows.append(("Result", judged(n)))
    blocks = [_subheading(n.label), _facts(rows)]
    steps = [[_t(s.label), _t(s.text or NONE, [e for f in s.figures for e in f.evidence]), _t(s.how or "")]
             for s in n.steps]
    if steps:
        blocks.append(_table(["Step", "Figure", "How"], steps, numeric=[1]))
    return blocks


def obligations(d: LapDraft) -> list[CamBlock]:
    foir = d.norm("foir")
    emi = round(norm_income.proposed_emi(d.env))
    owed = norm_income.continuing_obligations(d.env)
    owes = (f"Continuing obligations come to {owed.text} a month." if owed.text else
            f"Continuing obligations are not yet known (still needed: {missing_words(owed.missing)}).")
    opening = (f"{owes} The proposed "
               f"instalment on {rupees(d.env.loan_inr)} at {d.env.grids.roi.annual_pct:g}% over "
               f"{d.env.tenor_months} months is {rupees(emi)} a month.")
    if foir is not None and foir.outcome != "cannot_evaluate":
        opening += f" FOIR is {actual(foir).text}, {judged(foir).text.lower()}."
    elif foir is not None:
        opening += " FOIR cannot be assessed until these are on file."
    return [_paragraph(opening), *_loans_table(d), *_exposure(d), *norm_working(foir)]


# --- 10. Eligibility summary ---


def _basis(d: LapDraft, limit) -> str:
    x = limit.detail
    if limit.id == "requested":
        return "As applied for"
    if limit.id == "foir" and "cap_pct" in x:
        r = documented(d).result
        return (f"{x['cap_pct']:g}% × {rupees(x['income_monthly_inr'])} − {rupees(x['obligations_monthly_inr'])} = "
                f"{rupees(x['capacity_monthly_inr'])} a month of instalment, at {rupees(r.emi_per_lakh_inr)} a month for "
                f"each lakh ({r.roi_pct:g}% over {r.tenor_months} months)")
    if limit.id == "ltv" and "value_inr" in x:
        cap = f"{x['cap_pct']:g}% × " if "cap_pct" in x else "Each property's cap × "
        return f"{cap}{rupees(x['value_inr'])} value used"
    if limit.id == "loan_to_income" and "multiple" in x:
        return f"{x['multiple']:g} × {rupees(x['annual_income_inr'])} annual eligible income"
    if limit.id == "product":
        return f"Product range {rupees(x.get('min_inr'))} to {rupees(x.get('max_inr'))}"
    return "Not worked out; still needed: " + _join([LIMIT_INPUTS.get(m, m) for m in limit.missing] or ["a figure"])


LIMIT_INPUTS = {"income": "the combined eligible monthly income", "property_value": "a property's value used"}


def _tenor_by_age(d: LapDraft) -> CamText:
    n = d.norm("age_at_maturity")
    if n is None or not n.parts:
        return _t(NONE)
    words = "; ".join(f"{p.label}: {actual(p).text} against {p.required}, {judged(p, False).text.lower()}"
                      for p in n.parts)
    return _t(words, [e for p in n.parts for e in actual(p).citations])


def eligibility(d: LapDraft) -> list[CamBlock]:
    e = documented(d)
    r = e.result
    near = nearest(r)

    def mark(limit_id: str) -> str:
        """Which limit decides the loan, beside its name: the one that binds, or (when every limit allows the
        request) the request and the nearest limit."""
        if not e.complete:
            return ""
        if r.binding != "requested":
            return " (binding)" if limit_id == r.binding else ""
        return " (within every limit)" if limit_id == "requested" else " (nearest limit)" \
            if near and limit_id == near.id else ""

    rows = [[_t(LIMIT.get(lim.id, lim.id) + mark(lim.id)), _t(_basis(d, lim)),
             _t(rupees(lim.limit_inr) if lim.limit_inr is not None else NOT_ON_FILE)] for lim in r.limits]
    blocks = [_table(["Constraint", "Basis", "Loan it allows"], rows, numeric=[2],
                     note="From the documents on file: the Income section's combined income, the continuing "
                          "obligations and each property's value used.")]
    facts = [("Requested", _t(rupees(r.requested_inr)))]
    if e.complete:
        facts += [("Eligible loan", _t(allowed_words(r)[:1].upper() + allowed_words(r)[1:])),
                  ("Shortfall against the request" if r.shortfall_inr else "Headroom over the request",
                   _t(rupees(r.shortfall_inr or r.headroom_inr)))]
    else:
        facts.append(("Eligible loan", _t(f"Not yet worked out (still needed: {missing_words(e.missing)})")))
    facts.append(("Tenor by age", _tenor_by_age(d)))
    if r.below_product_minimum and e.complete:
        facts.append(("Product minimum", _t(f"The eligible loan is below the product minimum of "
                                            f"{rupees(d.env.grids.product.min_inr)}")))
    return [*blocks, _facts(facts)]
