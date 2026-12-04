"""Phase 1 tests: xv_config loads and validates verification_fields.yaml + tolerances.yaml."""

from pathlib import Path

import pytest
import yaml

CONFIG = Path(__file__).parent.parent / "config"


def _load_tolerances_yaml():
    """Load tolerances directly from YAML (bypasses published-config requirement)."""
    from engine.configstore.schema import TolerancesSection
    raw = yaml.safe_load((CONFIG / "tolerances.yaml").read_text())
    return TolerancesSection.model_validate(raw)


# ---------------------------------------------------------------------------
# Tolerance schema
# ---------------------------------------------------------------------------

class TestToleranceSchema:
    def test_percent_tolerances_load(self):
        section = _load_tolerances_yaml()
        tols = {t.key: t for t in section.tolerances}
        t = tols["turnover_variance"]
        assert t.percent == 1.0
        assert t.value == pytest.approx(1.0)
        assert t.unit == "%"

    def test_ratio_tolerance_loads(self):
        section = _load_tolerances_yaml()
        tols = {t.key: t for t in section.tolerances}
        t = tols["name_match"]
        assert t.ratio == pytest.approx(0.90)
        assert t.value == pytest.approx(0.90)
        assert t.unit == "ratio"

    def test_days_tolerance_loads(self):
        section = _load_tolerances_yaml()
        tols = {t.key: t for t in section.tolerances}
        t = tols["itr_due_days"]
        assert t.days == 214
        assert t.value == pytest.approx(214)
        assert t.unit == "days"

    def test_amount_and_pass_when_absent_by_default(self):
        section = _load_tolerances_yaml()
        tols = {t.key: t for t in section.tolerances}
        assert tols["turnover_variance"].amount is None
        assert tols["turnover_variance"].pass_when is None

    def test_all_expected_keys_present(self):
        section = _load_tolerances_yaml()
        keys = {t.key for t in section.tolerances}
        required = {
            "turnover_variance", "declared_turnover_variance", "profit_variance",
            "comparatives_variance", "facility_amount_match", "balance_variance",
            "emi_amount_match", "name_match", "emi_min_occurrences",
            "turnover_window_min_months", "itr_due_days",
        }
        assert required <= keys


# ---------------------------------------------------------------------------
# verification_fields.yaml loads
# ---------------------------------------------------------------------------

class TestVerificationFieldsLoad:
    @pytest.fixture
    def vf_config(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG)

    def test_all_vf_ids_present(self, vf_config):
        ids = {f.id for f in vf_config.verification_fields}
        assert {"VF-01", "VF-02", "VF-03", "VF-04",
                "VF-05", "VF-07", "VF-08",
                "VF-09", "VF-10", "VF-11"} <= ids

    def test_vf08_disabled(self, vf_config):
        vf08 = vf_config.by_id("VF-08")
        assert vf08 is not None
        assert vf08.enabled is False

    def test_vf08_not_in_enabled(self, vf_config):
        enabled_ids = {f.id for f in vf_config.enabled_fields}
        assert "VF-08" not in enabled_ids

    def test_scalar_fields_have_sources(self, vf_config):
        for f in vf_config.enabled_fields:
            if f.kind == "scalar":
                assert len(f.sources) > 0, f"{f.id} has no sources"

    def test_set_fields_have_members(self, vf_config):
        for f in vf_config.enabled_fields:
            if f.kind == "set":
                assert f.members is not None, f"{f.id} missing members"
                assert len(f.members.lists) > 0


# ---------------------------------------------------------------------------
# VF-01: identity, PAN
# ---------------------------------------------------------------------------

