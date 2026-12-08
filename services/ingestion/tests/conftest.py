import json
import os
from pathlib import Path

import pytest

from ingestion.config import loader
from ingestion.config.loader import load_dir
from ingestion.contracts import FileSpec
from ingestion.llm.openai import FixtureProvider
from ingestion.llm.recorder import ModelClient
from ingestion.pipeline import Ingestor
from ingestion.store import Store
from ingestion.util import sha256_hex

HERE = Path(__file__).parent
CONFIG = HERE.parent.parent.parent / "config" / "ingestion"

# The tests run with the model settings their recordings were made under, whatever provider the shipped
# configuration names (config/ingestion/llm.yaml may point at an Azure deployment): every configuration a
# test builds has these values, and no deployment. With the shipped OpenAI settings this changes nothing.
PINNED_MODEL = {"provider": "openai", "model": "gpt-5.4-nano", "base_url": "https://api.openai.com/v1",
                "api_key_env": "OPENAI_API_KEY"}
_build = loader._build


def _pinned_build(raw: dict, version: str):
    llm = {k: v for k, v in dict(raw.get("llm") or {}).items() if k != "deployment"}
    return _build({**raw, "llm": {**llm, **PINNED_MODEL}}, version)


_pinned_build.unpinned = _build   # for a test of a provider other than the pinned one
loader._build = _pinned_build
OVERLAY = HERE / "fixtures" / "southgate_config"
FIXTURE_DOCS = Path(os.environ.get("INGEST_FIXTURE_DOCS", HERE.parent.parent.parent / "workflow" / "docs" / "reference" / "fixtures" / "southgate"))

pytestmark = pytest.mark.skipif(not FIXTURE_DOCS.exists(), reason="fixture documents not present")


IN_SCOPE = {
    "Southgate_Certificate_of_Incorporation.pdf": "certificate_of_incorporation",
    "Southgate_MOA_AOA.pdf": "memorandum_articles_of_association",
    "Southgate_Entity_PAN.pdf": "company_pan",
    "Southgate_Director_KYC_Iyer_x2.pdf": "director_kyc",
    "Southgate_Board_Resolution_draft.pdf": "board_resolution_borrowing",
    "Southgate_Audited_FS_FY2024.pdf": "audited_financial_statements",
    "Southgate_Audited_FS_FY2025.pdf": "audited_financial_statements",
    "Southgate_ITR_FY2024_FY2025.pdf": "income_tax_return",
    "Southgate_GSTR3B_Dec2025_Jul2026.pdf": "gstr_3b",
    "Southgate_CCB_CA_Statements_12m.pdf": "bank_statement",
    # A declaration of nil facilities is a declaration of existing facilities that declares none.
    "Southgate_Nil_Facilities_Declaration.pdf": "existing_facilities_declaration",
    # Types added for the restructure (decision 14).
    "Southgate_Provisional_FY2026.pdf": "provisional_financial_statements",
    "Southgate_Stock_BookDebt_30Jun2026.pdf": "stock_statement",
}
OUT_OF_SCOPE = ["Southgate_Title_Deed_Coimbatore_Unit.pdf"]


@pytest.fixture(autouse=True)
def _fresh_breakers():
    """Each test starts with every model server's breaker closed (they are kept per process)."""
    from ingestion.llm import errors

    errors.reset_breakers()
    yield
    errors.reset_breakers()


@pytest.fixture(scope="session")
def cfg():
    return load_dir(CONFIG, version="test", overlay=OVERLAY)


@pytest.fixture(scope="session")
def rules_cfg(cfg):
    """The same configuration with every type read by rules first (the model only fills what is left): for tests of that path."""
    c = cfg.model_copy(deep=True)
    for t in c.fields.types.values():
        t.extraction = "rules"
    return c


def fixture_doc(name: str) -> bytes:
    """The corpus is git-ignored source material (workflow/docs/reference/fixtures/southgate,
    or INGEST_FIXTURE_DOCS). Without it the tests that read a document skip; the rest still run.
    The `pytestmark` above cannot do this, as pytest does not propagate it from a conftest."""
    path = FIXTURE_DOCS / name
    if not path.exists():
        pytest.skip(f"fixture document not present: {path}")
    return path.read_bytes()


def spec(name: str, data: bytes, ctype: str = "application/pdf", fid: str = "f1") -> FileSpec:
    return FileSpec(file_id=fid, sha256=sha256_hex(data), original_name=name, content_type=ctype)


@pytest.fixture()
def ingestor(cfg):
    return Ingestor(cfg, Store(), None, None)


@pytest.fixture(scope="session")
def results(cfg):
    """Every in-scope sample processed once with signals only (no model, no OCR), as a business banking case's."""
    ing = Ingestor(cfg, Store(), None, None)
    return {n: ing.process_file("CASE", spec(n, fixture_doc(n)), fixture_doc(n), "bbg") for n in [*IN_SCOPE, *OUT_OF_SCOPE]}


def values(doc) -> dict:
    return {k: f.value for k, f in doc.fields.items() if f.status == "found"}
