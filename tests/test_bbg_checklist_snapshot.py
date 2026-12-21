"""TC-L25: the business-banking checklist stays exactly as it was when Loan against property is added.

For every constitution a business-banking case can carry (config/app.yaml `constitutions`) and every
combination of what sets a checklist attribute (each facility asked for, and term loan with cash
credit; the amount at and above the MPBF limit; collateral; existing facilities declared; each case
type), the items the case is asked for are compared with a recording made from the configuration as
it stood before LAP existed. Each item is recorded with what decides its status and its share of the
score: section, blocking, weight, coverage rule, constitutions, required attributes and the document
types that satisfy it; the taxonomy's section weights and gate thresholds are recorded too.

A normal run never rewrites the recording. After a deliberate change to the business-banking
checklist, record it again with

    UPDATE_BBG_CHECKLIST_SNAPSHOT=1 .venv/bin/python -m pytest tests/test_bbg_checklist_snapshot.py

and review the diff of tests/fixtures/bbg_checklist_snapshot.json before committing it.
"""

from __future__ import annotations

import itertools
import json
import os
from pathlib import Path

import pytest

from engine.completeness import items_for
from engine.config import load_app_config, option_list
from engine.configstore import reader

SNAPSHOT = Path(__file__).resolve().parent / "fixtures" / "bbg_checklist_snapshot.json"
REGENERATE = "UPDATE_BBG_CHECKLIST_SNAPSHOT"
PRODUCT = "bbg"


def _facility_combinations() -> list[list[str]]:
    """Each facility alone (so a change to the attribute any one of them sets shows), and the usual pair."""
    return [[f["id"]] for f in load_app_config()["facilities"]] + [["cash_credit", "term_loan"]]


def _combinations(root: Path):
    limit = reader.load_policy(root).working_capital.mpbf_above_limit_inr
    amounts = {"at_mpbf_limit": limit, "above_mpbf_limit": limit + 1}
    for constitution, facilities, amount, collateral, existing, case_type in itertools.product(
        [o["id"] for o in option_list("constitutions")],
        _facility_combinations(),
        amounts,
        (True, False),
        (True, False),
        [o["id"] for o in option_list("case_types")],
    ):
        key = "|".join((
            constitution, "+".join(facilities), amount, "collateral" if collateral else "no_collateral",
            "existing_declared" if existing else "none_declared", case_type,
        ))
        yield key, {"constitution": constitution, "facilities": facilities, "amount_inr": amounts[amount],
                    "collateral_present": collateral, "existing_facilities_declared": existing,
                    "case_type": case_type}


def _item_record(item, types) -> dict:
    return {
        "category": item.category,
        "blocking": item.blocking,
        "weight": item.weight,
        "constitutions": list(item.constitutions),
        "requires_attributes": list(item.requires_attributes),
        "coverage": item.coverage.model_dump(mode="json") if item.coverage else None,
        "document_types": sorted(t.id for t in types if item.id in t.satisfies),
    }


def _derive(root: Path) -> dict:
    """The checklist of every combination, each distinct list kept once."""
    taxonomy = reader.load_checklist_taxonomy(root)
    types = reader.load_document_types(root).types
    names: dict[tuple, str] = {}
    cases: dict[str, str] = {}
    for key, args in _combinations(root):
        items, provisional = items_for(root, product=PRODUCT, **args)
        signature = (provisional, tuple(i.id for i in items))
        cases[key] = names.setdefault(signature, f"list_{len(names) + 1}")
    used = {item_id for _, ids in names for item_id in ids}
    return {
        "regenerate": f"{REGENERATE}=1 .venv/bin/python -m pytest tests/test_bbg_checklist_snapshot.py",
        "taxonomy": {
            "sections": list(taxonomy.sections),
            "section_weight": dict(taxonomy.section_weight),
            "review_gate_threshold": taxonomy.review_gate_threshold,
            "disbursement_gate_threshold": taxonomy.disbursement_gate_threshold,
        },
        "items": {i.id: _item_record(i, types) for i in taxonomy.items if i.id in used},
        "lists": {name: {"provisional": p, "items": list(ids)} for (p, ids), name in names.items()},
        "cases": cases,
    }


def _resolved(snapshot: dict) -> dict[str, dict]:
    return {key: snapshot["lists"][name] for key, name in snapshot["cases"].items()}


def _differences(recorded: dict, now: dict) -> list[str]:
    before, after = _resolved(recorded), _resolved(now)
    lines = [f"no longer derived: {k}" for k in sorted(before.keys() - after.keys())]
    lines += [f"newly derived: {k}" for k in sorted(after.keys() - before.keys())]
    lines += [f"{k}: {before[k]} -> {after[k]}" for k in sorted(before.keys() & after.keys()) if before[k] != after[k]]
    return lines


def test_business_banking_checklist_matches_the_recording(published_data_root: Path):
    now = _derive(published_data_root)
    if os.environ.get(REGENERATE) == "1":
        SNAPSHOT.write_text(json.dumps(now, indent=1, sort_keys=False) + "\n", encoding="utf-8")
        pytest.skip(f"recorded {SNAPSHOT.name} again; review its diff before committing")
    recorded = json.loads(SNAPSHOT.read_text(encoding="utf-8"))

    assert now["taxonomy"] == recorded["taxonomy"]
    assert now["items"] == recorded["items"]
    differences = _differences(recorded, now)
    assert not differences, f"{len(differences)} checklist(s) changed, first ten:\n" + "\n".join(differences[:10])


def test_the_recording_covers_every_constitution_and_case_type():
    """The recording is of the business-banking lists themselves, so a list that gains or loses a
    choice shows here as well as in the checklists."""
    recorded = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    keys = [k.split("|") for k in recorded["cases"]]
    constitutions = {o["id"] for o in option_list("constitutions")}
    case_types = {o["id"] for o in option_list("case_types")}
    assert {k[0] for k in keys} == constitutions
    assert {k[5] for k in keys} == case_types
    # amount, collateral and existing facilities: two values each.
    assert len(keys) == len(constitutions) * len(_facility_combinations()) * 2 * 2 * 2 * len(case_types)
