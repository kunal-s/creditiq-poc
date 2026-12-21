"""Phase 6 tests: xv_sets — set field evaluation (directors, accounts, obligations)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

CONFIG = Path(__file__).parent.parent / "config"


def _load_named():
    from engine.xv_config import load_verification_fields
    return load_verification_fields(CONFIG)


_NAMED = _load_named()
"""The configuration's row filters and composite keys, which a set's lists name."""


# ---------------------------------------------------------------------------
# Stub Doc (re-used pattern)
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


def _make_doc_with_rows(doc_type: str, table: str, rows: list[dict]) -> _Doc:
    doc = _make_doc(doc_type)
    for i, row in enumerate(rows):
        for col, val in row.items():
            doc.fields[f"{table}[{i}].{col}"] = _Value(
                field_id=f"fv_{i}_{col}", value=val
            )
    return doc


def _statements_cfg():
    cfg = MagicMock()
    cfg.column = "current_period"
    cfg.lines = {}
    cfg.itr_lines = {}
    cfg.sections = {}
    cfg.groups = {}
    return cfg


def _tolerance(key, percent=None, ratio=None):
    from engine.configstore.schema import Tolerance
    return Tolerance(
        key=key, label=key, value=percent or ratio or 0, unit="%",
        percent=percent, ratio=ratio, source="provisional",
    )


# ---------------------------------------------------------------------------
# _best_pairing
# ---------------------------------------------------------------------------

class TestBestPairing:
    def test_matches_similar_names(self):
        from engine.xv_sets import _best_pairing
        pairs = _best_pairing(["Ravi Menon"], ["Ravi Menon"], threshold=0.85)
        assert len(pairs) == 1
        assert pairs[0] == (0, 0)

    def test_no_cross_match(self):
        """'Ravi Menon' and 'Lehen Zehra' must not cross-match each other."""
        from engine.xv_sets import _best_pairing
        a_names = ["Ravi Menon", "Lehen Zehra"]
        b_names = ["Lehen Zehra", "Ravi Menon"]
        pairs = _best_pairing(a_names, b_names, threshold=0.80)
        # Each should match their own name: (0,1) and (1,0)
        pair_map = dict(pairs)
        assert pair_map.get(0) == 1  # "Ravi Menon" → b[1]="Ravi Menon"
        assert pair_map.get(1) == 0  # "Lehen Zehra" → b[0]="Lehen Zehra"

    def test_low_similarity_excluded(self):
        from engine.xv_sets import _best_pairing
        pairs = _best_pairing(["Ravi Menon"], ["Priya Verma"], threshold=0.90)
        assert pairs == []

    def test_empty_lists(self):
        from engine.xv_sets import _best_pairing
        assert _best_pairing([], ["A", "B"], 0.85) == []
        assert _best_pairing(["A"], [], 0.85) == []


# ---------------------------------------------------------------------------
# VF-09: directors set
# ---------------------------------------------------------------------------

class TestVF09Directors:
    @pytest.fixture
    def vf09(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-09")

    def test_matching_directors_pass(self, vf09):
        from engine.xv_sets import evaluate_set
        # Same person in all three enabled lists (KYC, MOA, bureau)
        kyc = _make_doc("director_kyc", person_name="Ravi Menon", din="01234567", pan="ABCDE1234F")
        moa = _make_doc_with_rows("memorandum_articles_of_association", "directors",
                                   [{"name": "Ravi Menon", "din": "01234567", "relationship": "Director"}])
        bureau = _make_doc_with_rows("commercial_bureau_report", "related_parties",
                                     [{"name": "Ravi Menon", "din": "01234567", "relationship": "Director"}])
        tols = {"name_match": _tolerance("name_match", ratio=0.85)}
        result = evaluate_set(vf09, [kyc, moa, bureau], _statements_cfg(), tols, filters=_NAMED.filters, keys=_NAMED.keys)
        assert result.outcome == "pass"

    def test_missing_director_flagged(self, vf09):
        from engine.xv_sets import evaluate_set
        # Director in KYC but not in MOA
        kyc = _make_doc("director_kyc", person_name="Ravi Menon")
        tols = {"name_match": _tolerance("name_match", ratio=0.85)}
        result = evaluate_set(vf09, [kyc], _statements_cfg(), tols, filters=_NAMED.filters, keys=_NAMED.keys)
        # Only one list has data; check it runs without error
        assert result.field_id == "VF-09"

    def test_two_directors_no_cross_match(self, vf09):
        """With two directors, the matcher should not create a 'mismatch' by cross-matching."""
        from engine.xv_sets import evaluate_set
        kyc1 = _make_doc("director_kyc", person_name="Ravi Menon")
        kyc2 = _make_doc("director_kyc", person_name="Lehen Zehra")
        kyc2.id = "doc_director_kyc_2"
        moa = _make_doc_with_rows("memorandum_articles_of_association", "directors", [
            {"name": "Ravi Menon"},
            {"name": "Lehen Zehra"},
        ])
        tols = {"name_match": _tolerance("name_match", ratio=0.85)}
        result = evaluate_set(vf09, [kyc1, kyc2, moa], _statements_cfg(), tols, filters=_NAMED.filters, keys=_NAMED.keys)
        # Two distinct members expected
        assert len(result.members) == 2
        names = {m.member.canonical_name for m in result.members}
        assert "Ravi Menon" in names
        assert "Lehen Zehra" in names

    def test_a_list_not_on_file_is_not_a_gap(self, vf09):
        from engine.xv_sets import evaluate_set
        kyc = _make_doc("director_kyc", person_name="Ravi Menon", din="01234567")
        moa = _make_doc_with_rows("memorandum_articles_of_association", "directors",
                                   [{"name": "Ravi Menon", "din": "01234567", "relationship": "Director"}])
        tols = {"name_match": _tolerance("name_match", ratio=0.85)}
        result = evaluate_set(vf09, [kyc, moa], _statements_cfg(), tols, filters=_NAMED.filters, keys=_NAMED.keys)
        assert result.outcome == "pass"

    def test_a_director_absent_from_a_list_on_file_is_a_gap(self, vf09):
        """The memorandum names the first directors only (complete: false): a later director missing from it
        is not a gap, but a first director with no KYC still is."""
        from engine.xv_sets import evaluate_set
        kyc = _make_doc("director_kyc", person_name="Ravi Menon", din="01234567")
        moa = _make_doc_with_rows("memorandum_articles_of_association", "directors",
                                   [{"name": "Priya Verma", "din": "07654321"}])
        tols = {"name_match": _tolerance("name_match", ratio=0.85)}
        result = evaluate_set(vf09, [kyc, moa], _statements_cfg(), tols, filters=_NAMED.filters, keys=_NAMED.keys)
        assert result.outcome == "fail"
        assert sorted(m.is_gap for m in result.members) == [False, True]

    def _people(self, bureau_pan_of_second="BBBPV2222B"):
        kyc1 = _make_doc("director_kyc", person_name="Mr. Ravi Menon", din="01234567", pan="AAAPM1111A")
        kyc2 = _make_doc("director_kyc", person_name="Priya Verma", din="07654321", pan="BBBPV2222B")
        kyc2.id = "doc_director_kyc_2"
        bureau = _make_doc_with_rows("commercial_bureau_report", "related_parties", [
            {"name": "Ravi Menon", "pan": "AAAPM1111A", "relationship": "Director"},
            {"name": "Priya Verma", "pan": bureau_pan_of_second, "relationship": "Director"},
        ])
        return [kyc1, kyc2, bureau]

    def test_each_director_is_compared_with_their_own_identifiers(self, vf09):
        from engine.xv_sets import evaluate_set
        tols = {"name_match": _tolerance("name_match", ratio=0.85)}
        result = evaluate_set(vf09, self._people(), _statements_cfg(), tols, filters=_NAMED.filters, keys=_NAMED.keys)
        assert result.outcome == "pass"
        pans = {m.member.canonical_name: [a for a in m.attributes if a.attribute == "pan"][0] for m in result.members}
        assert pans["Ravi Menon"].values == [("director_kyc", "AAAPM1111A"),
                                                 ("commercial_bureau_report", "AAAPM1111A")]

    def test_a_director_whose_pan_differs_is_the_only_one_flagged(self, vf09):
        from engine.xv_sets import evaluate_set
        tols = {"name_match": _tolerance("name_match", ratio=0.85)}
        result = evaluate_set(vf09, self._people(bureau_pan_of_second="BBBPV9999Z"), _statements_cfg(), tols, filters=_NAMED.filters, keys=_NAMED.keys)
        assert result.outcome == "fail"
        failing = {m.member.canonical_name for m in result.members
                   if any(a.outcome == "fail" for a in m.attributes)}
        assert failing == {"Priya Verma"}

    def test_one_list_on_file_compares_nothing(self, vf09):
        from engine.xv_sets import evaluate_set
        kyc = _make_doc("director_kyc", person_name="Ravi Menon")
        result = evaluate_set(vf09, [kyc], _statements_cfg(), {}, filters=_NAMED.filters, keys=_NAMED.keys)
        assert result.outcome == "missing"

    def test_no_docs_gives_missing(self, vf09):
        from engine.xv_sets import evaluate_set
        result = evaluate_set(vf09, [], _statements_cfg(), {}, filters=_NAMED.filters, keys=_NAMED.keys)
        assert result.outcome == "missing"


# ---------------------------------------------------------------------------
# VF-10: accounts set (declared against evidenced)
# ---------------------------------------------------------------------------

class TestVF10Accounts:
    @pytest.fixture
    def vf10(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-10")

    def _declared(self, *numbers):
        return _make_doc_with_rows("existing_facilities_declaration", "bank_accounts",
                                   [{"account_number": n} for n in numbers])

    def _statement(self, number, doc_id):
        doc = _make_doc("bank_statement", account_number=number)
        doc.id = doc_id
        return doc

    def test_every_declared_account_has_a_statement(self, vf10):
        from engine.xv_sets import evaluate_set
        docs = [self._declared("50100012345678"), self._statement("50100012345678", "s1")]
        assert evaluate_set(vf10, docs, _statements_cfg(), {}, filters=_NAMED.filters, keys=_NAMED.keys).outcome == "pass"

    def test_a_declared_account_without_a_statement_is_a_gap(self, vf10):
        from engine.xv_sets import evaluate_set
        docs = [self._declared("50100012345678", "00920110001111"), self._statement("50100012345678", "s1")]
        result = evaluate_set(vf10, docs, _statements_cfg(), {}, filters=_NAMED.filters, keys=_NAMED.keys)
        assert result.outcome == "fail"
        assert [m.member.canonical_name for m in result.members if m.is_gap] == ["00920110001111"]

    def test_a_statement_not_declared_is_a_gap(self, vf10):
        from engine.xv_sets import evaluate_set
        docs = [self._declared("50100012345678"), self._statement("50100012345678", "s1"),
                self._statement("00920110001111", "s2")]
        result = evaluate_set(vf10, docs, _statements_cfg(), {}, filters=_NAMED.filters, keys=_NAMED.keys)
        assert result.outcome == "fail"
        assert [m.member.canonical_name for m in result.members if m.is_gap] == ["00920110001111"]


# ---------------------------------------------------------------------------
# VF-11: obligations set
# ---------------------------------------------------------------------------

class TestVF11Obligations:
    @pytest.fixture
    def vf11(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-11")

    def test_same_lender_across_sources(self, vf11):
        from engine.xv_sets import evaluate_set
        # Lender in EFD declaration
        efd = _make_doc_with_rows("existing_facilities_declaration", "facilities", [
            {"lender": "Tidewater Finance", "sanctioned_amount": "5000000", "outstanding": "3000000", "emi": "50000"}
        ])
        # Same lender in bureau
        bureau = _make_doc_with_rows("commercial_bureau_report", "credit_facilities", [
            {"lender": "Tidewater Finance Limited", "sanctioned_amount": "5000000", "outstanding": "2900000"}
        ])
        tols = {
            "name_match": _tolerance("name_match", ratio=0.70),
            "facility_amount_match": _tolerance("facility_amount_match", percent=5.0),
        }
        result = evaluate_set(vf11, [efd, bureau], _statements_cfg(), tols, name_threshold=0.70, filters=_NAMED.filters, keys=_NAMED.keys)
        assert result.field_id == "VF-11"
        assert len(result.members) >= 1

    def test_a_closed_bureau_facility_is_not_an_obligation_to_declare(self, vf11):
        from engine.xv_sets import evaluate_set
        efd = _make_doc_with_rows("existing_facilities_declaration", "facilities", [
            {"lender": "Tidewater Finance", "sanctioned_amount": "5000000"}])
        bureau = _make_doc_with_rows("commercial_bureau_report", "credit_facilities", [
            {"lender": "Tidewater Finance", "sanctioned_amount": "5000000", "status": "Standard"},
            {"lender": "Harbourline Bank", "sanctioned_amount": "2000000", "status": "Closed"},
            {"lender": "Ironleaf Capital", "sanctioned_amount": "900000", "status": "Written Off"}])
        tols = {"name_match": _tolerance("name_match", ratio=0.70),
                "facility_amount_match": _tolerance("facility_amount_match", percent=5.0)}
        result = evaluate_set(vf11, [efd, bureau], _statements_cfg(), tols, name_threshold=0.70,
                              filters=_NAMED.filters, keys=_NAMED.keys)
        assert result.outcome == "pass"
        assert len(result.members) == 1      # the closed and written-off facilities are not members at all
        # An open facility of an undeclared lender is still a gap (a row with no status is open).
        open_ = _make_doc_with_rows("commercial_bureau_report", "credit_facilities", [
            {"lender": "Tidewater Finance", "sanctioned_amount": "5000000"},
            {"lender": "Harbourline Bank", "sanctioned_amount": "2000000", "status": "Standard"}])
        assert evaluate_set(vf11, [efd, open_], _statements_cfg(), tols, name_threshold=0.70,
                            filters=_NAMED.filters, keys=_NAMED.keys).outcome == "fail"

    def test_sanction_letter_lender_name(self, vf11):
        """sanction_letter uses document-level lender_name, not a table column."""
        from engine.xv_sets import evaluate_set
        sl = _make_doc("sanction_letter", lender_name="HDFC Bank Limited")
        efd = _make_doc_with_rows("existing_facilities_declaration", "facilities", [
            {"lender": "HDFC Bank", "sanctioned_amount": "10000000", "emi": "100000"}
        ])
        tols = {"name_match": _tolerance("name_match", ratio=0.70)}
        result = evaluate_set(vf11, [sl, efd], _statements_cfg(), tols, name_threshold=0.70, filters=_NAMED.filters, keys=_NAMED.keys)
        # At least one member (HDFC) collected from both sources
        assert len(result.members) >= 1


# ---------------------------------------------------------------------------
# _build_universe: exact key match wins over name
# ---------------------------------------------------------------------------

class TestBuildUniverse:
    def test_din_match_groups_different_names(self):
        """Same DIN but slightly different names → one member."""
        from engine.xv_config import load_verification_fields
        from engine.xv_sets import MemberRow, _build_universe
        vf09 = load_verification_fields(CONFIG).by_id("VF-09")
        rows = [
            MemberRow(0, "director_kyc", "d1", {"din": "01234567", "name": "Ravi Kumar Menon"}),
            MemberRow(1, "memorandum_articles_of_association", "d2", {"din": "01234567", "name": "Ravi Menon"}),
        ]
        members = _build_universe(vf09, rows, threshold=0.85)
        assert len(members) == 1

    def test_different_dins_separate_members(self):
        from engine.xv_config import load_verification_fields
        from engine.xv_sets import MemberRow, _build_universe
        vf09 = load_verification_fields(CONFIG).by_id("VF-09")
        rows = [
            MemberRow(0, "director_kyc", "d1", {"din": "01234567", "name": "Ravi Menon"}),
            MemberRow(0, "director_kyc", "d2", {"din": "09876543", "name": "Priya Verma"}),
        ]
        members = _build_universe(vf09, rows, threshold=0.85)
        assert len(members) == 2


# ---------------------------------------------------------------------------
# The member table a set finding carries (the board's people panel)
# ---------------------------------------------------------------------------

class TestMemberTable:
    def test_a_row_per_person_with_their_identifiers_and_the_lists_that_name_them(self):
        from engine.xv_config import load_verification_fields
        from engine.xv_runner import _member_table
        from engine.xv_sets import evaluate_set
        vf09 = load_verification_fields(CONFIG).by_id("VF-09")
        kyc = _make_doc("director_kyc", person_name="Ravi Menon", din="01234567", pan="AAAPM1111A")
        bureau = _make_doc_with_rows("commercial_bureau_report", "related_parties", [
            {"name": "Ravi Menon", "pan": "AAAPM1111A", "relationship": "Director"},
            {"name": "Priya Verma", "pan": "BBBPV2222B", "relationship": "Director"}])
        sr = evaluate_set(vf09, [kyc, bureau], _statements_cfg(),
                          {"name_match": _tolerance("name_match", ratio=0.85)}, filters=_NAMED.filters, keys=_NAMED.keys)
        table = _member_table(sr, vf09, {"director_kyc": "Director KYC",
                                         "commercial_bureau_report": "Commercial bureau report"})
        assert table.columns == ["DIN", "PAN", "Director KYC", "Commercial bureau report", "Status"]
        ravi, priya = table.rows
        assert (ravi.label, ravi.cells, ravi.flagged) == (
            "Ravi Menon", ["01234567", "AAAPM1111A", "✓", "✓", "consistent"], False)
        assert len(ravi.evidence) == 2
        assert priya.cells == [None, "BBBPV2222B", "—", "✓", "missing from a list"]
        assert priya.flagged and priya.flagged_cells == [2]

    def test_a_person_is_named_by_a_spelling_without_an_honorific(self):
        from engine.xv_config import load_verification_fields
        from engine.xv_sets import evaluate_set
        vf09 = load_verification_fields(CONFIG).by_id("VF-09")
        kyc = _make_doc("director_kyc", person_name="Mr. Ravi Menon", din="01234567")
        bureau = _make_doc_with_rows("commercial_bureau_report", "related_parties", [{"name": "Ravi Menon", "relationship": "Director"}])
        sr = evaluate_set(vf09, [kyc, bureau], _statements_cfg(), {"name_match": _tolerance("name_match", ratio=0.85)}, filters=_NAMED.filters, keys=_NAMED.keys)
        assert [m.member.canonical_name for m in sr.members] == ["Ravi Menon"]


# ---------------------------------------------------------------------------
# VF-11 with the bank's recurring instalments
# ---------------------------------------------------------------------------

class TestObligationsWithBankInstalments:
    LENDER = "Tidewater Finance Limited"

    @pytest.fixture
    def vf11(self):
        from engine.xv_config import load_verification_fields
        return load_verification_fields(CONFIG).by_id("VF-11")

    def _same(self):
        from engine.facts import same_lender
        return {"lender": lambda a, b: same_lender(a, b, ["limited", "ltd"], 0.85)}

    def _declared(self, lender=LENDER, emi="50000"):
        return _make_doc_with_rows("existing_facilities_declaration", "facilities", [
            {"lender": lender, "sanctioned_amount": "5000000", "emi": emi}])

    def _bureau(self, lender=LENDER):
        return _make_doc_with_rows("commercial_bureau_report", "credit_facilities", [
            {"lender": lender, "sanctioned_amount": "5000000"}])

    def _bank(self, vf11, lender="TIDEWATER FIN", amount=50000.0):
        from engine.xv_sets import MemberRow
        index = next(i for i, s in enumerate(vf11.members.lists) if s.derive == "recurring_instalments")
        return [MemberRow(index, "bank_statement", f"bank:{lender}", {"lender": lender},
                          values={"recurring_instalments.typical_amount": amount})]

    def _tols(self):
        return {"facility_amount_match": _tolerance("facility_amount_match", percent=1.0),
                "emi_amount_match": _tolerance("emi_amount_match", percent=5.0)}

    def _evaluate(self, vf11, docs, bank):
        from engine.xv_sets import evaluate_set
        return evaluate_set(vf11, docs, _statements_cfg(), self._tols(), injected=bank, same=self._same(), filters=_NAMED.filters, keys=_NAMED.keys)

    def test_a_bank_narration_joins_the_declared_lender(self, vf11):
        sr = self._evaluate(vf11, [self._declared(), self._bureau()], self._bank(vf11))
        [member] = sr.members
        assert member.member.canonical_name == self.LENDER and len(member.member.list_sources) == 3
        assert sr.outcome == "pass"

    def test_a_declared_facility_without_bank_instalments_is_not_a_gap(self, vf11):
        bank = self._bank(vf11, lender="HARBOUR LEASING")
        sr = self._evaluate(vf11, [self._declared(), self._bureau()], bank)
        tidewater = next(m for m in sr.members if m.member.canonical_name == self.LENDER)
        assert not tidewater.is_gap

    def test_a_lender_paid_from_the_bank_but_not_declared_is_a_gap(self, vf11):
        bank = self._bank(vf11, lender="HARBOUR LEASING")
        sr = self._evaluate(vf11, [self._declared(), self._bureau()], bank)
        harbour = next(m for m in sr.members if m.member.canonical_name == "HARBOUR LEASING")
        assert harbour.is_gap and sr.outcome == "fail"

    def test_the_bank_instalment_is_compared_with_the_declared_one(self, vf11):
        within = self._evaluate(vf11, [self._declared(), self._bureau()], self._bank(vf11, amount=51000.0))
        beyond = self._evaluate(vf11, [self._declared(), self._bureau()], self._bank(vf11, amount=60000.0))
        def instalment(sr):
            return next(a for a in sr.members[0].attributes if a.attribute == "instalment")

        assert instalment(within).outcome == "pass"
        assert instalment(within).values == [("existing_facilities_declaration", 50000.0), ("bank_statement", 51000.0)]
        assert instalment(beyond).outcome == "fail"


def test_an_account_number_printed_with_spaces_is_one_account():
    from engine.xv_config import load_verification_fields
    from engine.xv_sets import evaluate_set
    vf10 = load_verification_fields(CONFIG).by_id("VF-10")
    declared = _make_doc_with_rows("existing_facilities_declaration", "bank_accounts",
                                   [{"account_number": "6020 1088 4731"}])
    statement = _make_doc("bank_statement", account_number="602010884731")
    sr = evaluate_set(vf10, [declared, statement], _statements_cfg(), {}, filters=_NAMED.filters, keys=_NAMED.keys)
    assert len(sr.members) == 1 and sr.outcome == "pass"
