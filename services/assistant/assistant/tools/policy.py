"""get_policy_results: the bank's norms for the case and the case's outcome on each (GET /api/cases/{id}/policy,
`NormResult`), in the engine's words: pass is "meets", cannot_evaluate is "cannot_assess" (plan tool 6)."""

from __future__ import annotations

from ..engine_client import case_path
from . import ToolContext, closest, engine_refusal, norm_name, tool

OUTCOMES = {"pass": "meets", "deviation": "deviation", "cannot_evaluate": "cannot_assess", "not_applicable": "not_applicable"}


def _part(ctx: ToolContext, p: dict) -> dict:
    return {"label": ctx.text(p.get("label")), "required": ctx.text(p.get("threshold_text") or p.get("required")),
            "actual": ctx.text(p.get("actual_text") if p.get("actual_text") is not None else p.get("actual")),
            "outcome": OUTCOMES.get(str(p.get("outcome")), p.get("outcome")), "reason": ctx.text(p.get("reason")),
            "missing": [ctx.text(m) for m in p.get("missing") or []]}


# Words a model sends for "every norm" (["all"]); they filter nothing.
EVERY = {norm_name(w) for w in ("all", "all norms", "every", "every norm", "any", "*")}


@tool("get_policy_results")
async def get_policy_results(ctx: ToolContext, args: dict) -> dict:
    read = await ctx.engine.get(case_path(ctx.case_id, "/policy"))
    if (refusal := engine_refusal(read)):
        return refusal
    body = read.body or {}
    norms = [n for n in body.get("norms") or [] if isinstance(n, dict) and n.get("id")]
    if not norms:
        return {"status": "missing", "reason": "the bank's norms have not been assessed for this case, so no "
                                               "deviation can be shown or ruled out"}
    index = {}
    for n in norms:
        for name in (n.get("id"), n.get("label"), n.get("ratio")):
            if name:
                index.setdefault(norm_name(name), n["id"])
    wanted, missing = None, []
    asked_all = [a for a in args.get("norms") or [] if norm_name(a) in EVERY]
    if args.get("norms") and not asked_all:
        wanted = set()
        for asked in args["norms"]:
            nid = index.get(norm_name(asked))
            if nid:
                wanted.add(nid)
            else:
                missing.append(f"{asked}: not a norm of this case")
        if not wanted:
            # Told only "no such norm", a model answered that the case has no norms.
            return {"status": "refused", "reason": "no norm is named so; leave out norms to get every norm of this case",
                    "known": closest(args["norms"][0], [str(n.get("label") or n["id"]) for n in norms], 10)}
    out = {}
    for n in norms:
        if wanted is not None and n["id"] not in wanted:
            continue
        actual = n.get("actual_text") if n.get("actual_text") is not None else n.get("actual")
        item = {"label": ctx.text(n.get("label")), "required": ctx.text(n.get("threshold_text") or n.get("required")),
                "actual": ctx.text(actual), "unit": n.get("unit"),
                "outcome": OUTCOMES.get(str(n.get("outcome")), n.get("outcome")), "reason": ctx.text(n.get("reason")),
                "missing": [ctx.text(m) for m in n.get("missing") or []], "provisional": bool(n.get("provisional"))}
        if n.get("parts"):
            item["parts"] = [_part(ctx, p) for p in n["parts"] if isinstance(p, dict)]
        out[n["id"]] = item
    result = {"period": body.get("period"), "norms": out, "missing": missing}
    if wanted is not None and (others := [str(n.get("label") or n["id"]) for n in norms if n["id"] not in wanted]):
        # Given only the norms asked for, a model called the case's other norms "not norms of this case".
        result["other_norms"] = others
    return result
