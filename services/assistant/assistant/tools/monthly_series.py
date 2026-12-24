"""get_monthly_series: month by month figures for one bank statement (credits, debits, month-end balance, from the
document's own months: GET .../documents/{id}/content `months.rows`) or the case's GST returns (sales, from
GET /api/cases/{id}/facts `months`), with the first and last month, the change, the lowest and highest month, and the
total (an average for a balance) worked out here with Decimal (plan tool 4). A second stretch of months
(`compare_from`, `compare_to`) gets its own total and the change between the two, so a quarter is never added up by
the model. Months come from the data, never from today's date. A month with no
figure is listed as missing, never zero."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

from ..engine_client import case_path
from . import ToolContext, engine_refusal, tool

BANK_MEASURES = {"credits": "credits", "debits": "debits", "balance": "closing_balance"}


# Words a name may carry or drop: titles and company endings ("Pvt Ltd" against "Private Limited").
_NAME_NOISE = {"mr", "mrs", "ms", "miss", "dr", "smt", "shri", "sri", "ms/", "m/s", "pvt", "private", "ltd",
               "limited", "llp", "co", "company", "the"}
NOT_A_PARTY = ("the holder is no party on this case: never call it the applicant's, the co-applicant's or the "
               "borrower's statement")
MAYBE_A_PARTY = "not named as a party, but shares a name with the {roles}: maybe their firm; name the holder"


def _words(name: object) -> frozenset[str]:
    return frozenset(w for w in re.findall(r"[a-z/]+", str(name or "").lower()) if len(w) > 1 and w not in _NAME_NOISE)


async def _party_roles(ctx: ToolContext, holder: str) -> tuple[list[str], list[str]] | None:
    """The roles of the parties whose name is the holder's (all its words), and of those that only share a word with
    it (maybe their firm); None when the case has no parties or the holder no name."""
    names: list[tuple[object, object]] = []
    case = await ctx.engine.get(case_path(ctx.case_id, ""))
    if case.ok and isinstance(case.body, dict) and case.body.get("borrower"):
        names.append((case.body["borrower"], "borrower"))
    parties = await ctx.engine.get(case_path(ctx.case_id, "/parties"))
    if parties.ok and isinstance(parties.body, list):
        names += [(p.get("name"), p.get("role")) for p in parties.body if isinstance(p, dict)]
    if ctx.card.product == "lap":
        lap = await ctx.engine.get(f"/api/lap/cases/{ctx.case_id}")
        if lap.ok and isinstance(lap.body, dict):
            names += [(a.get("name"), a.get("role")) for a in lap.body.get("applicants") or [] if isinstance(a, dict)]
    held = _words(holder)
    if not names or not held:
        return None
    roles = sorted({str(role) for name, role in names if role and (w := _words(name)) and (w <= held or held <= w)})
    near = sorted({str(role) for name, role in names if role and _words(name) & held})
    return roles, near


async def _holder_party(ctx: ToolContext, holder: str) -> dict:
    """Which party on the case holds the statement, by the words of the names, so "the applicant's balance" is never
    read off another person's account. The model, told the holder and the parties apart, still mixed them up."""
    found = await _party_roles(ctx, holder)
    if found is None:
        return {}
    roles, near = found
    if not roles:
        # "Hiremath Hardware and Electricals" shares "hiremath" with the applicant: likely the applicant's own firm,
        # which the engine does not record, so it is neither the applicant's statement nor "no party's"
        if near:
            return {"holder_maybe": MAYBE_A_PARTY.format(roles=" or ".join(near))}
        return {"holder_note": NOT_A_PARTY}
    return {"holder_role": roles[0] if len(roles) == 1 else roles}


