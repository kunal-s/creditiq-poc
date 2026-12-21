"""Eligible income, continuing obligations and the figures built on them (docs/lap-functional-requirements.md
L-20, L-21, L-23).

- Income: the eligible monthly income of the Income section (engine/lap/income.py): for each applicant whose income
  counts, the program applied (the analyst's choice, else the engine's proposal) plus the other income included. One
  source: the figure a norm is judged on is the figure the section shows, with the same working.
- Continuing obligations: the bureau's live loans and the instalments paid from the bank statements that no bureau
  loan accounts for, less the loan this case takes over (the same reading as XL-11).

If any counted applicant has no income worked out, the combined income is not on file: a total of the others would
understate it. A figure still awaiting a person's review is never judged on (F-17.2).

Each fact carries its working (engine/contracts/policy.py `NormStep`): the steps in the order done, every figure
with the document, page and printed line it was read from, and every configured value with its key."""

from __future__ import annotations

from .. import facts as facts_module
from ..contracts import Evidence, LapApplicant, NormFigure, NormStep
from ..contracts.lap_income import ApplicantIncome, IncomeProgram, LapIncomeAssessment
from . import income as income_module
from .crosschecks.obligations import bank_emis, bt_lender, bureau_loans, lender_of
from .eligibility import LAKH, MONTHS_PER_YEAR, PERCENT, emi_per_lakh
from .norm_inputs import Env, Fact, configured, figure, given, rupees, step, tenor_figure

inr = facts_module.inr
NOT_CONSIDERED = "not_considered"
INCOME = "Combined eligible monthly income"


def counted(env: Env) -> list[LapApplicant]:
    """The applicants whose income and obligations count (L-23.1): by role, and not of an excluded profile."""
    income = env.grids.income
    return [a for a in env.v.applicants if a.role in income.roles and a.profile not in income.excluded_profiles]


# --- Income: the Income section's figure, with its working ---


def income_assessment(env: Env) -> LapIncomeAssessment | None:
    """The Income section's assessment of this case, on the documents the norms read (one view, one attribution)."""
    def make() -> LapIncomeAssessment | None:
        try:
            return income_module.assess_view(env.conn, env.root, env.case, env.v)
        except income_module.IncomeError:
            return None

    return env.once("income_assessment", make)


def _program_figures(program: IncomeProgram) -> list[NormFigure]:
    read = [figure(f.label, f.text, found=list(f.evidence), document=f.document, manual=f.relies_on_manual,
                   pending=f.awaiting_review) for f in program.figures]
    return read + [configured(f.label, f.text, f.key) for f in program.factors]


def _program_step(label: str, program: IncomeProgram, words: str | None) -> NormStep:
    return step(label, words, how=program.formula, figures=_program_figures(program),
                steps=[step(s.label, s.text) for s in program.steps])


def _applicant_step(x: ApplicantIncome) -> NormStep:
    """One applicant's eligible income: the program applied, then each other income included."""
    if x.applied == NOT_CONSIDERED:
        return step(x.name, x.monthly_text, how="Income not considered: nothing of this applicant's income is counted")
    main = next((p for p in x.programs if p.id == x.applied), None)
    if main is None:
        return step(x.name, None, how="No income program has its documents on file")
    lines = [line for line in x.other_income if line.included and line.counted is not None]
    if not lines:
        return _program_step(f"{x.name} · {main.label}", main, x.monthly_text)
    parts = [_program_step(main.label, main, main.monthly_text if main.measure == "income" else inr(0))]
    parts += [_program_step(line.program.label, line.program, line.counted_text) for line in lines]
    return step(x.name, x.monthly_text, how="The program applied and the other income included, added up", steps=parts)


def _evidence_of(program: IncomeProgram | None) -> list[Evidence]:
    return [e for f in (program.figures[:3] if program else []) for e in f.evidence[:1]]


