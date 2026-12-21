"""Checks of the case as a whole (L-24.1 XL-22 and XL-24): whose documents and whose bank accounts are on the
case. Neither concerns one applicant, so the finding has no scope."""

from __future__ import annotations

from ...configstore.schema import CrossCheckRule
from ...contracts import Finding
from ...crosschecks import Context, _finding, _side
from ...names import same_by_parts, similarity
from ..business import is_organisation
from ..checklist import NAMES_SOMEONE_ELSE
from .view import join, view


def named_others(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v = view(ctx)
    if not v.docs:
        return [_finding(ctx, rule, "not_applicable", [], note="No document has been read yet.")]
    others = [d for d in v.docs if v.owners.get(d.id) == NAMES_SOMEONE_ELSE]
    if not others:
        return [_finding(ctx, rule, "pass", [],
                         note="Every document that names a person names someone on this application.")]
    by_file: dict[str, list] = {}
    for d in others:
        by_file.setdefault(v.file(d), []).append(d)
    sides = [_side(name, f"{len(docs)} document{'s' if len(docs) != 1 else ''}",
                   [e for d in docs[:3] for e in d.evidence()], differs=True,
                   sources=[t for d in docs for t in d.types[:1]])
             for name, docs in list(by_file.items())[:6]]
    return [_finding(ctx, rule, "fail", sides, files=join(by_file), n=str(len(others)))]


def bank_holders(ctx: Context, rule: CrossCheckRule) -> list[Finding]:
    v = view(ctx)
    threshold = ctx.tol(rule.tolerance, 0.85)
    statements = v.everyones("bank_statement")
    if not statements:
        return [_finding(ctx, rule, "not_applicable", [], note="No bank statement has been read yet.")]
    names = [a.name for a in v.applicants]
    keys = {a.key for a in v.applicants}
    stated = [(d, d.get("account_holder_name")) for d in statements]
    stated = [(d, s) for d, s in stated if s is not None]
    if not stated:
        return [_finding(ctx, rule, "incomplete", [], note="No bank statement shows its account holder yet.")]

    def stranger(d, holder: str) -> bool:
        # An account in the name of an applicant's business, already attributed to that applicant (by its GSTIN,
        # Udyam number or trade name), is the applicant's.
        if is_organisation(holder) and v.owners.get(d.id) in keys:
            return False
        return not names or max(max(similarity(holder, x), 1.0 if same_by_parts(holder, x) else 0.0)
                                for x in names) < threshold

    differ = [(d, str(s.value)) for d, s in stated if stranger(d, str(s.value))]
    sides = [_side(v.label(d), str(s.value), d.evidence(s), s.manual, awaiting=s.pending,
                   differs=stranger(d, str(s.value)), field_ids=[s.field_id], sources=d.types[:1])
             for d, s in stated[:6]]
    if differ:
        return [_finding(ctx, rule, "fail", sides, holders=join(n for _, n in differ),
                         files=join(v.file(d) for d, _ in differ))]
    return [_finding(ctx, rule, "pass", sides, note="Every bank statement is in the name of an applicant.")]
