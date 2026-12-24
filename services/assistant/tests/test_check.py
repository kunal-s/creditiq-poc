"""The check: which numbers trace, and the confidence it sets."""

import pytest

from assistant import config
from assistant.check import judge

from .conftest import CONFIG

TEXTS = config.load(CONFIG).runtime.notes

RESULTS = {
    "R1": {"ratio": "Current ratio", "years": {"FY2026": {"value": 1.34, "unit": "x"}, "FY2025": {"value": 1.21, "unit": "x"}}},
    "R2": {"lines": {"ebitda": {"FY2026": {"value": 7.0, "unit": "cr", "inr": 70_000_000, "docs": [{"doc": "D2", "page": 4}]}}},
           "missing": []},
    "R3": {"returns": {"count": 2, "amount": {"value": 0.03, "unit": "cr", "inr": 300_000}}, "share_pct": 41.0},
}


def run(answer, sources=("R1", "R2", "R3"), *, question="q", explanation="", **kw):
    final = {"answer": answer, "explanation": explanation, "sources": list(sources), "cannot_answer": False}
    return judge(final, RESULTS, question, None, limit_reached=kw.get("limit", False), partial=kw.get("partial", False), texts=TEXTS)


@pytest.mark.parametrize("answer", [
    "Current ratio 1.34 in FY2026 and 1.21 in FY2025.",
    "EBITDA was ₹7.00 cr (₹7,00,00,000) in FY2026, see D2 page 4.",
    "EBITDA was 700 lakh.",
    "Two cheques were returned: 2 returns worth 0.03 cr.",
    "The top customer has 41% of credits.",
    "1.3x",
])
def test_traced_answers_are_high(answer):
    assert run(answer).confidence == "high", run(answer)


@pytest.mark.parametrize("answer", [
    "Current ratio 1.21 in FY2026.",           # the other year's value
    "Current ratio 1.34%.",                    # x is never %
    "EBITDA was 7.10 cr.",
    "There were 3 returns.",                   # a small bare number traces only to a count
    "The top customer has 14% of credits.",
])
def test_untraced_answers_are_low(answer):
    assert run(answer).confidence == "low"


def test_notes_make_it_medium():
    assert run("Current ratio 1.34.", partial=True).confidence == "medium"
    assert run("Current ratio 1.34.", limit=True).confidence == "medium"
    v = run("Current ratio 1.34.", sources=["R2"])
    assert v.confidence == "medium" and v.notes[0] == TEXTS.other_source
    assert run("You said 2.5x; the ratio is 1.34.", question="is it 2.5x?").confidence == "medium"


def test_no_final_answer_is_low():
    assert judge(None, RESULTS, "q", None, limit_reached=False, partial=False, texts=TEXTS).confidence == "low"


def test_explanation_numbers_are_checked_too():
    assert run("It is fine.", explanation="Current assets 9.99 cr.").confidence == "low"


YEARS = {"R1": {"lines": {"revenue": {"FY2025": {"value": 3.39, "unit": "cr"}, "FY2026": {"value": 3.86, "unit": "cr"}},
                          "margin": {"FY2025": {"value": 7.2, "unit": "%"}, "FY2026": {"value": 7.1, "unit": "%"}}}}}


@pytest.mark.parametrize("answer, confidence", [
    ("Revenue was 3.39 cr in FY2025 and 3.86 cr in FY2026.", "high"),
    ("FY2025: 3.39 cr, FY2026: 3.86 cr.", "high"),
    ("In FY2026, revenue was 3.86 cr, up from 3.39 cr in FY2025.", "high"),
    ("Margin: 7.2% (FY 2024-25), 7.1% (FY 2025-26).", "high"),
    ("Revenue was 3.86 cr in FY2025 and 3.39 cr in FY2026.", "low"),
    ("FY2025: 3.86 cr, FY2026: 3.39 cr.", "low"),
    ("Revenue grew from 3.39 cr to 3.86 cr between FY2025 and FY2026.", "high"),
    ("Margin was 7.2% in FY2024.", "low"),
    ("Revenue was 3.39 cr and 3.86 cr in FY2025 and FY2026 respectively.", "high"),
    ("Revenue was 3.86 cr and 3.39 cr in FY2025 and FY2026 respectively.", "low"),
])
def test_numbers_must_belong_to_the_year_named(answer, confidence):
    final = {"answer": answer, "explanation": "", "sources": ["R1"], "cannot_answer": False}
    assert judge(final, YEARS, "q", None, limit_reached=False, partial=False, texts=TEXTS).confidence == confidence
