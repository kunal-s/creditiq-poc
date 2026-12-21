"""Read-only access to the published config store.

Runtime code (the API, the checklist deriver, the future rule engine) reads
config through this module only. It never reads `config/*.yaml` directly and
never imports `writer` — see `.importlinter`. If no version has been
published yet, callers get a clear error, not a silent fall-through to the
authored source (that would defeat the point of publishing).
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

from .schema import (
    SECTION_MODELS,
    AlignmentSection,
    BankConductSection,
    ApprovalMatrixSection,
    CamSectionConfig,
    ChecklistTaxonomySection,
    CrossChecksSection,
    DocumentAgesSection,
    DocumentTypesSection,
    PolicySection,
    StatementsSection,
    TolerancesSection,
    TxnClassificationSection,
    VerificationFieldsConfig,
    UserDocumentTypesSection,
)
from .lap_grids_schema import LapGridsSection
from .lap_income_schema import LapIncomeSection


class NoPublishedConfig(RuntimeError):
    pass


def _store_dir(data_root: Path) -> Path:
    return Path(data_root) / "config_store"


def published_version(data_root: Path) -> dict:
    path = _store_dir(data_root) / "published.json"
    if not path.is_file():
        raise NoPublishedConfig(
            f"no published config version under {data_root} — run `creditiq config publish` first"
        )
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=32)
def _load_section_json(data_root_str: str, version: str, section: str) -> dict:
    path = Path(data_root_str) / "config_store" / "versions" / version / f"{section}.json"
    if not path.is_file():
        raise NoPublishedConfig(f"published version {version} has no section {section!r}")
    return json.loads(path.read_text(encoding="utf-8"))


def _load_section(data_root: Path, section: str) -> dict:
    version = published_version(data_root)["version"]
    return _load_section_json(str(data_root), version, section)


def published_sections(data_root: Path) -> dict[str, BaseModel]:
    """Every authored section of the version now published, validated (the Administration
    screen's edits are checked against the rest of the version, F-00.6)."""
    held = published_version(data_root)["section_hashes"]
    # A section added since the version was published (lap_grids, lap_income_programs) is absent until the next
    # publish from the files.
    return {name: model.model_validate(_load_section(data_root, name)) for name, model in SECTION_MODELS.items()
            if name in held}


def published_ingestion_sections(data_root: Path) -> dict[str, dict]:
    version = published_version(data_root)
    return {name.removeprefix("ingestion."): _load_section_json(str(data_root), version["version"], name)
            for name in version["section_hashes"] if name.startswith("ingestion.")}


def load_policy(data_root: Path) -> PolicySection:
    return PolicySection.model_validate(_load_section(data_root, "policy"))


def load_approval_matrix(data_root: Path) -> ApprovalMatrixSection:
    """The published approval matrix (F-21). A version published before the section existed raises NoPublishedConfig."""
    return ApprovalMatrixSection.model_validate(_load_section(data_root, "approval_matrix"))


def load_checklist_taxonomy(data_root: Path) -> ChecklistTaxonomySection:
    return ChecklistTaxonomySection.model_validate(_load_section(data_root, "checklist_taxonomy"))


def load_document_types(data_root: Path) -> DocumentTypesSection:
    return DocumentTypesSection.model_validate(_load_section(data_root, "document_types"))


def load_user_document_types(data_root: Path) -> UserDocumentTypesSection:
    """The user-defined document types of the version now published (F-09.11); none when the version was published
    before the section existed."""
    if "user_document_types" not in published_version(data_root)["section_hashes"]:
        return UserDocumentTypesSection()
    return UserDocumentTypesSection.model_validate(_load_section(data_root, "user_document_types"))


def load_ingestion_section(data_root: Path, name: str) -> dict:
    """One section of the document-processing service's configuration, as published (raw JSON)."""
    return _load_section(data_root, f"ingestion.{name}")


def reason_codes(data_root: Path) -> dict[str, str]:
    """Reason code to plain-language re-scan request (F-07.4)."""
    return load_ingestion_section(data_root, "quality")["reason_codes"]


def manual_entry_cap(data_root: Path) -> float:
    return float(load_ingestion_section(data_root, "confidence")["manual_entry_cap"])


def load_document_ages(data_root: Path) -> DocumentAgesSection:
    return DocumentAgesSection.model_validate(_load_section(data_root, "document_ages"))


def load_tolerances(data_root: Path) -> TolerancesSection:
    return TolerancesSection.model_validate(_load_section(data_root, "tolerances"))


def load_alignment(data_root: Path) -> AlignmentSection:
    return AlignmentSection.model_validate(_load_section(data_root, "alignment"))


def load_bank_conduct(data_root: Path) -> BankConductSection:
    return BankConductSection.model_validate(_load_section(data_root, "bank_conduct"))


def load_txn_classification(data_root: Path) -> TxnClassificationSection:
    return TxnClassificationSection.model_validate(_load_section(data_root, "txn_classification"))


def load_statements(data_root: Path) -> StatementsSection:
    return StatementsSection.model_validate(_load_section(data_root, "statements"))


def load_cam(data_root: Path) -> CamSectionConfig:
    return CamSectionConfig.model_validate(_load_section(data_root, "cam"))


def load_crosschecks(data_root: Path) -> CrossChecksSection:
    return CrossChecksSection.model_validate(_load_section(data_root, "crosschecks"))


def load_verification_fields(data_root: Path) -> VerificationFieldsConfig:
    return VerificationFieldsConfig.model_validate(_load_section(data_root, "verification_fields"))
def load_lap_grids(data_root: Path) -> LapGridsSection:
    """The loan against property grids (engine/lap/policy.py checks them against the form)."""
    return LapGridsSection.model_validate(_load_section(data_root, "lap_grids"))


def load_lap_income_programs(data_root: Path) -> LapIncomeSection:
    """The loan against property income programs (engine/lap/income_config.py checks them against the form). A
    version published before the section existed raises NoPublishedConfig."""
    return LapIncomeSection.model_validate(_load_section(data_root, "lap_income_programs"))


def section_path(data_root: Path, section: str) -> Path:
    """The published JSON file of a section, for services that read the
    published configuration directly (the ingest sidecar, AD-2)."""
    version = published_version(data_root)["version"]
    return _store_dir(data_root) / "versions" / version / f"{section}.json"


def publish_history(data_root: Path) -> list[dict]:
    """Every published version, newest first, with the sections each changed
    against the one before it (an administrator's audit view)."""
    log = _store_dir(data_root) / "publish_log.jsonl"
    entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()] if log.exists() else []
    current = published_version(data_root)["version"]
    by_version = {e["version"]: e for e in entries}
    out = []
    for e in entries:
        prior = by_version.get(e.get("prior_version") or "")
        before = prior["section_hashes"] if prior else {}
        changed = sorted(k for k, h in e["section_hashes"].items() if before.get(k) != h)
        out.append(
            {
                "version": e["version"],
                "author": e["author"],
                "note": e.get("note", ""),
                "published_at": e["published_at"],
                "prior_version": e.get("prior_version"),
                "sections_changed": changed,
                "current": e["version"] == current,
                "origin": e.get("origin", "cli"),
            }
        )
    return sorted(out, key=lambda v: v["published_at"], reverse=True)
