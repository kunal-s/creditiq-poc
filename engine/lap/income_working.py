"""What every income program of a loan against property case reads, and the working it builds
(docs/lap-functional-requirements.md L-20.2, L-20.3).

A program's working is its input figures, each with the document and page it was read from; its configured
factors, each with its configuration key and value; the arithmetic, line by line; and what is not on file for it to
be worked out. The documents are those the cross-checks attribute to each applicant (engine/lap/crosschecks/view.py),
so a figure here is the figure the checks compare."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .. import facts as facts_module
from ..configstore.lap_income_schema import LapIncomeSection
from ..configstore.schema import StatementsSection
from ..contracts import Evidence
from ..contracts.lap_income import IncomeFactor, IncomeFigure, IncomeProgram, IncomeStep
from ..crosschecks import Context
from .crosschecks.view import LapView
from .verification_config import term_text

inr = facts_module.inr
KEY = "lap_income_programs"
MONTHS_PER_YEAR = 12
PERCENT = 100
NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


@dataclass
class IncomeEnv:
    """The case as the programs read it: the cross-checks' context and view, the programs' configuration, the
    statements' line configuration and the case's fixed as-of date (CLAUDE.md rule 5)."""

    ctx: Context
    v: LapView
    cfg: LapIncomeSection
    lines: StatementsSection
    as_of: date


def number(value: object) -> float | None:
    """A printed amount: "1,23,456.00", "INR 12,000", "45,000.00 Cr"."""
    if value in (None, ""):
        return None
    found = NUMBER.search(str(value))
    return float(found[0].replace(",", "")) if found else None


def factor_text(value: float, unit: str) -> str:
    if unit == "pct":
        return f"{value:g}%"
    if unit == "months":
        return f"{int(value)} month" if value == 1 else f"{int(value)} months"
    if unit == "years":
        return f"{int(value)} year" if value == 1 else f"{int(value)} years"
    return f"{value:g}"


@dataclass
class Working:
    """A program's working as it is built: figures, factors and the arithmetic, then the result."""

    id: str
    label_key: str
    formula: str
    measure: str = "income"
    figures: list[IncomeFigure] = field(default_factory=list)
    factors: list[IncomeFactor] = field(default_factory=list)
    steps: list[IncomeStep] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    awaiting: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def figure(self, label: str, value: float | None, *, document: str | None = None,
               evidence: list[Evidence] | None = None, pending: bool = False, manual: bool = False,
               words: str | None = None) -> None:
        self.figures.append(IncomeFigure(label=label, value=value, text=words if words is not None else inr(value),
                                         document=document, evidence=evidence or [], awaiting_review=pending,
                                         relies_on_manual=manual))
        if pending and document and document not in self.awaiting:
            self.awaiting.append(document)

    def stored(self, v: LapView, doc: facts_module.Doc, label: str, stored: facts_module.Value | None,
               value: float | None) -> None:
        """A figure a document states, with its page and review state."""
        self.figure(label, value, document=v.label(doc), evidence=doc.evidence(stored),
                    pending=bool(stored and stored.pending), manual=bool(stored and stored.manual))

    def line(self, v: LapView, doc: facts_module.Doc, label: str, line) -> None:
        """A figure read as a statement line (engine/statements.py `Line`)."""
        self.figure(label, line.value, document=v.label(doc), evidence=line.evidence, pending=line.pending,
                    manual=line.manual)

    def factor(self, path: str, label: str, setting, unit: str) -> float:
        """A configured factor: shown with its key, and its value given back for the arithmetic."""
        value = float(setting.value)
        self.factors.append(IncomeFactor(key=f"{KEY}.{path}", label=label, value=value,
                                         text=factor_text(value, unit), provisional=setting.status == "provisional"))
        return value

    def step(self, label: str, value: float) -> float:
        self.steps.append(IncomeStep(label=label, value=round(value, 2), text=inr(value)))
        return value

    def result(self, monthly: float | None = None) -> IncomeProgram:
        """The program: worked out when nothing is missing and a monthly figure was reached."""
        done = monthly is not None and not self.missing
        value = round(monthly, 2) if done and monthly is not None else None
        return IncomeProgram(id=self.id, label=term_text(self.label_key), measure=self.measure,  # type: ignore[arg-type]
                             status="computed" if done else "incomplete", monthly=value,
                             monthly_text=inr(value) if value is not None else None, formula=self.formula,
                             figures=self.figures, factors=self.factors, steps=self.steps if done else [],
                             missing=self.missing, awaiting=self.awaiting, notes=self.notes)


def ay_label(start: int) -> str:
    """An assessment year as returns print it: AY 2025-26."""
    return f"AY {start}-{(start + 1) % 100:02d}"


def fy_label(end_year: int) -> str:
    """A financial year ending in March of this year: FY 2024-25."""
    return f"FY {end_year - 1}-{end_year % 100:02d}"