def monthly_income(env: Env) -> Fact:
    """The combined eligible monthly income of the applicants whose income counts, as the Income section has it."""
    def make() -> Fact:
        found = income_assessment(env)
        if found is None or not found.applicants:
            return Fact(missing=["An applicant whose income counts"])
        fact = Fact(missing=list(found.missing), awaiting=list(found.awaiting))
        for x in found.applicants:
            main = next((p for p in x.programs if p.id == x.applied), None)
            label = main.label if main else "Income"
            pending = any(f.awaiting_review for f in (main.figures if main else []))
            manual = any(f.relies_on_manual for f in (main.figures if main else []))
            fact.inputs.append(given(f"documented_income:{x.key}", f"{x.name}: {label}", x.monthly,
                                     words=x.monthly_text or "—", found=_evidence_of(main), manual=manual,
                                     pending=pending))
        people = [_applicant_step(x) for x in found.applicants]
        people += [step(n.name, "Not counted", how=n.reason) for n in found.not_counted]
        total = found.combined_monthly
        fact.steps = [step(INCOME, inr(total) if total is not None else None, steps=people,
                           how=" + ".join(rupees(x.monthly) for x in found.applicants) if total is not None else None)]
        if total is not None and not fact.missing:
            fact.value, fact.text = total, inr(total)
        elif not fact.missing:
            fact.missing = ["Eligible income of every applicant whose income counts"]
        return fact

    return env.once("monthly_income", make)


def _same(env: Env, a: str, b: str) -> bool:
    ctx = env.v.ctx
    a, b = lender_of(a), lender_of(b)
    return bool(a and b) and facts_module.same_lender(a, b, ctx.noise, ctx.threshold)


def continuing_obligations(env: Env) -> Fact:
    """The monthly instalments that continue after this loan is disbursed."""
    def make() -> Fact:
        explained, fact, total = bt_lender(env.v), Fact(), 0.0
        loans: list[NormFigure] = []
        left_out: list[NormFigure] = []
        for a in counted(env):
            bureau = bureau_loans(env.v, a.key)
            if not bureau.present:
                fact.missing.append(f"{a.name}: Bureau report")
                continue
            if not bureau.rows:
                fact.missing.append(f"{a.name}: Accounts on the bureau report")
                continue
            kept: list[tuple[str, float, list[Evidence]]] = []
            for loan in bureau.live:
                found = loan.doc.evidence(*loan.cells[:1])
                if _same(env, loan.lender, explained):
                    left_out.append(figure(f"{a.name}: {loan.lender}", inr(loan.emi or 0.0), found=found))
                else:
                    kept.append((loan.lender, loan.emi or 0.0, found))
            banked = bank_emis(env.v.ctx, env.v, a.key)
            for o in banked:
                if not _same(env, o.lender, explained) and not any(_same(env, o.lender, k[0]) for k in kept):
                    kept.append((lender_of(o.lender).title(), o.typical_amount, o.evidence[:1]))
            for loan in bureau.unreadable:
                if not _same(env, loan.lender, explained) and not any(_same(env, loan.lender, o.lender) for o in banked):
                    fact.missing.append(f"{a.name}: Instalment of {loan.lender}")
            for lender, emi, found in kept:
                total += emi
                fact.inputs.append(given(f"obligation:{a.key}:{len(fact.inputs) + 1}", f"{a.name}: {lender}", emi,
                                         words=inr(emi), found=found))
                loans.append(figure(f"{a.name}: {lender}", inr(emi), found=found))
            if not kept:
                reports = env.v.of(a.key, "consumer_bureau_report")
                loans.append(figure(f"{a.name}: live loans with an instalment", "None",
                                    found=[e for d in reports[:1] for e in d.evidence()]))
        under = [step("Left out: the loan this case takes over", figures=left_out)] if left_out else []
        how = " + ".join(i.text or "" for i in fact.inputs) if len(fact.inputs) > 1 else \
            (None if fact.inputs else "No live loan on the bureau reports and no instalment paid from the bank statements")
        fact.steps = [step("Continuing obligations a month", inr(total) if not fact.missing else None, how=how,
                           figures=loans, steps=under)]
        if not fact.missing:
            fact.value, fact.text = total, inr(total)
        return fact

    return env.once("obligations", make)


def proposed_emi(env: Env) -> float:
    return emi_per_lakh(env.grids.roi.annual_pct, env.tenor_months) * env.loan_inr / LAKH


