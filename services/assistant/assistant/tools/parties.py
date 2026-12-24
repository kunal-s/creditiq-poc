"""get_parties: the people and firms on the case (GET /api/cases/{id}/parties, `Party`) and, for a loan against
property, its applicants (GET /api/lap/cases/{id}). `kyc` is only "documents on file" or "none on file": the engine
does not work out whether KYC is complete or verified, and neither does this tool. PAN and DIN are always masked."""

from __future__ import annotations

from .. import masking
from ..engine_client import case_path
from . import ToolContext, engine_refusal, tool

SHARE_KEYS = ("shareholding_pct", "shareholding", "share_pct", "ownership_pct")
NOT_RECORDED = "no shareholding is recorded on this case"
# Asked for applicants, a loan against property also has co-applicants: they apply too, each with its own role.
ROLES = {"applicant": {"applicant", "co_applicant"}}


def _wanted(role: str | None, value: str | None) -> bool:
    return not role or value in ROLES.get(role, {role})


def _same(a: dict, b: dict) -> bool:
    return a.get("role") == b.get("role") and " ".join(str(a.get("name") or "").lower().split()) == " ".join(
        str(b.get("name") or "").lower().split())


@tool("get_parties")
async def get_parties(ctx: ToolContext, args: dict) -> dict:
    read = await ctx.engine.get(case_path(ctx.case_id, "/parties"))
    if (refusal := engine_refusal(read)):
        return refusal
    role = args.get("role")
    parties = []
    for p in read.body or []:
        if not isinstance(p, dict) or not _wanted(role, p.get("role")):
            continue
        docs = list(dict.fromkeys(ctx.card.d_of(d) for d in p.get("kyc_document_ids") or []))
        parties.append({"name": ctx.text(p.get("name"), name=True), "role": p.get("role"),
                        "pan": masking.by_name("pan", p.get("pan")), "din": masking.by_name("din", p.get("din")),
                        "kyc_docs": docs, "kyc": "documents on file" if docs else "none on file",
                        "shareholding_pct": None, "shareholding_note": NOT_RECORDED})
    if ctx.card.product == "lap":
        lap = await ctx.engine.get(f"/api/lap/cases/{ctx.case_id}")
        if lap.ok:
            for a in (lap.body or {}).get("applicants") or []:
                if not isinstance(a, dict) or not _wanted(role, a.get("role")):
                    continue
                values = a.get("values") or {}
                share = next((values.get(k) for k in SHARE_KEYS if values.get(k) not in (None, "")), None)
                entry = {"name": ctx.text(a.get("name"), name=True), "role": a.get("role"),
                         "role_label": ctx.text(a.get("role_label")), "profile": ctx.text(a.get("profile_label")),
                         "shareholding_pct": share, "shareholding_note": None if share is not None else NOT_RECORDED}
                same = next((q for q in parties if _same(q, entry)), None)
                if same is None:
                    parties.append({**entry, "source": "applicant"})
                else:                                    # the same person on the KYC list: one entry
                    parties[parties.index(same)] = {
                        **same, "role_label": entry["role_label"], "profile": entry["profile"],
                        "shareholding_pct": entry["shareholding_pct"], "shareholding_note": entry["shareholding_note"]}
    result: dict = {"parties": parties, "count": len(parties)}
    if not parties:
        result["status"] = "missing"
        result["reason"] = f"no {role.replace('_', ' ')} on this case" if role else "no parties recorded on this case"
    return result
