"""get_cross_check_results: the engine's cross-checks between documents (GET /api/cases/{id}/cross-verification),
keyed by rule id (stable across runs; never the finding id), with any decision already taken and never who took
it (plan tool 7). The tool never explains why two documents differ. It also gives the engine's name flags (GET
/api/review, kind "party"): personal documents whose printed name matches no party on the case, or another party
than the one they are filed under. These are raised when documents are read, before the cross-checks run, so "do
the names match?" has an answer while the assessment is not open."""

from __future__ import annotations

import asyncio
from urllib.parse import quote

from ..engine_client import Read, case_path
from ..numbers import rupees_text
from . import NOT_OPEN, ToolContext, engine_refusal, norm_name, tool

MAX_FLAGS = 12
FLAGS_NOTE = "documents whose printed name matches no party on this case, or another party, as flagged when read"


def _side(ctx: ToolContext, s: dict, money: bool = False) -> dict:
    # The engine's `differs` marks the side a failed check is about, not values that differ: for "property is not on
    # another appraisal" it marks the other appraisals that hold the same property. Passed on as "differs", it was
    # read as "the values differ" and the answer said the opposite of the check.
    # `says` puts each value beside its label: given as label and value apart, "the return and the form show
    # ₹29,40,000 and ₹26,14,550 respectively" came out the wrong way round.
    value, label = s.get("value"), ctx.text(s.get("label"))
    shown = ctx.text(value) if isinstance(value, str) else value
    side = {"label": label, "value": shown, "docs": ctx.docs(s.get("evidence")), "flagged": bool(s.get("differs"))}
    if label and shown is not None:
        if money and isinstance(shown, (int, float)) and not isinstance(shown, bool):
            # A check with a rupee gap compares rupees: written out with the display unit, as every other tool does
            # ("₹2,12,69,71,000 (212.70 cr)"). Given the grouped figure alone, the model wrote "₹21,26,97,100
            # (212.70 cr)": a digit lost in the regrouping.
            side["says"] = f"{label}: {ctx.amount(shown)['text']}"
        else:
            side["says"] = f"{label}: {_grouped(shown) if isinstance(shown, (int, float)) else shown}"
    return side


