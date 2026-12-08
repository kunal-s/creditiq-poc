"""Loan against property: the form's configuration and the checks on what it sends
(docs/lap-functional-requirements.md L-01 to L-04; test plan TC-L03 to TC-L08)."""

from __future__ import annotations

import copy

import pytest

from engine.contracts import LapCaseCreate, LapRow
from engine.lap.config import LapConfigError, load_lap_config, parse, raw_lap_config
from engine.lap.intake import LapRefused, validate
from tests import lap_support


def _body(loan: dict | None = None, applicants: list[dict] | None = None, properties: list[dict] | None = None,
          ) -> LapCaseCreate:
    """The minimum the form needs (TC-L03), with any value replaced or added."""
    rows = applicants if applicants is not None else [{"name": "Meera Joshi", "profile": "senp"}]
    places = properties if properties is not None else [{"city": "Pune"}]
    return LapCaseCreate(
        loan=lap_support.loan({"case_type": "fresh", "loan_amount_inr": 8_500_000, **(loan or {})}),
        applicants=[LapRow(key=f"a{n}", values=lap_support.applicant(v)) for n, v in enumerate(rows, start=1)],
        properties=[LapRow(key=f"p{n}", values=lap_support.prop(v)) for n, v in enumerate(places, start=1)],
    )


def _refusal(body: LapCaseCreate) -> LapRefused:
    with pytest.raises(LapRefused) as caught:
        validate(load_lap_config(), body)
    return caught.value


def _invalid(body: LapCaseCreate) -> dict[str, str]:
    return {i["field"]: i["reason"] for i in _refusal(body).invalid}


def _ok(body: LapCaseCreate):
    return validate(load_lap_config(), body)


# --- The configuration ---


def test_the_form_has_its_three_sections_and_every_list_it_names():
    config = load_lap_config()
    assert [s.id for s in config.sections] == ["loan", "applicants", "properties"]
    named = {f.options for s in config.sections for f in s.fields if f.options}
    assert named <= set(config.options)
    assert {"case_types", "profiles", "roles", "constitutions", "end_uses", "property_types", "occupancies",
            "other_income", "relationships", "branches"} <= set(config.options)
    assert [o.id for o in config.options["case_types"]] == ["fresh", "balance_transfer", "top_up", "bt_top_up"]
    assert "mumbai_hub" in {o.id for o in config.options["branches"]}
    applicants = config.section("applicants")
    assert (applicants.repeating, applicants.min_rows, applicants.max_rows) == (True, 1, 6)
    assert config.section("properties").required_any == ["city", "pin"]
    assert config.section("properties").required_any_rows == "all"
    assert (config.section("applicants").required_any, config.section("applicants").required_any_rows) == (
        ["pan", "form60"], "all")
    assert config.case_id_format == "LAP-{year}-{seq:06d}" and config.channel == "other"


def _broken(change) -> str:
    raw = copy.deepcopy(raw_lap_config())
    change(raw)
    with pytest.raises(LapConfigError) as caught:
        parse(raw)
    return str(caught.value)


def _field(raw: dict, section: str, field: str) -> dict:
    return next(f for f in next(s for s in raw["form"] if s["id"] == section)["fields"] if f["id"] == field)


def test_a_form_naming_an_unknown_list_is_refused_at_load():
    message = _broken(lambda raw: _field(raw, "loan", "end_use").update(options="purposes"))
    assert "end_use" in message and "purposes" in message


def test_a_form_showing_a_field_on_an_unknown_field_is_refused_at_load():
    message = _broken(lambda raw: _field(raw, "applicants", "gstin").update(show_when={"customer_type": ["sep"]}))
    assert "gstin" in message and "customer_type" in message


