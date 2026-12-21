"""Verification fields as configuration: every key checked, every path checked against what the documents
are read for, comparisons against a base source with each source's own limit, documents that disagree for
a period held for review, row filters and composite keys for sets, overlapping statements of one account
read once, and the dry run. Every name is fictional."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from pydantic import ValidationError

from tests.test_xv_sets import _NAMED, _make_doc, _make_doc_with_rows, _statements_cfg

CONFIG = Path(__file__).parent.parent / "config"


def _field(**over) -> dict:
    base = {"id": "VF-99", "title": "Trial", "area": "identity",
            "sources": [{"from": "gstr_3b.gstin"}, {"from": "commercial_bureau_report.gstin"}]}
    return {**base, **over}


def _parse(*fields: dict, **top):
    from engine.xv_config import parse
    return parse({"verification_fields": list(fields), **top})


def _catalogue():
    from engine.xv_catalogue import build
    return build(json.loads((CONFIG / "ingestion" / "document_types.json").read_text()))


def _statements():
    from engine.configstore.schema import StatementsSection
    return StatementsSection.model_validate(yaml.safe_load((CONFIG / "statements.yaml").read_text()))


def _tol(key, percent):
    from engine.configstore.schema import Tolerance
    return Tolerance(key=key, label=key, value=percent, unit="%", percent=percent, source="provisional")


# --- Every key is checked -------------------------------------------------------------------------


@pytest.mark.parametrize("field, words", [
    (_field(sources=[{"from": "gstr_3b.gstin", "optinal": True}, {"from": "commercial_bureau_report.gstin"}]),
     "optinal"),
    (_field(compare={"method": "exact", "tolerence": "x"}), "tolerence"),
    (_field(severty="serious"), "severty"),
])
def test_a_misspelt_key_is_an_error(field, words):
    with pytest.raises(ValidationError, match=words):
        _parse(field)


def test_an_amount_is_compared_period_by_period():
    amounts = [{"from": "audited_financial_statements.line:net_worth"}, {"from": "commercial_bureau_report.capital"}]
    with pytest.raises(ValidationError, match="period by period"):
        _parse(_field(area="financials", sources=amounts, compare={"method": "amount", "tolerance": "turnover_variance"}))


def test_a_field_with_windows_reads_each_source_for_a_period():
    with pytest.raises(ValidationError, match="give it a grain"):
        _parse(_field(windows={"completed_years": {"count": 2}}))


def test_a_base_must_be_one_of_the_compared_sources():
    sources = [{"from": "audited_financial_statements.line:revenue_from_operations", "grain": "year", "combine": "as_is"},
               {"from": "income_tax_return.line:turnover", "grain": "year", "combine": "as_is"}]
    windows = {"completed_years": {"count": 2, "compare": {"method": "amount", "tolerance": "turnover_variance",
                                                           "base": "gstr_9"}}}
    with pytest.raises(ValidationError, match="base 'gstr_9'"):
        _parse(_field(area="turnover", sources=sources, windows=windows))


def test_a_source_of_its_own_tolerance_needs_a_base():
    sources = [{"from": "audited_financial_statements.line:revenue_from_operations", "grain": "year"},
               {"from": "income_tax_return.line:turnover", "grain": "year", "tolerance": "turnover_variance"}]
    windows = {"completed_years": {"count": 2, "compare": {"method": "amount", "tolerance": "turnover_variance"}}}
    with pytest.raises(ValidationError, match="give the compare a base"):
        _parse(_field(area="turnover", sources=sources, windows=windows))


@pytest.mark.parametrize("source, words", [
    ({"derive": "no_such_derive"}, "unknown derive"),
    ({"derive": "own_accounts_in_narration"}, "not computed yet"),
    ({"derive": "pan_from_gstin"}, "give it a 'from'"),
    ({"from": "gstr_3b.gstin", "coverage": "any_account"}, "coverage is for a bank figure"),
    ({"from": "gstr_3b.gstin", "period_offset": -1}, "give it grain: year"),
])
def test_a_source_is_checked_on_its_own(source, words):
    with pytest.raises(ValidationError, match=words):
        _parse(_field(sources=[source, {"from": "commercial_bureau_report.gstin"}]))


def test_only_names_a_filter():
    sources = [{"from": "commercial_bureau_report.related_parties.pan", "only": "directors"},
               {"from": "director_kyc.pan"}]
    with pytest.raises(ValidationError, match="names no filter"):
        _parse(_field(sources=sources))


def test_the_published_fields_parse_and_check_clean():
    from engine.xv_catalogue import problems
    from engine.xv_config import load_verification_fields
    assert problems(load_verification_fields(CONFIG), _catalogue(), _statements()) == []


# --- Every path is checked against what the documents are read for --------------------------------


@pytest.mark.parametrize("sources, words", [
    ([{"from": "gstr_3b.gstn"}, {"from": "commercial_bureau_report.gstin"}], "GSTR-3B is not read for 'gstn'"),
    ([{"from": "no_such_doc.pan"}, {"from": "director_kyc.pan"}], "no document type 'no_such_doc'"),
    ([{"from": "commercial_bureau_report.related_parties.din"}, {"from": "director_kyc.din"}], "has no column 'din'"),
    ([{"from": "gstr_3b.legal_name"}, {"from": "commercial_bureau_report.company_name"}],
     "a name, which a 'exact' comparison does not suit"),
])
def test_a_path_or_comparison_that_does_not_fit_the_documents_is_reported(sources, words):
    from engine.xv_catalogue import problems
    found = problems(_parse(_field(sources=sources)), _catalogue(), _statements())
    assert any(words in p for p in found), found


def test_a_derived_statement_line_is_a_line():
    from engine.xv_catalogue import resolve
    assert resolve("audited_financial_statements.line:net_worth", _catalogue(), _statements()).kind == "amount"


def test_a_filter_must_read_a_column_its_table_has():
    from engine.xv_catalogue import problems
    config = _parse(_field(sources=[{"from": "commercial_bureau_report.related_parties.pan", "only": "x"},
                                    {"from": "director_kyc.pan"}]),
                    filters={"x": {"column": "designation", "values": ["director"]}})
    assert any("reads column 'designation'" in p for p in problems(config, _catalogue(), _statements()))


# --- Statement lines, previous-year columns ---------------------------------------------------------


def test_a_field_with_lines_is_checked_once_per_line_with_the_previous_year_moved_back():
    from engine.xv_config import load_verification_fields
    vf08 = load_verification_fields(CONFIG).by_id("VF-08")
    copies = vf08.expand({"revenue_from_operations": "Revenue from operations"})
    assert [c.line for c in copies] == vf08.lines
    first = copies[0]
    assert first.title == "Prior-year figures: Revenue from operations"
    assert [s.from_ for s in first.sources] == ["audited_financial_statements.line:revenue_from_operations"] * 2
    assert [s.period_offset for s in first.sources] == [0, -1]
    assert first.sources[0].label != first.sources[1].label


def test_a_period_offset_moves_the_year_end():
    from engine.xv_collect import _shift_years
    assert _shift_years("2026-03-31", -1) == "2025-03-31"
    assert _shift_years("2024-02-29", 1) == "2025-02-28"


# --- Against a base source, each leg with its own limit ---------------------------------------------


def _value(index, doc_type, value, **more):
    from engine.xv_combine import CombinedValue
    return CombinedValue(source_index=index, doc_type=doc_type, period_key="2026-03-31", value=value, grain="year",
                         **more)


def test_each_source_is_held_to_its_own_limit_against_the_base():
    from engine.xv_compare import compare_window, limit_of
    from engine.xv_config import CompareSpec, SourceSpec
    spec = CompareSpec(method="amount", tolerance="tight", base="audited_financial_statements")
    values = [_value(0, "audited_financial_statements", 100.0), _value(1, "income_tax_return", 101.5),
              _value(2, "bank_statement", 115.0)]
    tolerances = {"tight": _tol("tight", 1), "loose": _tol("loose", 20)}
    # The return is 1.5% off against a 1% limit; the bank 15% off against its own 20%.
    result = compare_window(values, spec, tolerances, {2: limit_of(SourceSpec(from_="bank_statement.x",
                                                                              tolerance="loose"), tolerances)})
    assert result.outcome == "fail"
    assert [(leg.other_index, leg.gap_pct, leg.limit.percent, leg.breached) for leg in result.legs] == [
        (1, 1.5, 1, True), (2, 15.0, 20, False)]
    assert [s.differs for s in result.sides] == [False, True, False]


def test_a_rule_states_its_own_limit_in_percent_rupees_or_both():
    from engine.xv_compare import compare_window
    from engine.xv_config import CompareSpec, Limit
    two = [_value(0, "audited_financial_statements", 1_000_000.0), _value(1, "income_tax_return", 1_030_000.0)]
    # 3% and INR 30,000 apart.
    def outcome(**limit):
        return compare_window(two, CompareSpec(method="amount", limit=Limit(**limit)), {}).outcome
    assert outcome(percent=5) == "pass"
    assert outcome(percent=2) == "fail"
    assert outcome(amount=50_000) == "pass"
    assert outcome(amount=10_000) == "fail"
    assert outcome(percent=2, amount=50_000) == "pass"  # within either
    assert outcome(percent=2, amount=50_000, pass_when="both") == "fail"
    assert outcome(percent=5, amount=50_000, pass_when="both") == "pass"


def test_a_sources_own_limit_is_held_on_its_leg_against_the_base():
    from engine.xv_compare import compare_window
    from engine.xv_config import CompareSpec, Limit
    spec = CompareSpec(method="amount", limit=Limit(percent=1), base="audited_financial_statements")
    values = [_value(0, "audited_financial_statements", 100.0), _value(1, "bank_statement", 115.0)]
    assert compare_window(values, spec, {}).outcome == "fail"
    assert compare_window(values, spec, {}, {1: Limit(percent=20)}).outcome == "pass"
    assert compare_window(values, spec, {}, {1: Limit(amount=10)}).outcome == "fail"


def test_names_are_held_to_the_similarity_the_rule_states():
    from engine.xv_compare import compare_window
    from engine.xv_config import CompareSpec, Limit
    names = [_value(0, "gstr_3b", "Kestrel Fabricators Pvt Ltd"), _value(1, "mca_master_data", "Kestrel Fabricator Pvt Ltd")]
    assert compare_window(names, CompareSpec(method="name", limit=Limit(similarity=0.8)), {}).outcome == "pass"
    assert compare_window(names, CompareSpec(method="name", limit=Limit(similarity=1.0)), {}).outcome == "fail"


@pytest.mark.parametrize("spec, says", [
    ({"method": "amount"}, "needs a limit"),
    ({"method": "amount", "tolerance": "x", "limit": {"percent": 1}}, "not both"),
    ({"method": "amount", "limit": {"similarity": 0.9}}, "percentage or a rupee amount"),
    ({"method": "name", "limit": {"percent": 1}}, "how alike"),
    ({"method": "exact", "limit": {"percent": 1}}, "takes no limit"),
    ({"method": "amount", "limit": {}}, "a limit needs"),
    ({"method": "amount", "limit": {"percent": 1, "similarity": 0.9}}, "either for amounts"),
])
def test_a_limit_must_suit_its_comparison(spec, says):
    from pydantic import ValidationError
    from engine.xv_config import CompareSpec
    with pytest.raises(ValidationError, match=says):
        CompareSpec.model_validate(spec)


def test_without_the_base_the_sources_are_compared_with_each_other():
    from engine.xv_compare import compare_window
    from engine.xv_config import CompareSpec
    spec = CompareSpec(method="amount", tolerance="tight", base="audited_financial_statements")
    result = compare_window([_value(1, "income_tax_return", 100.0), _value(2, "gstr_3b", 100.4)], spec,
                            {"tight": _tol("tight", 1)})
    assert (result.outcome, result.legs) == ("pass", [])


def test_the_source_out_of_line_is_the_one_that_differs():
    from engine.xv_compare import compare_window
    from engine.xv_config import CompareSpec
    spec = CompareSpec(method="amount", tolerance="tight")
    values = [_value(0, "a", 100.0), _value(1, "b", 100.2), _value(2, "c", 130.0)]
    result = compare_window(values, spec, {"tight": _tol("tight", 1)})
    assert result.outcome == "fail"
    assert [s.differs for s in result.sides] == [False, False, True]


# --- Documents that disagree for a period wait for a person -----------------------------------------


def test_documents_that_disagree_make_the_window_incomplete_and_say_why():
    from engine.xv_combine import combine_source
    from engine.xv_collect import CollectedValue
    from engine.xv_compare import compare_window
    from engine.xv_config import CompareSpec
    from engine.xv_runner import _explanation
    restated = [CollectedValue(source_index=0, doc_type="audited_financial_statements", doc_id=d, value=v,
                               period_key="2026-03-31", grain="year", combine="as_is")
                for d, v in (("d1", 100_000_000.0), ("d2", 104_000_000.0))]
    (audited,) = combine_source(restated, "as_is")
    result = compare_window([audited, _value(1, "income_tax_return", 100_000_000.0)],
                            CompareSpec(method="amount", tolerance="tight"), {"tight": _tol("tight", 1)})
    assert result.outcome == "incomplete" and len(result.conflicts) == 1
    vf = SimpleNamespace(title="Turnover")
    text = _explanation(vf, result, "2025-26", "1%", {"audited_financial_statements": "Audited financial statements"})
    assert text == ("2 Audited financial statements documents for the year ended 31 Mar 2026 state different values "
                    "(INR 100,000,000, INR 104,000,000); confirm which one counts.")


# --- Sets: row filters and composite keys -----------------------------------------------------------


def test_the_bureau_list_keeps_only_directors_and_promoters():
    from engine.xv_config import load_verification_fields
    from engine.xv_sets import evaluate_set
    vf09 = load_verification_fields(CONFIG).by_id("VF-09")
    kyc = _make_doc("director_kyc", person_name="Ravi Menon", din="01234567", pan="ABCDE1234F")
    bureau = _make_doc_with_rows("commercial_bureau_report", "related_parties", [
        {"name": "Ravi Menon", "relationship": "Director", "pan": "ABCDE1234F"},
        {"name": "Kavita Rao", "relationship": "Guarantor", "pan": "BCDEF2345G"},
    ])
    sr = evaluate_set(vf09, [kyc, bureau], _statements_cfg(), {}, filters=_NAMED.filters, keys=_NAMED.keys)
    assert [m.member.canonical_name for m in sr.members] == ["Ravi Menon"]


def test_a_declared_account_masked_but_for_its_last_digits_matches_its_statement():
    from engine.xv_config import load_verification_fields
    from engine.xv_sets import evaluate_set
    vf10 = load_verification_fields(CONFIG).by_id("VF-10")
    declared = _make_doc_with_rows("existing_facilities_declaration", "bank_accounts",
                                   [{"bank": "Harbour Commercial Bank", "account_number": "XXXXXXXX4731"}])
    statement = _make_doc("bank_statement", bank_name="HARBOUR COMMERCIAL BANK", account_number="602010884731")
    sr = evaluate_set(vf10, [declared, statement], _statements_cfg(), {}, filters=_NAMED.filters, keys=_NAMED.keys)
    assert sr.outcome == "pass"
    assert len(sr.members) == 1


def test_a_composite_key_needs_every_part():
    from engine.xv_config import CompositeKey
    from engine.xv_sets import composite_value
    key = CompositeKey.model_validate({"parts": [{"columns": ["bank_name", "bank"], "normalise": "name"},
                                                 {"columns": ["account_number"], "last": 4}]})
    row = {"bank": "Harbour Commercial Bank Ltd.", "account_number": "6020 1088 4731"}
    assert composite_value(key, row.get) == "HARBOUR COMMERCIAL BANK LTD|4731"
    assert composite_value(key, {"account_number": "602010884731"}.get) is None


# --- Bank figures: coverage --------------------------------------------------------------------------


def _bank_facts():
    month = lambda m, net: SimpleNamespace(month=m, net=net, credit_evidence=[], evidence=[])  # noqa: E731
    return SimpleNamespace(
        bank_coverage={"A ·1111": ["2025-04", "2025-05"], "B ·2222": ["2025-05", "2025-06"]},
        credits=[SimpleNamespace(by_month=[month("2025-04", 10.0), month("2025-05", 20.0)]),
                 SimpleNamespace(by_month=[month("2025-05", 5.0), month("2025-06", 7.0)])],
        months=[], obligations=[])


@pytest.mark.parametrize("coverage, expected", [
    (None, [("2025-05", 25.0)]),
    ("every_account", [("2025-05", 25.0)]),
    ("any_account", [("2025-04", 10.0), ("2025-05", 25.0), ("2025-06", 7.0)]),
])
def test_a_bank_figure_covers_the_months_its_coverage_says(coverage, expected):
    from engine.xv_config import SourceSpec
    from engine.xv_runner import _bank_months
    src = SourceSpec.model_validate({"derive": "cleansed_credits", "grain": "month", "combine": "sum",
                                     **({"coverage": coverage} if coverage else {})})
    assert [(m, v) for m, v, _ in _bank_months(src, _bank_facts())] == expected


def test_every_derive_has_what_computes_it():
    from engine.xv_collect import TRANSFORMS
    from engine.xv_config import DERIVES
    from engine.xv_runner import SCALAR_SUPPLIERS, SET_SUPPLIERS
    for name, d in DERIVES.items():
        if d.kind == "transform":
            assert name in TRANSFORMS, name
        elif d.available:
            assert name in SCALAR_SUPPLIERS or name in SET_SUPPLIERS, name


# --- Against a case ------------------------------------------------------------------------------------


@pytest.fixture()
def case(client, published_data_root):
    from tests.conftest import ANALYST, make_case, sign_in
    return make_case(client, sign_in(client, ANALYST), published_data_root, borrower="Kestrel Tools Pvt Ltd")


def _compute(root: Path, case_id: str):
    from engine import cases, db, facts
    conn = db.connect(root)
    try:
        case = cases.get_case(conn, case_id)
        return case, facts.compute(conn, root, case), facts.load_documents(conn, root, case_id)
    finally:
        conn.close()


def _credits(months_: list[str], amount: int) -> list[dict]:
    return [{"date": f"{ym}-15", "description": "NEFT CR CUSTOMER RECEIPT", "credit": amount} for ym in months_]


def test_statements_of_one_account_that_overlap_are_read_once(case, published_data_root):
    from tests.triangulation import bank, months
    root = published_data_root
    # One account: a statement to October and a later one to November. Another account to November.
    bank(root, case, _credits(months((2025, 4), 7), 100_000), end="2025-10-31")
    bank(root, case, _credits(months((2025, 4), 8), 100_000), end="2025-11-30")
    bank(root, case, _credits(months((2025, 4), 8), 1_000), last4="9999", bank_name="Harbour Commercial Bank",
         end="2025-11-30")
    _, facts_, _ = _compute(root, case)
    by_month = {m.month: m.bank for m in facts_.months if m.bank is not None}
    assert by_month["2025-05"] == 101_000
    assert by_month["2025-11"] == 101_000
    assert sorted(facts_.bank_coverage) == ["Harbour Commercial Bank ·9999", "Lotuscrest Bank ·1234"]


def test_keep_all_reads_every_statement(case, published_data_root, monkeypatch):
    from engine.configstore import reader
    from tests.triangulation import bank, months
    root = published_data_root
    bank(root, case, _credits(months((2025, 4), 2), 100_000), end="2025-05-31")
    bank(root, case, _credits(months((2025, 4), 2), 100_000), end="2025-05-31")
    load = reader.load_alignment
    monkeypatch.setattr(reader, "load_alignment",
                        lambda r: load(r).model_copy(update={"overlapping_statements": "keep_all"}))
    _, facts_, _ = _compute(root, case)
    assert {m.month: m.bank for m in facts_.months if m.bank is not None}["2025-04"] == 200_000


def test_the_dry_run_shows_every_step_and_records_nothing(case, published_data_root):
    from engine import db
    from engine.configstore import reader
    from engine.xv_runner import trial
    from tests.triangulation import gstr
    root = published_data_root
    gstr(root, case, "April 2025", 1_000_000)
    gstr(root, case, "May 2025", 1_200_000)
    case_, facts_, docs = _compute(root, case)

    def stored() -> list:
        conn = db.connect(root)
        try:
            return [tuple(r) for r in conn.execute("SELECT id, outcome FROM findings WHERE case_id = ?", (case,))]
        finally:
            conn.close()

    before = stored()
    vf02 = reader.load_verification_fields(root).by_id("VF-02")
    out = trial(root, case_, facts_, docs, vf02)
    (step,) = out["steps"]
    assert {v["source"] for v in step["collected"]} == {"GSTR-3B (gstr_3b.gstin)"}
    assert [f["title"] for f in out["findings"]] == ["GSTIN"]
    assert stored() == before


def test_the_identifier_checks_are_the_ones_configured(published_data_root):
    from engine.cases import identifier_rules
    assert identifier_rules(published_data_root, "pan") == ["VF-01", "ID-01"]
    assert identifier_rules(published_data_root, "cin") == ["VF-03", "ID-05"]
    assert identifier_rules(published_data_root, "udyam") == []


def test_a_version_published_before_a_key_was_retired_still_reads():
    from engine.xv_config import SourceSpec
    assert SourceSpec.model_validate({"from": "gstr_3b.gstin", "side": None}).from_ == "gstr_3b.gstin"
    with pytest.raises(ValidationError, match="side"):
        SourceSpec.model_validate({"from": "gstr_3b.gstin", "side": "left"})
