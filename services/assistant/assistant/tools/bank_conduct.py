"""get_bank_conduct: how the accounts were run (GET /api/cases/{id}/transactions/conduct, `BankConduct`). Limits are
told only through the engine's own flags and their severity; this tool invents no thresholds. Counterparty names are
cut to 60 characters, at most 5 per list (plan tool 8)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from ..engine_client import case_path
from . import ToolContext, engine_refusal, tool

# While the assessment is not open, the statements' months are read already; the conduct checks are not.
CONDUCT_NOT_OPEN = ("conduct checks wait for the assessment; monthly credits, debits and balances are in "
                    "get_monthly_series")
TOPICS = ("returns", "cash", "salary", "statutory", "promoter", "balances", "concentration", "round_trips", "flags")


def _sum(rows: list[dict], key: str) -> float:
    return sum(float(r.get(key) or 0) for r in rows)


def _share(part: float, whole: float) -> float | None:
    """Cash deposits as a share of gross credits, in %, to one decimal (as the engine gives each month's)."""
    if not whole:
        return None
    return float((Decimal(str(part)) / Decimal(str(whole)) * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


@tool("get_bank_conduct")
async def get_bank_conduct(ctx: ToolContext, args: dict) -> dict:
    read = await ctx.engine.get(case_path(ctx.case_id, "/transactions/conduct"))
    if (refusal := engine_refusal(read, CONDUCT_NOT_OPEN)):
        return refusal
    body = read.body or {}
    months = [m for m in body.get("months") or [] if isinstance(m, dict)]
    balances = [b for b in body.get("balances") or [] if isinstance(b, dict)]
    if not months and not balances:
        return {"status": "not_available", "reason": "no bank statement transactions have been read"}
    account = args.get("account")
    if account:
        endings = sorted({str(b.get("account") or "").replace(" ", "")[-4:] for b in balances} - {""})
        balances = [b for b in balances if str(b.get("account") or "").replace(" ", "").endswith(account)]
        if not balances:
            return {"status": "refused", "known": endings,
                    "reason": "call again without account for all accounts; no account on this case ends in those "
                              "digits"}
    topics = args.get("topics") or list(TOPICS)
    out: dict = {"months_covered": [m.get("month") for m in months][:24]}
    if account:
        out["note"] = "month totals cover all accounts; balances are for the account asked"
    if "returns" in topics:
        out["returns"] = {"count": sum(int(m.get("returns_count") or 0) for m in months),
                          "amount": ctx.amount(_sum(months, "returns_amount")),
                          "months": {m["month"]: {"count": m.get("returns_count"), "amount": ctx.amount(m.get("returns_amount"))}
                                     for m in months if m.get("returns_count")}}
    if "cash" in topics:
        cash, credits = _sum(months, "cash_deposits"), _sum(months, "credits")
        out["cash"] = {"deposits": ctx.amount(cash), "credits": ctx.amount(credits), "share_pct": _share(cash, credits),
                       "months": {m["month"]: {"deposits": ctx.amount(m.get("cash_deposits")),
                                               "share_pct": m.get("cash_share_pct")} for m in months}}
    if "salary" in topics:
        out["salary"] = {"total": ctx.amount(_sum(months, "salary")),
                         "months": {m["month"]: ctx.amount(m.get("salary")) for m in months if m.get("salary")}}
    if "statutory" in topics:
        out["statutory"] = {m["month"]: m.get("statutory") for m in months if m.get("statutory")}
        out["statutory_note"] = "the day of the month each tax was paid; whether it was late is in flags"
    if "promoter" in topics:
        out["promoter"] = {"in": ctx.amount(body.get("promoter_in")), "out": ctx.amount(body.get("promoter_out"))}
    if "balances" in topics:
        out["balances"] = {f"account ending {str(b.get('account') or '')[-4:]}": {
            m.get("month"): {"average": ctx.amount(m.get("average")), "minimum": ctx.amount(m.get("minimum")),
                             "month_end": ctx.amount(m.get("month_end"))} for m in b.get("months") or [] if isinstance(m, dict)}
            for b in balances}
    if "concentration" in topics:
        out["concentration"] = {
            "top1_pct": body.get("customer_top1_pct"), "top5_pct": body.get("customer_top5_pct"),
            "customers": [{"name": ctx.text(p.get("party"), name=True), "share_pct": p.get("share_pct")}
                          for p in (body.get("customers") or [])[:5] if isinstance(p, dict)],
            "suppliers": [{"name": ctx.text(p.get("party"), name=True), "share_pct": p.get("share_pct")}
                          for p in (body.get("suppliers") or [])[:5] if isinstance(p, dict)]}
    if "round_trips" in topics:
        trips = [t for t in body.get("round_trips") or [] if isinstance(t, dict)]
        out["round_trips"] = {"count": len(trips), "items": [
            {"party": ctx.text(t.get("party"), name=True), "in": ctx.amount(t.get("in_amount")),
             "out": ctx.amount(t.get("out_amount")), "docs": ctx.docs(t.get("evidence"), 2)} for t in trips[:5]]}
    flags = [f for f in body.get("flags") or [] if isinstance(f, dict)]
    if "flags" not in topics:
        # The engine's flags on a topic asked for come with it: asked about statutory dues alone, the tool gave the
        # day GST was paid (the 25th) without the flag that says it is due by the 20th, and the answer said "on time".
        stems = [t.rstrip("s") for t in topics]
        flags = [f for f in flags if any(st in str(f.get("kind") or "") for st in stems)]
    if "flags" in topics or flags:
        out["flags"] = [{"kind": f.get("kind"), "severity": f.get("severity"), "message": ctx.text(f.get("message")),
                         "month": f.get("month"), "docs": ctx.docs(f.get("evidence"), 2)} for f in flags]
    return out
