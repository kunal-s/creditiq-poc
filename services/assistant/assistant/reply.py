"""The reply of a turn (plan 5.3): the answer and its explanation as plain text, the sources expanded from R-ids to
documents and pages, the confidence with its notes or warning, the tools used and the rounds."""

from __future__ import annotations

from .check import Verdict
from .tools import Runner


def _items(obj, out: list[dict], limit: int = 10) -> None:
    if len(out) >= limit:
        return
    if isinstance(obj, dict):
        if isinstance(obj.get("doc"), str):
            item = {"document": obj["doc"], "page": obj.get("page")}
            if item not in out:
                out.append(item)
        if isinstance(obj.get("document"), str) and obj["document"].startswith("D"):
            item = {"document": obj["document"], "page": None}
            if not any(i["document"] == item["document"] for i in out):
                out.append(item)
        if isinstance(obj.get("docs"), list):
            for d in obj["docs"]:
                if isinstance(d, str):
                    item = {"document": d, "page": None}
                    if item not in out:
                        out.append(item)
        for v in obj.values():
            _items(v, out, limit)
    elif isinstance(obj, list):
        for v in obj:
            _items(v, out, limit)


def _named(item: dict, runner: Runner) -> dict:
    """A source item with its document's engine id, label and period from the case card, so a screen can open it."""
    doc = runner.ctx.card.by_d(item["document"])
    if doc is None:
        return item
    return {**item, "document_id": doc.document_id, "label": doc.label, "period": doc.period}


def sources(final: dict, runner: Runner) -> list[dict]:
    tools = {c.r_id: c.name for c in runner.calls if not c.repeat_of}
    out = []
    for r in final.get("sources") or []:
        if r not in runner.results:
            continue
        items: list[dict] = []
        _items(runner.results[r], items)
        out.append({"ref": r, "tool": tools.get(r),
                    "items": [_named(i, runner) for i in items if i["document"] != "other"]})
    return out


def build(*, chat_id: str, message_id: str, case: dict, product: str | None, final: dict, verdict: Verdict,
          runner: Runner | None, rounds: int, low_warning: str) -> dict:
    tools_used = list(dict.fromkeys(c.name for c in runner.calls if c.ran)) if runner else []
    return {
        "chat_id": chat_id, "message_id": message_id,
        "case": {"id": case["id"], "product": (product or "").upper() or None, "label": f"Asking about {case['id']}"},
        "answer": final["answer"], "explanation": final.get("explanation") or "",
        "cannot_answer": bool(final.get("cannot_answer")),
        "sources": sources(final, runner) if runner else [],
        "confidence": verdict.confidence, "notes": verdict.notes if verdict.confidence == "medium" else [],
        "warning": low_warning if verdict.confidence == "low" else None,
        "tools_used": tools_used, "rounds": rounds,
    }
