"""The words the parser of a pasted RM message reads (config/lap_prefill.yaml; L-02.1).

Bootstrap configuration like config/lap_intake.yaml: checked when first read, so a word list that names an
option the form does not offer stops the engine at start. Read-only; never the configuration writer."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import yaml

from ..config import REPO_ROOT, load_app_config
from ..proposal import _alias_patterns, _words
from .config import load_lap_config

PATH = REPO_ROOT / "config" / "lap_prefill.yaml"
# Each option-keyed list of the file, and the list of config/lap_intake.yaml `options` its keys belong to.
OPTION_LISTS = {
    "case_types": "case_types", "end_uses": "end_uses", "profiles": "profiles", "other_income": "other_income",
    "property_types": "property_types", "occupancies": "occupancies", "relationships": "relationships",
    "roles": "roles",
}
WORD_LISTS = ("property_context", "value_words", "outstanding_words", "request_words", "tenor_years",
              "tenor_months", "application_id_labels", "total_words", "income_words", "obligation_words",
              "monthly_words", "annual_words", "non_person_words", "lender_words", "owner_words",
              "property_labels", "property_detail_labels", "occupancy_generic", "states", "form60_words",
              "organisation_endings", "ignored_phrases")


class PrefillConfigError(ValueError):
    """config/lap_prefill.yaml does not hold together."""


@dataclass(frozen=True)
class Vocabulary:
    options: dict[str, dict[str, list[str]]]
    """For each option-keyed list, the words of each option id."""
    lists: dict[str, list[str]]
    stopwords: frozenset[str]
    honorifics: frozenset[str]
    existing_words: list[str]

    def patterns(self, key: str) -> list[tuple[str, re.Pattern]]:
        """One whole-word pattern per word, with the id of the option it names (as engine/proposal.py)."""
        return _alias_patterns([{"id": oid, "aliases": words} for oid, words in self.options[key].items()])

    def pattern(self, key: str) -> re.Pattern:
        return _words(self.lists[key])


@lru_cache
def load_vocabulary() -> Vocabulary:
    raw = yaml.safe_load(PATH.read_text(encoding="utf-8"))
    problems = []
    known = {*OPTION_LISTS, *WORD_LISTS}
    problems += [f"unknown key {k!r}" for k in raw if k not in known]
    problems += [f"{k} is missing" for k in sorted(known - set(raw))]
    if problems:
        raise PrefillConfigError("config/lap_prefill.yaml: " + "; ".join(problems))
    lap = load_lap_config()
    options: dict[str, dict[str, list[str]]] = {}
    for key, list_key in OPTION_LISTS.items():
        ids = lap.option_ids(list_key)
        table = raw[key]
        if not isinstance(table, dict) or not all(isinstance(w, list) and w for w in table.values()):
            problems.append(f"{key}: must map each option id to a list of words")
            continue
        problems += [f"{key}: {oid!r} is not an option of {list_key}" for oid in table if oid not in ids]
        options[key] = {str(oid): [str(w) for w in words] for oid, words in table.items()}
    lists = {}
    for key in WORD_LISTS:
        if not isinstance(raw[key], list) or not raw[key]:
            problems.append(f"{key}: must be a list of words")
        else:
            lists[key] = [str(w) for w in raw[key]]
    if problems:
        raise PrefillConfigError("config/lap_prefill.yaml: " + "; ".join(problems))
    proposal = load_app_config()["proposal"]
    return Vocabulary(options=options, lists=lists, stopwords=frozenset(w.lower() for w in proposal["name_stopwords"]),
                      honorifics=frozenset(w.lower() for w in proposal["honorifics"]),
                      existing_words=list(proposal["existing_words"]))
