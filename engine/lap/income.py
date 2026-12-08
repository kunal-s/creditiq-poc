"""Loan against property: each applicant's income by program, and the analyst's choice
(docs/lap-functional-requirements.md L-20).

- Every applicant whose income counts (config/lap_grids.yaml `income`) is worked out under every program of
  config/lap_income_programs.yaml that applies to their profile (engine/lap/income_programs.py), with every
  other-income line they declare or have documents for (engine/lap/income_other.py) (L-20.1, L-20.3).
- Until a person chooses, the program with the highest documented income is proposed and applied; an other-income
  line worked out is proposed included. A person applies one program per applicant, or sets the applicant's income
  aside ("income not considered"), and includes or leaves out each line, each with a reason (L-20.4, L-20.1a). The
  choice is kept in the decision log (who, when, why) and read back from it: nothing is held in the browser.
- The applicant's eligible income is the program applied plus the lines included, agricultural income held to its
  share of that total; the combined income is the sum over the applicants (L-20.5). The same income is never counted
  twice: each document is one applicant's (engine/lap/attribution.py); the banking surrogate leaves out the credits
  the applicant's rent and commission lines count; a firm's payments to its partners are not added back when a
  partner counts on the case.

The checklist (engine/lap/checklist.py) is derived from the form's profiles, roles, case type and declared other
income, never from the program applied, so a choice here leaves it as it is.

Read-only but for the choice, which only appends to the decision log."""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

from .. import facts as facts_module
from ..config import load_roles_config
from ..configstore import reader
from ..contracts import CaseDetail, LapApplicant
from ..contracts.lap_income import (
    REASON_MIN,
    ApplicantIncome,
    IncomeChoiceRecord,
    IncomeProgram,
    IncomeStep,
    LapIncomeAssessment,
    LapIncomeChoice,
    NotCounted,
    OtherIncomeLine,
)
from ..crosschecks import Context
from ..db import log_decision, transaction
from ..util import now_iso
from .config import load_lap_config
from .crosschecks.view import LapView, view
from .income_config import load_programs
from .income_other import AGRICULTURAL, credit_words, declared, other_lines
from .income_programs import banking, salaried, self_employed
from .income_working import PERCENT, IncomeEnv, inr
from .labels import profile_label, role_label
from .policy import load_policy
from .read import lap_case

PROGRAM_CHOSEN = "lap.income.program_chosen"
LINE_CHOSEN = "lap.income.other_income_chosen"
NOT_CONSIDERED = "not_considered"
INCLUDED, EXCLUDED = "included", "excluded"


class IncomeError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


# --- The choices, from the decision log ---


Choices = tuple[dict[str, IncomeChoiceRecord], dict[tuple[str, str], IncomeChoiceRecord]]


def _choices(conn: sqlite3.Connection, case_id: str) -> Choices:
    """The latest choice of program per applicant, and of each other-income line."""
    names = {u["id"]: u["name"] for u in load_roles_config()["users"]}
    programs: dict[str, IncomeChoiceRecord] = {}
    lines: dict[tuple[str, str], IncomeChoiceRecord] = {}
    for row in conn.execute("SELECT at, actor, action, detail FROM decision_log WHERE case_id = ? AND action IN (?, ?) "
                            "ORDER BY seq", (case_id, PROGRAM_CHOSEN, LINE_CHOSEN)):
        detail = json.loads(row["detail"] or "{}")
        by = names.get(row["actor"], row["actor"])
        if row["action"] == PROGRAM_CHOSEN:
            programs[detail["key"]] = IncomeChoiceRecord(choice=detail["program"], reason=detail["reason"], by=by,
                                                         at=row["at"])
        else:
            lines[(detail["key"], detail["line"])] = IncomeChoiceRecord(
                choice=INCLUDED if detail["included"] else EXCLUDED, reason=detail["reason"], by=by, at=row["at"])
    return programs, lines


# --- One applicant ---


def _programs(env: IncomeEnv, a: LapApplicant, others: list[IncomeProgram], partners: bool) -> list[IncomeProgram]:
    progs = env.cfg.programs
    found = []
    if a.profile in progs.salaried.profiles:
        found.append(salaried(env, a))
    if a.profile in progs.self_employed.profiles:
        found.append(self_employed(env, a, partners))
    if a.profile in progs.banking.profiles:
        found.append(banking(env, a, credit_words(env, others)))
    return found


def _proposed(programs: list[IncomeProgram]) -> str | None:
    """The program with the highest documented income (an instalment capacity is not an income to compare)."""
    worked = [p for p in programs if p.status == "computed" and p.measure == "income" and p.monthly is not None]
    return max(worked, key=lambda p: p.monthly or 0.0).id if worked else None


