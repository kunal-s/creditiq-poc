"""Phase 2 tests: xv_collect — value collection from documents."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

CONFIG = Path(__file__).parent.parent / "config"


# ---------------------------------------------------------------------------
# Minimal Doc/Value stubs (avoid DB)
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
    """Minimal StatementsSection-like object for tests that don't need real statements."""
    cfg = MagicMock()
    cfg.column = "current_period"
    cfg.lines = {}
    cfg.itr_lines = {}
    cfg.sections = {}
    cfg.groups = {}
    return cfg


# ---------------------------------------------------------------------------
# _parse_from
# ---------------------------------------------------------------------------

class TestParsePath:
    def test_simple_field(self):
        from engine.xv_collect import _parse_from
        doc_type, field_or_col, table, line_id, is_itr = _parse_from("gstr_3b.gstin")
        assert doc_type == "gstr_3b"
        assert field_or_col == "gstin"
        assert table is None
        assert line_id is None
        assert not is_itr

    def test_statement_line(self):
        from engine.xv_collect import _parse_from
        doc_type, field_or_col, table, line_id, is_itr = _parse_from(
            "audited_financial_statements.line:revenue_from_operations"
        )
        assert doc_type == "audited_financial_statements"
        assert line_id == "revenue_from_operations"
        assert not is_itr

    def test_itr_line(self):
        from engine.xv_collect import _parse_from
        doc_type, _, table, line_id, is_itr = _parse_from(
            "income_tax_return.line_itr:profit_before_tax"
        )
        assert doc_type == "income_tax_return"
        assert line_id == "profit_before_tax"
        assert is_itr

    def test_a_returns_line_is_its_computations_however_written(self):
        # verification_fields.yaml writes "income_tax_return.line:turnover": read from itr_lines, not
        # from the audited statements' lines.
        from engine.xv_collect import _parse_from
        _, _, _, line_id, is_itr = _parse_from("income_tax_return.line:turnover")
        assert line_id == "turnover" and is_itr

    def test_a_return_is_for_the_year_before_its_assessment_year(self):
        from engine.xv_collect import _period_key_year
        assert _period_key_year(_make_doc("income_tax_return", assessment_year="2026-27")) == "2026-03-31"
        assert _period_key_year(_make_doc("income_tax_return", assessment_year="AY 2024-25",
                                          financial_year="2023-2024")) == "2024-03-31"

    def test_table_column(self):
        from engine.xv_collect import _parse_from
        doc_type, col, table, line_id, is_itr = _parse_from(
            "gstr_3b.outward_supplies.taxable_value"
        )
        assert doc_type == "gstr_3b"
        assert table == "outward_supplies"
        assert col == "taxable_value"
        assert line_id is None


# ---------------------------------------------------------------------------
# pan_from_gstin derive
# ---------------------------------------------------------------------------

class TestPanFromGstin:
    def test_extracts_pan(self):
        from engine.xv_collect import _derive_pan_from_gstin
        # GSTIN format: 2-char state + 10-char PAN + 1-char entity + 1-char Z + 1-char checksum
        pan = _derive_pan_from_gstin("27AABCU9603R1ZX")
        assert pan == "AABCU9603R"

    def test_short_string_returns_none(self):
        from engine.xv_collect import _derive_pan_from_gstin
        assert _derive_pan_from_gstin("ABCD") is None

    def test_non_string_returns_none(self):
        from engine.xv_collect import _derive_pan_from_gstin
        assert _derive_pan_from_gstin(None) is None


# ---------------------------------------------------------------------------
# collect_source: simple field
# ---------------------------------------------------------------------------

class TestCollectSimpleField:
    def setup_method(self):
        from engine.xv_config import SourceSpec
        self.spec = SourceSpec(**{"from": "company_pan.pan"})
        self.docs_by_type = {
            "company_pan": [_make_doc("company_pan", pan="AABCU9603R")]
        }
        self.cfg = _statements_cfg()

    def test_collects_value(self):
        from engine.xv_collect import collect_source
        results = collect_source(self.spec, 0, self.docs_by_type, self.cfg)
        assert len(results) == 1
        assert results[0].value == "AABCU9603R"

    def test_doc_type_set(self):
        from engine.xv_collect import collect_source
        results = collect_source(self.spec, 0, self.docs_by_type, self.cfg)
        assert results[0].doc_type == "company_pan"

    def test_source_index_set(self):
        from engine.xv_collect import collect_source
        results = collect_source(self.spec, 3, self.docs_by_type, self.cfg)
        assert results[0].source_index == 3

    def test_missing_doc_returns_empty(self):
        from engine.xv_collect import collect_source
        results = collect_source(self.spec, 0, {}, self.cfg)
        assert results == []

    def test_none_value_excluded(self):
        from engine.xv_collect import collect_source
        docs = {"company_pan": [_make_doc("company_pan")]}  # no pan field
        results = collect_source(self.spec, 0, docs, self.cfg)
        assert results == []

    def test_disabled_spec_returns_empty(self):
        from engine.xv_config import SourceSpec
        from engine.xv_collect import collect_source
        spec = SourceSpec(**{"from": "company_pan.pan", "enabled": False})
        results = collect_source(spec, 0, self.docs_by_type, self.cfg)
        assert results == []