async def _party_statement(ctx: ToolContext, party: str, named: str | None) -> str | dict:
    """The statement of the party asked for ("the applicant's balance"), by its printed holder: its D-number, or a
    refusal that lists whose each statement is. Left to pick, a model gave a non-party's statement as the
    applicant's, though the tool said whose it was."""
    statements = [d for d in ctx.card.documents if "bank_statement" in (d.type or "")]
    held, maybe = [], []
    for d in statements:
        read = await ctx.engine.get(case_path(ctx.case_id, f"/documents/{d.document_id}/content"))
        holder = _holder_of(read.body) if read.ok else None
        found = await _party_roles(ctx, holder) if holder else None
        if found and party in found[0]:
            held.append(d.d)
        elif found and party in found[1]:
            maybe.append(d.d)
    mine = held or maybe
    if named and named in mine:
        return named
    who = party.replace("_", "-")
    if named:
        return {"status": "refused", "reason": f"{named} is not the {who}'s statement; the {who}'s: "
                                               f"{', '.join(mine) or 'none on file'}",
                "statements": [await _listed(ctx, d) for d in statements]}
    if len(mine) == 1:
        return mine[0]
    if not mine:
        return {"status": "missing", "reason": f"no bank statement of the {who} is on file: say so; never give "
                                               f"another person's statement as the {who}'s",
                "statements": [await _listed(ctx, d) for d in statements]}
    return {"status": "refused", "reason": f"the {who} has several statements: name one in `document`, or give each",
            "statements": [await _listed(ctx, d) for d in statements if d.d in mine]}


def _holder_of(body: object) -> str | None:
    return next((f.get("value") for f in (body or {}).get("fields") or []
                 if isinstance(f, dict) and f.get("field") == "account_holder_name" and f.get("value")), None) \
        if isinstance(body, dict) else None


async def _listed(ctx: ToolContext, d) -> dict:
    """One statement in the list given when none is named: its period, holder and the holder's role on the case."""
    item: dict = {"doc": d.d, "period": d.period or "period not read"}
    read = await ctx.engine.get(case_path(ctx.case_id, f"/documents/{d.document_id}/content"))
    if read.ok and (holder := _holder_of(read.body)):
        item["holder"] = ctx.text(holder, name=True)
        item.update(await _holder_party(ctx, holder))
    return item


