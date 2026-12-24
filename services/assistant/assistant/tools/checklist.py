"""get_document_checklist: the case's checklist as the engine works it out (GET /api/cases/{id}/checklist,
`Readiness`). The status words are the engine's; "needed to submit" means blocking. How many items have each
status is counted here, over every item, so "what is still missing" is never read as "all the rest are done"."""

from __future__ import annotations

from ..engine_client import case_path
from . import ToolContext, engine_refusal, tool


@tool("get_document_checklist")
async def get_document_checklist(ctx: ToolContext, args: dict) -> dict:
    read = await ctx.engine.get(case_path(ctx.case_id, "/checklist"))
    if (refusal := engine_refusal(read)):
        return refusal
    body = read.body or {}
    counts: dict[str, int] = {}               # "missing_count": a key the check reads as a count
    for it in body.get("items") or []:
        key = f"{it.get('status')}_count"
        counts[key] = counts.get(key, 0) + 1
    wanted = set(args.get("status") or [])
    items = []
    for it in body.get("items") or []:
        if wanted and it.get("status") not in wanted:
            continue
        if args.get("blocking_only") and not it.get("blocking"):
            continue
        docs = list(dict.fromkeys(ctx.card.d_of(d) for d in it.get("document_ids") or []))
        items.append({"item": ctx.text(it.get("name")), "section": ctx.text(it.get("section")),
                      "status": it.get("status"), "blocking": bool(it.get("blocking")),
                      "basis": ctx.text(it.get("basis")), "docs": docs, "deficiency": ctx.text(it.get("deficiency"))})
    return {"items": items, "counts": counts,
            "not_applicable": [ctx.text(n.get("name")) for n in body.get("not_applicable") or [] if isinstance(n, dict)],
            # The engine's gate_pct is the mark to reach, not the share ready: passed on alone, it was given as "85% of
            # the documents received" on a case with every one received (score_pct 100).
            "ready_pct": body.get("score_pct"), "gate_needs_pct": body.get("gate_pct"), "gate_met": body.get("gate_met"),
            "blocking_open": body.get("blocking_open")}