class TestVF01:
    @pytest.fixture
    def vf01(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-01")

    def test_area(self, vf01):
        assert vf01.area == "identity"

    def test_has_pan_source(self, vf01):
        froms = [s.from_ for s in vf01.sources if s.from_]
        assert any("pan" in f for f in froms)

    def test_derive_sources_use_pan_from_gstin(self, vf01):
        derived = [s for s in vf01.sources if s.derive == "pan_from_gstin"]
        assert len(derived) >= 2

    def test_case_documents_optional(self, vf01):
        case_doc = next(
            (s for s in vf01.sources if s.from_ and "case_documents" in s.from_), None
        )
        assert case_doc is not None
        assert case_doc.optional is True

    def test_default_compare_exact(self, vf01):
        assert vf01.compare.method == "exact"


# ---------------------------------------------------------------------------
# VF-04: name comparison with tolerance
# ---------------------------------------------------------------------------

class TestVF04:
    @pytest.fixture
    def vf04(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-04")

    def test_compare_method_name(self, vf04):
        assert vf04.compare.method == "name"

    def test_compare_tolerance_name_match(self, vf04):
        assert vf04.compare.tolerance == "name_match"


# ---------------------------------------------------------------------------
# VF-05: turnover with windows
# ---------------------------------------------------------------------------

class TestVF05:
    @pytest.fixture
    def vf05(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-05")

    def test_has_completed_years(self, vf05):
        assert vf05.windows.completed_years is not None
        assert vf05.windows.completed_years.count == 2

    def test_has_year_to_date(self, vf05):
        assert vf05.windows.year_to_date is not None
        assert vf05.windows.year_to_date.snap == "coarsest_grain"

    def test_completed_years_tolerance(self, vf05):
        cmp = vf05.windows.completed_years.compare
        assert cmp.method == "amount"
        assert cmp.tolerance == "turnover_variance"

    def test_year_to_date_method_none(self, vf05):
        assert vf05.windows.year_to_date.compare.method == "none"

    def test_sources_include_audited_and_bank(self, vf05):
        froms = {s.from_ for s in vf05.sources if s.from_}
        assert any("audited_financial_statements" in f for f in froms)
        assert any("derive" == "cleansed_credits" or s.derive == "cleansed_credits"
                   for s in vf05.sources)


# ---------------------------------------------------------------------------
# VF-07: profit before tax
# ---------------------------------------------------------------------------

class TestVF07:
    @pytest.fixture
    def vf07(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-07")

    def test_no_year_to_date(self, vf07):
        assert vf07.windows.year_to_date is None

    def test_has_completed_years(self, vf07):
        assert vf07.windows.completed_years is not None


# ---------------------------------------------------------------------------
# VF-09: set field — directors
# ---------------------------------------------------------------------------

class TestVF09:
    @pytest.fixture
    def vf09(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-09")

    def test_kind_set(self, vf09):
        assert vf09.kind == "set"

    def test_match_on_includes_name(self, vf09):
        assert "name" in vf09.members.match_on

    def test_name_attribute_has_name_parts_method(self, vf09):
        attr = vf09.attributes.get("name")
        assert attr is not None
        assert attr.compare.method == "name_parts"
        assert attr.compare.tolerance == "name_match"


# ---------------------------------------------------------------------------
# VF-11: set field — obligations
# ---------------------------------------------------------------------------

class TestVF11:
    @pytest.fixture
    def vf11(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-11")

    def test_kind_set(self, vf11):
        assert vf11.kind == "set"

    def test_match_on_lender(self, vf11):
        assert vf11.members.match_on == ["lender"]

    def test_has_sanctioned_amount_attribute(self, vf11):
        attr = vf11.attributes.get("sanctioned_amount")
        assert attr is not None
        assert attr.compare.method == "amount"
        assert attr.compare.tolerance == "facility_amount_match"

    def test_sanction_letter_in_lists(self, vf11):
        froms = [lst.from_ for lst in vf11.members.lists if lst.from_]
        assert any("sanction_letter" in f for f in froms)


# ---------------------------------------------------------------------------
# CompareSpec validation
# ---------------------------------------------------------------------------

class TestCompareSpec:
    def test_exact_needs_no_tolerance(self):
        from engine.xv_config import CompareSpec
        spec = CompareSpec(method="exact")
        assert spec.tolerance is None

    def test_amount_requires_tolerance(self):
        from engine.xv_config import CompareSpec
        import pydantic
        with pytest.raises(pydantic.ValidationError):
            CompareSpec(method="amount")

    def test_name_requires_tolerance(self):
        from engine.xv_config import CompareSpec
        import pydantic
        with pytest.raises(pydantic.ValidationError):
            CompareSpec(method="name")


# ---------------------------------------------------------------------------
# Unknown derive is rejected
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Tolerance.passes and description (new methods added in configstore.schema)
# ---------------------------------------------------------------------------

class TestTolerancePasses:
    def _tol(self, *, percent=None, amount=None, pass_when=None):
        from engine.configstore.schema import Tolerance
        data = {"key": "tv", "label": "Test", "source": "provisional",
                "value": percent or 0.0, "unit": "%"}
        if percent is not None:
            data["percent"] = percent
        if amount is not None:
            data["amount"] = amount
        if pass_when is not None:
            data["pass_when"] = pass_when
        return Tolerance.model_validate(data)

    def test_within_percent_passes(self):
        t = self._tol(percent=1.0)
        assert t.passes(gap=9000.0, larger=1000000.0) is True   # 0.9%

    def test_outside_percent_fails(self):
        t = self._tol(percent=1.0)
        assert t.passes(gap=15000.0, larger=1000000.0) is False  # 1.5%

    def test_exact_match_passes(self):
        t = self._tol(percent=1.0)
        assert t.passes(gap=0.0, larger=5000000.0) is True

    def test_zero_larger_no_crash(self):
        t = self._tol(percent=1.0)
        assert t.passes(gap=0.0, larger=0.0) is True

    def test_either_passes_on_abs_even_when_pct_fails(self):
        t = self._tol(percent=0.5, amount=200000, pass_when="either")
        # gap = 150000: 15% > 0.5% but ≤ 200000 → pass on absolute
        assert t.passes(gap=150000.0, larger=1000000.0) is True

    def test_either_fails_when_both_fail(self):
        t = self._tol(percent=0.5, amount=50000, pass_when="either")
        # gap = 300000: 30% > 0.5% and > 50000
        assert t.passes(gap=300000.0, larger=1000000.0) is False

    def test_description_contains_percent(self):
        t = self._tol(percent=2.0)
        desc = t.description(gap=10000.0, larger=1000000.0)
        assert "2%" in desc or "2.0%" in desc

    def test_description_says_within_on_pass(self):
        t = self._tol(percent=2.0)
        desc = t.description(gap=10000.0, larger=1000000.0)
        assert "within" in desc

    def test_description_says_exceeds_on_fail(self):
        t = self._tol(percent=0.5)
        desc = t.description(gap=10000.0, larger=1000000.0)
        assert "exceeds" in desc


class TestSourceSpecValidation:
    def test_unknown_derive_rejected(self):
        from engine.xv_config import SourceSpec
        import pydantic
        with pytest.raises(pydantic.ValidationError):
            SourceSpec(**{"from": "doc.field", "derive": "not_a_real_derive"})

    def test_known_derive_accepted(self):
        from engine.xv_config import SourceSpec
        s = SourceSpec(**{"from": "gstr_3b.gstin", "derive": "pan_from_gstin"})
        assert s.derive == "pan_from_gstin"

    def test_missing_from_and_derive_rejected(self):
        from engine.xv_config import SourceSpec
        import pydantic
        with pytest.raises(pydantic.ValidationError):
            SourceSpec()
