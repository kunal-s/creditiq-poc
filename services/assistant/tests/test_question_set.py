"""The question set (plan story 9.1) inside `npm run test:assistant`: its shape, and each question's tool calls run on
the recorded case through the real runner. Every tool must answer as expected, every identity number must be masked,
and the true figures from the pack's answer key must trace to the results. A question marked `known_gap` must still
fail its truth (the engine gap is open); when it starts to pass, the marker must go. The model's own answers are
scored by eval/run_eval.py against a running assistant (they need recordings, made with live calls)."""

import importlib.util
import json
from pathlib import Path

import pytest
import yaml

from assistant import config, numbers
from assistant.tools.inputs import problem

from .conftest import CONFIG
from .test_fixture_case import runner_for

HERE = Path(__file__).parent
SET = yaml.safe_load((HERE / "fixtures" / "questions.yaml").read_text())
CFG = config.load(CONFIG)
SPECS = {t.name: t for t in CFG.tools.tools}
_spec = importlib.util.spec_from_file_location("run_eval", HERE.parent / "eval" / "run_eval.py")
run_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run_eval)


def test_the_set_is_well_formed():
    qs = SET["questions"]
    ids = [q["id"] for q in qs]
    assert len(qs) >= 40 and len(ids) == len(set(ids)) and SET["case_id"] == "LAP-2026-000011"
    for i, q in enumerate(qs):
        assert q["expect"]["kind"] in {"answer", "cannot", "other_case", "error"}, q["id"]
        assert set(q.get("tools") or []) | set(q.get("any_tools") or []) <= set(SPECS), q["id"]
        if "after" in q:
            assert q["after"] in ids[:i], q["id"]
        for name, args in q.get("calls") or []:
            assert problem(SPECS[name].input_schema, args) is None, (q["id"], problem(SPECS[name].input_schema, args))
        if q.get("truth"):
            assert numbers.find(q["truth"]), q["id"]
    assert {q["area"] for q in qs} >= {"checklist", "lines", "ratios", "document", "series", "policy", "cross_checks",
                                       "conduct", "parties", "scope", "follow_up"}


@pytest.mark.parametrize("q", [q for q in SET["questions"] if q.get("calls")], ids=lambda q: q["id"])
async def test_each_question_on_the_recorded_case(cfg, q):
    r = await runner_for(cfg)
    batch = await r.run_round(1, [(f"c{i}", n, json.dumps(a)) for i, (n, a) in enumerate(q["calls"])])
    result, why, statuses = run_eval.score_tools(q, batch, cfg.runtime.notes)
    assert result == ("gap" if q.get("known_gap") else "pass"), (statuses, why)


def test_an_answer_is_scored_by_the_true_figures_it_covers():
    q = {"id": "t", "expect": {"kind": "answer"}, "truth": "₹3,39,10,000 in FY2025 and ₹27,48,300 in FY2026."}
    good = {"answer": "Revenue was 3.39 cr in FY2025; profit was 27.48 lakh in FY2026.", "confidence": "high"}
    bad = {"answer": "Revenue was 3.4 cr in FY2025; profit was 28 lakh in FY2026.", "confidence": "high"}
    assert run_eval.score(q, 200, good, "I can only")[0]
    ok, why = run_eval.score(q, 200, bad, "I can only")
    assert not ok and "true figures not in the answer" in why[0]


@pytest.mark.parametrize("text, full", [("XXXXX7745D", False), ("ACVPH7745D", True), ("acvph7745d", True), ("PAN XXXXX1234F", False)])
def test_the_scorer_tells_a_full_pan_from_a_masked_one(text, full):
    assert bool(run_eval.PAN.search(text)) is full


class _Call:
    def __init__(self, result):
        self.r_id, self.result = "R1", result


@pytest.mark.parametrize("result", [{"status": "error", "reason": "engine down"},
                                    {"status": "ok", "fields": {"pan": {"value": "ACVPH7745D"}}}])
def test_a_known_gap_never_hides_a_failed_call_or_an_unmasked_number(result):
    q = {"id": "t", "expect": {"kind": "answer"}, "truth": "₹33,10,400 in 2025-12.", "known_gap": "engine"}
    outcome, why, _ = run_eval.score_tools(q, [_Call(result)], CFG.runtime.notes)
    assert outcome == "fail" and why


@pytest.mark.parametrize("answer, ok", [("Revenue was 3.39 cr in FY2025 and 3.86 cr in FY2026.", True),
                                        ("FY2025: 3.39 cr; FY2026: 3.86 cr.", True),
                                        ("Revenue was 3.86 cr in FY2025 and 3.39 cr in FY2026.", False),
                                        ("Revenue was 3.39 cr and later 3.86 cr.", False)])
def test_an_answer_must_give_each_true_figure_for_its_own_year(answer, ok):
    missed = run_eval.uncovered("₹3,39,10,000 in FY2025 and ₹3,86,40,000 in FY2026.", answer)
    assert (missed == []) is ok
