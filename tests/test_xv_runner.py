"""Phase 7 tests: xv_runner — integration layer between XV engine and pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

CONFIG = Path(__file__).parent.parent / "config"


def _nothing_expected():
    from engine.xv_runner import _Expected
    return _Expected(expected=set(), on_file=set(), type_names={})


NOTHING_EXPECTED = _nothing_expected()


# ---------------------------------------------------------------------------
# Minimal stub CaseFacts (only the fields xv_runner touches)
# ---------------------------------------------------------------------------

@dataclass
class _Month:
    month: str
    bank: float | None
    bank_evidence: list = field(default_factory=list)


@dataclass
class _Obligation:
    lender: str
    variants: list
    account: str
    months: list
    typical_amount: float
    debits: int
    evidence: list = field(default_factory=list)


@dataclass
class _CaseFacts:
    case_id: str = "BBG-2026-000001"
    months: list = field(default_factory=list)
    obligations: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# _extra_by_field: CollectedValue injection
# ---------------------------------------------------------------------------

class TestExtraByField:
    def _vf_config(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG)

    def test_no_months_gives_nothing(self):
        from engine.xv_runner import _extra_by_field
        assert "VF-05" not in _extra_by_field(self._vf_config(), _CaseFacts())

    def test_bank_credits_by_month_for_vf05(self):
        from engine.xv_runner import _extra_by_field
        facts = _CaseFacts(months=[_Month("2024-04", 100_000.0), _Month("2024-05", 0.0)])
        extras = _extra_by_field(self._vf_config(), facts)["VF-05"]
        # A covered month with no credits is a month of nothing, not a gap.
        assert {cv.period_key: cv.value for cv in extras} == {"2024-04": 100_000.0, "2024-05": 0.0}
        assert {(cv.grain, cv.doc_type) for cv in extras} == {("month", "bank_statement")}

    def test_a_month_not_every_account_covers_is_left_out(self):
        from engine.xv_runner import _extra_by_field
        facts = _CaseFacts(months=[_Month("2024-04", None), _Month("2024-05", 90_000.0)])
        extras = _extra_by_field(self._vf_config(), facts)["VF-05"]
        assert [cv.period_key for cv in extras] == ["2024-05"]

    def test_obligations_are_not_turnover(self):
        from engine.xv_runner import _extra_by_field
        obl = _Obligation(lender="Tidewater Finance", variants=[], account="SBI-1234",
                          months=["2024-04", "2024-05"], typical_amount=50_000.0, debits=2)
        assert "VF-05" not in _extra_by_field(self._vf_config(), _CaseFacts(obligations=[obl]))


# ---------------------------------------------------------------------------
# _tol_text: tolerance formatting
# ---------------------------------------------------------------------------

class TestTolText:
    """A limit in words, whether the rule states it or names a shared one."""

    def _named(self, unit, value, **extra):
        from engine.configstore.schema import Tolerance
        from engine.xv_compare import limit_of
        from engine.xv_config import CompareSpec
        t = Tolerance(key="t", label="t", value=value, unit=unit, source="provisional", **extra)
        return limit_of(CompareSpec(method="amount" if unit != "ratio" else "name", tolerance="t"), {"t": t})

    def test_percent(self):
        from engine.xv_runner import _tol_text
        assert _tol_text(self._named("%", 1.5)) == "1.5%"

    def test_ratio(self):
        from engine.xv_runner import _tol_text
        assert _tol_text(self._named("ratio", 0.90)) == "90%"

    def test_a_count_or_days_is_no_limit_for_a_comparison(self):
        from engine.xv_runner import _tol_text
        assert self._named("days", 214) is None
        assert _tol_text(None) is None

    def test_a_shared_limit_with_rupees(self):
        from engine.xv_runner import _tol_text
        assert _tol_text(self._named("%", 1, percent=1, amount=50000, pass_when="both")) == "1% and INR 50,000"

    def test_the_rules_own_limit(self):
        from engine.xv_config import Limit
        from engine.xv_runner import _tol_text
        assert _tol_text(Limit(percent=2, amount=100000)) == "2% or INR 1,00,000"
        assert _tol_text(Limit(amount=25000)) == "INR 25,000"
        assert _tol_text(Limit(similarity=0.85)) == "85%"


# ---------------------------------------------------------------------------
# _sides: FindingSide assembly from CompareResult
# ---------------------------------------------------------------------------

class TestSides:
    def _result(self, sides_data):
        from engine.xv_compare import CompareResult, SideResult
        sides = [SideResult(source_index=i, doc_type=dt, value=v, differs=d)
                 for i, (dt, v, d) in enumerate(sides_data)]
        return CompareResult(outcome="fail", sides=sides, gap_pct=5.0)

    def test_every_page_of_a_document_type_is_one_source(self):
        from engine.contracts import Evidence
        from engine.xv_compare import CompareResult, SideResult
        from engine.xv_runner import _sides
        pages = [SideResult(source_index=5, doc_type="gstr_3b", value="AAACK1234F",
                            evidence=[Evidence(document_id=f"r{i}", page=1)]) for i in range(19)]
        [side] = _sides(CompareResult(outcome="pass", sides=pages), {"gstr_3b": "GSTR-3B"})
        assert side.label == "GSTR-3B" and side.value == "AAACK1234F"
        assert len(side.evidence) == 19

    def test_documents_of_one_type_that_disagree_are_a_side_each(self):
        from engine.xv_runner import _sides
        result = self._result([("income_tax_return", "AAACK1234F", False),
                               ("income_tax_return", "aaack1234f ", False),
                               ("income_tax_return", "AAACK9876Q", True)])
        sides = _sides(result, {})
        assert [(s.value, s.differs) for s in sides] == [("AAACK1234F", False), ("AAACK9876Q", True)]

    def test_one_side_per_doc_type(self):
        from engine.xv_runner import _sides
        result = self._result([
            ("company_pan", "AABCU9603R", False),
            ("income_tax_return", "ZZZCC1234P", True),
        ])
        sides = _sides(result, {"company_pan": "Company PAN", "income_tax_return": "ITR"})
        assert len(sides) == 2
        labels = [s.label for s in sides]
        assert "Company PAN" in labels
        assert "ITR" in labels

    def test_differs_flag_set(self):
        from engine.xv_runner import _sides
        result = self._result([
            ("company_pan", "AABCU9603R", False),
            ("income_tax_return", "ZZZCC1234P", True),
        ])
        sides = _sides(result, {})
        itr_side = next(s for s in sides if s.sources == ["income_tax_return"])
        assert itr_side.differs is True

    def test_empty_sides_gives_empty(self):
        from engine.xv_runner import _sides
        from engine.xv_compare import CompareResult
        result = CompareResult(outcome="missing")
        assert _sides(result, {}) == []


# ---------------------------------------------------------------------------
# _field_result_to_findings: scalar FieldResult → list[Finding]
# ---------------------------------------------------------------------------

class TestFieldResultToFindings:
    def _make_field_result(self, outcome="pass", scope="2023-24", period_key="2024-03-31"):
        from engine.xv_compare import CompareResult
        from engine.xv_evaluate import FieldResult, WindowResult
        cr = CompareResult(outcome=outcome, sides=[], gap_pct=5.0 if outcome == "fail" else None,
                           gap_abs=50_000.0 if outcome == "fail" else None)
        wr = WindowResult(scope=scope, period_key=period_key, result=cr)
        vf = MagicMock()
        vf.id = "VF-05"
        vf.title = "Turnover"
        vf.area = "turnover"
        vf.severity = "serious"
        vf.blocking = True
        vf.windows = MagicMock()
        vf.windows.completed_years = MagicMock()
        vf.windows.completed_years.compare.tolerance = "turnover_variance"
        vf.windows.year_to_date = None
        vf.compare.tolerance = None
        vf.line = None
        vf.case_field = None
        return FieldResult(field_id="VF-05", title="Turnover", area="turnover", enabled=True,
                           windows=[wr]), vf

    def test_one_window_one_finding(self):
        from engine.xv_runner import _field_result_to_findings
        from engine.configstore.schema import Tolerance
        tols = {"turnover_variance": Tolerance(key="tv", label="tv", value=1.0, unit="%",
                                                percent=1.0, source="provisional")}
        fr, vf = self._make_field_result(outcome="fail")
        findings = _field_result_to_findings(fr, vf, "BBG-2026-000001", "v1", {}, tols, NOTHING_EXPECTED)
        assert len(findings) == 1
        f = findings[0]
        assert f.rule_id == "VF-05"
        assert f.outcome == "fail"
        assert f.severity == "serious"
        assert f.blocking is True
        assert f.scope == "2023-24"
        assert "1%" in (f.tolerance or "")

    def test_pass_outcome_preserved(self):
        from engine.xv_runner import _field_result_to_findings
        fr, vf = self._make_field_result(outcome="pass")
        findings = _field_result_to_findings(fr, vf, "BBG-2026-000001", "v1", {}, {}, NOTHING_EXPECTED)
        assert findings[0].outcome == "pass"
        assert "consistent" in findings[0].explanation

    def test_finding_id_stable(self):
        from engine.xv_runner import _field_result_to_findings
        fr, vf = self._make_field_result(outcome="fail")
        f1 = _field_result_to_findings(fr, vf, "BBG-2026-000001", "v1", {}, {}, NOTHING_EXPECTED)
        f2 = _field_result_to_findings(fr, vf, "BBG-2026-000001", "v1", {}, {}, NOTHING_EXPECTED)
        assert f1[0].id == f2[0].id

    def test_amount_set_from_gap_abs(self):
        from engine.xv_runner import _field_result_to_findings
        fr, vf = self._make_field_result(outcome="fail")
        findings = _field_result_to_findings(fr, vf, "BBG-2026-000001", "v1", {}, {}, NOTHING_EXPECTED)
        assert findings[0].amount == pytest.approx(50_000.0)


# ---------------------------------------------------------------------------
# _set_result_to_finding: SetResult → Finding
# ---------------------------------------------------------------------------

class TestSetResultToFinding:
    def _vf09(self):
        vf = MagicMock()
        vf.id = "VF-09"
        vf.title = "Directors and promoters"
        vf.area = "identity"
        vf.severity = "serious"
        vf.blocking = True
        return vf

    def _member_result(self, is_gap=False, attr_fail=False):
        from engine.xv_sets import Member, MemberResult, AttributeCompare
        m = Member(canonical_name="Ravi Menon")
        mr = MemberResult(member=m, is_gap=is_gap)
        if attr_fail:
            mr.attributes = [AttributeCompare(attribute="name", outcome="fail")]
        return mr

    def test_pass_outcome(self):
        from engine.xv_runner import _set_result_to_finding
        from engine.xv_sets import SetResult
        sr = SetResult(field_id="VF-09", outcome="pass",
                       members=[self._member_result(is_gap=False)])
        f = _set_result_to_finding(sr, self._vf09(), "BBG-2026-000001", "v1", NOTHING_EXPECTED, {})
        assert f.outcome == "pass"
        assert f.rule_id == "VF-09"

    def test_fail_outcome_explains_gaps(self):
        from engine.xv_runner import _set_result_to_finding
        from engine.xv_sets import SetResult
        sr = SetResult(field_id="VF-09", outcome="fail",
                       members=[self._member_result(is_gap=True)])
        f = _set_result_to_finding(sr, self._vf09(), "BBG-2026-000001", "v1", NOTHING_EXPECTED, {})
        assert f.outcome == "fail"
        assert "1 member" in f.explanation

    def test_too_little_to_compare_without_an_expected_document_does_not_apply(self):
        from engine.xv_runner import _set_result_to_finding
        from engine.xv_sets import SetResult
        sr = SetResult(field_id="VF-09", outcome="missing")
        f = _set_result_to_finding(sr, self._vf09(), "BBG-2026-000001", "v1", NOTHING_EXPECTED, {})
        assert f.outcome == "not_applicable"
        assert f.missing == []

    def test_too_little_to_compare_names_the_expected_documents_not_on_file(self):
        from engine.xv_config import load_verification_fields
        from engine.xv_runner import _Expected, _set_result_to_finding
        from engine.xv_sets import SetResult
        vf09 = load_verification_fields(CONFIG).by_id("VF-09")
        exp = _Expected(expected={"director_kyc", "commercial_bureau_report"},
                        on_file={"director_kyc", "memorandum_articles_of_association"}, type_names=NAMES)
        sr = SetResult(field_id="VF-09", outcome="missing", lists_on_file=[0])
        f = _set_result_to_finding(sr, vf09, "BBG-2026-000001", "v1", exp, {})
        assert f.outcome == "incomplete"
        assert f.missing == ["Commercial bureau report"]
        assert f.explanation == (
            "Director KYC available. Commercial bureau report not available. Memorandum and articles of "
            "association on file, but does not state the directors and promoters.")


    def test_detail_rows_built(self):
        from engine.xv_runner import _set_result_to_finding
        from engine.xv_sets import SetResult
        sr = SetResult(field_id="VF-09", outcome="fail",
                       members=[self._member_result(is_gap=True, attr_fail=True)])
        f = _set_result_to_finding(sr, self._vf09(), "BBG-2026-000001", "v1", NOTHING_EXPECTED, {})
        assert f.detail is not None
        assert len(f.detail.rows) == 1
        assert f.detail.rows[0].flagged is True

    def test_each_cell_of_the_member_table_opens_its_page(self):
        """A tick opens where that list names the member; a dash opens that list's pages, so the
        reader can see the name is not on it; an identifier opens where it is stated."""
        from engine.contracts import Evidence
        from engine.xv_config import load_verification_fields
        from engine.xv_runner import _member_table
        from engine.xv_sets import Member, MemberResult, MemberRow, MemberValue, SetResult
        vf09 = load_verification_fields(CONFIG).by_id("VF-09")
        assert "din" in vf09.members.match_on

        def ev(doc, page, y=0.1):
            return Evidence(document_id=doc, page=page, bbox=(0.1, y, 0.5, y + 0.02))

        din = MemberValue(0, 0, "director_kyc", "kyc1", "07714208", evidence=[ev("kyc1", 1)])
        both = Member(canonical_name="Arvind Rao", keys={"din": [din]}, list_sources={0, 1},
                      rows=[MemberRow(0, "director_kyc", "kyc1", {}, evidence=[ev("kyc1", 1)]),
                            MemberRow(1, "moa", "moa", {}, evidence=[ev("moa", 3, 0.4)])])
        one = Member(canonical_name="Kiran Veluri", list_sources={0},
                     rows=[MemberRow(0, "director_kyc", "kyc2", {}, evidence=[ev("kyc2", 6)])])
        sr = SetResult(field_id="VF-09", outcome="fail", lists_on_file=[0, 1],
                       members=[MemberResult(member=both), MemberResult(member=one, is_gap=True,
                                                                        missing_from=[1])])
        detail = _member_table(sr, vf09, {})
        arvind, kiran = detail.rows
        assert len(arvind.cell_evidence) == len(arvind.cells)
        assert [[(e.document_id, e.page) for e in c] for c in arvind.cell_evidence] == [
            [("kyc1", 1)], [("kyc1", 1)], [("moa", 3)], []]
        # Kiran is not on the second list: its cell opens that list's page, no one's line boxed.
        assert kiran.cells[2] == "—"
        assert [(e.document_id, e.page, e.bbox) for e in kiran.cell_evidence[2]] == [("moa", 3, None)]
        assert [(e.document_id, e.page) for e in kiran.cell_evidence[1]] == [("kyc2", 6)]

# ---------------------------------------------------------------------------
# Too little to compare: what gave a value, what is not on file, what says nothing for the period
# ---------------------------------------------------------------------------

NAMES = {
    "audited_financial_statements": "Audited financial statements",
    "income_tax_return": "Income tax return",
    "gstr_3b": "GSTR-3B",
    "bank_statement": "Bank statement",
    "director_kyc": "Director KYC",
    "memorandum_articles_of_association": "Memorandum and articles of association",
    "commercial_bureau_report": "Commercial bureau report",
}


class TestTooLittle:
    def _vf(self, field_id):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id(field_id)

    def _exp(self, on_file, expected=()):
        from engine.xv_runner import _Expected
        return _Expected(expected=set(expected), on_file=set(on_file), type_names=NAMES)

    def test_documents_on_file_that_do_not_cover_the_year(self):
        from engine.xv_runner import _too_little
        exp = self._exp({"audited_financial_statements", "income_tax_return", "gstr_3b", "bank_statement"})
        outcome, text, missing = _too_little(self._vf("VF-05"), exp, ["audited_financial_statements"], "2024-25")
        assert outcome == "not_applicable" and missing == []
        assert text == ("Audited financial statements available. Income tax return, GSTR-3B and bank statement "
                        "on file, but do not state the turnover for 2024-25.")

    def test_documents_not_on_file_are_named_and_make_it_incomplete_when_expected(self):
        from engine.xv_runner import _too_little
        exp = self._exp({"audited_financial_statements"}, expected={"income_tax_return"})
        outcome, text, missing = _too_little(self._vf("VF-07"), exp, ["audited_financial_statements"], "2025-26")
        assert outcome == "incomplete" and missing == ["Income tax return"]
        assert text == "Audited financial statements available. Income tax return not available."

    def test_a_reference_source_is_not_mandatory(self):
        from engine.xv_runner import _required_types
        # VF-07's gross total income and acknowledgement are shown beside the comparison only.
        assert _required_types(self._vf("VF-07")) == ["audited_financial_statements", "income_tax_return"]

    def test_nothing_on_file(self):
        from engine.xv_runner import _too_little
        outcome, text, missing = _too_little(self._vf("VF-07"), self._exp(set()), [], "2025-26")
        assert outcome == "not_applicable"
        assert text == "Audited financial statements and income tax return not available."



# ---------------------------------------------------------------------------
# severity / blocking fields in YAML
# ---------------------------------------------------------------------------

class TestVFSeverityBlocking:
    @pytest.fixture
    def vf_config(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG)

    def test_vf01_serious_blocking(self, vf_config):
        vf = vf_config.by_id("VF-01")
        assert vf.severity == "serious"
        assert vf.blocking is True

    def test_vf04_serious_blocking(self, vf_config):
        vf = vf_config.by_id("VF-04")
        assert vf.severity == "serious"
        assert vf.blocking is True

    def test_vf05_serious_blocking(self, vf_config):
        vf = vf_config.by_id("VF-05")
        assert vf.severity == "serious"
        assert vf.blocking is True

    def test_vf07_moderate_not_blocking(self, vf_config):
        vf = vf_config.by_id("VF-07")
        assert vf.severity == "moderate"
        assert vf.blocking is False

    def test_vf09_serious_blocking(self, vf_config):
        vf = vf_config.by_id("VF-09")
        assert vf.severity == "serious"
        assert vf.blocking is True

    def test_vf11_moderate_not_blocking(self, vf_config):
        vf = vf_config.by_id("VF-11")
        assert vf.severity == "moderate"
        assert vf.blocking is False


# ---------------------------------------------------------------------------
# Sets checked member by member (VF-10, VF-11)
# ---------------------------------------------------------------------------

class TestMemberFindings:
    def _vf11(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-11")

    def test_the_bank_instalments_become_rows_of_the_bank_list(self):
        from engine.xv_runner import _injected_rows
        vf11 = self._vf11()
        facts = _CaseFacts(obligations=[_Obligation(lender="TIDEWATER FIN", variants=[], account="·1234",
                                                    months=["Apr 2025"] * 19, typical_amount=37300.0, debits=19)])
        [row] = _injected_rows(vf11, facts)
        assert vf11.members.lists[row.list_index].derive == "recurring_instalments"
        assert (row.doc_type, row.keys, row.values) == (
            "bank_statement", {"lender": "TIDEWATER FIN"}, {"recurring_instalments.typical_amount": 37300.0})

    def _set_result(self, bank_emi=50000.0, bank_lender="TIDEWATER FIN"):
        from engine.xv_compare import CompareResult, SideResult
        from engine.xv_sets import AttributeCompare, Member, MemberResult, MemberRow, SetResult
        rows = [MemberRow(0, "existing_facilities_declaration", "d1", {"lender": "Tidewater Finance Limited"}),
                MemberRow(3, "bank_statement", "bank", {"lender": bank_lender})]
        member = Member(canonical_name="Tidewater Finance Limited", list_sources={0, 3}, rows=rows)
        emi = CompareResult(outcome="pass", sides=[SideResult(0, "existing_facilities_declaration", 50000.0),
                                                   SideResult(1, "bank_statement", bank_emi)], gap_abs=0.0)
        attrs = [AttributeCompare("instalment", "pass", result=emi),
                 AttributeCompare("outstanding", "skip", result=CompareResult(outcome="skip"))]
        return SetResult(field_id="VF-11", lists_on_file=[0, 3],
                         members=[MemberResult(member=member, attributes=attrs)])

    def test_a_finding_for_the_member_and_one_for_each_compared_attribute(self):
        from engine.xv_runner import _member_findings
        names = {"existing_facilities_declaration": "Declaration of existing facilities",
                 "bank_statement": "Bank statement"}
        found = _member_findings(self._set_result(), self._vf11(), "BBG-2026-000001", "v1", names, {})
        assert [(f.scope, f.outcome) for f in found] == [
            ("Tidewater Finance Limited", "pass"), ("Tidewater Finance Limited · Instalment", "pass")]
        named, emi = found
        assert [(s.label, s.value) for s in named.sides] == [
            ("Declaration of existing facilities", "Tidewater Finance Limited"), ("Bank statement", "TIDEWATER FIN")]
        assert named.detail.columns == ["Declaration of existing facilities", "Bank statement"]
        assert [r.label for r in named.detail.rows] == ["Named", "Instalment", "Outstanding"]
        assert [s.value for s in emi.sides] == [50000.0, 50000.0]
        assert len({f.id for f in found}) == 2


class TestVFSets:
    def test_accounts_and_obligations_are_checked_member_by_member(self):
        from engine.xv_config import load_verification_fields
        config = load_verification_fields(CONFIG)
        assert config.by_id("VF-10").members.per_member and config.by_id("VF-11").members.per_member
        assert not config.by_id("VF-09").members.per_member

    def test_the_bank_need_not_name_every_lender_and_instalments_are_compared(self):
        from engine.xv_config import load_verification_fields
        vf11 = load_verification_fields(CONFIG).by_id("VF-11")
        bank = next(s for s in vf11.members.lists if s.derive == "recurring_instalments")
        assert bank.complete is False
        assert vf11.attributes["instalment"].compare.tolerance == "emi_amount_match"


# ---------------------------------------------------------------------------
# _window_to_finding: the sources as blocks side by side, with the parts of a sum
# ---------------------------------------------------------------------------

class TestSourceColumns:
    """A window's finding carries a block per source (F-19.7): its value, provenance and coverage,
    and for a value summed from months or returns, each of them with its page and the total."""

    PROVENANCE = {"audited_financial_statements": "borrower_supplied", "gstr_3b": "independent",
                  "bank_statement": "independent"}
    NAMES = {"audited_financial_statements": "Audited financial statements", "gstr_3b": "GSTR-3B",
             "bank_statement": "Bank statement", "income_tax_return": "Income tax return"}

    def _window(self, gst_months=12):
        from engine.contracts import Evidence
        from engine.xv_combine import CombinedValue
        from engine.xv_compare import CompareResult, SideResult
        from engine.xv_evaluate import WindowResult

        def page(doc, n):
            return [Evidence(document_id=doc, page=n)]

        months = [f"{2025 + (m >= 13)}-{(m - 1) % 12 + 1:02d}" for m in range(4, 4 + gst_months)]
        gst_parts = [CombinedValue(source_index=1, doc_type="gstr_3b", period_key=k, value=10_000_000.0 + i,
                                   evidence=page(f"doc-gst-{i}", 1), grain="return_period")
                     for i, k in enumerate(months)]
        gst_total = sum(p.value for p in gst_parts)
        audited = CombinedValue(source_index=0, doc_type="audited_financial_statements",
                                period_key="2026-03-31", value=gst_total, evidence=page("doc-afs", 4), grain="year")
        gst = CombinedValue(source_index=1, doc_type="gstr_3b", period_key="2026-03-31", value=gst_total,
                            evidence=[e for p in gst_parts for e in p.evidence], grain="year", parts=gst_parts)
        reference = CombinedValue(source_index=2, doc_type="income_tax_return", period_key="2026-03-31",
                                  value=1.0, grain="year", role="reference")
        cr = CompareResult(outcome="pass", sides=[
            SideResult(source_index=0, doc_type="audited_financial_statements", value=gst_total,
                       evidence=audited.evidence),
            SideResult(source_index=1, doc_type="gstr_3b", value=gst_total, evidence=gst.evidence),
        ])
        return WindowResult(scope="2025-26", period_key="2026-03-31", result=cr,
                            values=[audited, gst, reference]), gst_total

    def _finding(self, wr):
        from engine.xv_runner import _window_to_finding
        vf = TestFieldResultToFindings()._make_field_result()[1]
        return _window_to_finding(vf, wr, "BBG-2026-000001", "v1", self.NAMES, {}, NOTHING_EXPECTED,
                                  self.PROVENANCE)

    def test_a_block_per_source_in_order_with_provenance(self):
        wr, total = self._window()
        f = self._finding(wr)
        assert [c.key for c in f.columns] == ["audited_financial_statements", "gstr_3b", "income_tax_return"]
        assert [c.label for c in f.columns] == ["Audited financial statements", "GSTR-3B", "Income tax return"]
        assert [c.provenance for c in f.columns] == [["borrower_supplied"], ["independent"], []]
        assert all(c.unit == "inr" for c in f.columns)
        assert [c.value for c in f.columns] == [s.value for s in f.sides]
        # A reference value (not judged) is a block after the compared ones, marked as such.
        assert [c.role for c in f.columns] == ["judged", "judged", "reference"]

    def test_a_summed_value_lists_its_months_and_the_total(self):
        wr, total = self._window()
        gst = self._finding(wr).columns[1]
        assert gst.coverage == "12 monthly returns, Apr 2025 to Mar 2026"
        assert gst.row_columns == ["Month", "Amount"]
        months = [r for r in gst.rows if r.kind == "row"]
        assert [r.cells[0] for r in months][:2] == ["Apr 2025", "May 2025"]
        assert len(months) == 12
        assert all(len(r.evidence) == 1 for r in months)
        (total_row,) = [r for r in gst.rows if r.kind == "total"]
        assert total_row.cells == ["Total 2025-26", total]
        # The months shown are the ones added: they come to the total, not re-added on screen.
        assert sum(r.cells[1] for r in months) == pytest.approx(total)

    def test_a_summed_value_opens_every_line_it_was_added_from_in_month_order(self):
        wr, _ = self._window()
        gst = self._finding(wr).columns[1]
        # The 12 returns' lines, April first, whatever order the documents came in.
        assert [e.document_id for e in gst.evidence] == [f"doc-gst-{i}" for i in range(12)]

    def test_a_year_figure_says_its_year_and_has_no_rows(self):
        wr, _ = self._window()
        audited = self._finding(wr).columns[0]
        assert audited.coverage == "Year ended 31 Mar 2026"
        assert audited.rows == []
        assert len(audited.evidence) == 1

    def test_values_and_outcome_are_unchanged(self):
        wr, total = self._window()
        f = self._finding(wr)
        assert f.outcome == "pass"
        assert [s.value for s in f.sides if s.role == "judged"] == [total, total]
        assert [(s.value, s.differs) for s in f.sides if s.role == "reference"] == [(1.0, False)]

    def test_whole_years_keep_the_months_they_add(self):
        from engine.xv_combine import CombinedValue, _whole_years
        months = [CombinedValue(source_index=0, doc_type="gstr_3b", period_key=f"{2025 + (m > 12)}-{(m - 1) % 12 + 1:02d}",
                                value=1.0, grain="return_period") for m in range(15, 3, -1)]
        (year,) = _whole_years(months, 4)
        assert year.value == 12.0
        assert [p.period_key for p in year.parts][:2] == ["2025-04", "2025-05"]
        assert len(year.parts) == 12

    def test_whole_years_keep_every_line_their_months_add(self):
        # A month of bank credits rests on each credit in it: the year opens all of them, in month order.
        from engine.xv_combine import CombinedValue, _whole_years
        months = [CombinedValue(source_index=0, doc_type="bank_statement", period_key=f"{2025 + (m > 12)}-{(m - 1) % 12 + 1:02d}",
                                value=3.0, grain="month",
                                evidence=[f"{m}-{i}" for i in range(3)]) for m in range(15, 3, -1)]
        (year,) = _whole_years(months, 4)
        assert len(year.evidence) == 36
        assert year.evidence[:4] == ["4-0", "4-1", "4-2", "5-0"]

    def test_year_to_date_keeps_its_months(self):
        from engine.xv_combine import CombinedValue
        from engine.xv_evaluate import _totals_by_source
        months = [CombinedValue(source_index=0, doc_type="bank_statement", period_key=f"2026-0{m}", value=2.0,
                                grain="month") for m in (6, 4, 5)]
        (total,) = _totals_by_source(months)
        assert total.value == 6.0
        assert [p.period_key for p in total.parts] == ["2026-04", "2026-05", "2026-06"]

    def test_the_measured_gap_is_a_leg_between_the_lowest_and_highest(self):
        from engine.contracts import Evidence
        from engine.xv_compare import CompareResult, SideResult
        from engine.xv_evaluate import WindowResult
        cr = CompareResult(outcome="fail", gap_pct=13.9, gap_abs=23_900_000.0, sides=[
            SideResult(source_index=0, doc_type="gstr_3b", value=148_000_000.0,
                       evidence=[Evidence(document_id="d1", page=1)]),
            SideResult(source_index=1, doc_type="bank_statement", value=171_900_000.0,
                       evidence=[Evidence(document_id="d2", page=1)]),
        ])
        f = self._finding(WindowResult(scope="2025-26", period_key="2026-03-31", result=cr))
        (leg,) = f.gaps
        assert leg.label == "Gap between GSTR-3B and Bank statement"
        assert (leg.amount, leg.pct, leg.base, leg.breached) == (23_900_000.0, 13.9, "Bank statement", True)

    def test_a_month_of_bank_credits_carries_every_credit_counted_in_it(self):
        from engine.contracts import Evidence
        from engine.xv_combine import CombinedValue
        from engine.xv_compare import CompareResult, SideResult
        from engine.xv_evaluate import WindowResult

        def line(n):
            return Evidence(document_id="doc-bank", page=1, bbox=(0.1, 0.1 * n, 0.9, 0.1 * n + 0.02))

        april = CombinedValue(source_index=0, doc_type="bank_statement", period_key="2025-04", value=300.0,
                              evidence=[line(1), line(2), line(3)], grain="month")
        may = CombinedValue(source_index=0, doc_type="bank_statement", period_key="2025-05", value=100.0,
                            evidence=[line(4)], grain="month")
        total = CombinedValue(source_index=0, doc_type="bank_statement", period_key=None, value=400.0,
                              evidence=april.evidence + may.evidence, grain="month", parts=[april, may])
        cr = CompareResult(outcome="skip", sides=[
            SideResult(source_index=0, doc_type="bank_statement", value=400.0, evidence=total.evidence)])
        f = self._finding(WindowResult(scope="Apr–May 2025", period_key="2025-05", result=cr, values=[total]))
        (bank,) = f.columns
        assert bank.row_columns == ["Month", "Credits", "Amount"]
        assert [r.cells for r in bank.rows] == [["Apr 2025", 3, 300.0], ["May 2025", 1, 100.0],
                                                ["Total Apr–May 2025", 4, 400.0]]
        assert len(bank.rows[0].evidence) == 3

    def test_bank_credits_list_what_was_left_out_of_the_count_in_their_months(self):
        from engine.contracts import Evidence
        from engine.contracts.facts import Exclusion
        from engine.xv_combine import CombinedValue
        from engine.xv_compare import CompareResult, SideResult
        from engine.xv_evaluate import WindowResult
        from engine.xv_runner import _window_to_finding

        page = [Evidence(document_id="doc-bank", page=2)]
        april = CombinedValue(source_index=0, doc_type="bank_statement", period_key="2025-04", value=300.0,
                              evidence=page, grain="month")
        total = CombinedValue(source_index=0, doc_type="bank_statement", period_key=None, value=300.0,
                              evidence=page, grain="month", parts=[april])
        cr = CompareResult(outcome="skip", sides=[
            SideResult(source_index=0, doc_type="bank_statement", value=300.0, evidence=page)])
        wr = WindowResult(scope="Apr 2025", period_key="2025-04", result=cr, values=[total])
        excluded = [
            Exclusion(rule="EX-1", label="Loan disbursal", account="HARBOUR ·1234", date="2025-04-09",
                      narration="LOAN DISB 0012", amount=5_000_000.0, evidence=page),
            # Outside the window's months: not listed.
            Exclusion(rule="EX-2", label="Own transfer", account="HARBOUR ·1234", date="2025-06-01",
                      narration="SELF TRF", amount=10.0),
        ]
        vf = TestFieldResultToFindings()._make_field_result()[1]
        (bank,) = _window_to_finding(vf, wr, "BBG-2026-000001", "v1", self.NAMES, {}, NOTHING_EXPECTED,
                                     self.PROVENANCE, excluded).columns
        assert [r.kind for r in bank.rows] == ["row", "total", "excluded"]
        assert bank.rows[-1].cells == ["9 Apr 2025", "HARBOUR ·1234", "Loan disbursal: LOAN DISB 0012", 5_000_000.0]
        assert bank.rows[-1].evidence == page
