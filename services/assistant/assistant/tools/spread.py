"""Reading the engine's spread (GET /api/cases/{id}/spread): its years, and its rows' cells by year. Cells are a list
in the same order as the columns. Shared by get_financial_lines and calculate_ratio."""

from __future__ import annotations

from decimal import Decimal

from ..years import Year, fy_name, years  # noqa: F401 - shared with the tools


def rows(spread: dict, kinds: tuple[str, ...]) -> dict[str, dict]:
    return {r["key"]: r for r in spread.get("rows") or [] if isinstance(r, dict) and r.get("kind") in kinds and r.get("key")}


def cell(row: dict, year: Year) -> dict:
    cells = row.get("cells") or []
    return cells[year.index] if year.index < len(cells) and isinstance(cells[year.index], dict) else {}


def line_values(spread: dict, year: Year) -> dict[str, Decimal]:
    """Every line and derived line with a value in that year, in rupees."""
    out = {}
    for key, row in rows(spread, ("line", "derived")).items():
        v = cell(row, year).get("value")
        if v is not None:
            out[key] = Decimal(str(v))
    return out


def not_on_file(absent: list[str], all_years: list[Year]) -> list[str]:
    """"FY2024: not on file; on file: FY2025, FY2026" for each year asked that is not on file."""
    held = ", ".join(dict.fromkeys(y.name.split(" ")[0] for y in all_years))
    return [f"{a}: not on file; on file: {held}" for a in absent]


def pick_years(all_years: list[Year], asked: list[str] | None) -> tuple[list[Year], list[str]]:
    """The years asked that are on file (all when none asked), and the ones that are not."""
    if not asked:
        return all_years, []
    found = [y for y in all_years if y.name.split(" ")[0] in asked]
    missing = [a for a in asked if not any(y.name.split(" ")[0] == a for y in all_years)]
    return found, missing
