"""The configuration writer — an administrative publish.

This is the ONLY code path that creates a new config version. It is a
separate package on purpose: pipeline, review and harness code must not be
able to import it (CLAUDE.md rule 4), enforced by the import-linter
contract in `.importlinter`. A publish is not a runtime event; it is
something an Administrator does, ledgered with author and diff, and it never
edits a prior version in place. Two ways in: `publish` from the configuration
files (the command line), and `publish_edited` from the settings an
Administrator edits on the screen (engine/admin_config.py, F-00.6) and from
the user-defined document types saved as types are made on the Files page
(F-09.11), which `write_user_types_file` also writes back to their file.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import yaml
from pydantic import BaseModel

from ..config import option_ids
from ..intake import checklist_terms
from ..lap.income_config import income_problems
from ..lap.policy import grid_problems
from .schema import SECTION_MODELS, UserDocumentTypesSection, cross_check

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"


def _canonical_json(data: dict) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")


def section_hash(data: dict) -> str:
    return hashlib.sha256(_canonical_json(data)).hexdigest()


def _merkle_root(section_hashes: dict[str, str]) -> str:
    """Hash of the sorted (section, hash) pairs — the version id."""
    joined = "".join(f"{name}:{h}" for name, h in sorted(section_hashes.items()))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def _load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


INGESTION_SECTIONS = {
    "document_types": "document_types.json", "fields": "fields.yaml", "validators": "validators.yaml",
    "quality": "quality.yaml", "routing": "routing.yaml", "llm": "llm.yaml", "confidence": "confidence.yaml", "decision": "decision.yaml",
    "integrity": "integrity.yaml",  # F-07A
    "keywords": "keywords.yaml",    # page typing by keywords (decision 14)
}


def load_ingestion_sections() -> dict[str, dict]:
    """The document-processing service's configuration (config/ingestion/), stored raw: the service
    validates it against its own models when it loads the version, and
    `python -m ingestion.cli config-validate config/ingestion` checks it before a publish."""
    out: dict[str, dict] = {}
    for name, fname in INGESTION_SECTIONS.items():
        path = CONFIG_DIR / "ingestion" / fname
        if not path.is_file():
            raise FileNotFoundError(f"missing ingestion config section: {path}")
        out[name] = json.loads(path.read_text(encoding="utf-8")) if path.suffix == ".json" else _load_yaml(path)
    return out


def _section_path(name: str, private_dir: Path | None) -> Path:
    """config/<name>.yaml, or <private_dir>/<name>.yaml when that file exists: RBL's own norms and
    matrix are published from a git-ignored directory (workflow/private/config), never committed. The
    user-defined document types are read from the file they are written to (`user_types_file`)."""
    if private_dir is not None and (Path(private_dir) / f"{name}.yaml").is_file():
        return Path(private_dir) / f"{name}.yaml"
    if name == "user_document_types":
        return user_types_file()
    return CONFIG_DIR / f"{name}.yaml"


def private_sections(private_dir: Path | None) -> list[str]:
    return sorted(name for name in SECTION_MODELS
                  if name not in SCREEN_SAVED_SECTIONS and _section_path(name, private_dir).parent != CONFIG_DIR)


def load_authored_sections(private_dir: Path | None = None) -> dict[str, BaseModel]:
    """Validate every authored config file under config/ (or its private override) against its schema."""
    sections: dict[str, BaseModel] = {}

    for name, model in SECTION_MODELS.items():
        path = _section_path(name, private_dir)
        if not path.is_file() and name in SCREEN_SAVED_SECTIONS:
            # Written when the first type is saved (a test copy's file, before any type is made there).
            sections[name] = model()
            continue
        if not path.is_file():
            raise FileNotFoundError(f"missing authored config section: {path}")
        # `authored`: a key a section's schema does not define is refused here, not dropped (schema.py).
        sections[name] = model.model_validate(_load_yaml(path), context={"authored": True})

    problems = cross_check(sections, load_ingestion_sections(), facilities=option_ids("facilities"),
                           products=option_ids("products"), checklist_terms=checklist_terms())
    problems += [f"lap_grids.{p}" for p in grid_problems(sections["lap_grids"])]
    problems += [f"lap_income_programs.{p}" for p in income_problems(sections["lap_income_programs"])]
    if problems:
        raise ValueError("config cross-check failed:\n  " + "\n  ".join(problems))
    return sections


_HELD = threading.local()


@contextmanager
def store_lock(data_root: Path) -> Iterator[None]:
    """One publish at a time on a data root, across threads and processes (the engine's workers, the command line). A
    publish reads the version now published and writes the next: two interleaved would leave the later one standing
    and drop the other's change unnoticed. A caller that reads, changes and publishes holds it over all three; taking
    it again inside (the publish itself) is allowed."""
    held = getattr(_HELD, "roots", None)
    if held is None:
        held = _HELD.roots = set()
    key = str(Path(data_root).resolve())
    if key in held:
        yield
        return
    store = Path(data_root) / "config_store"
    store.mkdir(parents=True, exist_ok=True)
    with (store / ".lock").open("a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        held.add(key)
        try:
            yield
        finally:
            held.discard(key)
            fcntl.flock(handle, fcntl.LOCK_UN)


def publish(*, data_root: Path, author: str, note: str = "", private_dir: Path | None = None) -> dict:
    """Validate every authored section, hash it, and — if the resulting
    version doesn't already exist — write it immutably and point
    published.json at it. Returns the version record."""
    with store_lock(data_root):
        return _publish(data_root=data_root, author=author, note=note, private_dir=private_dir)


def _publish(*, data_root: Path, author: str, note: str, private_dir: Path | None) -> dict:
    sections = load_authored_sections(private_dir)
    if _keep_saved_types(data_root, sections):
        problems = cross_check(sections, load_ingestion_sections(), facilities=option_ids("facilities"),
                               products=option_ids("products"), checklist_terms=checklist_terms())
        if problems:
            raise ValueError("config cross-check failed:\n  " + "\n  ".join(problems))
    section_dumps = {name: model.model_dump(mode="json") for name, model in sections.items()}
    section_dumps.update({f"ingestion.{name}": data for name, data in load_ingestion_sections().items()})
    return _write_version(data_root, section_dumps, author=author, note=note, origin="cli",
                          private=private_sections(private_dir))


# The sections an Administrator edits on the screen (F-00.6).
EDITABLE_SECTIONS = ("tolerances", "policy", "crosschecks", "approval_matrix", "statements")
# The sections a person adds to from a case's screens, each save a new version (F-09.11). They hold only what was saved
# on the screen, so a publish from the files keeps them (`_keep_saved_types`).
SCREEN_SAVED_SECTIONS = ("user_document_types",)
# F-09.11: every save of a user-defined document type also rewrites this file with the section (all but the names of
# the files the types were made from), and a publish from the files reads it. CREDITIQ_USER_TYPES_FILE moves it: the
# tests and a test copy write their own.
USER_TYPES_FILE = CONFIG_DIR / "user_document_types.yaml"
USER_TYPES_HEADER = """\
# User-defined document types (docs/functional-requirements.md F-09.11), each for the appraisals of one product.
# A type is saved here automatically when a person makes a document type on an appraisal's Files page, and is
# published as a new configuration version at the same time (engine/admin_config.py); this file is then rewritten
# with every saved type. The classifier never reads this section (the document service loads only the ingestion
# sections): a person assigns a user-defined type to a document the classifier could not identify, and the model
# reads the fields named here, or proposes them when none are named. A publish from these files keeps the types
# published already.

"""


def user_types_file() -> Path:
    """Where the user-defined document types are written and read (F-09.11)."""
    return Path(os.environ.get("CREDITIQ_USER_TYPES_FILE") or USER_TYPES_FILE)


def write_user_types_file(section: UserDocumentTypesSection) -> Path:
    """F-09.11: the section as saved, written over the file (`user_types_file`) after each save, in the shape a
    publish from the files reads. Replaced in one step, so a publish never reads half a file. Returns the path."""
    path = user_types_file()
    # The file is kept in the repository, and the name of the file a type was made from can name a borrower: it
    # stays in the published version in the data root only, and a publish from the files keeps it there
    # (`_keep_saved_types`).
    types = section.model_dump(mode="json", exclude={"types": {"__all__": {"made_from_file"}}})["types"]
    body = yaml.safe_dump({"types": types}, sort_keys=False, allow_unicode=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(USER_TYPES_HEADER + body, encoding="utf-8")
    os.replace(partial, path)
    return path


def _keep_saved_types(data_root: Path, sections: dict[str, BaseModel]) -> bool:
    """A publish from the files keeps the user-defined document types saved on the screen (F-09.11), ahead of any the
    file adds: the file is rewritten after each save, and a publish from an older copy of it must not undo a save.
    Each saved type is kept as published, so the name of the file it was made from, which the file never holds, is
    kept too. True when some were kept."""
    current = _published(data_root)
    if current is None or "user_document_types" not in current["section_hashes"]:
        return False
    path = Path(data_root) / "config_store" / "versions" / current["version"] / "user_document_types.json"
    saved = UserDocumentTypesSection.model_validate(json.loads(path.read_text(encoding="utf-8")))
    if not saved.types:
        return False
    from_files = sections["user_document_types"]
    assert isinstance(from_files, UserDocumentTypesSection)
    held = {t.id for t in saved.types}
    sections["user_document_types"] = UserDocumentTypesSection(
        types=[*saved.types, *(t for t in from_files.types if t.id not in held)])
    return True


def publish_edited(*, data_root: Path, author: str, note: str, sections: dict[str, BaseModel],
                   changes: list[dict]) -> dict:
    """Publish the settings an Administrator edited on the screen: every section of the version now
    published, with the edited ones replaced, validated as a file publish is. Recorded with
    origin "app" and the changes, so a later publish from the files cannot drop them unnoticed."""
    with store_lock(data_root):
        return _publish_edited(data_root=data_root, author=author, note=note, sections=sections, changes=changes)


def _publish_edited(*, data_root: Path, author: str, note: str, sections: dict[str, BaseModel],
                    changes: list[dict]) -> dict:
    current = _published(data_root)
    if current is None:
        raise ValueError("no configuration is published yet")
    unknown = set(sections) - set(EDITABLE_SECTIONS) - set(SCREEN_SAVED_SECTIONS)
    if unknown:
        raise ValueError(f"not editable on the screen: {', '.join(sorted(unknown))}")
    version_dir = Path(data_root) / "config_store" / "versions" / current["version"]
    dumps = {name: json.loads((version_dir / f"{name}.json").read_text(encoding="utf-8"))
             for name in current["section_hashes"]}
    models = {name: model.model_validate(dumps[name]) for name, model in SECTION_MODELS.items() if name in dumps}
    models.update(sections)
    ingestion = {name.removeprefix("ingestion."): data for name, data in dumps.items() if name.startswith("ingestion.")}
    problems = cross_check(models, ingestion, facilities=option_ids("facilities"),
                           products=option_ids("products"), checklist_terms=checklist_terms())
    if problems:
        raise ValueError("config cross-check failed:\n  " + "\n  ".join(problems))
    dumps.update({name: model.model_dump(mode="json") for name, model in sections.items()})
    return _write_version(data_root, dumps, author=author, note=note, origin="app",
                          private=current.get("private_sections", []), changes=changes)


def _published(data_root: Path) -> dict | None:
    path = Path(data_root) / "config_store" / "published.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _edited_on_screen(data_root: Path) -> set[str]:
    """The sections the Administrator changed on the screen since the last publish from the files: the sections of
    the changes the screen publishes recorded, newest first, back to the first publish that was not from the screen.
    A user-defined type saved from a case (F-09.11) records no settings change, so it puts nothing at risk."""
    log = Path(data_root) / "config_store" / "publish_log.jsonl"
    entries = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()] \
        if log.is_file() else []
    out: set[str] = set()
    for e in reversed(entries):
        if e.get("origin") != "app":
            break
        out |= {c["section"] for c in e.get("changes") or [] if isinstance(c, dict) and c.get("section")}
    return out


def app_edits_at_risk(*, data_root: Path, private_dir: Path | None = None) -> list[str]:
    """What a publish from the configuration files would undo: when the version now published was
    edited on the screen, each edited section whose files say otherwise. Empty otherwise."""
    current = _published(data_root)
    if current is None or current.get("origin") != "app":
        return []
    version_dir = Path(data_root) / "config_store" / "versions" / current["version"]
    files = load_authored_sections(private_dir)
    edited = _edited_on_screen(data_root)
    out = []
    for name in EDITABLE_SECTIONS:
        if name not in edited:
            continue
        published = json.loads((version_dir / f"{name}.json").read_text(encoding="utf-8"))
        if section_hash(published) != section_hash(files[name].model_dump(mode="json")):
            out.append(name)
    return out


def _write_version(data_root: Path, section_dumps: dict[str, dict], *, author: str, note: str, origin: str,
                   private: list[str], changes: list[dict] | None = None) -> dict:
    section_hashes = {name: section_hash(dump) for name, dump in section_dumps.items()}
    version = _merkle_root(section_hashes)

    store_dir = Path(data_root) / "config_store"
    version_dir = store_dir / "versions" / version
    published_path = store_dir / "published.json"

    is_new = not version_dir.is_dir()
    if is_new:
        version_dir.mkdir(parents=True)
        for name, dump in section_dumps.items():
            (version_dir / f"{name}.json").write_text(
                json.dumps(dump, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
        (version_dir / "_manifest.json").write_text(
            json.dumps({"section_hashes": section_hashes, "version": version}, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )

    prior = None
    if published_path.is_file():
        prior = json.loads(published_path.read_text(encoding="utf-8"))

    record = {
        "version": version,
        "published_at": datetime.now(timezone.utc).isoformat(),
        "author": author,
        "note": note,
        "section_hashes": section_hashes,
        "prior_version": prior["version"] if prior else None,
        "private_sections": private,
        "origin": origin,
    }
    if changes is not None:
        record["changes"] = changes
    store_dir.mkdir(parents=True, exist_ok=True)
    published_path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    history_path = store_dir / "publish_log.jsonl"
    with history_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, sort_keys=True) + "\n")

    return record
