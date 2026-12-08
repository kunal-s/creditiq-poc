"""Loan against property: the grids of the indicative eligibility and the norms (L-05, L-21.5, L-22.5, L-23).

Published configuration: the section `lap_grids` (authored in config/lap_grids.yaml, schema
engine/configstore/lap_grids_schema.py), read through the config store's reader like every other rule, so a
figure computed from them names the version it used. A role, a profile or a property type the form
(config/lap_intake.yaml) does not offer is refused when the section is published and again when it is read.
Read-only; never the configuration writer (CLAUDE.md rule 4)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import ValidationError

from ..config import REPO_ROOT
from ..configstore import reader
from ..configstore.lap_grids_schema import LapGridsSection
from ..store import data_root
from .config import load_lap_config

PATH = REPO_ROOT / "config" / "lap_grids.yaml"
SECTION = "lap_grids"

LapPolicy = LapGridsSection
"""The grids, by the name the calculator and the norms use."""


class PolicyError(ValueError):
    """The grids do not hold together, or name what the form does not offer."""


def grid_problems(policy: LapGridsSection) -> list[str]:
    """What the grids name that the form does not offer: each a sentence, empty when they agree."""
    form = load_lap_config()
    problems = [f"income.roles: {r!r} is not a role of the form" for r in policy.income.roles
                if r not in form.option_ids("roles")]
    problems += [f"income.excluded_profiles: {p!r} is not a profile of the form" for p in policy.income.excluded_profiles
                 if p not in form.option_ids("profiles")]
    problems += [f"ltv.by_property_type: {t!r} is not a property type of the form" for t in policy.ltv.by_property_type
                 if t not in form.option_ids("property_types")]
    return problems


def parse(raw: dict, where: str = "config/lap_grids.yaml") -> LapGridsSection:
    try:
        policy = LapGridsSection.model_validate(raw)
    except ValidationError as e:
        raise PolicyError(f"{where}: {e}") from e
    problems = grid_problems(policy)
    if problems:
        raise PolicyError(f"{where}: " + "; ".join(problems))
    return policy


@lru_cache(maxsize=16)
def _published(root: str, version: str) -> LapGridsSection:
    grids = reader.load_lap_grids(Path(root))
    problems = grid_problems(grids)
    if problems:
        raise PolicyError(f"published version {version}, section {SECTION}: " + "; ".join(problems))
    return grids


def load_policy(root: Path | None = None) -> LapGridsSection:
    """The grids of the version published under the data root (the engine's own when none is given)."""
    where = Path(root or data_root())
    return _published(str(where), reader.published_version(where)["version"])


@lru_cache
def authored_policy() -> LapGridsSection:
    """The grids as authored in config/lap_grids.yaml: checked when the engine starts, so a broken file stops it
    before it is published, and the calculator's own tests. Runtime code reads `load_policy`."""
    return parse(yaml.safe_load(PATH.read_text(encoding="utf-8")))