# ---------------------------------------------------------------------------
# collect_source: derive on top of field
# ---------------------------------------------------------------------------

class TestCollectWithDerive:
    def test_pan_from_gstin(self):
        from engine.xv_config import SourceSpec
        from engine.xv_collect import collect_source
        spec = SourceSpec(**{"from": "gstr_3b.gstin", "derive": "pan_from_gstin"})
        docs = {"gstr_3b": [_make_doc("gstr_3b", gstin="27AABCU9603R1ZX")]}
        results = collect_source(spec, 0, docs, _statements_cfg())
        assert results[0].value == "AABCU9603R"

    def test_bad_gstin_excluded(self):
        from engine.xv_config import SourceSpec
        from engine.xv_collect import collect_source
        spec = SourceSpec(**{"from": "gstr_3b.gstin", "derive": "pan_from_gstin"})
        docs = {"gstr_3b": [_make_doc("gstr_3b", gstin="BAD")]}
        results = collect_source(spec, 0, docs, _statements_cfg())
        assert results == []


# ---------------------------------------------------------------------------
# collect_source: return_period grain
# ---------------------------------------------------------------------------

class TestReturnPeriodGrain:
    def test_period_key_set_from_tax_period(self):
        from engine.xv_config import SourceSpec
        from engine.xv_collect import collect_source
        spec = SourceSpec(**{"from": "gstr_3b.gstin", "grain": "return_period", "combine": "sum"})
        doc = _make_doc("gstr_3b", gstin="27AABCU9603R1ZX", tax_period="012024")
        results = collect_source(spec, 0, {"gstr_3b": [doc]}, _statements_cfg())
        assert results[0].period_key == "2024-01"

    def test_yyyy_mm_format_accepted(self):
        from engine.xv_config import SourceSpec
        from engine.xv_collect import collect_source
        spec = SourceSpec(**{"from": "gstr_3b.gstin", "grain": "return_period", "combine": "sum"})
        doc = _make_doc("gstr_3b", gstin="27AABCU9603R1ZX", tax_period="2024-03")
        results = collect_source(spec, 0, {"gstr_3b": [doc]}, _statements_cfg())
        assert results[0].period_key == "2024-03"

    def test_a_month_without_its_year_is_placed_by_the_financial_year(self):
        from engine.xv_config import SourceSpec
        from engine.xv_collect import collect_source
        spec = SourceSpec(**{"from": "gstr_3b.gstin", "grain": "return_period", "combine": "sum"})
        sep = _make_doc("gstr_3b", gstin="27AABCU9603R1ZX", tax_period="Sep", financial_year="2026-27")
        jan = _make_doc("gstr_3b", gstin="27AABCU9603R1ZX", tax_period="Jan", financial_year="2026-27")
        results = collect_source(spec, 0, {"gstr_3b": [sep, jan]}, _statements_cfg())
        assert [r.period_key for r in results] == ["2026-09", "2027-01"]

    def test_a_quarterly_return_covers_its_three_months(self):
        from engine.xv_config import SourceSpec
        from engine.xv_collect import collect_source
        spec = SourceSpec(**{"from": "gstr_3b.gstin", "grain": "return_period", "combine": "sum"})
        doc = _make_doc("gstr_3b", gstin="27AABCU9603R1ZX", tax_period="Jan-Mar", financial_year="2025-26")
        results = collect_source(spec, 0, {"gstr_3b": [doc]}, _statements_cfg())
        assert results[0].period_key == "2026-01_2026-03"

    def test_no_tax_period_gives_none_key(self):
        from engine.xv_config import SourceSpec
        from engine.xv_collect import collect_source
        spec = SourceSpec(**{"from": "gstr_3b.gstin", "grain": "return_period", "combine": "sum"})
        doc = _make_doc("gstr_3b", gstin="27AABCU9603R1ZX")
        results = collect_source(spec, 0, {"gstr_3b": [doc]}, _statements_cfg())
        assert results[0].period_key is None


# ---------------------------------------------------------------------------
# collect_source: table rows
# ---------------------------------------------------------------------------

