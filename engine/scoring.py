"""The cross-verification report of a case store: what each check found on each case, the bank credits by
category, the entities the facts resolved and the model calls made. Run before a change as the baseline and
after it to compare (review doc §5.2, "What each epic reports").

The report only reads what a case refresh records; with `refresh` it first refreshes each case as the
pipeline does after a publish (pipeline.refresh_case), without a model client, so no model is called. It is
meant for a test copy of the data root, never the team's own.
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from pathlib import Path

from . import cases, db, facts, pipeline, reads
from .configstore import reader
from .util import now_iso

OUTCOMES = ("pass", "fail", "incomplete", "not_applicable", "error")


def _findings(conn: sqlite3.Connection, case_id: str) -> dict:
    found = reads.findings(conn, case_id)
    decided = {r["ref"]: r["decision"] for r in conn.execute(
        "SELECT ref, decision FROM review_items WHERE case_id = ? AND kind = 'finding' AND status = 'decided'",
        (case_id,))}
    checks: dict[str, dict] = {}
    for f in found:
        c = checks.setdefault(f.rule_id, {"title": f.title, "outcomes": Counter(), "failed_scopes": []})
        c["outcomes"][f.outcome] += 1
        if f.outcome == "fail":
            c["failed_scopes"].append(f.scope or "")
    for c in checks.values():
        c["outcomes"] = dict(c["outcomes"])
    failed = [f for f in found if f.outcome == "fail"]
    decisions = Counter(decided.get(f"finding:{f.id}") or "open" for f in failed)
    return {
        "outcomes": dict(Counter(f.outcome for f in found)),
        "checks": dict(sorted(checks.items())),
        "decisions": {"accepted": decisions.get("confirm", 0), "dismissed": decisions.get("waive", 0),
                      "open": decisions.get("open", 0)},
    }


def _bank(conn: sqlite3.Connection, case_facts) -> dict:
    by_category = {r["category"]: {"count": r["n"], "amount": round(r["amount"] or 0, 2)} for r in conn.execute(
        """SELECT category, COUNT(*) AS n, SUM(credit) AS amount FROM txn_class
           WHERE case_id = ? AND credit > 0 GROUP BY category ORDER BY category""", (case_facts.case_id,))}
    by_status = {f"{r['method']}:{r['status']}": r["n"] for r in conn.execute(
        "SELECT method, status, COUNT(*) AS n FROM txn_class WHERE case_id = ? GROUP BY method, status",
        (case_facts.case_id,))}
    credits = case_facts.credits
    return {
        "credits_by_category": by_category,
        "rows_by_method_status": by_status,
        "gross": round(sum(a.gross for a in credits), 2),
        "excluded": round(sum(a.excluded for a in credits), 2),
        "business": round(sum(a.net for a in credits), 2),
        "unsettled": round(sum(a.unsettled for a in credits), 2),
        "unsettled_count": sum(a.unsettled_count for a in credits),
    }


def _entities(case_facts) -> dict:
    lenders: dict[str, list[str]] = {}
    for f in case_facts.facilities:
        lenders.setdefault(f.source, []).append(f.lender)
    if case_facts.obligations:
        lenders["bank instalments"] = [o.lender for o in case_facts.obligations]
    return {
        "lenders": {k: sorted(set(v)) for k, v in sorted(lenders.items())},
        "accounts": [{"account": a.label, "declared": a.declared, "statement": a.has_statement, "sources": a.sources}
                     for a in sorted(case_facts.accounts, key=lambda a: a.label)],
        "persons": {p.label: sorted(p.names) for p in case_facts.persons},
    }


def _model_calls(conn: sqlite3.Connection, case_id: str) -> dict:
    return {f"{r['service']}:{r['source']}": r["n"] for r in conn.execute(
        "SELECT service, source, COUNT(*) AS n FROM model_log WHERE case_ref = ? GROUP BY service, source",
        (case_id,))}


def case_report(conn: sqlite3.Connection, root: Path, case_id: str, *, refresh: bool) -> dict:
    """One case's report. A case that cannot be refreshed or read is reported with its error."""
    out: dict = {"case_id": case_id}
    try:
        if refresh:
            pipeline.refresh_case(conn, root, case_id)
        case = cases.get_case(conn, case_id)
        if case is None:
            return {**out, "error": "no such case"}
        out.update(product=case.product, as_of=case.as_of)
        case_facts = facts.compute(conn, root, case)
        out.update(findings=_findings(conn, case_id), bank=_bank(conn, case_facts),
                   entities=_entities(case_facts), model_calls=_model_calls(conn, case_id))
    except Exception as e:  # one case must not stop the report; its error is part of it
        out["error"] = f"{type(e).__name__}: {e}"
    return out


def report(root: Path, *, refresh: bool, label: str, only: list[str] | None = None) -> dict:
    """The report of every case in the store (or the `only` ones)."""
    conn = db.connect(root)
    try:
        ids = [c.id for c in cases.list_cases(conn) if not only or c.id in only]
        per_case = [case_report(conn, root, i, refresh=refresh) for i in ids]
    finally:
        conn.close()
    totals: Counter = Counter()
    per_check: dict[str, Counter] = {}
    for c in per_case:
        for outcome, n in (c.get("findings") or {}).get("outcomes", {}).items():
            totals[outcome] += n
        for rule, check in (c.get("findings") or {}).get("checks", {}).items():
            per_check.setdefault(rule, Counter()).update(check["outcomes"])
    return {
        "label": label,
        "at": now_iso(),
        "data_root": str(root),
        "config_version": reader.published_version(root)["version"],
        "refreshed": refresh,
        "cases": len(per_case),
        "errors": {c["case_id"]: c["error"] for c in per_case if "error" in c},
        "outcomes": dict(totals),
        "per_check": {k: dict(v) for k, v in sorted(per_check.items())},
        "per_case": per_case,
    }


def compare(base: dict, new: dict) -> list[str]:
    """What moved between two reports, one line each: outcome totals, each check's outcomes, and per case the
    business credits and the failing checks."""
    lines: list[str] = []

    def delta(name: str, a: dict, b: dict) -> None:
        for k in sorted(set(a) | set(b)):
            if a.get(k, 0) != b.get(k, 0):
                lines.append(f"{name} {k}: {a.get(k, 0)} -> {b.get(k, 0)}")

    delta("total", base.get("outcomes", {}), new.get("outcomes", {}))
    for rule in sorted(set(base.get("per_check", {})) | set(new.get("per_check", {}))):
        delta(rule, base.get("per_check", {}).get(rule, {}), new.get("per_check", {}).get(rule, {}))
    old_cases = {c["case_id"]: c for c in base.get("per_case", [])}
    for c in new.get("per_case", []):
        o = old_cases.get(c["case_id"], {})
        ob, nb = (o.get("bank") or {}).get("business"), (c.get("bank") or {}).get("business")
        if ob != nb:
            lines.append(f"{c['case_id']} business credits: {ob} -> {nb}")
        of = {r for r, ch in ((o.get("findings") or {}).get("checks") or {}).items() if ch["outcomes"].get("fail")}
        nf = {r for r, ch in ((c.get("findings") or {}).get("checks") or {}).items() if ch["outcomes"].get("fail")}
        for r in sorted(nf - of):
            lines.append(f"{c['case_id']} now fails {r}")
        for r in sorted(of - nf):
            lines.append(f"{c['case_id']} no longer fails {r}")
        if c.get("error") != o.get("error"):
            lines.append(f"{c['case_id']} error: {o.get('error')} -> {c.get('error')}")
    return lines
