"""A section edited on the Administration screen written back into its configuration file
(engine/configstore/authored.py): only what changed is rewritten, and the text always reads back as
exactly the edited section."""

import random
import re

import pytest
import yaml

from engine.configstore import authored
from engine.configstore.schema import SECTION_MODELS
from tests.conftest import REPO_CONFIG

FILES = authored.WRITTEN_BACK


def _load(name: str):
    text = (REPO_CONFIG / f"{name}.yaml").read_text(encoding="utf-8")
    model = SECTION_MODELS[name]
    return text, model, model.model_validate(yaml.safe_load(text)).model_dump(mode="json")


def _render(name: str, edit) -> tuple[str, str, dict]:
    text, model, data = _load(name)
    edit(data)
    section = model.model_validate(data)
    new = authored.render(text, model, section)
    assert model.model_validate(yaml.safe_load(new)).model_dump(mode="json") == section.model_dump(mode="json")
    return text, new, data


def _blocks(text: str) -> dict[str, str]:
    """Each verification field's lines, by id."""
    parts = re.split(r"(?m)^(?=  - id: )", text)
    return {m.group(1): part for part in parts if (m := re.match(r"  - id: (\S+)", part))}


@pytest.mark.parametrize("name", FILES)
def test_an_unchanged_section_leaves_its_file_as_it_is(name):
    text, new, _ = _render(name, lambda data: None)
    assert new == text


def test_one_change_rewrites_its_own_line_alone():
    def edit(data):
        vf = {f["id"]: f for f in data["verification_fields"]}
        vf["VF-01"]["severity"] = "moderate"
    text, new, _ = _render("verification_fields", edit)
    before, after = text.splitlines(), new.splitlines()
    assert len(before) == len(after)
    assert [(a, b) for a, b in zip(before, after) if a != b] == [("    severity: serious", "    severity: moderate")]


def test_a_rule_added_removed_or_moved_keeps_the_others_as_written():
    def edit(data):
        fields = data["verification_fields"]
        vf = {f["id"]: f for f in fields}
        fields.remove(vf["VF-08"])
        fields.remove(vf["VF-03"])
        fields.insert(0, vf["VF-03"])
        fields.append({"id": "VF-12", "title": "Udyam number", "area": "identity", "severity": "mild",
                       "blocking": False, "sources": [{"from": "case_documents.udyam"}]})
    text, new, _ = _render("verification_fields", edit)
    old, now = _blocks(text), _blocks(new)
    assert "VF-08" not in now and list(now)[0] == "VF-03" and list(now)[-1] == "VF-12"
    for rule in ("VF-01", "VF-02", "VF-04", "VF-05", "VF-07", "VF-09", "VF-10"):
        assert old[rule].rstrip() in new, rule
    # The headings between the areas stay where they were.
    assert new.count("# ------------------------------ Sets ------------------------------") == 1
    assert "    severity: mild\n" in now["VF-12"]


def test_random_edits_always_read_back_and_leave_unedited_rules_alone():
    rng = random.Random(7)
    for _ in range(40):
        touched: set[str] = set()

        def edit(data):
            fields = data["verification_fields"]
            for f in rng.sample(fields, 3):
                touched.add(f["id"])
                choice = rng.randrange(5)
                if choice == 0:
                    f["severity"] = rng.choice(["serious", "moderate", "mild"])
                elif choice == 1:
                    f["blocking"] = not f["blocking"]
                elif choice == 2:
                    f["enabled"] = not f["enabled"]
                elif choice == 3 and f.get("sources"):
                    s = rng.choice(f["sources"])
                    s["optional"] = not s.get("optional", False)
                else:
                    f["title"] = f["title"] + " (checked)"

        text, new, _ = _render("verification_fields", edit)
        old = _blocks(text)
        for rule, block in old.items():
            if rule not in touched:
                assert block.rstrip() in new, rule


def test_a_shared_limit_changes_on_its_own_lines():
    def edit(data):
        next(t for t in data["tolerances"] if t["key"] == "emi_amount_match")["value"] = 7
    text, new, _ = _render("tolerances", edit)
    gone = [line for line in text.splitlines() if line not in new.splitlines()]
    assert len(gone) == 1 and "emi_amount_match" in gone[0]
    assert "value: 7," in next(line for line in new.splitlines() if "emi_amount_match" in line)


def test_a_file_it_cannot_walk_is_written_whole_and_still_reads_back():
    model = SECTION_MODELS["tolerances"]
    data = model.model_validate(yaml.safe_load((REPO_CONFIG / "tolerances.yaml").read_text())).model_dump(mode="json")
    text = "# Shared limits.\ntolerances: " + yaml.safe_dump(data["tolerances"], default_flow_style=True, width=10**6)
    data["tolerances"][0]["value"] = 3
    new = authored.render(text, model, model.model_validate(data))
    assert new.startswith("# Shared limits.\n")
    assert model.model_validate(yaml.safe_load(new)).tolerances[0].value == 3


def test_the_file_is_replaced_at_once_keeping_its_mode(tmp_path):
    path = tmp_path / "tolerances.yaml"
    path.write_text("old\n")
    path.chmod(0o640)
    authored.write(path, "new\n")
    assert path.read_text() == "new\n" and path.stat().st_mode & 0o777 == 0o640
    assert [p.name for p in tmp_path.iterdir()] == ["tolerances.yaml"]