@pytest.mark.parametrize("change, words", [
    (lambda raw: _field(raw, "applicants", "gstin").update(show_when={"profile": ["trader"]}), ["trader"]),
    (lambda raw: _field(raw, "applicants", "relationship").update(show_when={"row": ["last"]}), ["last"]),
    (lambda raw: _field(raw, "loan", "tenor_months").update(show_when={"row": ["first"]}), ["tenor_months"]),
    (lambda raw: _field(raw, "applicants", "pan").update(show_when={"form60": ["yes"]}), ["form60"]),
    (lambda raw: _field(raw, "loan", "tenor_months").update(kind="years"), ["tenor_months"]),
    (lambda raw: _field(raw, "loan", "case_type").pop("options"), ["case_type"]),
    (lambda raw: raw["form"][2].update(required_any=["city", "street"]), ["street"]),
    (lambda raw: raw.update(channel="fax"), ["fax"]),
    (lambda raw: raw.update(colour="blue"), ["colour"]),
    (lambda raw: raw["form"].pop(1), ["applicants"]),
    (lambda raw: raw["form"][0]["fields"].append({"id": "case_type", "kind": "text"}), ["case_type"]),
    (lambda raw: raw["options"]["roles"].append({"id": "applicant", "label": "Again"}), ["roles"]),
    (lambda raw: raw["options"].update(branches=[{"id": "x", "label": "X"}]), ["branches"]),
])
def test_other_configuration_mistakes_are_refused_at_load(change, words):
    message = _broken(change)
    assert all(w in message for w in words), message


# --- TC-L03: the minimum ---


def test_the_required_values_are_enough_and_the_first_row_is_the_applicant():
    clean = _ok(_body())
    assert clean.loan == {"case_type": "fresh", "loan_amount_inr": 8_500_000, "tenor_months": 180,
                          "end_use": "business_expansion"}
    assert clean.applicants[0].values == {"name": "Meera Joshi", "profile": "senp", "form60": True,
                                          "role": "applicant"}
    assert clean.properties[0].values == {"city": "Pune", "property_type": "residential_flat", "owners": ["a1"]}


def test_a_pin_alone_is_enough_for_the_property():
    values = _ok(_body(properties=[{"pin": "411038"}])).properties[0].values
    assert (values["pin"], "city" in values) == ("411038", False)


def test_an_empty_form_lists_each_missing_value():
    body = LapCaseCreate(loan={}, applicants=[LapRow(key="a1")], properties=[LapRow(key="p1")])
    refusal = _refusal(body)
    assert refusal.missing == ["loan.case_type", "loan.loan_amount_inr", "loan.tenor_months", "loan.end_use",
                               "applicants[0].name", "applicants[0].profile", "applicants[0].pan_or_form60",
                               "properties[0].property_type", "properties[0].owners", "properties[0].city_or_pin"]
    assert refusal.invalid == []
    assert "10" in refusal.message
    assert refusal.code == "minimum_missing"


def test_blank_text_and_empty_lists_count_as_not_given():
    body = _body(loan={"case_type": ""}, applicants=[{"name": "   ", "profile": "senp", "other_income": []}],
                 properties=[{"city": " ", "owners": []}])
    assert _refusal(body).missing == ["loan.case_type", "applicants[0].name", "properties[0].owners",
                                      "properties[0].city_or_pin"]


def test_later_rows_need_a_name_and_a_role_but_no_profile():
    body = _body(applicants=[{"name": "Meera Joshi", "profile": "senp"}, {}])
    assert _refusal(body).missing == ["applicants[1].name", "applicants[1].role"]


def test_a_case_needs_its_tenor_and_end_use():
    body = _body(loan={"tenor_months": None, "end_use": None})
    assert _refusal(body).missing == ["loan.tenor_months", "loan.end_use"]


def test_every_applicant_gives_a_pan_or_declares_form_60():
    neither = {"name": "Anil Joshi", "role": "co_applicant", "form60": False}
    assert _refusal(_body(applicants=[{"name": "Meera Joshi", "profile": "senp"}, neither])).missing == [
        "applicants[1].pan_or_form60"]
    assert _ok(_body(applicants=[{"name": "Meera Joshi", "profile": "senp"}, {**neither, "form60": True}]))
    assert _ok(_body(applicants=[{"name": "Meera Joshi", "profile": "senp"},
                                 {"name": "Anil Joshi", "role": "co_applicant", "pan": "PQRPT6789K"}]))


def test_every_property_needs_its_type_its_owners_and_a_city_or_pin():
    bare = {"property_type": None, "owners": [], "city": None}
    body = _body(properties=[{"city": "Pune"}, bare])
    assert _refusal(body).missing == ["properties[1].property_type", "properties[1].owners",
                                      "properties[1].city_or_pin"]


def test_a_form_with_only_refused_values_is_coded_as_invalid_not_missing():
    refusal = _refusal(_body(loan={"case_type": "takeover"}))
    assert (refusal.missing, refusal.code) == ([], "case_invalid")


def test_text_is_trimmed():
    clean = _ok(_body(loan={"application_id": "  LA0012345 "},
                      applicants=[{"name": " Meera Joshi ", "profile": "senp"}]))
    assert clean.loan["application_id"] == "LA0012345"
    assert clean.applicants[0].values["name"] == "Meera Joshi"


