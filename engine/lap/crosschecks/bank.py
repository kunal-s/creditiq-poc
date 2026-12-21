"""What an applicant's own bank statements show, for the income checks: each credit with its date, narration and
account, the months the statements cover, and the account labels as engine/facts.py names them (so the cleansed
credits and the inferred instalments of the case can be told apart by applicant)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from ... import facts as facts_module
from ...contracts import Evidence
from ...util import month_add, parse_date
from .view import LapView


@dataclass(frozen=True)
class Credit:
    when: date | None
    amount: float
    narration: str
    account: str
    evidence: list[Evidence] = field(default_factory=list)


@dataclass
class Statements:
    """An applicant's bank statements."""

    docs: list[facts_module.Doc]
    credits: list[Credit]
    accounts: dict[str, set[tuple[int, int]]]
    """Each account's label ("Bank ·1234") and the months its statements cover."""

    @property
    def covered(self) -> set[tuple[int, int]]:
        """The months every account's statements cover."""
        return set.intersection(*self.accounts.values()) if self.accounts else set()


def _number(value) -> float:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def account_label(d: facts_module.Doc) -> str:
    bank = d.get("bank_name")
    last4 = d.get("account_number")
    return facts_module._account_label(str(bank.value) if bank else "Bank",
                                       facts_module._last4(last4.value if last4 else None))


def statements_of(v: LapView, key: str) -> Statements:
    docs = v.of(key, "bank_statement")
    credits: list[Credit] = []
    accounts: dict[str, set[tuple[int, int]]] = {}
    for d in docs:
        label = account_label(d)
        months = accounts.setdefault(label, set())
        start = parse_date(d.get("statement_period_start").value) if d.get("statement_period_start") else None
        end = parse_date(d.get("statement_period_end").value) if d.get("statement_period_end") else None
        if start and end:
            ym = (start.year, start.month)
            while ym <= (end.year, end.month):
                months.add(ym)
                ym = month_add(*ym, 1)
        for r in d.rows("transactions"):
            when = parse_date(r["date"].value) if r.get("date") else None
            if when and not (start and end):
                months.add((when.year, when.month))
            amount = _number(r["credit"].value) if r.get("credit") else 0.0
            if amount:
                credits.append(Credit(when, amount, str(r["description"].value) if r.get("description") else "",
                                      label, d.evidence(r.get("credit"), r.get("description"))))
    return Statements(docs, credits, accounts)
