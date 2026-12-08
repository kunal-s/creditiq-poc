"""The loan against property income programs are published configuration (FRD L-20.1; CLAUDE.md rule 4): the section
`lap_income_programs`, read from the version published under the data root, refused at publish when it names a
profile or other income the form does not offer, a label that is not a terminology key or a factor out of range, and
answered 503 (not a server error) by a version published before the section existed."""

import json
from pathlib import Path

import pytest
import yaml

from engine.configstore import reader, writer
from engine.lap import income_config


def _publish_with(tmp_path: Path, change) -> None:
    raw = yaml.safe_load(income_config.PATH.read_text(encoding="utf-8"))
    change(raw)
    (tmp_path / "lap_income_programs.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    writer.publish(data_root=tmp_path / "root", author="test", private_dir=tmp_path)


def test_the_programs_are_a_section_of_the_published_version(published_data_root: Path):
    version = reader.published_version(published_data_root)

    assert "lap_income_programs" in version["section_hashes"]
    assert income_config.load_programs(published_data_root) == income_config.authored_programs()


def test_every_factor_is_provisional_until_the_bank_confirms_it():
    raw = yaml.safe_load(income_config.PATH.read_text(encoding="utf-8"))
    statuses = [v["status"] for group in raw.values() for item in group.values() for v in item.values()
                if isinstance(v, dict) and "status" in v]

    assert statuses and set(statuses) == {"provisional"}


@pytest.mark.parametrize(("change", "message"), [
    (lambda raw: raw["programs"]["salaried"]["profiles"].append("astronaut"),
     "lap_income_programs.programs.salaried.profiles: 'astronaut' is not a profile of the form"),
    (lambda raw: raw["programs"]["banking"].update(label="lap.income.program.nowhere"),
     "lap_income_programs.programs.banking.label: 'lap.income.program.nowhere' is not a key of terminology"),
    (lambda raw: raw["programs"]["banking"].update(balance_days=[5, 31]), "balance_days"),
    (lambda raw: raw["other_income"]["rental"]["share_counted_pct"].update(value=140), "share_counted_pct"),
    (lambda raw: raw["programs"]["salaried"].update(bonus_rule="always"), "bonus_rule"),
])
def test_a_publish_with_a_bad_program_section_is_refused(tmp_path: Path, change, message: str):
    with pytest.raises(ValueError, match=message.replace("(", r"\(").replace(")", r"\)")):
        _publish_with(tmp_path, change)
    assert not (tmp_path / "root" / "config_store" / "published.json").exists()


def test_a_version_without_the_programs_answers_503_not_a_server_error(client, published_data_root: Path):
    from tests.conftest import ANALYST, open_assessment, sign_in
    from tests.test_lap_checklist import PAN_A, applicant, body, create

    _, case_id = create(client, body([applicant("Meera Joshi", "salaried", pan=PAN_A)]), published_data_root)
    open_assessment(published_data_root, case_id)
    store = published_data_root / "config_store"
    record = json.loads((store / "published.json").read_text(encoding="utf-8"))
    source = store / "versions" / record["version"]
    record["section_hashes"].pop("lap_income_programs")
    record["version"] = "pre-income-" + record["version"][:8]
    (store / "versions" / record["version"]).mkdir(parents=True)
    for name in record["section_hashes"]:
        (store / "versions" / record["version"] / f"{name}.json").write_text(
            (source / f"{name}.json").read_text(encoding="utf-8"))
    (store / "published.json").write_text(json.dumps(record), encoding="utf-8")

    response = client.get(f"/api/lap/cases/{case_id}/income", headers=sign_in(client, ANALYST))

    assert response.status_code == 503 and "lap_income_programs" in response.json()["detail"]
