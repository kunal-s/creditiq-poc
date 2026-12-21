"""Which loan against property checks apply to which case (L-24.1; plan 2026-12-07 section 2, "applies when").

Cases of different shapes are built with no documents, so what each check does is what it does on the shape alone:
a check that applies to someone gives a finding for them (incomplete: it waits for what the checklist expects), a
check that is asked of a shape but has nothing to compare gives one that is not applicable, and a check that is not
asked of a shape gives none. Every name is fictional."""

from __future__ import annotations

import itertools

from tests.lap_xv import add_doc, applicant, new_case, run

NAME = "Meera Joshi"
INCOMPLETE, NOT_APPLICABLE = "incomplete", "not_applicable"
PROPERTY_RULES = ("XL-13", "XL-14", "XL-15", "XL-16", "XL-17", "XL-18")
FIELD_VISIT = "XL-19"
"""Asked of an applicant a field investigation is proposed for (config/lap_verifications.yaml), and of no one else."""
EVERYONE = {"XL-01", "XL-02", "XL-03", "XL-10", "XL-20", "XL-21"}
"""Asked of every person on the application who is an applicant, co-applicant or guarantor (XL-10: the bureau
report is theirs; for a non-individual it is not applicable)."""
BY_PROFILE = {
    "salaried": EVERYONE | {"XL-04", "XL-05", "XL-06", "XL-19"},
    "sep": EVERYONE | {"XL-07", "XL-08", "XL-19", "XL-23"},
    "senp": EVERYONE | {"XL-07", "XL-08", "XL-19", "XL-23"},
    "non_individual": EVERYONE | {"XL-07", "XL-08", "XL-19", "XL-23"},
    "non_earning": EVERYONE,
}
DECLARED = "XL-11"
"""Asked of an earning applicant who declares monthly instalments on the application, and of no one else."""
CASE_LEVEL = {"XL-12", "XL-22", "XL-24"}
_pans = itertools.count(1)


def _pan() -> str:
    return f"ABCDE{3000 + next(_pans)}F"


def _person(name: str, profile: str | None, role: str | None = None, **values) -> dict:
    return applicant(name, profile, role, pan=_pan(), **values)


def _by_rule(found: dict) -> dict[str, dict[str, str]]:
    """Each rule's outcome for each scope; a scope is the applicant's name (or the property) without its place."""
    out: dict[str, dict[str, str]] = {}
    for (rule, scope), f in found.items():
        key = (scope or "case").split(" (")[0].split(" · ")[0]
        out.setdefault(rule, {})[key] = f["outcome"]
    return out


def _rules_for(found: dict, name: str) -> set[str]:
    return {rule for rule, scopes in _by_rule(found).items() if name in scopes}


def test_case_types_ask_for_the_loan_taken_over_only_on_a_balance_transfer(client, published_data_root):
    root = published_data_root
    for case_type, asked in (("fresh", False), ("balance_transfer", True), ("top_up", False), ("bt_top_up", True)):
        case_id = new_case(client, root, [_person(NAME, "salaried")], case_type=case_type)
        found = run(root, case_id)
        finding = found[("XL-12", None)]
        assert (finding["outcome"] == INCOMPLETE and finding["missing"]) if asked else \
            finding["outcome"] == NOT_APPLICABLE, case_type
        assert _rules_for(found, NAME) == BY_PROFILE["salaried"], case_type
        assert {r for r, s in _by_rule(found).items() if "Property 1" in s} == set(PROPERTY_RULES), case_type


def test_each_profile_is_asked_its_own_checks(client, published_data_root):
    root = published_data_root
    for profile, expected in BY_PROFILE.items():
        case_id = new_case(client, root, [_person(NAME, profile)])
        found = run(root, case_id)
        assert _rules_for(found, NAME) == expected, profile
        outcomes = _by_rule(found)
        if profile == "non_individual":
            # An organisation has no date of birth or residence, and its bureau report has no personal loans.
            assert {outcomes[r][NAME] for r in ("XL-02", "XL-03", "XL-10")} == {NOT_APPLICABLE}
        if profile == "salaried":
            assert not {"XL-07", "XL-08", "XL-23"} & set(outcomes), "turnover and the return are not a salaried check"
        else:
            assert not {"XL-04", "XL-05", "XL-06"} & set(outcomes), "salary checks are for the salaried only"


def test_gst_is_held_twice_for_a_business_applicant_and_never_for_a_salaried_one(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [_person(NAME, "senp")])
    scopes = {s for (r, s) in run(root, case_id) if r == "XL-08"}
    assert scopes == {f"{NAME} · bank credits", f"{NAME} · income tax return"}
    salaried = new_case(client, root, [_person(NAME, "salaried")])
    assert not [k for k in run(root, salaried) if k[0] == "XL-08"]


def test_the_checks_that_need_an_earning_applicant_leave_a_non_earning_one_out(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [_person(NAME, "salaried", monthly_obligations_inr=20_000),
                                      _person("Raj Joshi", "non_earning", "co_applicant")])
    found = run(root, case_id)
    for rule in ("XL-11", "XL-23"):
        assert "Raj Joshi" not in _by_rule(found).get(rule, {}), rule
    assert "Raj Joshi" in _by_rule(found)["XL-10"] and _by_rule(found)[DECLARED][NAME] == INCOMPLETE


