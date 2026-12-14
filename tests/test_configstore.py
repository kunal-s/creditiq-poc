"""An administrative publish is not a runtime event (CLAUDE.md rule 4; FRD
principle 3). These tests cover the "store unchanged after a full run of
reads" half of that contract; the other half (review decisions never change
configuration) is added with FRD F-17."""

import json
from pathlib import Path

from engine.checklist import CaseAttributes, derive_checklist
from engine.configstore import reader, writer
from engine.configstore.schema import CamSectionConfig, CrossChecksSection, PolicySection


def _published_json_snapshot(data_root: Path) -> dict:
    version = reader.published_version(data_root)
    versions_dir = data_root / "config_store" / "versions"
    return {
        p.name: p.read_text(encoding="utf-8")
        for p in sorted((versions_dir / version["version"]).glob("*.json"))
    }


def test_reading_config_never_changes_the_store(published_data_root: Path):
    before = _published_json_snapshot(published_data_root)

    # Simulate a full run's worth of config reads.
    reader.load_policy(published_data_root)
    reader.load_checklist_taxonomy(published_data_root)
    attrs = CaseAttributes.from_request(
        facility_types=["cash_credit", "term_loan"], collateral_present=True, mpbf_applicable=True
    )
    derive_checklist(published_data_root, "private_limited", attrs)
    derive_checklist(published_data_root, "proprietorship", attrs)
    derive_checklist(published_data_root, "partnership", attrs)

    after = _published_json_snapshot(published_data_root)
    assert before == after


def test_republishing_unchanged_config_reuses_the_same_version(published_data_root: Path):
    first = reader.published_version(published_data_root)
    second = writer.publish(data_root=published_data_root, author="someone-else", note="no-op republish")
    assert first["version"] == second["version"]
    assert first["section_hashes"] == second["section_hashes"]


def test_published_version_is_immutable_on_disk(published_data_root: Path):
    version = reader.published_version(published_data_root)["version"]
    version_dir = published_data_root / "config_store" / "versions" / version
    mtimes_before = {p: p.stat().st_mtime_ns for p in version_dir.glob("*.json")}

    writer.publish(data_root=published_data_root, author="someone-else", note="no-op republish")

    mtimes_after = {p: p.stat().st_mtime_ns for p in version_dir.glob("*.json")}
    assert mtimes_before == mtimes_after


def test_republishing_with_the_matrix_unchanged_reuses_the_version(published_data_root: Path):
    first = reader.published_version(published_data_root)
    assert "approval_matrix" in first["section_hashes"]
    assert writer.publish(data_root=published_data_root, author="someone-else")["version"] == first["version"]


def test_changing_one_band_changes_the_version(tmp_path: Path, monkeypatch):
    import shutil

    config = tmp_path / "config"
    shutil.copytree(writer.CONFIG_DIR, config)
    path = config / "approval_matrix.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("up_to_inr: 20000000", "up_to_inr: 25000000", 1),
                    encoding="utf-8")
    default = writer.publish(data_root=tmp_path / "a", author="t")
    monkeypatch.setattr(writer, "CONFIG_DIR", config)
    changed = writer.publish(data_root=tmp_path / "b", author="t")
    assert changed["version"] != default["version"]
    assert changed["section_hashes"]["approval_matrix"] != default["section_hashes"]["approval_matrix"]
    assert reader.load_approval_matrix(tmp_path / "b").bands["working_capital"][0].up_to_inr == 25_000_000


def test_reading_the_matrix_never_changes_the_store(published_data_root: Path):
    before = _published_json_snapshot(published_data_root)
    reader.load_approval_matrix(published_data_root)
    assert _published_json_snapshot(published_data_root) == before


def test_a_version_published_before_the_note_wording_and_the_download_labels_still_reads(published_data_root: Path):
    version = reader.published_version(published_data_root)["version"]
    folder = published_data_root / "config_store" / "versions" / version
    cam, checks, policy = (json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
                           for name in ("cam", "crosschecks", "policy"))
    # As a version published before them has these sections.
    del cam["labels"], cam["pd_note"]["labels"], cam["pd_note"]["sign_off"], checks["pd_finding"]
    for norm in policy["norms"]:
        del norm["pd_gap_question"]

    older = CamSectionConfig.model_validate(cam)
    assert (older.labels, older.pd_note.labels, older.pd_note.sign_off) == ({}, {}, ["Discussion held by"])
    assert CrossChecksSection.model_validate(checks).pd_finding == (
        "{explanation} What is the position, and what will be provided?")
    assert all(n.pd_gap_question is None for n in PolicySection.model_validate(policy).norms)

    # The current files set them: the labels in today's words, and FR-03's question for its gap.
    published = reader.load_cam(published_data_root)
    assert published.labels["sources"] == "Sources" and published.pd_note.labels["why_we_ask"] == "Why we ask"
    assert published.pd_note.sign_off == ["Discussion held by"]
    dscr = next(n for n in reader.load_policy(published_data_root).norms if n.id == "FR-03")
    assert dscr.pd_gap_question and "{reason}" in dscr.pd_gap_question
    assert "{request}" in reader.load_crosschecks(published_data_root).pd_incomplete


def test_a_checklist_published_before_products_still_reads_as_the_default_products(published_data_root: Path):
    """An item that names no product is the default product's only: a loan against property never
    inherits a business's items from a version published before products were named."""
    from engine.checklist import for_product

    from engine.configstore.schema import ChecklistTaxonomySection

    version = reader.published_version(published_data_root)["version"]
    folder = published_data_root / "config_store" / "versions" / version
    taxonomy = json.loads((folder / "checklist_taxonomy.json").read_text(encoding="utf-8"))
    for item in taxonomy["items"]:
        del item["products"]
    older = ChecklistTaxonomySection.model_validate(taxonomy)
    assert all(item.products == [] for item in older.items)
    assert all(for_product(item, "bbg") and not for_product(item, "lap") for item in older.items)
    # Today's file names the product of every item.
    assert all(item.products for item in reader.load_checklist_taxonomy(published_data_root).items)


def test_publishing_refuses_an_item_of_an_unknown_product(tmp_path: Path, monkeypatch):
    import shutil

    import pytest

    config = tmp_path / "config"
    shutil.copytree(writer.CONFIG_DIR, config)
    path = config / "checklist_taxonomy.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("products: [bbg]", "products: [car_loan]", 1),
                    encoding="utf-8")
    monkeypatch.setattr(writer, "CONFIG_DIR", config)
    with pytest.raises(ValueError, match="unknown product 'car_loan'"):
        writer.publish(data_root=tmp_path / "a", author="t")


def test_one_publish_at_a_time_on_a_data_root_and_the_holder_may_publish_inside(tmp_path):
    # Arrange: this thread holds the store, as a save that reads, changes and publishes does
    import threading
    import time

    got = []

    def other():
        with writer.store_lock(tmp_path):
            got.append("other")

    # Act
    with writer.store_lock(tmp_path):
        with writer.store_lock(tmp_path):  # the publish inside the same step takes it again without waiting on itself
            thread = threading.Thread(target=other)
            thread.start()
            time.sleep(0.2)
            held_out = list(got)
    thread.join(5)
    # Assert: the other publish waited until the holder was done, then went ahead
    assert held_out == [] and got == ["other"]