def _loan_figure(env: Env) -> NormFigure:
    return figure("Loan amount", inr(env.loan_inr), basis="form")


def _emi_step(env: Env, emi: float) -> NormStep:
    roi = env.grids.roi.annual_pct
    return step("Proposed instalment a month", inr(round(emi)),
                how=f"The equated monthly instalment on {rupees(env.loan_inr)} at {roi:g}% a year over "
                    f"{env.tenor_months} months",
                figures=[_loan_figure(env), configured("Rate of interest a year", f"{roi:g}%", "lap_grids.roi.annual_pct"),
                         tenor_figure(env)])


def _basis(env: Env, income: Fact, obligations: Fact) -> Fact | None:
    """The reasons FOIR and the loan to income cannot be worked out, or None."""
    gaps = Fact(inputs=[*income.inputs, *obligations.inputs], missing=[*income.missing, *obligations.missing],
                awaiting=[*income.awaiting, *obligations.awaiting], steps=[*income.steps, *obligations.steps])
    return gaps if gaps.missing or gaps.awaiting else None


def foir(env: Env, _: object = None) -> Fact:
    """(continuing obligations + the proposed instalment) over the combined eligible income (L-21.5), against the
    cap the grid gives the income's band (the grid the indicative eligibility reads)."""
    income, obligations = monthly_income(env), continuing_obligations(env)
    if (gaps := _basis(env, income, obligations)) is not None:
        return gaps
    if not income.value or income.value <= 0:
        return Fact(inputs=income.inputs, missing=["Eligible income above nil"], steps=income.steps)
    emi = proposed_emi(env)
    owed = obligations.value or 0.0
    ratio = (owed + emi) / income.value * PERCENT
    cap = env.grids.foir_cap_pct(income.value)
    band = [b for b in env.grids.foir.bands if income.value >= b.from_income_inr][-1]
    tenor = env.tenor_months
    return Fact(value=round(ratio, 4), text=f"{ratio:.1f}%", threshold=cap,
                formula=f"(Continuing obligations + Proposed instalment) ÷ {INCOME} × 100",
                sum=f"({rupees(owed)} + {rupees(emi)}) ÷ {rupees(income.value)} × 100",
                cap_basis=f"The FOIR grid gives {cap:g}% from a combined monthly income of "
                          f"{inr(band.from_income_inr)} (lap_grids.foir)",
                steps=[*income.steps, *obligations.steps, _emi_step(env, emi)],
                inputs=[*income.inputs, given("documented_income", INCOME, income.value,
                                              words=inr(income.value or 0)),
                        *obligations.inputs,
                        given("continuing_obligations", "Continuing obligations a month", obligations.value,
                              words=inr(obligations.value or 0)),
                        given("proposed_instalment", "Proposed instalment a month", round(emi),
                              words=f"{inr(round(emi))} at {env.grids.roi.annual_pct:g}% for {tenor} months",
                              basis="form")])


def loan_to_income(env: Env, _: object = None) -> Fact:
    income = monthly_income(env)
    if income.missing or income.awaiting:
        return Fact(inputs=income.inputs, missing=income.missing, awaiting=income.awaiting, steps=income.steps)
    annual = income.value * MONTHS_PER_YEAR  # type: ignore[operator]
    if annual <= 0:
        return Fact(missing=["Eligible income above nil"], inputs=income.inputs, steps=income.steps)
    multiple = env.loan_inr / annual
    return Fact(value=round(multiple, 4), text=f"{multiple:.2f}x", formula="Loan ÷ Annual eligible income",
                sum=f"{rupees(env.loan_inr)} ÷ {rupees(annual)}",
                steps=[*income.steps,
                       step("Annual eligible income", inr(annual), how=f"{rupees(income.value)} × 12"),
                       step("Loan amount", inr(env.loan_inr), figures=[_loan_figure(env)])],
                inputs=[*income.inputs, given("annual_income", "Annual eligible income", annual, words=inr(annual)),
                        given("loan_amount", "Loan amount", env.loan_inr, words=inr(env.loan_inr), basis="form")])
