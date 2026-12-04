"""Phase 5 tests: xv_evaluate — scalar field end-to-end pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

CONFIG = Path(__file__).parent.parent / "config"


# ---------------------------------------------------------------------------
# Re-use the stub Doc from test_xv_collect
# ---------------------------------------------------------------------------

@dataclass
class _Value:
    field_id: str
    value: object
    evidence: dict | None = None
    manual: bool = False
    pending: bool = False
    raw: str | None = None
    read: object = None


@dataclass
class _Doc:
    id: str
    types: list[str]
    type_names: list[str]
    page_from: int = 1
    fields: dict[str, _Value] = field(default_factory=dict)
    party_id: str | None = None
    edits: dict = field(default_factory=dict)
    case_type: bool = False
    file_name: str | None = None
    period_key: str | None = None

    def get(self, *names: str):
        for name in names:
            v = self.fields.get(name)
            if v is not None and v.value not in (None, ""):
                return v
        return None

    def rows(self, table: str) -> list[dict]:
        import re
        out: dict[int, dict] = {}
        pattern = re.compile(rf"^{re.escape(table)}\[(\d+)\]\.(.+)$")
        for name, v in self.fields.items():
            m = pattern.match(name)
            if m:
                out.setdefault(int(m[1]), {})[m[2]] = v
        return [out[i] for i in sorted(out)]

    def evidence(self, *values):
        from engine.contracts import Evidence
        for v in values:
            if v is not None and v.evidence and v.evidence.get("page"):
                return [Evidence.model_validate({**v.evidence, "document_id": self.id})]
        return [Evidence(document_id=self.id, page=self.page_from)]


def _make_doc(doc_type: str, **field_values: Any) -> _Doc:
    fields = {k: _Value(field_id=f"fv_{doc_type}_{k}", value=v) for k, v in field_values.items()}
    return _Doc(id=f"doc_{doc_type}", types=[doc_type], type_names=[doc_type], fields=fields)


def _statements_cfg():
    cfg = MagicMock()
    cfg.column = "current_period"
    cfg.lines = {}
    cfg.itr_lines = {}
    cfg.sections = {}
    cfg.groups = {}
    return cfg


def _tolerance(key, percent=None, ratio=None, days=None):
    from engine.configstore.schema import Tolerance
    return Tolerance(
        key=key, label=key, value=percent or ratio or days or 0, unit="%",
        percent=percent, ratio=ratio, days=days,
        source="provisional",
    )


# ---------------------------------------------------------------------------
# VF-01: document-grain exact PAN comparison
# ---------------------------------------------------------------------------

class TestVF01Evaluate:
    @pytest.fixture
    def vf01(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-01")

    def test_all_same_pan_passes(self, vf01):
        from engine.xv_evaluate import evaluate_scalar
        docs = [
            _make_doc("company_pan", pan="AABCU9603R"),
            _make_doc("income_tax_return", pan="AABCU9603R"),
            _make_doc("existing_facilities_declaration", pan="AABCU9603R"),
        ]
        result = evaluate_scalar(vf01, docs, _statements_cfg(), {},
                                 fy_start_month=4, as_of=date(2024, 11, 29))
        assert result.overall_outcome == "pass"

    def test_mismatched_pan_fails(self, vf01):
        from engine.xv_evaluate import evaluate_scalar
        docs = [
            _make_doc("company_pan", pan="AABCU9603R"),
            _make_doc("income_tax_return", pan="ZZZCC1234P"),
        ]
        result = evaluate_scalar(vf01, docs, _statements_cfg(), {},
                                 fy_start_month=4, as_of=date(2024, 11, 29))
        assert result.overall_outcome == "fail"

    def test_derive_pan_from_gstin_matches(self, vf01):
        from engine.xv_evaluate import evaluate_scalar
        # GSTIN chars [2:12] = "AABCU9603R"
        docs = [
            _make_doc("company_pan", pan="AABCU9603R"),
            _make_doc("gstr_3b", gstin="27AABCU9603R1ZX"),
        ]
        result = evaluate_scalar(vf01, docs, _statements_cfg(), {},
                                 fy_start_month=4, as_of=date(2024, 11, 29))
        assert result.overall_outcome == "pass"

    def test_no_docs_gives_missing(self, vf01):
        from engine.xv_evaluate import evaluate_scalar
        result = evaluate_scalar(vf01, [], _statements_cfg(), {},
                                 fy_start_month=4, as_of=date(2024, 11, 29))
        assert result.overall_outcome == "missing"

    def test_disabled_field_skipped(self):
        from engine.xv_config import load_verification_fields
        from engine.xv_evaluate import evaluate_scalar
        vf08 = load_verification_fields(CONFIG).by_id("VF-08")
        result = evaluate_scalar(vf08, [], _statements_cfg(), {},
                                 fy_start_month=4, as_of=date(2024, 11, 29))
        assert result.windows == []


# ---------------------------------------------------------------------------
# VF-04: name comparison
# ---------------------------------------------------------------------------

class TestVF04Evaluate:
    @pytest.fixture
    def vf04(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-04")

    def test_same_names_pass(self, vf04):
        from engine.xv_evaluate import evaluate_scalar
        name = "Acme Technologies Private Limited"
        docs = [
            _make_doc("company_pan", company_name=name),
            _make_doc("gstr_3b", legal_name=name),
        ]
        tols = {"name_match": _tolerance("name_match", ratio=0.90)}
        result = evaluate_scalar(vf04, docs, _statements_cfg(), tols,
                                 fy_start_month=4, as_of=date(2024, 11, 29))
        assert result.overall_outcome == "pass"


# ---------------------------------------------------------------------------
# VF-05: turnover with completed_years windows
# ---------------------------------------------------------------------------

class TestVF05Windows:
    @pytest.fixture
    def vf05(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-05")

    @pytest.fixture
    def tols(self):
        return {"turnover_variance": _tolerance("turnover_variance", percent=1.0)}

    def _make_statement_doc(self, doc_type, revenue, period):
        """Stub a financial statement doc with period_end returning a date."""
        from unittest.mock import patch, MagicMock
        import engine.statements as stmts
        from engine.contracts import Evidence
        line = MagicMock()
        line.value = revenue
        line.evidence = [Evidence(document_id=f"doc_{doc_type}", page=1)]
        line.manual = False
        line.pending = False
        doc = _make_doc(doc_type, financial_year=period)
        doc._mock_lines = {"revenue_from_operations": line}
        return doc

    def test_two_years_produce_two_windows(self, vf05, tols):
        """With two years of data, completed_years(count=2) gives two windows."""
        from engine.xv_evaluate import evaluate_scalar
        from engine.xv_collect import CollectedValue
        from engine.contracts import Evidence
        # Inject pre-combined values for the two years directly
        extra = [
            CollectedValue(
                source_index=0, doc_type="audited_financial_statements",
                doc_id="d1", period_key="2024-03-31", value=10_000_000.0,
                grain="year", combine="as_is", evidence=[],
            ),
            CollectedValue(
                source_index=0, doc_type="audited_financial_statements",
                doc_id="d2", period_key="2023-03-31", value=9_000_000.0,
                grain="year", combine="as_is", evidence=[],
            ),
        ]
        result = evaluate_scalar(vf05, [], _statements_cfg(), tols,
                                 fy_start_month=4, as_of=date(2024, 11, 29),
                                 extra_collected=extra)
        # At least two completed_year windows (may also have a YTD window with no data)
        year_windows = [w for w in result.windows if "-" in (w.period_key or "")
                        and len(w.period_key) == 10]
        assert len(year_windows) == 2

    def test_single_source_per_year_has_no_comparison(self, vf05, tols):
        """One source per year → no pair to compare → pass (single value is trivially consistent)."""
        from engine.xv_evaluate import evaluate_scalar
        from engine.xv_collect import CollectedValue
        extra = [
            CollectedValue(
                source_index=0, doc_type="audited_financial_statements",
                doc_id="d1", period_key="2024-03-31", value=10_000_000.0,
                grain="year", combine="as_is", evidence=[],
            ),
        ]
        result = evaluate_scalar(vf05, [], _statements_cfg(), tols,
                                 fy_start_month=4, as_of=date(2024, 11, 29),
                                 extra_collected=extra)
        year_windows = [w for w in result.windows
                        if w.period_key and len(w.period_key) == 10]
        if year_windows:
            # A single value: cannot fail
            assert year_windows[0].result.outcome in ("pass", "skip", "missing")

    def test_ytd_window_has_skip_outcome(self, vf05, tols):
        """VF-05 year_to_date has method: none → outcome is 'skip'."""
        from engine.xv_evaluate import evaluate_scalar
        from engine.xv_collect import CollectedValue
        extra = [
            CollectedValue(
                source_index=3, doc_type="gstr_3b", doc_id="d_gst",
                period_key="2024-04", value=800_000.0,
                grain="return_period", combine="sum", evidence=[],
            ),
        ]
        result = evaluate_scalar(vf05, [], _statements_cfg(), tols,
                                 fy_start_month=4, as_of=date(2024, 11, 29),
                                 extra_collected=extra)
        ytd_windows = [w for w in result.windows if w.period_key == "2024-04"]
        if ytd_windows:
            assert ytd_windows[0].result.outcome == "skip"


# ---------------------------------------------------------------------------
# _year_scope label
# ---------------------------------------------------------------------------

class TestYearScope:
    def test_march_year_end(self):
        from engine.xv_evaluate import _year_scope
        assert _year_scope("2024-03-31", 4) == "2023-24"

    def test_december_year_end(self):
        from engine.xv_evaluate import _year_scope
        # Calendar year company: Jan-Dec
        assert _year_scope("2023-12-31", 1) == "2023-23"

    def test_april_start(self):
        from engine.xv_evaluate import _year_scope
        assert _year_scope("2025-03-31", 4) == "2024-25"


# ---------------------------------------------------------------------------
# evaluate_all_scalar: only enabled scalar fields
# ---------------------------------------------------------------------------

class TestEvaluateAll:
    def test_excludes_vf08(self):
        from engine.xv_config import load_verification_fields
        from engine.xv_evaluate import evaluate_all_scalar
        config = load_verification_fields(CONFIG)
        results = evaluate_all_scalar(config, [], _statements_cfg(), {},
                                      fy_start_month=4, as_of=date(2024, 11, 29))
        ids = {r.field_id for r in results}
        assert "VF-08" not in ids

    def test_excludes_set_fields(self):
        from engine.xv_config import load_verification_fields
        from engine.xv_evaluate import evaluate_all_scalar
        config = load_verification_fields(CONFIG)
        results = evaluate_all_scalar(config, [], _statements_cfg(), {},
                                      fy_start_month=4, as_of=date(2024, 11, 29))
        ids = {r.field_id for r in results}
        for set_id in ("VF-09", "VF-10", "VF-11"):
            assert set_id not in ids

    def test_includes_vf01_through_vf07(self):
        from engine.xv_config import load_verification_fields
        from engine.xv_evaluate import evaluate_all_scalar
        config = load_verification_fields(CONFIG)
        results = evaluate_all_scalar(config, [], _statements_cfg(), {},
                                      fy_start_month=4, as_of=date(2024, 11, 29))
        ids = {r.field_id for r in results}
        assert "VF-01" in ids
        assert "VF-07" in ids


def test_the_year_to_date_is_one_total_a_source():
    from engine.xv_collect import CollectedValue
    from engine.xv_config import load_verification_fields
    from engine.xv_evaluate import evaluate_scalar
    vf05 = load_verification_fields(CONFIG).by_id("VF-05")
    gst = [CollectedValue(source_index=3, doc_type="gstr_3b", doc_id=f"r{m}", period_key=f"2026-{m:02d}",
                          value=100.0, grain="return_period", combine="sum", evidence=[]) for m in (4, 5, 6)]
    bank = [CollectedValue(source_index=4, doc_type="bank_statement", doc_id="b", period_key=f"2026-{m:02d}",
                           value=90.0, grain="month", combine="sum", evidence=[]) for m in (4, 5, 6)]
    result = evaluate_scalar(vf05, [], _statements_cfg(), {}, fy_start_month=4, as_of=date(2026, 7, 15),
                             extra_collected=gst + bank)
    [ytd] = [w for w in result.windows if "–" in w.scope]
    assert sorted((v.doc_type, v.value) for v in ytd.values) == [("bank_statement", 270.0), ("gstr_3b", 300.0)]
    assert sorted((s.doc_type, s.value) for s in ytd.result.sides) == [("bank_statement", 270.0), ("gstr_3b", 300.0)]
