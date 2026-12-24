"""The ratio master file against the engine (plan story 5.11): each formula reads only spread lines; no entry repeats
a ratio the engine works out (config/statements.yaml `analysis:`, config/policy.yaml `ratios:` and the spread's own
ratio and derived rows, read from a recorded case); every `also_called` key is one of the engine's ratios; and the
figure for a norm's ratio equals the policy's actual. The engine's files are read, never imported."""

import json
from pathlib import Path

import pytest
import yaml

from assistant import config, formula, numbers
from assistant.tools import norm_name

from .conftest import CONFIG
from .test_tools import call, make_runner

REPO = Path(__file__).resolve().parents[3]
RATIOS = config.load(CONFIG).ratios
STATEMENTS = yaml.safe_load((REPO / "config" / "statements.yaml").read_text())
POLICY = yaml.safe_load((REPO / "config" / "policy.yaml").read_text())
SPREAD = json.loads((Path(__file__).parent / "fixtures" / "lap-case" / "engine.json").read_text())[
    "/api/cases/LAP-2026-000011/spread"]["body"]["rows"]

LINE_KEYS = set(STATEMENTS["lines"]) | set(STATEMENTS["derived"]) | {r["key"] for r in SPREAD if r["kind"] in ("line", "derived")}
ENGINE_RATIOS = {
    **{a["key"]: a["label"] for a in STATEMENTS["analysis"]},
    **{(r.get("key") or r.get("id")): r.get("label", "") for r in POLICY["ratios"]},
    **{r["key"]: r["label"] for r in SPREAD if r["kind"] == "ratio" or (r["kind"] == "derived" and r.get("unit") in ("%", "x", "days"))},
}


def expressions():
    for e in RATIOS.ratios:
        yield e.key, e.expression
        for m in e.methods:
            yield f"{e.key}/{m.id}", m.expression


@pytest.mark.parametrize("where, expression", list(expressions()))
def test_every_formula_parses_and_reads_only_spread_lines(where, expression):
    used = formula.names(expression)
    assert used and set(used) <= LINE_KEYS, (where, set(used) - LINE_KEYS)


def test_no_entry_repeats_a_ratio_the_engine_works_out():
    engine_names = {norm_name(x) for k, label in ENGINE_RATIOS.items() for x in (k, label)}
    for e in RATIOS.ratios:
        ours = {norm_name(x) for x in (e.key, e.label, *e.names)}
        assert not ours & engine_names, (e.key, ours & engine_names)


def test_every_other_name_points_at_an_engine_ratio():
    assert RATIOS.also_called and set(RATIOS.also_called) <= set(ENGINE_RATIOS), set(RATIOS.also_called) - set(ENGINE_RATIOS)


def test_a_name_with_two_meanings_is_refused(tmp_path):
    import shutil
    folder = tmp_path / "config"
    shutil.copytree(CONFIG, folder)
    path = folder / "ratios.yaml"
    path.write_text(path.read_text().replace("pat_margin: [net margin,", "pat_margin: [leverage, net margin,"))
    with pytest.raises(config.ConfigError) as e:
        config.load(folder)
    assert "leverage" in str(e.value)


async def test_a_norm_ratio_equals_the_policy_actual(cfg, engine):
    r = await make_runner(cfg, engine)
    ratio = await call(r, "calculate_ratio", {"ratio": "current ratio", "years": ["FY2026"]})
    policy = await call(r, "get_policy_results", {"norms": ["current-ratio"]}, 2)
    [shown] = numbers.find(policy["norms"]["current-ratio"]["actual"])       # the engine's words, "1.34x"
    assert ratio["years"]["FY2026"]["value"] == float(shown.value) == 1.34
    coverage = await call(r, "calculate_ratio", {"ratio": "icr"}, 3)
    assert coverage["ratio"] == "Interest coverage" and coverage["years"]["FY2026"]["value"] == 1.6