def test_declared_instalments_are_held_against_the_bureau_only_for_those_who_declare_them(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [_person(NAME, "salaried")])
    assert DECLARED not in _by_rule(run(root, case_id))
    for profile in ("sep", "senp", "non_individual"):
        declared = new_case(client, root, [_person(NAME, profile, monthly_obligations_inr=20_000)])
        assert _by_rule(run(root, declared))[DECLARED][NAME] == INCOMPLETE, profile
    # A non-earning applicant has no field to declare it in.
    assert DECLARED not in _by_rule(run(root, new_case(client, root, [_person(NAME, "non_earning")])))


def test_other_income_asks_for_rent_only_when_rent_is_declared(client, published_data_root):
    root = published_data_root
    for ticked, rent in ((["rental"], True), (["rental", "agricultural", "commission"], True),
                         (["agricultural"], False), (["commission"], False), ([], False)):
        case_id = new_case(client, root, [_person(NAME, "salaried", other_income=ticked)])
        found = run(root, case_id)
        assert (NAME in _by_rule(found).get("XL-09", {})) is rent, ticked
        if rent:
            assert _by_rule(found)["XL-09"][NAME] == INCOMPLETE and found[("XL-09", NAME)]["missing"]
        assert _rules_for(found, NAME) - {"XL-09"} == BY_PROFILE["salaried"], ticked


def test_roles_decide_who_is_checked(client, published_data_root):
    root = published_data_root
    case_id = new_case(client, root, [
        _person(NAME, "salaried"), _person("Anil Joshi", "sep", "co_applicant"),
        _person("Raj Joshi", "non_earning", "guarantor"), _person("Sita Joshi", None, "owner_only")])
    found = run(root, case_id)
    assert _rules_for(found, NAME) == BY_PROFILE["salaried"]
    assert _rules_for(found, "Anil Joshi") == BY_PROFILE["sep"]
    assert _rules_for(found, "Raj Joshi") == BY_PROFILE["non_earning"]
    # An owner who is not borrowing is held to nothing about income, and nothing waits on their documents.
    owner = _by_rule(found)
    assert {rule for rule in owner if "Sita Joshi" in owner[rule] and owner[rule]["Sita Joshi"] != NOT_APPLICABLE} == set()
    assert {rule for rule in owner if "Sita Joshi" in owner[rule]} <= EVERYONE


def test_form_60_in_place_of_a_pan_leaves_the_pan_check_not_applicable(client, published_data_root):
    root = published_data_root
    form60 = new_case(client, root, [applicant(NAME, "salaried")])
    found = _by_rule(run(root, form60))
    assert found["XL-20"][NAME] == NOT_APPLICABLE
    assert {found[r][NAME] for r in ("XL-01", "XL-02", "XL-03")} == {INCOMPLETE}, "the rest of identity still runs"
    with_pan = new_case(client, root, [_person(NAME, "salaried")])
    assert _by_rule(run(root, with_pan))["XL-20"][NAME] == INCOMPLETE


def test_every_property_gets_every_property_check_once(client, published_data_root):
    root = published_data_root
    sets = [[{"city": "Pune", "pin": "411038"}],
            [{"city": "Pune", "pin": "411038"}, {"city": "Thane", "pin": "400601", "property_type": "commercial_shop"}],
            [{"city": "Pune", "pin": "411038"}, {"city": "Thane", "pin": "400601", "property_type": "commercial_shop"},
             {"city": "Nashik", "pin": "422001", "property_type": "plot"}]]
    for places in sets:
        case_id = new_case(client, root, [_person(NAME, "salaried")], places)
        found = _by_rule(run(root, case_id))
        for rule in PROPERTY_RULES:
            assert set(found[rule]) == {f"Property {n}" for n in range(1, len(places) + 1)}, (rule, len(places))
        assert len([k for k in run(root, case_id) if k[0] == "XL-17"]) == len(places)


def test_every_property_type_is_checked(client, published_data_root):
    root = published_data_root
    for kind in ("residential_flat", "residential_house", "commercial_shop", "plot", "commercial_office"):
        case_id = new_case(client, root, [_person(NAME, "salaried")], [{"city": "Pune", "pin": "411038",
                                                                       "property_type": kind}])
        found = _by_rule(run(root, case_id))
        assert all(found[rule]["Property 1"] in (INCOMPLETE, NOT_APPLICABLE) for rule in PROPERTY_RULES), kind
        assert {r for r, s in found.items() if "Property 1" in s} == set(PROPERTY_RULES), kind


def test_a_property_with_one_valuation_has_nothing_to_hold_it_against(client, published_data_root):
    root = published_data_root
    outcomes = []
    for count in (0, 1, 2):
        case_id = new_case(client, root, [_person(NAME, "salaried")])
        for value in (32_350_000, 31_125_000)[:count]:
            add_doc(root, case_id, "valuation_report", {"market_value": value})
        outcomes.append(_by_rule(run(root, case_id))["XL-17"]["Property 1"])
    assert outcomes == [INCOMPLETE, NOT_APPLICABLE, "pass"]