def _number(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _grouped(n: float) -> str:
    """A figure in Indian grouping, as the documents print it (26,14,550); not marked as rupees: no unit is given."""
    return f"{n:g}" if abs(n) < 1000 else str(rupees_text(n)).replace("₹", "")


def _stem(word: str) -> str:
    """'names' finds the title word 'name' and 'applicants' finds 'applicant'; 'address' stays as it is."""
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _entry(ctx: ToolContext, item: dict, f: dict) -> dict:
    decision = ((item.get("escalation") and "escalate") or (item.get("decision") or {}).get("decision") or "none")
    title = ctx.text(str(f.get("title") or ""))
    gaps = [g for g in f.get("gaps") or [] if isinstance(g, dict)]
    money = any(_number(g.get("amount")) for g in gaps)     # a gap in rupees: the sides it compares are rupees
    out = {
        "title": title, "area": f.get("area"), "outcome": f.get("outcome"),
        "severity": f.get("severity"), "blocking": bool(f.get("blocking")),
        "sides": [_side(ctx, s, money) for s in f.get("sides") or [] if isinstance(s, dict)],
        "gap": [{"label": ctx.text(g.get("label")), "amount": g.get("amount"), "pct": g.get("pct"),
                 "breached": bool(g.get("breached")),
                 **({"says": f"{ctx.text(g.get('label'))}: {ctx.amount(g['amount'])['text']}"
                             + (f", {g['pct']}%" if _number(g.get("pct")) else "")}
                    if _number(g.get("amount")) else {})} for g in gaps],
        "missing": [ctx.text(m) for m in f.get("missing") or []], "decision": decision}
    if f.get("outcome") == "fail" and title:
        # A check's title says what should hold. Failed "Property is not on another appraisal" (three other
        # appraisals hold the same property), the answer said the property details "do not match" them.
        out["means"] = f"this does not hold for the case: {title.split(' · ')[0]}"
    return out


def _is_open(entry: dict) -> bool:
    return entry["outcome"] == "fail" and entry["decision"] == "none"


async def _name_flags(ctx: ToolContext) -> list[dict]:
    """Each open name flag: the document's D-number and type, and what the engine says of it. The engine's summary
    starts with the file name ("x.pdf: NAME matches no party ..."); the file name is never sent, only what follows."""
    if not ctx.principal.can("review.read"):
        return []
    read = await ctx.engine.get(f"/api/review?case_id={quote(ctx.case_id, safe='')}")
    if not read.ok or not isinstance(read.body, list):
        return []
    out = []
    for item in read.body:
        if not isinstance(item, dict) or item.get("kind") != "party" or item.get("status") != "open":
            continue
        _, sep, said = str(item.get("summary") or "").partition(": ")
        if not sep or not said.strip():
            continue
        doc = ctx.card.by_d(ctx.card.d_of(str(item.get("ref") or "").partition(":")[2]))
        out.append({"doc": doc.d if doc else "other", "type": doc.label if doc else None, "flag": ctx.text(said)})
    return out[:MAX_FLAGS]


@tool("get_cross_check_results")
async def get_cross_check_results(ctx: ToolContext, args: dict) -> dict:
    read, flags = await asyncio.gather(ctx.engine.get(case_path(ctx.case_id, "/cross-verification")), _name_flags(ctx))
    if read.status == 409 and flags:            # no cross-checks yet, but the name flags are data
        return {"checks": {}, "checks_note": f"the cross-checks between documents run once the assessment is open; "
                                              f"{NOT_OPEN}", "name_flags": flags, "name_flags_note": FLAGS_NOTE}
    if (refusal := engine_refusal(read)):
        return refusal
    result = _checks(ctx, args, read)
    if flags:
        result.update(name_flags=flags, name_flags_note=FLAGS_NOTE)
    return result


def _checks(ctx: ToolContext, args: dict, read: Read) -> dict:
    asked = str(args.get("check") or "")
    wanted = norm_name(asked)
    words = [_stem(w) for w in asked.lower().split() if len(w) > 2]
    every: dict[str, dict] = {}
    named: dict[str, dict] = {}
    for item in (read.body or {}).get("items") or []:
        f = (item or {}).get("finding") or {}
        if not f.get("rule_id"):
            continue
        key, n = str(f["rule_id"]), 2
        while key in every:
            key, n = f"{f['rule_id']}#{n}", n + 1
        every[key] = _entry(ctx, item, f)
        if wanted and (wanted == norm_name(f["rule_id"]) or all(w in str(f.get("title") or "").lower() for w in words)):
            named[key] = every[key]
    if not every:
        if wanted:
            return {"checks": {}, "status": "missing", "reason": "no cross-checks on this case"}
        return {"checks": {}, "note": "no cross-checks on this case"}
    if wanted and not named:
        # A name that matches no title: every check in short, so the reader still sees what was checked.
        return {"checks": {k: {f: e[f] for f in ("title", "area", "outcome", "decision")} for k, e in every.items()},
                "checks_note": "call again with check set to a title below for its sides; none is named so, all are listed"}
    pool = named if wanted else every
    if not args.get("only_open"):
        if wanted:
            return {"checks": pool}
        # Every check at once: the failed ones in full and first, the rest in short. Given all in full, a case with
        # 27 checks was cut at the result limit, the failed turnover checks after the identity ones were lost, and
        # the answer said the promoter check was the only one that failed.
        full = {k: e for k, e in pool.items() if e["outcome"] == "fail"}
        short = {k: {f: e[f] for f in ("title", "area", "outcome", "decision")} for k, e in pool.items() if k not in full}
        return {"checks": {**full, **short},
                **({"checks_note": "failed checks in full; the rest in short (call again with check set to a title "
                                   "for its sides)"} if short and full else {})}
    opened = {k: e for k, e in pool.items() if _is_open(e)}
    if opened or not wanted:
        return {"checks": opened} if opened else {"checks": {}, "note": "no cross-check is failed and still open"}
    # "Do the names match?" asked as open checks only: the named checks all passed or were decided, so give them.
    return {"checks": pool, "note": "none of these is failed and still open; all that match are given"}
