"""The case card (plan 5.5): a short summary of the open case the agent always gets first, built by code from engine
reads for every turn. Names and counts only: never a figure value, document text, a file name, the borrower's name,
PAN, GSTIN, CIN, Udyam number, or the names of the people working the case. Documents get D-numbers in a fixed
order (document type order in the configuration, then period, then file, then page, then id), so the same documents
get the same numbers on every turn. A read the user may not make (403) leaves its part out; a read refused because
the assessment is not open (409) says so."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from decimal import Decimal


from . import masking
from .engine_client import EngineClient, Read, case_path
from .numbers import rupees_text, to_display
from .untrusted import clean
from .years import main_document
from .years import years as spread_years

NOT_OPEN = "assessment_not_open"
SKIP_STATUSES = {"superseded", "duplicate"}
STATUS_WORDS = {
    "extracted": "read", "accepted": "read",
    "in_review": "held for review", "in_exception": "held for review",
    "unclassified": "not identified",
    "received": "being read", "graded": "being read", "split": "being read", "classified": "being read",
}
PRODUCT_WORDS = {"bbg": "Business banking", "lap": "Loan against property"}
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@dataclass(frozen=True)
class CardDocument:
    d: str
    document_id: str
    type: str | None
    label: str
    period: str
    status: str
    engine_status: str
    start: str = ""            # the engine's period dates (ISO), when it has them
    end: str = ""


@dataclass
class Card:
    case_id: str
    product: str | None
    text: str
    documents: list[CardDocument] = field(default_factory=list)
    divisor: Decimal = Decimal(10_000_000)
    unit: str = "cr"
    assessment_open: bool = False

    def by_d(self, d: str) -> CardDocument | None:
        return next((doc for doc in self.documents if doc.d == d), None)

    def d_of(self, document_id: str | None) -> str:
        return next((doc.d for doc in self.documents if doc.document_id == document_id), "other")


def _month(iso: str | None) -> str | None:
    if not iso or len(iso) < 7:
        return None
    try:
        return f"{_MONTHS[int(iso[5:7]) - 1]} {iso[:4]}"
    except (ValueError, IndexError):
        return None


def period_text(period: dict | None) -> str:
    if not isinstance(period, dict):
        return ""
    a, b = _month(period.get("start")), _month(period.get("end"))
    if a and b:
        return a if a == b else f"{a}–{b}"
    return f"to {b}" if b else (f"from {a}" if a else "")


# The engine's key for a document of kind "year" or "period" (config/document_types.yaml `instance_key`), in the
# forms document processing writes or wrote: "AY 2025-26", "FY2025", "2025-26" (a return's year as printed), a month
# ("Sep 2026", "September 2025", or "Jul | 2026-27": July of financial year 2026-27), a quarter ("Apr-Jun 2025") or a
# year end ("2025-03-31"). Keys of other kinds (an account number, a person) never reach the card.
KEY_KINDS = ("year", "period")
AY_TYPES = ("income_tax_return",)     # documents whose bare year key is an assessment year
_BARE_YEARS = re.compile(r"^\d{4}-\d{2}$")
_KEY_MONTH = re.compile(r"(?i)^([a-z]{3,9})\.?\s*(?:\|\s*(\d{4})\s*[-/]\s*\d{2,4}|[\s,'-]+(\d{4}))$")
_KEY_QUARTER = re.compile(r"(?i)^([a-z]{3})\s*[-–]\s*([a-z]{3})\s+(\d{4})$")
_KEY_YEARS = re.compile(r"(?i)^(AY\s?)?(\d{4})\s*[-–/]\s*(\d{2})$")
_KEY_FY = re.compile(r"(?i)^FY\s?(\d{4})$")
_KEY_END = re.compile(r"^(\d{4})-(\d{2})-\d{2}$")
_MONTH_NO = {m.lower(): n for n, m in enumerate(_MONTHS, start=1)}


def key_period(kind: str | None, key: object) -> tuple[str, str]:
    """A document's year or month from its key, as text and as a sortable "YYYY-MM"; ("", "") when the key holds none
    (or is of a kind that may name a person or an account)."""
    if kind not in KEY_KINDS or not isinstance(key, str):
        return "", ""
    text = key.strip()
    if (m := _KEY_MONTH.match(text)) and (n := _MONTH_NO.get(m[1][:3].lower())):
        year = int(m[3]) if m[3] else int(m[2]) + (1 if n < 4 else 0)
        return f"{_MONTHS[n - 1]} {year}", f"{year}-{n:02d}"
    if (m := _KEY_QUARTER.match(text)) and (a := _MONTH_NO.get(m[1].lower())) and (b := _MONTH_NO.get(m[2].lower())):
        start = int(m[3]) - (1 if a > b else 0)
        return f"{_MONTHS[a - 1]} {start}–{_MONTHS[b - 1]} {m[3]}", f"{start}-{a:02d}"
    if (m := _KEY_YEARS.match(text)):
        return f"{'AY ' if m[1] else ''}{m[2]}-{m[3]}", f"{m[2]}-04"
    if (m := _KEY_FY.match(text)):
        return f"FY{m[1]}", f"{int(m[1]) - 1}-04"
    if (m := _KEY_END.match(text)) and 1 <= int(m[2]) <= 12:
        return f"to {_MONTHS[int(m[2]) - 1]} {m[1]}", f"{m[1]}-{m[2]}"
    return "", ""


def _key_kinds(*reads: Read) -> dict[str, str]:
    out: dict[str, str] = {}
    for r in reads:
        body = r.body if r.ok else None
        items = body.get("types") if isinstance(body, dict) else body
        for t in items or []:
            if isinstance(t, dict) and t.get("id") and t.get("instance_key"):
                out.setdefault(str(t["id"]), str(t["instance_key"]))
    return out


def _labels(*reads: Read) -> dict[str, str]:
    out: dict[str, str] = {}
    for r in reads:
        body = r.body if r.ok else None
        items = body.get("types") if isinstance(body, dict) else body
        for t in items or []:
            if isinstance(t, dict) and t.get("id"):
                out.setdefault(str(t["id"]), str(t.get("name") or t.get("label") or t["id"]))
    return out


def _order(*reads: Read) -> dict[str, int]:
    order: dict[str, int] = {}
    for r in reads:
        body = r.body if r.ok else None
        items = body.get("types") if isinstance(body, dict) else body
        for t in items or []:
            if isinstance(t, dict) and t.get("id"):
                order.setdefault(str(t["id"]), len(order))
    return order


def documents(docs: list[dict], labels: dict[str, str], order: dict[str, int], limit: int,
              kinds: dict[str, str] | None = None) -> list[CardDocument]:
    kept = [d for d in docs if isinstance(d, dict) and d.get("id") and d.get("status") not in SKIP_STATUSES]
    kinds = kinds or {}

    def type_of(d: dict) -> str | None:
        types = ((d.get("classification") or {}).get("types")) or []
        return str(types[0]) if types else None

    def when(d: dict) -> tuple[str, str, str]:
        """The period as text, and its start and end to sort by: the period's dates, else the key's year or month."""
        period = d.get("period") or {}
        if period.get("start") or period.get("end"):
            return period_text(period), period.get("start") or "", period.get("end") or ""
        text, start = key_period(kinds.get(type_of(d) or ""), d.get("instance_key"))
        if type_of(d) in AY_TYPES and _BARE_YEARS.match(text):
            # A tax return's "2025-26" is its assessment year (FY2024-25's income). Shown bare, "the AY2026-27
            # return" was read off the one marked 2025-26, and an older year's figure was given.
            text = f"AY {text}"
        return text, start, start

    def key(d: dict) -> tuple:
        t = type_of(d)
        _, start, end = when(d)
        return (order.get(t, len(order)) if t else len(order) + 1, t or "", start, end, str(d.get("file_id") or ""),
                int(d.get("page_from") or 0), str(d["id"]))

    out = []
    for n, d in enumerate(sorted(kept, key=key), start=1):
        t = type_of(d)
        label = clean(labels.get(t, t.replace("_", " ").capitalize()) if t else "Unidentified document", limit)
        period = d.get("period") or {}
        out.append(CardDocument(f"D{n}", str(d["id"]), t, masking.sweep(label or ""), when(d)[0],
                                STATUS_WORDS.get(str(d.get("status")), "being read"), str(d.get("status")),
                                str(period.get("start") or ""), str(period.get("end") or "")))
    return out


def _option_label(meta: Read, key: str, value: str | None) -> str | None:
    if not value:
        return None
    for o in (meta.body or {}).get(key, []) if meta.ok and isinstance(meta.body, dict) else []:
        if isinstance(o, dict) and o.get("id") == value:
            return str(o.get("label") or value)
    return value.replace("_", " ")


async def build(engine: EngineClient, case: dict, permissions: frozenset[str], *, max_documents: int,
                max_label: int) -> Card:
    """The card for `case` (the engine's CaseDetail, already read and visible to the user)."""
    case_id = str(case["id"])
    product = (case.get("product") or None)
    can = permissions.__contains__
    skip = Read(403)

    async def read(path: str, permission: str) -> Read:
        return await engine.get(path) if can(permission) else skip

    (meta, unit, types, lap_types, docs, spread, policy, xv, parties, lap) = await asyncio.gather(
        engine.get("/api/meta"),
        engine.get("/api/config/display-unit"),
        engine.get("/api/config/document-types"),
        read("/api/lap/document-types", "case.read") if product == "lap" else _none(),
        read(case_path(case_id, "/documents"), "case.read"),
        read(case_path(case_id, "/spread"), "output.read"),
        read(case_path(case_id, "/policy"), "finding.read"),
        read(case_path(case_id, "/cross-verification"), "finding.read"),
        read(case_path(case_id, "/parties"), "case.read"),
        read(f"/api/lap/cases/{case_id}", "case.read") if product == "lap" else _none(),
    )
    divisor, suffix = Decimal(10_000_000), "cr"
    if unit.ok and isinstance(unit.body, dict) and unit.body.get("divisor"):
        divisor = Decimal(str(unit.body["divisor"]))
        suffix = (unit.body.get("suffix") or "").strip() or "rupees"

    lines = [f"Case:      {case_id} · {_product_label(meta, product)}"]
    constitution = _option_label(meta, "constitutions", case.get("constitution"))
    if constitution:
        lines.append(f"Borrower:  {clean(constitution, max_label)}")
    amount = to_display(case.get("amount_inr"), divisor) if case.get("amount_inr") else None
    as_of = case.get("as_of")
    this_year = as_of_year(as_of)
    lines.append(f"As of:     {as_of or 'not set'}" + (f" (in {this_year})" if this_year else "")
                 + (f"        Amount asked: {rupees_text(case.get('amount_inr'))} ({amount} {suffix.strip()})"
                    if amount is not None else ""))
    facilities = [label for f in case.get("facilities") or [] if isinstance(f, str)
                  and (label := _option_label(meta, "facilities", f))]
    if facilities:
        # Without it, "what cash credit limit is asked for?" was answered "not given": the amount asked is the case's.
        lines.append(f"Facilities: {clean(', '.join(facilities), max_label * 2)}"
                     + ("   (the amount asked is for these together)" if len(facilities) > 1 else ""))
    if lap.ok and isinstance(lap.body, dict):
        # A count alone was read as "the names are not known": the names come from get_parties.
        lines.append(f"Applicants: {len(lap.body.get('applicants') or [])} (names and roles: get_parties)")

    card_docs: list[CardDocument] = []
    if docs.ok and isinstance(docs.body, list):
        card_docs = documents(docs.body, _labels(types, lap_types), _order(types, lap_types), max_label,
                              _key_kinds(types, lap_types))

    def year_text(y) -> str:
        """"FY2027 provisional (Apr 2026–Sep 2026)": a provisional year may cover only some months."""
        text = f"{y.name.split(' ')[0]} {y.basis}"
        if y.basis != "audited":
            doc = next((d for d in card_docs if d.document_id == main_document(spread.body, y)), None)
            if doc is not None and doc.period:
                # Told only its months, the model gave this year's first half as "next year".
                so_far = "; this year so far" if this_year and y.name.split(" ")[0] == this_year else ""
                text += f" ({doc.period}{so_far})"
        return text

    assessment_open = bool(case.get("assessment_opened_at"))
    not_open = any(r.status == 409 for r in (spread, policy, xv)) or not assessment_open
    if not_open:
        # Said with what can still be read: told only "not open", the model gave up on figures the documents print.
        lines.append("Financial figures: the assessment is not open yet, so no reviewed figures, ratios, norms or "
                     "cross-checks; each document's own figures can be read with get_document_fields")
    elif spread.ok:
        on_file = spread_years(spread.body)
        years = ", ".join(year_text(y) for y in on_file)
        # Rules alone did not stop "next year" being answered with this year's provisional months.
        upcoming = next_year(this_year)
        ahead = (f"   Next year ({upcoming}): no figures, nothing projected"
                 if upcoming and not any(y.basis == "projected" for y in on_file) else "")
        lines.append(f"Years:     {years or 'no financial years read yet'}{ahead}")
    elif spread.status not in (403,):
        lines.append("Years:     not available just now")

    if docs.ok and isinstance(docs.body, list):
        lines.append(f"Documents ({len(card_docs)}):")
        for doc in card_docs[:max_documents]:
            lines.append(f"  {doc.d:<4}{doc.label:<34}{doc.period:<20}{doc.status}".rstrip())
        if len(card_docs) > max_documents:
            lines.append(f"  and {len(card_docs) - max_documents} more")
        if not card_docs:
            lines.append("  none on file yet")
    elif docs.status != 403:
        lines.append("Documents: not available just now")

    if spread.ok and not not_open:
        rows = spread.body.get("rows") or []
        held = [r["key"] for r in rows if r.get("kind") in ("line", "derived") and any(
            (c or {}).get("value") is not None for c in r.get("cells") or [])]
        lines.append("Lines we hold (names only):")
        lines.append("  " + (", ".join(held) if held else "none yet"))
        ratios = sum(1 for r in rows if r.get("kind") == "ratio")
        counts = [f"Ratios on the spread: {ratios}"]
    else:
        counts = []
    if policy.ok and not not_open:
        counts.append(f"Norms: {len((policy.body or {}).get('norms') or [])}")
    if xv.ok and not not_open:
        counts.append(f"Cross-checks: {len((xv.body or {}).get('items') or [])}")
    if parties.ok and isinstance(parties.body, list):
        counts.append(f"Parties: {len(parties.body)}")
    if counts:
        lines.append("   ".join(counts))
    text = masking.sweep("\n".join(lines))
    return Card(case_id, product, text, card_docs, divisor, suffix, assessment_open and not not_open)


def as_of_year(as_of: str | None) -> str | None:
    """The financial year of the case's as-of date: 2026-12-07 is in FY2027 (April 2026 to March 2027)."""
    m = re.match(r"^(\d{4})-(\d{2})", str(as_of or ""))
    if not m:
        return None
    year, month = int(m[1]), int(m[2])
    return f"FY{year + 1 if month >= 4 else year}"


def next_year(this_year: str | None) -> str | None:
    """The financial year after the as-of date's: FY2027 -> FY2028."""
    return f"FY{int(this_year[2:]) + 1}" if this_year else None


def _product_label(meta: Read, product: str | None) -> str:
    if not product:
        return "product not set"
    for p in (meta.body or {}).get("products", []) if meta.ok and isinstance(meta.body, dict) else []:
        if isinstance(p, dict) and p.get("id") == product and p.get("label"):
            return str(p["label"])
    return PRODUCT_WORDS.get(product, product)


async def _none() -> Read:
    return Read(404)


