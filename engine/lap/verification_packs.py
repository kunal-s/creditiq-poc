"""Loan against property: the pack for a verification task (L-15.3): the loan and the property or applicant it is
about, the documents that go to the agency and why, and the people's identifiers masked. A JSON document and a PDF
of the same; nothing is sent from the engine. Read-only toward the configuration (CLAUDE.md rule 4)."""

from __future__ import annotations

import re
import sqlite3

from ..contracts.lap_verification_packs import LapPackDocument, LapPackFact, LapVerificationPack
from ..exports import layout, pdf
from ..pipeline import effective_types
from .labels import mask_identifier, place, text
from .verification_config import VerificationConfig, load_verification_config, term_text
from .verifications import VerificationError, _amount, _form, sync
from . import rcu as rcu_sampling

_SENSITIVE = re.compile(r"phone|mobile|email|pan|aadhaar|account|contact", re.I)
LOAN_FACTS = (("loan_amount_inr", "Loan amount (INR)"), ("tenure_months", "Tenure (months)"))


def _masked(key: str, value: object) -> str:
    shown = text(value) if not isinstance(value, (int, float)) else str(value)
    return mask_identifier(shown) if _SENSITIVE.search(key) and shown else shown


def _scope_values(detail, scope: str) -> tuple[list[LapPackFact], list[LapPackFact]]:
    """(facts, contacts) of the property or applicant a task is about; identifiers and contact details masked."""
    row = next((a for a in detail.applicants if a.key == scope), None) or \
        next((p for p in detail.properties if p.key == scope), None)
    if row is None:
        return [], []
    facts, contacts = [], []
    for key, value in row.values.items():
        if value in (None, "", []):
            continue
        (contacts if _SENSITIVE.search(key) else facts).append(LapPackFact(label=key, value=_masked(key, value)))
    name = getattr(row, "name", None)
    if name:
        facts.insert(0, LapPackFact(label="name", value=name))
    return facts, contacts


def _documents(conn: sqlite3.Connection, config: VerificationConfig, case_id: str, task: sqlite3.Row,
               amount: int | None) -> tuple[list[LapPackDocument], bool]:
    if task["kind"] == "rcu":
        pack = rcu_sampling.pack(conn, config, case_id, task["id"], amount)
        picks = pack.picks if pack else []
        return [LapPackDocument(file_name=p.file_name, page_from=p.page_from, page_to=p.page_to, types=p.types,
                                reasons=[r.label for r in p.reasons]) for p in picks], \
            bool(pack and pack.status == "provisional")
    kind = config.kind(task["kind"])
    wanted = set(kind.pack_types if kind else [])
    rows = conn.execute("SELECT d.*, f.original_name FROM documents d JOIN files f ON f.id = d.file_id "
                        "WHERE d.case_id = ? AND d.status NOT IN ('duplicate', 'superseded') "
                        "ORDER BY f.original_name, d.page_from", (case_id,)).fetchall()
    return [LapPackDocument(file_name=r["original_name"], page_from=r["page_from"], page_to=r["page_to"],
                            types=effective_types(r)) for r in rows if wanted & set(effective_types(r))], False


def build(conn: sqlite3.Connection, case_id: str, task_id: str,
          config: VerificationConfig | None = None) -> LapVerificationPack:
    config = config or load_verification_config()
    sync(conn, case_id, config)
    task = conn.execute("SELECT * FROM lap_verifications WHERE id = ? AND case_id = ?", (task_id, case_id)).fetchone()
    if task is None:
        raise VerificationError(f"case {case_id!r} has no verification {task_id!r}", 404)
    detail = _form(conn, case_id)
    kind = config.kind(task["kind"])
    facts = [LapPackFact(label=label, value=str(detail.loan[key])) for key, label in LOAN_FACTS
             if detail.loan.get(key) not in (None, "")]
    scoped, contacts = _scope_values(detail, task["scope"])
    documents, provisional = _documents(conn, config, case_id, task, _amount(detail))
    return LapVerificationPack(
        case_id=case_id, task_id=task_id, kind=task["kind"], kind_label=term_text(kind.label) if kind else task["kind"],
        scope_label=task["scope_label"], facts=facts + scoped, contacts=contacts, documents=documents,
        provisional=provisional)


def _span(value: str) -> layout.Spans:
    return (layout.Span(layout.clean(value)),)


def render_pdf(pack: LapVerificationPack) -> bytes:
    """The pack as a PDF: what is asked, the loan and the property or applicant, the people's contacts (masked) and
    the documents with the reasons they were chosen."""
    blocks: list[layout.Block] = [layout.Title(
        text=pack.kind_label, facts=(("Appraisal", _span(pack.case_id)),
                                     ("For", _span(pack.scope_label or "The whole appraisal"))),
        note="This pack is a list of what to send. Nothing is sent from the system.")]

    def facts(title: str, items: list[LapPackFact]) -> None:
        if items:
            blocks.append(layout.Heading(title))
            blocks.append(layout.Table(columns=(), rows=tuple((_span(f.label), _span(f.value)) for f in items),
                                       widths=(0.35, 0.65), kind="facts"))

    facts("Loan and subject", pack.facts)
    facts("Contacts (masked)", pack.contacts)
    blocks.append(layout.Heading("Documents"))
    if pack.documents:
        blocks.append(layout.Table(
            columns=("File", "Pages", "Why"),
            rows=tuple((_span(d.file_name),
                        _span(str(d.page_from) if d.page_from == d.page_to else f"{d.page_from} to {d.page_to}"),
                        _span("; ".join(term_text(r) for r in d.reasons))) for d in pack.documents),
            widths=(0.5, 0.15, 0.35)))
    else:
        blocks.append(layout.Paragraph(_span("No documents on the appraisal yet."), style="note"))
    if pack.provisional:
        blocks.append(layout.Paragraph(_span("The rules that chose these documents are provisional."), style="note"))
    return pdf.render(layout.Document(
        title=f"{pack.kind_label} pack", subject=pack.case_id, header=f"{pack.kind_label} · {pack.case_id}",
        footer="Verification pack", as_of=None, blocks=tuple(blocks)))