class TestCollectTableRows:
    def _doc_with_rows(self, rows: list[dict]) -> _Doc:
        doc = _make_doc("gstr_3b")
        for i, row in enumerate(rows):
            for col, val in row.items():
                doc.fields[f"outward_supplies[{i}].{col}"] = _Value(
                    field_id=f"fv_{i}_{col}", value=val
                )
        return doc

    def test_collects_matching_rows(self):
        from engine.xv_config import SourceSpec
        from engine.xv_collect import collect_source
        # spec without rows selector — collects all rows with that column
        spec = SourceSpec(**{
            "from": "gstr_3b.outward_supplies.taxable_value",
            "grain": "return_period", "combine": "sum",
        })
        doc = self._doc_with_rows([
            {"particulars": "Outward taxable supplies", "taxable_value": "100000"},
            {"particulars": "Zero rated", "taxable_value": "50000"},
        ])
        doc.fields["tax_period"] = _Value("fv_tp", "2024-01")
        results = collect_source(spec, 0, {"gstr_3b": [doc]}, _statements_cfg())
        # Both rows collected (no rows selector)
        assert len(results) == 2
        assert all(r.period_key == "2024-01" for r in results)

    def test_numeric_string_converted_to_float(self):
        from engine.xv_config import SourceSpec
        from engine.xv_collect import collect_source
        spec = SourceSpec(**{
            "from": "gstr_3b.outward_supplies.taxable_value",
            "grain": "return_period", "combine": "sum",
        })
        doc = self._doc_with_rows([{"particulars": "supplies", "taxable_value": "1,234,567"}])
        results = collect_source(spec, 0, {"gstr_3b": [doc]}, _statements_cfg())
        assert results[0].value == pytest.approx(1234567.0)


# ---------------------------------------------------------------------------
# multiple docs of same type
# ---------------------------------------------------------------------------

class TestMultipleDocsPerType:
    def test_one_result_per_doc(self):
        from engine.xv_config import SourceSpec
        from engine.xv_collect import collect_source
        spec = SourceSpec(**{"from": "gstr_3b.gstin", "grain": "return_period"})
        docs = [
            _make_doc("gstr_3b", gstin="27AABCU9603R1ZX", tax_period="2024-01"),
            _make_doc("gstr_3b", gstin="27AABCU9603R1ZX", tax_period="2024-02"),
        ]
        docs[1].id = "doc_gstr_3b_2"
        results = collect_source(spec, 0, {"gstr_3b": docs}, _statements_cfg())
        assert len(results) == 2
        period_keys = {r.period_key for r in results}
        assert period_keys == {"2024-01", "2024-02"}


# ---------------------------------------------------------------------------
# docs_by_type index
# ---------------------------------------------------------------------------

class TestDocsByType:
    def test_indexed_by_all_types(self):
        from engine.xv_collect import docs_by_type
        doc = _make_doc("company_pan")
        doc.types = ["company_pan", "identity_document"]
        result = docs_by_type([doc])
        assert "company_pan" in result
        assert "identity_document" in result
        assert result["company_pan"][0] is doc
        assert result["identity_document"][0] is doc

    def test_multiple_docs_same_type(self):
        from engine.xv_collect import docs_by_type
        doc1 = _make_doc("gstr_3b")
        doc2 = _make_doc("gstr_3b")
        doc2.id = "doc_gstr_3b_2"
        result = docs_by_type([doc1, doc2])
        assert len(result["gstr_3b"]) == 2


# ---------------------------------------------------------------------------
# collect_field: collects across all sources
# ---------------------------------------------------------------------------

class TestCollectField:
    def test_collects_from_multiple_sources(self):
        from pathlib import Path
        from engine.xv_config import load_verification_fields
        from engine.xv_collect import collect_field, docs_by_type as _dbt
        vf = load_verification_fields(CONFIG).by_id("VF-01")
        docs = [
            _make_doc("company_pan", pan="AABCU9603R"),
            _make_doc("income_tax_return", pan="AABCU9603R"),
        ]
        result = collect_field(vf, _dbt(docs), _statements_cfg())
        types_seen = {r.doc_type for r in result}
        assert "company_pan" in types_seen
        assert "income_tax_return" in types_seen

    def test_derive_sources_produce_values(self):
        from engine.xv_config import load_verification_fields
        from engine.xv_collect import collect_field, docs_by_type as _dbt
        vf = load_verification_fields(CONFIG).by_id("VF-01")
        docs = [
            _make_doc("gstr_3b", gstin="27AABCU9603R1ZX"),
        ]
        result = collect_field(vf, _dbt(docs), _statements_cfg())
        derived = [r for r in result if r.value == "AABCU9603R"]
        assert len(derived) >= 1
