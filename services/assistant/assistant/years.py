"""The engine's financial years, named one way: FY and the year the financial year ends ("FY2026" runs April 2025 to
March 2026), whatever form the engine's label takes. Used by the case card and the tools alike."""

from __future__ import annotations

import re
from dataclasses import dataclass

_RANGE = re.compile(r"((?:19|20)\d{2})\s*[-–/]\s*(\d{2,4})")
_SINGLE = re.compile(r"(?i)FY\s?'?(\d{4}|\d{2})\b")


def fy_name(fy: object) -> str:
    """The engine's year label ("FY 2024-25", "FY2025", "2024-25", "FY25") as FY and its end year: "FY2025" runs
    April 2024 to March 2025. A label not in any of those forms is kept as it is."""
    text = str(fy or "").strip()
    if (m := _RANGE.search(text)):
        end = m.group(2)
        return f"FY{end if len(end) == 4 else m.group(1)[:2] + end}"
    if (m := _SINGLE.search(text)):
        y = m.group(1)
        return f"FY{y if len(y) == 4 else '20' + y}"
    return text


@dataclass(frozen=True)
class Year:
    name: str        # FY2026, or "FY2026 provisional" when two columns share a year
    basis: str
    index: int
    label: str = ""  # the engine's own name for the year, such as "FY 2025-26"


def years(spread: dict) -> list[Year]:
    cols = spread.get("columns") or []
    counts: dict[str, int] = {}
    for c in cols:
        counts[fy_name(c.get("fy"))] = counts.get(fy_name(c.get("fy")), 0) + 1
    out = []
    for i, c in enumerate(cols):
        fy = fy_name(c.get("fy"))
        out.append(Year(fy if counts[fy] == 1 else f"{fy} {c.get('basis')}", str(c.get("basis")), i, str(c.get("fy") or "")))
    return out


def main_document(spread: dict, year: Year) -> str | None:
    """The engine id of the document most of a year's figures come from (its statement), or None. Its period says
    how many months a provisional year covers: the spread's column gives only the year it ends in."""
    counts: dict[str, int] = {}
    for r in spread.get("rows") or []:
        if not isinstance(r, dict) or r.get("kind") not in ("line", "derived"):
            continue
        cells = r.get("cells") or []
        c = cells[year.index] if year.index < len(cells) and isinstance(cells[year.index], dict) else {}
        for e in c.get("evidence") or []:
            if isinstance(e, dict) and e.get("document_id"):
                counts[str(e["document_id"])] = counts.get(str(e["document_id"]), 0) + 1
    return max(sorted(counts), key=lambda d: counts[d]) if counts else None