def _line(a: LapApplicant, program: IncomeProgram, choice: IncomeChoiceRecord | None) -> OtherIncomeLine:
    included = choice.choice == INCLUDED if choice else program.status == "computed" and bool(program.monthly)
    return OtherIncomeLine(program=program, declared=declared(a, program.id), included=included, proposed=choice is None,
                           choice=choice)


def _capped(env: IncomeEnv, line: OtherIncomeLine, base: float) -> OtherIncomeLine:
    """Agricultural income held to its share of the applicant's total eligible income (itself included)."""
    value = line.program.monthly or 0.0
    cap = env.cfg.other_income.agricultural.cap_pct.value
    if line.program.id != AGRICULTURAL or cap >= PERCENT:
        return line.model_copy(update={"counted": value, "counted_text": inr(value)})
    most = base * cap / (PERCENT - cap)
    if value <= most:
        return line.model_copy(update={"counted": value, "counted_text": inr(value)})
    step = IncomeStep(label=f"At most {cap:g}% of the total eligible income", value=round(most, 2), text=inr(most))
    program = line.program.model_copy(update={"steps": [*line.program.steps, step]})
    return line.model_copy(update={"program": program, "counted": round(most, 2), "counted_text": inr(most)})


def _totals(env: IncomeEnv, out: ApplicantIncome, main: IncomeProgram | None) -> ApplicantIncome:
    """The applicant's eligible income: the program applied and the lines included (L-20.5)."""
    if out.applied == NOT_CONSIDERED:
        out.monthly, out.monthly_text = 0.0, inr(0)
        out.notes.append("Income not considered: nothing of this applicant's income is counted.")
        return out
    if main is None:
        out.missing.append(f"{out.name}: an income program with its documents on file")
        return out
    if main.status != "computed":
        out.missing.append(f"{out.name}: {main.label}: " + "; ".join(main.missing))
        return out
    income = main.monthly if main.measure == "income" else 0.0
    if main.measure == "instalment_capacity":
        out.instalment_capacity = main.monthly
    included = [line for line in out.other_income if line.included and line.program.status == "computed"]
    base = (income or 0.0) + sum(line.program.monthly or 0.0 for line in included if line.program.id != AGRICULTURAL)
    lines = []
    for line in out.other_income:
        counted = line.included and line.program.status == "computed"
        lines.append(_capped(env, line, base) if counted else line)
        if line.included and not counted:
            out.notes.append(f"{line.program.label} is included but cannot be worked out yet: it is not counted.")
    out.other_income = lines
    total = (income or 0.0) + sum(line.counted or 0.0 for line in lines)
    out.monthly, out.monthly_text = round(total, 2), inr(total)
    return out


def _applicant(env: IncomeEnv, a: LapApplicant, choices: Choices, partners: bool) -> ApplicantIncome:
    form = load_lap_config()
    others = other_lines(env, a)
    programs = _programs(env, a, others, partners)
    chosen = choices[0].get(a.key)
    valid = {p.id for p in programs} | {NOT_CONSIDERED}
    proposed = _proposed(programs)
    applied = chosen.choice if chosen is not None and chosen.choice in valid else proposed
    out = ApplicantIncome(key=a.key, name=a.name, role_label=role_label(form, a.role), profile=a.profile,
                          profile_label=profile_label(form, a.profile), programs=programs, proposed=proposed,
                          applied=applied, chosen=chosen is not None and chosen.choice in valid,
                          choice=chosen if chosen is not None and chosen.choice in valid else None,
                          other_income=[_line(a, p, choices[1].get((a.key, p.id))) for p in others],
                          missing=[], notes=[])
    if chosen is not None and chosen.choice not in valid:
        out.notes.append("The program chosen earlier no longer applies to this applicant's profile: the proposal "
                         "is applied until a program is chosen again.")
    return _totals(env, out, next((p for p in programs if p.id == applied), None))


# --- The case ---


def _env(conn: sqlite3.Connection, root: Path, case: CaseDetail) -> IncomeEnv:
    ctx = Context(root, case, facts_module.compute(conn, root, case))
    return IncomeEnv(ctx=ctx, v=view(ctx), cfg=load_programs(root), lines=reader.load_statements(root),
                     as_of=date.fromisoformat(case.as_of))


def _not_counted(a: LapApplicant, roles: list[str], excluded: list[str]) -> NotCounted:
    form = load_lap_config()
    reason = (f"{role_label(form, a.role)}: income does not count" if a.role not in roles
              else f"{profile_label(form, a.profile) or a.profile}: no income to count")
    return NotCounted(key=a.key, name=a.name, reason=reason)


def assess(conn: sqlite3.Connection, root: Path, case: CaseDetail) -> LapIncomeAssessment:
    """Every counted applicant's programs, the program applied and the combined eligible monthly income."""
    if lap_case(conn, case.id) is None:
        raise IncomeError(404, f"case {case.id!r} has no loan against property form")
    return _assess(conn, root, case, _env(conn, root, case))


