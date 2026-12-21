"""The loan against property grids are published configuration (FRD L-22.5, L-23; CLAUDE.md rule 4): the section
`lap_grids`, read from the version published under the data root, refused at publish when it names a role, a
profile or a property type the form does not offer, and absent (not breaking the Administration screen) from a
version published before it existed."""

import json
from pathlib import Path

import pytest
import yaml

from engine.configstore import reader, writer
from engine.lap import policy as grids


def test_the_grids_are_a_section_of_the_published_version(published_data_root: Path):
    version = reader.published_version(published_data_root)

    assert "lap_grids" in version["section_hashes"]
    assert grids.load_policy(published_data_root) == grids.authored_policy()


def test_a_figure_reads_the_grids_of_the_version_now_published(tmp_path: Path):
    private = tmp_path / "private"
    private.mkdir()
    raw = yaml.safe_load(grids.PATH.read_text(encoding="utf-8"))
    raw["loan_to_income"]["multiple"] = 7
    (private / "lap_grids.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    root = tmp_path / "root"
    writer.publish(data_root=root, author="test", note="default grids")
    before = grids.load_policy(root).loan_to_income.multiple

    writer.publish(data_root=root, author="test", note="bank grids", private_dir=private)

    assert (before, grids.load_policy(root).loan_to_income.multiple) == (5, 7)
    assert "lap_grids" in reader.published_version(root)["private_sections"]


def test_a_publish_naming_a_property_type_the_form_does_not_offer_is_refused(tmp_path: Path):
    raw = yaml.safe_load(grids.PATH.read_text(encoding="utf-8"))
    raw["ltv"]["by_property_type"]["castle"] = 50
    (tmp_path / "lap_grids.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")

    with pytest.raises(ValueError, match="lap_grids.ltv.by_property_type: 'castle'"):
        writer.publish(data_root=tmp_path / "root", author="test", private_dir=tmp_path)


def test_a_version_published_before_the_grids_existed_still_lists_its_own_sections(published_data_root: Path):
    store = published_data_root / "config_store"
    record = json.loads((store / "published.json").read_text(encoding="utf-8"))
    record["section_hashes"].pop("lap_grids")
    (store / "published.json").write_text(json.dumps(record), encoding="utf-8")

    sections = reader.published_sections(published_data_root)

    assert "lap_grids" not in sections and "policy" in sections


def test_a_version_without_the_grids_answers_503_not_a_server_error(client, published_data_root: Path):
    # A data root still on a version published before `lap_grids` existed: the screen must say the configuration
    # needs publishing (503), not fail with a server error the browser reports as the service being unreachable.
    from tests.conftest import ANALYST, sign_in
    from tests.test_lap_checklist import PAN_A, applicant, body, create

    headers, case_id = create(client, body([applicant("Meera Joshi", "salaried", pan=PAN_A)]), published_data_root)
    store = published_data_root / "config_store"
    record = json.loads((store / "published.json").read_text(encoding="utf-8"))
    record["section_hashes"].pop("lap_grids")
    record["version"] = "pre-grids-" + record["version"][:8]
    (store / "versions" / record["version"]).mkdir(parents=True)
    for name in record["section_hashes"]:
        source = store / "versions" / json.loads((store / "published.json").read_text())["version"] / f"{name}.json"
        (store / "versions" / record["version"] / f"{name}.json").write_text(source.read_text(encoding="utf-8"))
    (store / "published.json").write_text(json.dumps(record), encoding="utf-8")

    response = client.get(f"/api/lap/cases/{case_id}/verifications", headers=sign_in(client, ANALYST))

    assert response.status_code == 503 and "lap_grids" in response.json()["detail"]
