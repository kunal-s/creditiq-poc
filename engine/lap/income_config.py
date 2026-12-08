"""Loan against property: the income programs' configuration (docs/lap-functional-requirements.md L-20).

Published configuration: the section `lap_income_programs` (authored in config/lap_income_programs.yaml, schema
engine/configstore/lap_income_schema.py), read through the config store's reader, so a working names the version it
used. A profile or an other-income line the form (config/lap_intake.yaml) does not offer, or a label that is not a
key of terminology/rbl.yaml, is refused when the section is published and again when it is read.
Read-only; never the configuration writer (CLAUDE.md rule 4)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import ValidationError

from ..config import REPO_ROOT
from ..configstore import reader
from ..configstore.lap_income_schema import LapIncomeSection
from ..store import data_root
from .config import load_lap_config
from .verification_config import term_text

PATH = REPO_ROOT / "config" / "lap_income_programs.yaml"
SECTION = "lap_income_programs"


class IncomeConfigError(ValueError):
    """The programs do not hold together, or name what the form or the terminology does not offer."""


def income_problems(section: LapIncomeSection) -> list[str]:
    """What the programs name that the form or the terminology does not offer: each a sentence, empty when they
    agree."""
    form = load_lap_config()
    profiles = set(form.option_ids("profiles"))
    lines = set(form.option_ids("other_income"))
    problems = [f"{where}: {p!r} is not a profile of the form" for where, p in section.profiles() if p not in profiles]
    problems += [f"other_income.{name}: {name!r} is not other income the form offers"
                 for name, _ in section.other_income if name not in lines]
    problems += [f"{where}: {key!r} is not a key of terminology/rbl.yaml" for where, key in section.labels()
                 if term_text(key) == key]
    return problems


def parse(raw: dict, where: str = "config/lap_income_programs.yaml") -> LapIncomeSection:
    try:
        section = LapIncomeSection.model_validate(raw)
    except ValidationError as e:
        raise IncomeConfigError(f"{where}: {e}") from e
    problems = income_problems(section)
    if problems:
        raise IncomeConfigError(f"{where}: " + "; ".join(problems))
    return section


@lru_cache(maxsize=16)
def _published(root: str, version: str) -> LapIncomeSection:
    section = reader.load_lap_income_programs(Path(root))
    problems = income_problems(section)
    if problems:
        raise IncomeConfigError(f"published version {version}, section {SECTION}: " + "; ".join(problems))
    return section


def load_programs(root: Path | None = None) -> LapIncomeSection:
    """The programs of the version published under the data root (the engine's own when none is given)."""
    where = Path(root or data_root())
    return _published(str(where), reader.published_version(where)["version"])


@lru_cache
def authored_programs() -> LapIncomeSection:
    """The programs as authored in config/lap_income_programs.yaml: checked when the engine starts, so a broken file
    stops it before it is published. Runtime code reads `load_programs`."""
    return parse(yaml.safe_load(PATH.read_text(encoding="utf-8")))