# --- TC-L04: a value for a field that is not shown ---


@pytest.mark.parametrize("loan, field", [
    ({"bt_amount_inr": 4_000_000}, "loan.bt_amount_inr"),
    ({"topup_amount_inr": 4_000_000}, "loan.topup_amount_inr"),
    ({"existing_lender": "Another Bank"}, "loan.existing_lender"),
    ({"existing_outstanding_inr": 3_000_000}, "loan.existing_outstanding_inr"),
])
def test_loan_values_hidden_by_the_case_type_are_refused(loan, field):
    assert field in _invalid(_body(loan=loan))


def test_the_existing_loan_is_asked_for_a_transfer_or_top_up():
    for case_type in ("balance_transfer", "top_up", "bt_top_up"):
        clean = _ok(_body(loan={"case_type": case_type, "existing_lender": "Another Bank",
                                "existing_outstanding_inr": 3_000_000}))
        assert clean.loan["existing_lender"] == "Another Bank"


@pytest.mark.parametrize("profile, field, value, shown", [
    ("salaried", "gstin", "27ABCDE1234F1Z5", False),
    ("senp", "gstin", "27ABCDE1234F1Z5", True),
    ("sep", "udyam", "UDYAM-MH-26-0012345", True),
    ("non_earning", "udyam", "UDYAM-MH-26-0012345", False),
    ("sep", "constitution", "llp", False),
    ("non_individual", "constitution", "llp", True),
    ("non_earning", "other_income", ["rental"], False),
    ("salaried", "other_income", ["rental", "commission"], True),
])
def test_applicant_values_follow_the_profile(profile, field, value, shown):
    body = _body(applicants=[{"name": "Meera Joshi", "profile": profile, field: value}])
    if shown:
        assert _ok(body).applicants[0].values[field] == value
    else:
        assert "applicants[0]." + field in _invalid(body)


def test_a_row_without_a_profile_shows_no_profile_fields():
    body = _body(applicants=[{"name": "Meera Joshi", "profile": "senp"},
                             {"name": "Anil Joshi", "role": "co_applicant", "gstin": "27ABCDE1234F1Z5"}])
    assert "applicants[1].gstin" in _invalid(body)


def test_the_relationship_is_asked_only_of_later_rows():
    first = _body(applicants=[{"name": "Meera Joshi", "profile": "senp", "relationship": "spouse"}])
    assert "applicants[0].relationship" in _invalid(first)
    later = _body(applicants=[{"name": "Meera Joshi", "profile": "senp"},
                              {"name": "Anil Joshi", "role": "co_applicant", "relationship": "spouse"}])
    assert _ok(later).applicants[1].values["relationship"] == "spouse"


def test_a_value_for_a_field_the_form_does_not_have_is_refused():
    invalid = _invalid(_body(loan={"colour": "blue"}, applicants=[{"name": "M", "profile": "senp", "dob": "1980"}],
                             properties=[{"city": "Pune", "survey_no": "12"}]))
    assert {"loan.colour", "applicants[0].dob", "properties[0].survey_no"} <= set(invalid)


# --- Choices, amounts and months ---


@pytest.mark.parametrize("loan, field", [
    ({"case_type": "takeover"}, "loan.case_type"),
    ({"end_use": "holiday"}, "loan.end_use"),
    ({"branch": "pune"}, "loan.branch"),
    ({"case_type": ["fresh"]}, "loan.case_type"),
])
def test_a_choice_outside_its_list_is_refused(loan, field):
    assert field in _invalid(_body(loan=loan))


def test_several_choices_are_each_checked_and_kept_once():
    bad = _body(applicants=[{"name": "M", "profile": "salaried", "other_income": ["rental", "lottery"]}])
    assert "applicants[0].other_income" in _invalid(bad)
    twice = _body(applicants=[{"name": "M", "profile": "salaried", "other_income": ["rental", "rental"]}])
    assert _ok(twice).applicants[0].values["other_income"] == ["rental"]


@pytest.mark.parametrize("amount", [0, -5, True, "8500000"])
def test_an_amount_is_whole_rupees_above_zero(amount):
    assert "loan.loan_amount_inr" in _invalid(_body(loan={"loan_amount_inr": amount}))