def _next(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    return f"{y + (m == 12)}-{(m % 12) + 1:02d}"


def _gaps(months: list[str]) -> list[str]:
    out = []
    for a, b in zip(months, months[1:]):
        m = _next(a)
        while m < b and len(out) < 60:
            out.append(m)
            m = _next(m)
    return out


@tool("get_monthly_series")
async def get_monthly_series(ctx: ToolContext, args: dict) -> dict:
    source, measure = args["source"], args["measure"]
    lo, hi = args.get("from"), args.get("to")
    if lo and hi and lo > hi:
        return {"status": "refused", "reason": "`from` is after `to`"}
    if source == "bank":
        if measure not in BANK_MEASURES:
            return {"status": "refused", "reason": "for a bank statement the measure is credits, debits or balance"}
        if args.get("party"):
            picked = await _party_statement(ctx, args["party"], args.get("document"))
            if isinstance(picked, dict):
                return picked
            args = {**args, "document": picked}
        if not args.get("document"):
            # Asked with no statement named, it once answered "cannot: the statement number was not given" to "bank
            # credits in 2024". One statement is simply read; several are listed with their periods, so a stretch
            # none of them covers is answered as "not on file".
            statements = [d for d in ctx.card.documents if "bank_statement" in (d.type or "")]
            if len(statements) != 1:      # each result string is cut to 120 characters: the list goes apart
                # Each with its holder and the holder's role on the case: listed by D-number and period only, "the
                # applicant's closing balance" was answered "cannot: not clear which statement is the applicant's".
                return {"status": "refused",
                        "reason": "name a statement in `document`: pick by its holder; months none covers are not on file",
                        "statements": [await _listed(ctx, d) for d in statements]}
            args = {**args, "document": statements[0].d}
        doc = ctx.card.by_d(args["document"])
        if doc is None:
            return {"status": "refused", "reason": f"{args['document']} is not a document on this case"}
        if "bank_statement" not in (doc.type or ""):
            return {"status": "refused", "reason": f"{doc.d} is not a bank statement"}
        read = await ctx.engine.get(case_path(ctx.case_id, f"/documents/{doc.document_id}/content"))
        if (refusal := engine_refusal(read)):
            return refusal
        rows = ((read.body or {}).get("months") or {}).get("rows") or []
        points, notes = {}, []
        for r in rows:
            if not isinstance(r, dict) or not r.get("month"):
                continue
            field = BANK_MEASURES[measure]
            page = r.get("closing_page") if measure == "balance" else r.get("first_page")
            points[str(r["month"])[:7]] = (r.get(field), [{"doc": doc.d, "page": page}] if page else [{"doc": doc.d}])
            if r.get("status") == "not_confirmed" and "some months are not confirmed yet" not in notes:
                notes.append("some months are not confirmed yet")
        label = doc.d
        # Whose statement it is, as printed on it: "the applicant's closing balance" must not be read off the
        # co-applicant's account.
        holder = _holder_of(read.body)
    else:
        if args.get("document") or args.get("party"):
            return {"status": "refused",
                    "reason": "GST sales are read from all the case's GST returns; leave out `document` and `party`"}
        if measure != "sales":
            return {"status": "refused", "reason": "for GST the measure is sales"}
        read = await ctx.engine.get(case_path(ctx.case_id, "/facts"))
        if (refusal := engine_refusal(read)):
            return refusal
        points, notes = {}, []
        for r in (read.body or {}).get("months") or []:
            if not isinstance(r, dict) or not r.get("month"):
                continue
            points[str(r["month"])[:7]] = (r.get("gst"), ctx.docs(r.get("gst_evidence")))
            if r.get("awaiting_review") and "some months are awaiting review" not in notes:
                notes.append("some months are awaiting review")
        label = holder = None
    if not points:
        return {"status": "not_available", "reason": "no months have been read"}
    on_file = sorted(points)
    if (lo and lo < on_file[0]) or (hi and hi > on_file[-1]):
        notes.append(f"cut to the months on file, {on_file[0]} to {on_file[-1]}")
    months, missing = _window(ctx, points, lo, hi, source)
    if months is not None and (part := _part_only(lo, hi, months)):
        notes.append(part)
    if months is None:
        return {"status": "missing", "reason": f"no months on file in that range; on file: {on_file[0]} to {on_file[-1]}"}
    result: dict = {"source": source, "measure": measure, "unit": ctx.card.unit, "months": months,
                    "missing_months": missing, "notes": notes}
    if label:
        result["document"] = label
    if holder:
        result["holder"] = ctx.text(holder, name=True)
        result.update(await _holder_party(ctx, holder))
    if not months:
        result["status"] = "missing"
        return result
    have = sorted(months)
    first, last = have[0], have[-1]
    a, b = Decimal(str(months[first]["inr"])), Decimal(str(months[last]["inr"]))
    result.update(first=first, last=last,
                  lowest=min(have, key=lambda k: Decimal(str(months[k]["inr"]))),
                  highest=max(have, key=lambda k: Decimal(str(months[k]["inr"]))))
    if a == 0:
        result["change_pct"] = None
        result["change_note"] = "first month is zero"
    else:
        result["change_pct"] = _pct(b, a)
        # Read as one year against another, -1.2% once came out as "FY2026 (4 months) against FY2027 (8 months)".
        result["change_is"] = f"the last month ({last}) against the first ({first}) only"
    result.update(_summary(ctx, measure, months, missing))
    if args.get("compare_from") or args.get("compare_to"):
        result.update(_compare(ctx, args, points, source, measure, result))
    return result


def _window(ctx: ToolContext, points: dict, lo: str | None, hi: str | None, source: str) -> tuple[dict | None, list]:
    """The months on file from `lo` to `hi` with a figure, and those without one; None when none is on file."""
    picked = [m for m in sorted(points) if (not lo or m >= lo) and (not hi or m <= hi)]
    if not picked:
        return None, []
    months, missing = {}, []
    for m in picked:
        value, docs = points[m]
        if value is None:
            missing.append(f"{m}: no GST figure read" if source == "gst" else f"{m}: no figure")
            continue
        months[m] = {**ctx.amount(value), "docs": docs}
    return months, missing + [f"{m}: no figure" for m in _gaps(picked)]


MONTHS_IN_YEAR = 12


def _part_only(lo: str | None, hi: str | None, months: dict) -> str | None:
    """A stretch asked (a quarter) of which only some months have a figure. Told only "months with no figure are left
    out", a model gave December 2025 alone as "debits in the last quarter of 2025"."""
    if not (lo and hi and months):
        return None
    asked, m = [], lo
    while m <= hi and len(asked) <= 60:
        asked.append(m)
        m = _next(m)
    if len(months) >= len(asked):
        return None
    have = ", ".join(sorted(months))
    return (f"only {len(months)} of the {len(asked)} months asked ({lo} to {hi}) have a figure ({have}): the answer "
            f"itself must say the figure is for those months only, never for the whole stretch")


def _pct(new: Decimal, old: Decimal) -> float:
    return float(((new - old) / abs(old) * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _summary(ctx: ToolContext, measure: str, months: dict, missing: list) -> dict:
    """Money in or out adds up over the months (a total); a month-end balance does not (an average)."""
    values = [Decimal(str(m["inr"])) for m in months.values()]
    if measure == "balance":
        out = {"average": ctx.amount(float((sum(values) / len(values)).quantize(Decimal("1"), ROUND_HALF_UP)))}
    else:
        out = {"total": ctx.amount(float(sum(values)))}
        years: dict[str, list[Decimal]] = {}
        for month, m in months.items():                    # "2025-04" is in FY2026 (April 2025 to March 2026)
            y, mo = int(month[:4]), int(month[5:7])
            years.setdefault(f"FY{y + 1 if mo >= 4 else y}", []).append(Decimal(str(m["inr"])))
        out["by_year"] = {fy: {"months": len(v), **ctx.amount(float(sum(v)))} for fy, v in sorted(years.items())}
        if any(len(v) < MONTHS_IN_YEAR for v in years.values()):
            out["by_year_note"] = ("a year with fewer than 12 months here is only part of it: never set its total "
                                   "against another year's")
    out["months_counted"] = len(values)
    if missing:
        out["summary_note"] = "months with no figure are left out"
    return out


def _compare(ctx: ToolContext, args: dict, points: dict, source: str, measure: str, result: dict) -> dict:
    """A second stretch of months, its own total (or average) and the change to the stretch asked first."""
    lo, hi = args.get("compare_from"), args.get("compare_to")
    if lo and hi and lo > hi:
        return {"compare": {"status": "refused", "reason": "`compare_from` is after `compare_to`"}}
    months, missing = _window(ctx, points, lo, hi, source)
    if not months:
        on_file = sorted(points)
        return {"compare": {"status": "missing", "from": lo, "to": hi, "missing_months": missing,
                            "reason": f"no figures in that range; on file: {on_file[0]} to {on_file[-1]}"}}
    other = _summary(ctx, measure, months, missing)
    out: dict = {"compare": {"from": lo or min(months), "to": hi or max(months), "months": months,
                             "missing_months": missing, **other}}
    if (part := _part_only(lo, hi, months)):
        out["compare"]["note"] = part
    key = "average" if measure == "balance" else "total"
    old, new = Decimal(str(other[key]["inr"])), Decimal(str(result[key]["inr"]))
    out["change_from_compare_pct"] = None if old == 0 else _pct(new, old)
    return out