def assess_view(conn: sqlite3.Connection, root: Path, case: CaseDetail, v: LapView) -> LapIncomeAssessment:
    """The same assessment on a view of the case's documents the caller already holds: the norms read their income
    here (engine/lap/norm_income.py), so the figure they judge is this section's, on one attribution."""
    if lap_case(conn, case.id) is None:
        raise IncomeError(404, f"case {case.id!r} has no loan against property form")
    env = IncomeEnv(ctx=v.ctx, v=v, cfg=load_programs(root), lines=reader.load_statements(root),
                    as_of=date.fromisoformat(case.as_of))
    return _assess(conn, root, case, env)


def _assess(conn: sqlite3.Connection, root: Path, case: CaseDetail, env: IncomeEnv) -> LapIncomeAssessment:
    grids = load_policy(root).income
    choices = _choices(conn, case.id)
    people = env.v.applicants
    counted = [a for a in people if a.role in grids.roles and a.profile not in grids.excluded_profiles]
    partners = any(a.profile in env.cfg.programs.self_employed.partner_profiles for a in counted)
    applicants = [_applicant(env, a, choices, partners) for a in counted]
    missing = [m for x in applicants for m in x.missing]
    counted_programs = [(x.name, p) for x in applicants
                        for p in [*(q for q in x.programs if q.id == x.applied),
                                  *(line.program for line in x.other_income if line.included)]]
    awaiting = sorted({f"{name}: {w}" for name, p in counted_programs for w in p.awaiting})
    combined = None if missing or not applicants else round(sum(x.monthly or 0.0 for x in applicants), 2)
    if not applicants:
        missing.append("An applicant whose income counts")
    capacity = sum(x.instalment_capacity or 0.0 for x in applicants) or None
    return LapIncomeAssessment(
        case_id=case.id, config_version=reader.published_version(root)["version"], applicants=applicants,
        not_counted=[_not_counted(a, grids.roles, grids.excluded_profiles) for a in people if a not in counted],
        combined_monthly=combined, combined_text=inr(combined) if combined is not None else None,
        instalment_capacity=capacity, instalment_capacity_text=inr(capacity) if capacity else None,
        missing=missing, awaiting=awaiting,
        provisional=any(f.provisional for _, p in counted_programs for f in p.factors))


def _refuse_program(applicant: ApplicantIncome, program: str) -> None:
    if program == NOT_CONSIDERED:
        return
    found = next((p for p in applicant.programs if p.id == program), None)
    if found is None:
        raise IncomeError(422, f"{program!r} is not a program that applies to {applicant.name}")
    if found.status != "computed":
        raise IncomeError(409, f"{found.label} cannot be applied to {applicant.name} yet: "
                               + "; ".join(found.missing))


def _refuse_line(applicant: ApplicantIncome, line_id: str, included: bool | None) -> None:
    line = next((x for x in applicant.other_income if x.program.id == line_id), None)
    if line is None:
        raise IncomeError(422, f"{applicant.name} has no other income {line_id!r}")
    if included is None:
        raise IncomeError(422, "say whether the line is included or left out")
    if included and line.program.status != "computed":
        raise IncomeError(409, f"{line.program.label} cannot be included yet: " + "; ".join(line.program.missing))


def choose(conn: sqlite3.Connection, root: Path, case: CaseDetail, key: str, body: LapIncomeChoice, *,
           actor: str) -> LapIncomeAssessment:
    """L-20.4, L-20.1a: apply a program to an applicant (or set their income aside), or include or leave out one of
    their other-income lines, with a reason kept in the decision log. 404 for an applicant whose income does not
    count; 422 for a program or line the applicant does not have; 409 for one that cannot be worked out yet."""
    current = assess(conn, root, case)
    applicant = next((x for x in current.applicants if x.key == key), None)
    if applicant is None:
        raise IncomeError(404, f"no applicant {key!r} whose income counts on case {case.id}")
    reason = body.reason.strip()
    if len(reason) < REASON_MIN:
        raise IncomeError(422, f"give a reason of at least {REASON_MIN} characters")
    if body.target == "program":
        _refuse_program(applicant, body.program)
        action, detail = PROGRAM_CHOSEN, {"key": key, "program": body.program, "reason": reason}
    else:
        _refuse_line(applicant, body.program, body.included)
        action, detail = LINE_CHOSEN, {"key": key, "line": body.program, "included": body.included, "reason": reason}
    with transaction(conn):
        log_decision(conn, at=now_iso(), actor=actor, case_id=case.id, action=action, detail=json.dumps(detail))
    return assess(conn, root, case)