@pytest.mark.parametrize("emi, accepted", [(0, True), (14_200, True), (-1, False), ("0", False)])
def test_monthly_instalments_may_be_zero(emi, accepted):
    """An applicant who pays no loan instalments declares 0 (config `zero_allowed`); a loan amount may not be 0."""
    body = _body(applicants=[{"name": "M", "profile": "salaried", "monthly_obligations_inr": emi}])
    if accepted:
        assert _ok(body).applicants[0].values["monthly_obligations_inr"] == emi
    else:
        assert "applicants[0].monthly_obligations_inr" in _invalid(body)


@pytest.mark.parametrize("months, accepted", [(1, True), (480, True), (0, False), (481, False), ("12", False)])
def test_the_tenor_is_one_to_480_months(months, accepted):
    body = _body(loan={"tenor_months": months})
    if accepted:
        assert _ok(body).loan["tenor_months"] == months
    else:
        assert "loan.tenor_months" in _invalid(body)


def test_a_branch_from_the_bank_list_is_kept():
    assert _ok(_body(loan={"branch": "head_office"})).loan["branch"] == "head_office"


def test_text_longer_than_the_limit_is_refused():
    assert "applicants[0].name" in _invalid(_body(applicants=[{"name": "M" * 201, "profile": "senp"}]))


def test_every_problem_is_reported_together():
    refusal = _refusal(_body(loan={"case_type": "takeover", "tenor_months": 999},
                             applicants=[{"profile": "senp", "pan": "BAD"}]))
    assert refusal.missing == ["applicants[0].name"]
    assert {i["field"] for i in refusal.invalid} == {"loan.case_type", "loan.tenor_months", "applicants[0].pan"}


# --- TC-L05: the balance transfer and the top-up ---


def test_the_two_parts_add_up_to_the_loan_amount():
    clean = _ok(_body(loan={"case_type": "bt_top_up", "bt_amount_inr": 4_000_000, "topup_amount_inr": 4_500_000}))
    assert (clean.loan["bt_amount_inr"], clean.loan["topup_amount_inr"]) == (4_000_000, 4_500_000)


def test_parts_that_do_not_add_up_are_refused():
    body = _body(loan={"case_type": "bt_top_up", "bt_amount_inr": 4_000_000, "topup_amount_inr": 4_000_000})
    assert "add up" in _invalid(body)["loan.bt_amount_inr"]


def test_one_part_without_the_other_is_missing_the_other():
    assert _refusal(_body(loan={"case_type": "bt_top_up", "bt_amount_inr": 4_000_000})).missing == [
        "loan.topup_amount_inr"]
    assert _refusal(_body(loan={"case_type": "bt_top_up", "topup_amount_inr": 4_000_000})).missing == [
        "loan.bt_amount_inr"]


def test_the_parts_are_optional():
    assert "bt_amount_inr" not in _ok(_body(loan={"case_type": "bt_top_up"})).loan


# --- TC-L06: exactly one main applicant; how many rows ---


def test_the_first_row_must_be_the_applicant():
    body = _body(applicants=[{"name": "Meera Joshi", "profile": "senp", "role": "co_applicant"}])
    assert "applicants[0].role" in _invalid(body)


def test_no_later_row_may_be_the_applicant():
    body = _body(applicants=[{"name": "Meera Joshi", "profile": "senp"},
                             {"name": "Anil Joshi", "role": "applicant"}])
    assert "applicants[1].role" in _invalid(body)


def test_a_later_row_may_hold_any_other_role():
    rows = [{"name": "Meera Joshi", "profile": "senp", "role": "applicant"}] + [
        {"name": f"Person {n}", "role": role} for n, role in enumerate(("co_applicant", "guarantor", "owner_only"))]
    assert [r.values["role"] for r in _ok(_body(applicants=rows)).applicants] == [
        "applicant", "co_applicant", "guarantor", "owner_only"]


def test_one_to_six_applicants_and_one_to_three_properties():
    seven = [{"name": "Meera Joshi", "profile": "senp"}] + [{"name": f"P{n}", "role": "guarantor"} for n in range(6)]
    assert "applicants" in _invalid(_body(applicants=seven))
    assert len(_ok(_body(applicants=seven[:6])).applicants) == 6
    assert "applicants" in _invalid(_body(applicants=[]))
    assert "properties" in _invalid(_body(properties=[{"city": "Pune"}] * 4))
    assert len(_ok(_body(properties=[{"city": "Pune"}] * 3)).properties) == 3
    assert "properties" in _invalid(_body(properties=[]))


