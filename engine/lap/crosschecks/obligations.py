"""Obligation checks (L-24.1 XL-10 to XL-12): the loans each applicant has, as the bureau reports them, as the bank
statements show them paid, and as the applicant declared them.

- bureau loans: the live accounts of an applicant's consumer bureau report (a closed or revolving account is not a
  loan with an instalment to find);
- bank instalments: the recurring debits to a lender that engine/facts.py infers from the case's statements,
  attributed to the applicant whose statement they are on, less standing instructions that are investments
  (config/app.yaml `lap_crosschecks`);
- a loan the case takes over (balance transfer) is explained: it ends when the loan is disbursed."""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations

from ... import facts as facts_module
from ...configstore.schema import CrossCheckRule
from ...contracts import Finding, Obligation
from ...crosschecks import Context, _finding, _rows, _side, _variance
from .income import INCOME_PROFILES
from .view import CASE, LapView, absent, amount, declared_side, join, text, view, vocabulary

inr = facts_module.inr
EARNING = INCOME_PROFILES | {"salaried"}
TAKEN_OVER = {"balance_transfer", "bt_top_up"}
"""The case types that take over a loan of another lender."""
NO_LENDER = re.compile(r"^(?:name of .*|lender|bank|nil|none|n/?a|total|-+)$", re.IGNORECASE)


@dataclass
class BureauLoan:
    lender: str
    kind: str
    emi: float | None
    balance: float | None
    joint: bool
    doc: facts_module.Doc
    cells: list
    """The row's stored values, for the evidence behind it."""


@dataclass
class Bureau:
    present: bool
    """A bureau report of the applicant is on file."""
    rows: int
    """Accounts read from it."""
    live: list[BureauLoan]
    unreadable: list[BureauLoan]
    """Live loans whose instalment is not read."""


def is_lender(name: str) -> bool:
    """Whether a bureau cell names a lender: letters only, and not the label of a bureau field ("Date Opened",
    "Sanctioned 45,00,000"), as the cells of a block the reader did not take apart read."""
    lowered = name.strip().lower()
    letters = re.sub(r"[^a-z]", "", lowered)
    return (len(letters) >= 3 and not re.search(r"\d", lowered) and not NO_LENDER.match(name.strip())
            and not any(re.match(rf"{re.escape(w)}\b", lowered) for w in vocabulary().label))


def lender_of(narration: str) -> str:
    """A lender as a bank prints it ("D- SILVERLEAF HOUSING FIN-SHFSHPHL0018734"): without the debit words before
    it and the reference after it."""
    words = [w for w in re.split(r"[\s\-]+", narration) if w]
    skip = {w.lower() for w in vocabulary().narration}
    while words and words[0].lower() in skip:
        words.pop(0)
    return " ".join(w for w in words if not re.search(r"\d", w))


def bureau_loans(v: LapView, key: str) -> Bureau:
    voc = vocabulary()
    docs = v.of(key, "consumer_bureau_report")
    live, unreadable, rows = [], [], 0
    for d in docs:
        for r in d.rows("accounts"):
            lender = text(r["lender"].value) if r.get("lender") else ""
            if not is_lender(lender):
                continue
            rows += 1
            kind = text(r["account_type"].value) if r.get("account_type") else ""
            status = text(r["status"].value) if r.get("status") else ""
            if voc.has("closed", status) or voc.has("revolving", kind):
                continue
            emi = amount(r["emi"].value) if r.get("emi") else None
            loan = BureauLoan(lender, kind, emi, amount(r["current_balance"].value) if r.get("current_balance") else None,
                              "joint" in text(r["ownership"].value).lower() if r.get("ownership") else False, d,
                              [c for c in r.values()])
            (live if emi else unreadable).append(loan)
    return Bureau(bool(docs), rows, live, unreadable)


def bank_emis(ctx: Context, v: LapView, key: str | None = None) -> list[Obligation]:
    """The instalments the case's statements show, those on this applicant's statements only when `key` is given."""
    voc = vocabulary()
    owner = {d.id: k for k, docs in v.by_applicant.items() for d in docs if "bank_statement" in d.types}
    out = []
    for o in ctx.facts.obligations:
        if any(voc.has("mandate", name) for name in (o.lender, *o.variants)):
            continue
        doc = o.evidence[0].document_id if o.evidence else None
        if key is None or owner.get(doc) == key:
            out.append(o)
    return out


