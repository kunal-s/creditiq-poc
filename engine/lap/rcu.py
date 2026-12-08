"""Loan against property: which of a case's documents go to risk containment (RCU), and why (L-15.2).

By rule (config/lap_verifications.yaml `rcu.rules`): a share of the case's documents of some types, at least a
minimum, when the loan amount is in the rule's band. Then the risk additions: a document whose file's integrity
check asks for review, one that is not what its label said, one on the differing side of a failed cross-check
finding. A document picked more than once carries every reason. The choice inside a rule is ordered by
sha256(case id + document id), so it does not depend on the order the files were uploaded in.

The pack is fixed when the RCU task is initiated (table lap_verification_packs); documents the same rules pick
afterwards show as "added since initiation". Provisional until the bank's risk containment policy gives its own.
Read-only toward the configuration: never imports the configuration writer (CLAUDE.md rule 4).
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from dataclasses import dataclass, field

from ..contracts.lap_verifications import LapRcuPack, LapRcuPick, LapRcuReason
from ..db import log_decision
from ..pipeline import effective_types
from ..util import now_iso
from .verification_config import VerificationConfig

FROZEN = "lap.rcu.pack_frozen"
INTEGRITY = "lap.verifications.rcu.risk.integrity"
LABEL_MISMATCH = "lap.verifications.rcu.risk.label_mismatch"
FAILED_FINDING = "lap.verifications.rcu.risk.failed_finding"


@dataclass
class _Doc:
    id: str
    file_name: str
    page_from: int
    page_to: int
    types: list[str]
    integrity: str | None
    label_mismatch: bool
    reasons: list[LapRcuReason] = field(default_factory=list)


def order_key(case_id: str, document_id: str) -> str:
    """The deterministic order: sha256(case id + document id)."""
    return hashlib.sha256((case_id + document_id).encode()).hexdigest()


def _documents(conn: sqlite3.Connection, config: VerificationConfig, case_id: str) -> list[_Doc]:
    """The case's documents the unit is asked about: every document but the verification reports themselves."""
    reports = {t for k in config.kinds if k.report for t in k.report.types}
    out = []
    for r in conn.execute(
            "SELECT d.*, f.original_name, f.integrity_recommendation FROM documents d JOIN files f ON f.id = d.file_id "
            "WHERE d.case_id = ? AND d.status NOT IN ('duplicate', 'superseded')", (case_id,)):
        types = effective_types(r)
        if types and not set(types) <= reports:
            out.append(_Doc(r["id"], r["original_name"], r["page_from"], r["page_to"], types,
                            r["integrity_recommendation"], bool(r["label_mismatch"])))
    return sorted(out, key=lambda d: order_key(case_id, d.id))


def _differing_documents(conn: sqlite3.Connection, case_id: str) -> dict[str, str]:
    """document id -> the title of a failed finding on whose differing side the document stands."""
    found: dict[str, str] = {}
    for f in conn.execute("SELECT title, sides FROM findings WHERE case_id = ? AND outcome = 'fail'", (case_id,)):
        for side in json.loads(f["sides"] or "[]"):
            if not side.get("differs"):
                continue
            for fid in side.get("field_ids") or []:
                row = conn.execute("SELECT document_id FROM field_values WHERE id = ?", (fid,)).fetchone()
                if row:
                    found.setdefault(row["document_id"], f["title"])
    return found


def sample(conn: sqlite3.Connection, config: VerificationConfig, case_id: str,
           amount_inr: int | None) -> list[LapRcuPick]:
    """The documents to send, each with all its reasons, in the deterministic order."""
    rcu = config.rcu
    if rcu is None:
        return []
    docs = _documents(conn, config, case_id)
    for rule in rcu.rules:
        if not rule.applies(amount_inr):
            continue
        matching = [d for d in docs if set(d.types) & set(rule.types)]
        if not matching:
            continue
        take = min(len(matching), max(rule.minimum, math.ceil(round(rule.share * len(matching), 9))))
        for d in matching[:take]:
            d.reasons.append(LapRcuReason(code=rule.id, label=rule.label))
    differing = _differing_documents(conn, case_id) if rcu.risk.failed_finding else {}
    for d in docs:
        if d.integrity and d.integrity in rcu.risk.integrity:
            d.reasons.append(LapRcuReason(code="integrity", label=INTEGRITY, detail=d.integrity))
        if rcu.risk.label_mismatch and d.label_mismatch:
            d.reasons.append(LapRcuReason(code="label_mismatch", label=LABEL_MISMATCH))
        if d.id in differing:
            d.reasons.append(LapRcuReason(code="failed_finding", label=FAILED_FINDING, detail=differing[d.id]))
    return [LapRcuPick(document_id=d.id, file_name=d.file_name, page_from=d.page_from, page_to=d.page_to,
                       types=d.types, reasons=d.reasons) for d in docs if d.reasons]


def frozen(conn: sqlite3.Connection, task_id: str) -> tuple[str, list[LapRcuPick]] | None:
    row = conn.execute("SELECT frozen_at, picks FROM lap_verification_packs WHERE task_id = ?", (task_id,)).fetchone()
    if row is None:
        return None
    return row["frozen_at"], [LapRcuPick.model_validate(p) for p in json.loads(row["picks"])]


def pack(conn: sqlite3.Connection, config: VerificationConfig, case_id: str, task_id: str,
         amount_inr: int | None) -> LapRcuPack | None:
    """The task's pack: fixed once initiated (with what the rules pick now beyond it marked), else as the
    rules pick now."""
    if config.rcu is None:
        return None
    now = sample(conn, config, case_id, amount_inr)
    kept = frozen(conn, task_id)
    if kept is None:
        return LapRcuPack(status=config.rcu.status, picks=now)
    at, picks = kept
    have = {p.document_id for p in picks}
    added = [p.model_copy(update={"added_since_initiation": True}) for p in now if p.document_id not in have]
    return LapRcuPack(status=config.rcu.status, frozen_at=at, picks=picks + added)


def freeze(conn: sqlite3.Connection, config: VerificationConfig, case_id: str, task_id: str, amount_inr: int | None,
           actor: str) -> bool:
    """Fix the pack as the rules pick it now. Once: False when it is already fixed. The caller holds the
    transaction."""
    if config.rcu is None or frozen(conn, task_id) is not None:
        return False
    picks = sample(conn, config, case_id, amount_inr)
    at = now_iso()
    conn.execute("INSERT INTO lap_verification_packs (task_id, case_id, frozen_at, frozen_by, picks) "
                 "VALUES (?, ?, ?, ?, ?)", (task_id, case_id, at, actor,
                                            json.dumps([p.model_dump() for p in picks])))
    log_decision(conn, at=at, actor=actor, case_id=case_id, action=FROZEN,
                 detail=json.dumps({"task_id": task_id, "documents": [p.document_id for p in picks]}))
    return True