def test_row_keys_are_unique_in_their_section():
    body = LapCaseCreate(
        loan={"case_type": "fresh", "loan_amount_inr": 1},
        applicants=[LapRow(key="a1", values={"name": "M", "profile": "senp"}),
                    LapRow(key="a1", values={"name": "N", "role": "guarantor"})],
        properties=[LapRow(key="a1", values={"city": "Pune"})],
    )
    assert set(_invalid(body)) == {"applicants[1].key"}


# --- TC-L07: owners ---


def test_owners_are_applicant_rows_on_the_form():
    rows = [{"name": "Meera Joshi", "profile": "senp"}, {"name": "Anil Joshi", "role": "co_applicant"}]
    clean = _ok(_body(applicants=rows, properties=[{"city": "Pune", "owners": ["a1", "a2", "a1"]}]))
    assert clean.properties[0].values["owners"] == ["a1", "a2"]


@pytest.mark.parametrize("owners", [["a9"], ["a1", "p1"], "a1"])
def test_an_owner_who_is_not_an_applicant_row_is_refused(owners):
    assert "properties[0].owners" in _invalid(_body(properties=[{"city": "Pune", "owners": owners}]))


# --- TC-L08: PAN, Form 60 and Aadhaar ---


def test_a_pan_is_upper_cased_and_trimmed():
    clean = _ok(_body(applicants=[{"name": "M", "profile": "senp", "pan": " abcde1234f "}]))
    assert clean.applicants[0].values["pan"] == "ABCDE1234F"


@pytest.mark.parametrize("pan", ["ABCDE12345", "ABCD1234F", "1BCDE1234F", 1234])
def test_a_malformed_pan_is_refused(pan):
    assert "applicants[0].pan" in _invalid(_body(applicants=[{"name": "M", "profile": "senp", "pan": pan}]))


def test_pan_and_form_60_are_not_both_given():
    body = _body(applicants=[{"name": "M", "profile": "senp", "pan": "ABCDE1234F", "form60": True}])
    assert "Form 60" in _invalid(body)["applicants[0].pan"]
    clean = _ok(_body(applicants=[{"name": "M", "profile": "senp", "form60": True}]))
    assert clean.applicants[0].values == {"name": "M", "profile": "senp", "form60": True, "role": "applicant"}


def test_an_unticked_form_60_is_not_kept_and_a_non_tick_is_refused():
    unticked = _ok(_body(applicants=[{"name": "M", "profile": "senp", "form60": False, "pan": "ABCPM1234Q"}]))
    assert "form60" not in unticked.applicants[0].values
    assert "applicants[0].form60" in _invalid(_body(applicants=[{"name": "M", "profile": "senp", "form60": "yes"}]))


@pytest.mark.parametrize("aadhaar", ["123456789012", "1234 5678 9012", "12a4", "123", 1234])
def test_only_the_last_four_aadhaar_digits_are_accepted(aadhaar):
    refusal = _refusal(_body(applicants=[{"name": "M", "profile": "senp", "aadhaar_last4": aadhaar}]))
    assert [i["field"] for i in refusal.invalid] == ["applicants[0].aadhaar_last4"]
    # The refusal never repeats the number it was given.
    assert "123456789012" not in refusal.message + str(refusal.invalid)


def test_four_aadhaar_digits_are_kept():
    clean = _ok(_body(applicants=[{"name": "M", "profile": "senp", "aadhaar_last4": " 0123 "}]))
    assert clean.applicants[0].values["aadhaar_last4"] == "0123"


@pytest.mark.parametrize("field, good, bad", [
    ("gstin", "27abcde1234f1z5", "27ABCDE1234F1X5"),
    ("udyam", "udyam-mh-26-0012345", "UDYAM-MH-26-12345"),
])
def test_gstin_and_udyam_formats(field, good, bad):
    clean = _ok(_body(applicants=[{"name": "M", "profile": "senp", field: good}]))
    assert clean.applicants[0].values[field] == good.upper()
    assert f"applicants[0].{field}" in _invalid(_body(applicants=[{"name": "M", "profile": "senp", field: bad}]))


@pytest.mark.parametrize("pin, accepted", [("411038", True), ("011038", False), ("41103", False), (411038, False)])
def test_a_pin_is_six_digits_not_starting_with_zero(pin, accepted):
    body = _body(properties=[{"pin": pin}])
    if accepted:
        assert _ok(body).properties[0].values["pin"] == pin
    else:
        assert "properties[0].pin" in _invalid(body)