def bt_lender(v: LapView) -> str:
    return text(v.loan.get("existing_lender")) if text(v.loan.get("case_type")) in TAKEN_OVER else ""


def _same(ctx: Context, a: str, b: str) -> bool:
    a, b = lender_of(a), lender_of(b)
    return bool(a and b) and facts_module.same_lender(a, b, ctx.noise, ctx.threshold)


def _within(ctx: Context, emi: float | None, typical: float, allowed: float) -> bool:
    return not emi or abs(typical - emi) / emi * 100 <= allowed


# --- XL-10: the bureau's live loans against the bank's instalments, both ways ---


def bureau_vs_bank(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    allowed = ctx.tol(rule.tolerance, 5.0) if rule.tolerance else ctx.tol("emi_amount_match", 5.0)
    explained = bt_lender(v)
    for a in v.applicants:
        out.append(_bureau_vs_bank(ctx, rule, v, a, allowed, explained))
    return out


def _bureau_vs_bank(ctx: Context, rule: CrossCheckRule, v: LapView, a, allowed: float, explained: str) -> Finding:
    bureau = bureau_loans(v, a.key)
    if not bureau.present:
        return absent(v, rule, a.name, a.key, types=["consumer_bureau_report"],
                      na=f"No credit bureau report of {a.name} has been read yet.")
    if not bureau.rows:
        return _finding(ctx, rule, "incomplete", [], a.name,
                        note=f"The accounts of {a.name}'s credit bureau report are not read yet.")
    if not v.everyones("bank_statement"):
        return absent(v, rule, a.name, a.key, types=["bank_statement"], na=f"No bank statement has been read yet.")
    mine = bank_emis(ctx, v, a.key)
    # A loan the applicant holds jointly may be paid from another applicant's account.
    pool = mine + [o for o in bank_emis(ctx, v) if o not in mine] if any(loan.joint for loan in bureau.live) else mine
    rows, unmatched_loans, unmatched_emis, used = [], [], [], set()  # used: ids of the instalments matched
    for loan in bureau.live:
        match = next((i for i, o in enumerate(pool) if _same(ctx, loan.lender, o.lender)
                      and _within(ctx, loan.emi, o.typical_amount, allowed)), None)
        if match is not None:
            used.add(id(pool[match]))
        known = match is not None or _same(ctx, loan.lender, explained)
        if not known:
            unmatched_loans.append(loan)
        rows.append((loan.lender, [loan.emi, pool[match].typical_amount if match is not None else None,
                                   "taken over" if not match and _same(ctx, loan.lender, explained) else None], not known))
    for o in mine:
        if id(o) in used:
            continue
        if not any(_same(ctx, o.lender, loan.lender) for loan in bureau.live + bureau.unreadable) \
                and not _same(ctx, o.lender, explained):
            unmatched_emis.append(o)
            rows.append((lender_of(o.lender).title(), [None, o.typical_amount, None], True))
    bureau_side = _side("Live loans on the bureau report", "; ".join(f"{loan.lender} ({inr(loan.emi)})" for loan in bureau.live + bureau.unreadable) or "None",
                        [e for loan in bureau.live[:3] for e in loan.doc.evidence(*loan.cells[:1])], sources=["consumer_bureau_report"],
                        differs=bool(unmatched_loans))
    bank_side = _side("Instalments in bank statements", "; ".join(f"{lender_of(o.lender).title()} ({inr(o.typical_amount)})" for o in mine) or "None",
                      [e for o in mine[:3] for e in o.evidence[:1]], sources=["bank_statement"], differs=bool(unmatched_emis))
    detail = _rows(["Bureau instalment", "Bank instalment", "Note"], rows)
    if unmatched_loans or unmatched_emis:
        items = [f"{loan.lender} ({inr(loan.emi)} a month) is on the bureau report and no matching instalment is paid"
                 for loan in unmatched_loans]
        items += [f"{lender_of(o.lender).title()} ({inr(o.typical_amount)} a month) is paid from the account and is not on the bureau report"
                  for o in unmatched_emis]
        lenders = join([loan.lender for loan in unmatched_loans] + [lender_of(o.lender).title() for o in unmatched_emis])
        return _finding(ctx, rule, "fail", [bureau_side, bank_side], a.name, detail=detail, name=a.name,
                        items="; ".join(items), lenders=lenders)
    # A live loan whose instalment the report does not print is accounted for by an instalment paid to its lender.
    open_loans = [loan for loan in bureau.unreadable if not any(_same(ctx, loan.lender, o.lender) for o in pool)
                and not _same(ctx, loan.lender, explained)]
    if open_loans:
        names = join(loan.lender for loan in open_loans)
        return _finding(ctx, rule, "incomplete", [bureau_side, bank_side], a.name,
                        note=f"The instalment of {names} on {a.name}'s bureau report is not read yet.")
    return _finding(ctx, rule, "pass", [bureau_side, bank_side], a.name, detail=detail,
                    note="Every live loan on the bureau report is paid by instalment, and every instalment paid is on it.")


# --- XL-11: the declared instalments against what is evidenced ---


@dataclass
class Evidenced:
    lender: str
    amount: float
    source: str


def evidenced(ctx: Context, v: LapView, key: str, explained: str) -> tuple[list[Evidenced], Bureau]:
    """The applicant's continuing instalments: the bureau's live loans (the instalment it reports) and the
    instalments paid from the account that no bureau loan accounts for, less the loan this case takes over."""
    bureau = bureau_loans(v, key)
    found = [Evidenced(loan.lender, loan.emi or 0.0, "bureau") for loan in bureau.live
             if not _same(ctx, loan.lender, explained)]
    for o in bank_emis(ctx, v, key):
        if _same(ctx, o.lender, explained):
            continue
        if not any(_same(ctx, o.lender, e.lender) for e in found):
            found.append(Evidenced(lender_of(o.lender).title(), o.typical_amount, "bank"))
    return found, bureau


def _declared_lenders(v: LapView, key: str) -> list[str]:
    out = []
    for d in v.of(key, "application_form"):
        for r in d.rows("existing_loans_declared"):
            lender = text(r["lender"].value) if r.get("lender") else ""
            if is_lender(lender):
                out.append(lender)
    return out


def declared_vs_bureau(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v, out = view(ctx), []
    allowed = ctx.tol(rule.tolerance, 5.0)
    explained = bt_lender(v)
    earning = [a for a in v.applicants if a.profile in EARNING and amount(a.values.get("monthly_obligations_inr")) is not None]
    totals = {a.key: evidenced(ctx, v, a.key, explained) for a in earning}
    case_declared = sum(amount(a.values.get("monthly_obligations_inr")) or 0.0 for a in earning)
    case_evidenced = sum(e.amount for found, _ in totals.values() for e in found)
    for a in earning:
        out.append(_declared_for(ctx, rule, v, a, totals[a.key], allowed, case_declared, case_evidenced))
    return out


def _declared_for(ctx, rule, v: LapView, a, ev, allowed, case_declared, case_evidenced) -> Finding:
    found, bureau = ev
    declared = amount(a.values.get("monthly_obligations_inr")) or 0.0
    total = sum(e.amount for e in found)
    form = declared_side(f"INR {declared:,.0f} a month")
    form.value = declared
    sources = bureau.present or bool(v.everyones("bank_statement"))
    if not sources:
        return absent(v, rule, a.name, a.key, types=["consumer_bureau_report", "bank_statement"], sides=[form],
                      na=f"No bureau report or bank statement of {a.name} has been read yet.")
    evidence_side = _side("Instalments evidenced (bureau report and bank statements)", total,
                          [], differs=False, sources=[s for s in ("consumer_bureau_report", "bank_statement")])
    over = total > declared * (1 + allowed / 100)
    unread = bureau.present and not bureau.rows and not v.everyones("bank_statement")
    if not over:
        if unread:
            return _finding(ctx, rule, "incomplete", [form, evidence_side], a.name,
                            note=f"The accounts of {a.name}'s credit bureau report are not read yet.")
        return _finding(ctx, rule, "pass", [form, evidence_side], a.name,
                        note=f"The instalments evidenced are within {allowed:g}% of the {inr(declared)} declared.")
    if case_evidenced <= case_declared * (1 + allowed / 100):
        return _finding(ctx, rule, "pass", [form, evidence_side], a.name,
                        note="A loan evidenced here is declared under another applicant: the case's instalments agree.")
    others = _undeclared(ctx, found, _declared_lenders(v, a.key), declared, allowed)
    form.differs = evidence_side.differs = True
    rows = [(e.lender, [e.amount, e.source], e in others) for e in found]
    return _finding(ctx, rule, "fail", [form, evidence_side], a.name, detail=_rows(["Instalment", "Seen in"], rows),
                    name=a.name, declared=inr(declared), found=inr(total), variance=f"{_variance(declared, total):.0f}%",
                    lenders=join(f"{e.lender} {inr(e.amount)}" for e in others), count=str(len(others)))


def _undeclared(ctx: Context, found: list[Evidenced], listed: list[str], declared: float, allowed: float) -> list[Evidenced]:
    """The loans the declared figure leaves out: those the application form does not list; failing that, those left
    when the declared figure is taken to be the instalments of the loans it matches best (every subset is tried: an
    applicant has a few loans); failing that, all of them."""
    named = [e for e in found if not any(_same(ctx, e.lender, lender) for lender in listed)]
    if named and len(named) < len(found):
        return named
    for size in range(len(found), 0, -1):
        for chosen in combinations(found, size):
            if abs(sum(e.amount for e in chosen) - declared) <= declared * allowed / 100:
                rest = [e for e in found if e not in chosen]
                return rest or found
    return found


# --- XL-12: the outstanding of the loan taken over ---


def bt_outstanding(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v = view(ctx)
    if text(v.loan.get("case_type")) not in TAKEN_OVER:
        return [_finding(ctx, rule, "not_applicable", [], note="The case does not take over a loan.")]
    allowed = ctx.tol(rule.tolerance, 5.0)
    lender = text(v.loan.get("existing_lender"))
    declared = amount(v.loan.get("existing_outstanding_inr"))
    figures = []
    if declared:
        figures.append(("declared", declared, _side("Application form", declared, [], manual=True, sources=[])))
    for d in v.everyones("loan_statement"):
        stored, who = d.get("outstanding"), d.get("lender")
        if stored is not None and amount(stored.value) and (who is None or not lender or _same(ctx, text(who.value), lender)):
            figures.append(("statement", amount(stored.value), _side(
                v.label(d), amount(stored.value), d.evidence(stored), stored.manual, awaiting=stored.pending,
                field_ids=[stored.field_id], sources=["loan_statement"])))
    for a in v.applicants:
        for loan in bureau_loans(v, a.key).live:
            if _same(ctx, loan.lender, lender) and loan.balance:
                figures.append(("bureau", loan.balance, _side(
                    "Credit bureau report", loan.balance, loan.doc.evidence(*loan.cells[:1]),
                    sources=["consumer_bureau_report"])))
    if len(figures) < 2:
        return [absent(v, rule, "", CASE, types=["loan_statement", "consumer_bureau_report"],
                       sides=[s for *_, s in figures], na="Fewer than two sources state the outstanding of the loan taken over.",
                       unread="The outstanding of the loan taken over is not read from its statement or the bureau report yet.")]
    top = max(f[1] for f in figures)
    low = min(f[1] for f in figures)
    variance = _variance(top, low)
    over = variance > allowed
    sides = [s for *_, s in figures]
    for s in sides:
        s.differs = over
    fmt = dict(lender=lender, left=inr(top), right=inr(low), variance=f"{variance:.1f}%")
    if over:
        return [_finding(ctx, rule, "fail", sides, **fmt)]
    return [_finding(ctx, rule, "pass", sides, note=f"The outstanding agrees across the sources within {allowed:g}%.")]
