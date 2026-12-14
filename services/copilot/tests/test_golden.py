"""The golden set replays from recorded model answers: no key, no network, the same outcome every run."""

import json

import pytest
import yaml

from copilot.config import load_dir
from copilot.store import Store
from tests import golden

CFG = load_dir(golden.ROOT / "config")
SPEC = golden.load()
ALL = [(cases.stem, case) for cases, _ in golden.SETS for case in golden.load(cases)["cases"]]


@pytest.mark.parametrize("name,case", ALL, ids=lambda v: v if isinstance(v, str) else v["id"])
async def test_case_behaves_as_expected(name, case, monkeypatch):
    monkeypatch.delenv(CFG.llm.api_key_env, raising=False)
    cases_file, recordings_file = next(s for s in golden.SETS if s[0].stem == name)
    spec = golden.load(cases_file)
    store = Store(":memory:")
    for r in json.loads(recordings_file.read_text()):
        store.put_llm_call(r["request_key"], r["model"], golden.NOW(), r["request"], r["response"])
    try:
        res, trace = await golden.run_case(CFG, spec, case, store, "replay")
    except Exception as e:
        pytest.fail(f"{type(e).__name__}: {e}. A prompt, example or tool description changed? Re-record: scripts/record_golden.py --write")
    assert golden.problems(CFG, case, res, trace) == []


def test_every_question_suggested_for_a_chosen_document_is_answered_for_a_document_of_that_kind():
    # The panel offers the chosen document's type's list (terminology/rbl.yaml assistant.documentSuggestions), the
    # default list for another type and the notIdentified one for a document of no type: each question is a case here,
    # asked of a document of that kind, and the replay test holds it to an answer.
    terms = yaml.safe_load((golden.ROOT.parent.parent / "terminology" / "rbl.yaml").read_text())
    lists = terms["assistant"]["documentSuggestions"]
    assert {"default", "notIdentified"} <= set(lists)

    def kind(host) -> str | None:
        if not isinstance(host, dict) or "identified" not in host:  # a case-wide answer, asked with a document chosen
            return None
        if not host["identified"]:
            return "notIdentified"
        return host["types"][0] if host["types"][0] in lists else "default"

    answered = {(kind(SPEC["hosts"][c["host"]["rows"]]), c["say"]) for c in SPEC["cases"]
                if c["context"].get("document_id") and isinstance(c["say"], str)
                and c["expect"]["terminal"] == "answer" and c["expect"].get("use_case")}
    assert [(k, q) for k, qs in lists.items() for q in qs if (k, q) not in answered] == []


def test_every_use_case_has_positive_cases_and_every_expectation_names_a_real_use_case():
    covered = {c["expect"].get("use_case") for c in SPEC["cases"] if c["expect"]["terminal"] in ("answer", "confirm")}
    assert {u.id for u in CFG.registry.use_cases} <= covered
    named = {c["expect"]["use_case"] for c in SPEC["cases"] if c["expect"].get("use_case")}
    assert named <= {u.id for u in CFG.registry.use_cases}
    assert len({c["id"] for c in SPEC["cases"]}) == len(SPEC["cases"])
