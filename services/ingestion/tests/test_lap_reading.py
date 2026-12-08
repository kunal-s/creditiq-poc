"""Layouts of the LAP documents the rules read without a model: a credit report that prints each account as a block of
"label value" pairs, the parties of a deed and its schedule under the headings deeds print, a valuer's address that
wraps under a two-line label, a loan statement's outstanding and borrowers, and a loan list that ends at its total. All
names and numbers are fictional."""

import pytest

from ingestion.contracts import FileSpec, IngestRequest
from ingestion.pipeline import Ingestor
from ingestion.store import Store
from ingestion.util import sha256_hex

from .docgen import make_pdf, text_width


def _read(cfg, rows: list[list[tuple]], doc_type: str):
    data = make_pdf([rows], size=8)
    f = FileSpec(file_id="f0", sha256=sha256_hex(data), original_name="doc.pdf", assigned_type=doc_type)
    req = IngestRequest(case_ref="C", config_version="test", files=[f], product="lap")
    return Ingestor(cfg, Store(), None, None).process_request(req, {"f0": data}).files[0].documents[0]


def test_a_credit_report_that_prints_each_account_as_a_block_gives_one_row_per_account(cfg):
    d = _read(cfg, [
        [(40, "Fieldmark Credit Bureau Limited")], [(40, "ACCOUNT INFORMATION")],
        [(40, "Member Name"), (140, "Hillcrest Finance Ltd"), (320, "Account Type"), (400, "Housing loan")],
        [(40, "Ownership"), (140, "JOINT"), (320, "Date Opened/Disbursed"), (440, "20-08-2018")],
        [(40, "Sanctioned"), (140, "45,00,000"), (320, "Current Balance"), (440, "35,21,963")],
        [(40, "Amount/Credit Limit")],
        [(40, "EMI Amount"), (140, "40,199"), (320, "Account Status"), (440, "Active")],
        [(40, "Member Name"), (140, "Lakeview Bank Ltd"), (320, "Account Type"), (400, "Personal loan")],
        [(40, "Date Opened/Disbursed"), (140, "02-04-2019"), (320, "Date Closed"), (440, "28-03-2022")],
        [(40, "Sanctioned"), (140, "5,00,000"), (320, "Current Balance"), (440, "0")],
        [(40, "Account Status"), (140, "Closed")],
        [(40, "ENQUIRY INFORMATION")],
    ], "consumer_bureau_report")
    rows = [r.cells for r in d.tables["accounts"].rows]
    assert [(r["lender"], r["account_type"], r["sanctioned_amount"], r["current_balance"], r["emi"], r["status"], r["date_closed"])
            for r in rows] == [
        ("Hillcrest Finance Ltd", "Housing loan", 4500000, 3521963, 40199, "Active", None),
        ("Lakeview Bank Ltd", "Personal loan", 500000, 0, None, "Closed", "28-03-2022")]


def test_the_buyers_and_sellers_of_a_deed_are_the_people_before_each_party_role(cfg):
    d = _read(cfg, [
        [(40, "SALE DEED")],
        [(40, "BETWEEN")],
        [(40, "(1)"), (80, "Shri Arun Kumar Rao, aged about 58 years, residing at Plot 4,")],
        [(40, "(2)"), (80, "Smt. Leela Arun Rao, aged about 54 years, residing at Plot 4")],
        [(40, 'hereinafter jointly called "the VENDORS" of the ONE PART;')],
        [(40, "AND")],
        [(40, "(1)"), (80, "Dr. Meena Sharad Pillai, W/o Sharad Pillai, aged about 33 years, residing at Plot 9,")],
        [(40, 'hereinafter called "the PURCHASER" of the OTHER PART.')],
    ], "property_title")
    assert d.fields["seller_names"].value == ["Arun Kumar Rao", "Leela Arun Rao"]
    assert d.fields["buyer_names"].value == ["Meena Sharad Pillai"]


def test_a_valuers_address_that_wraps_under_a_two_line_label_is_one_address(cfg):
    d = _read(cfg, [
        [(40, "3"), (60, "Site address and address as per"), (250, "At site: Flat 12, Tower B, Riverside Heights, Station Road,")],
        [(60, "documents"), (250, "Lakeview, Maharashtra 411001")],
        [(250, "As per sale deed: Flat 12, Tower B")],
        [(40, "1"), (60, "Name of the applicant(s) and"), (250, "Applicant(s): Dr. Asha Rane, Vikram Rane")],
        [(60, "owner(s)"), (250, "Owner(s) as per title document: Dr. Asha Rane, Vikram Rane")],
    ], "valuation_report")
    assert d.fields["property_address"].value == "Flat 12, Tower B, Riverside Heights, Station Road, Lakeview, Maharashtra 411001"
    assert d.fields["owner_names"].value == ["Asha Rane", "Vikram Rane"]


def test_a_loan_statements_outstanding_with_a_written_month_and_its_borrowers(cfg):
    d = _read(cfg, [
        [(40, "Hillcrest Housing Finance Limited")],
        [(40, "Borrower"), (140, "Asha Rane"), (330, "Co-borrower"), (400, "Vikram Rane")],
        [(40, "Principal outstanding as on 30-Nov-2026 (Rs.)"), (330, "35,21,963.41")],
    ], "loan_statement")
    assert d.fields["borrower_names"].value == ["Asha Rane", "Vikram Rane"]
    assert d.fields["outstanding"].value == 3521963.41


def test_the_declared_loans_end_at_their_total(cfg):
    d = _read(cfg, [
        [(40, "E. EXISTING LOANS AND OBLIGATIONS")],
        [(40, "Name of lender"), (200, "Loan type"), (300, "Borrower"), (420, "EMI (Rs.)"), (500, "Outstanding (Rs.)")],
        [(40, "Lakeview Bank Ltd"), (200, "Auto loan"), (300, "Vikram Rane"), (460, "14,200", "r"), (540, "5,12,400", "r")],
        [(40, "Total monthly obligations (Rs.)"), (460, "14,200", "r")],
        [(40, "F. BANK ACCOUNTS (all applicants)")],
        [(40, "Account holder"), (200, "Bank")],
    ], "application_form")
    assert [r.cells["lender"] for r in d.tables["existing_loans_declared"].rows] == ["Lakeview Bank Ltd"]


def test_a_salary_slips_employee_name_ends_before_the_next_label_printed_close_after_it(cfg):
    name = "SURESH KUMAR PATIL"
    label_at = 145 + text_width(name, 8) + 6   # closer than a column gap (config/ingestion/routing.yaml column_gap)
    d = _read(cfg, [
        [(40, "Kesar Fabricators Private Limited")],
        [(40, "SALARY SLIP FOR THE MONTH OF SEPTEMBER 2026")],
        [(40, "Name of Employee"), (140, ":"), (145, name), (label_at, "Employee No."), (330, ":"), (335, "KFP/D/001")],
        [(40, "Designation"), (140, ":"), (145, "Managing Director"), (280, "Department"), (330, ":"), (335, "Management")],
    ], "salary_slip")
    assert d.fields["employee_name"].value == name
    assert d.identity["name"] == name


def test_a_statements_holder_is_the_name_printed_under_the_banks_name(cfg):
    d = _read(cfg, [
        [(40, "Lotuscrest Bank Limited")],
        [(40, "KESAR FABRICATORS PRIVATE LIMITED"), (330, "Your Base Branch"), (430, "Industrial Estate")],
        [(40, "Kesar Fabricators Private Limited"), (330, "Shop 6, Phase II, Kalindipur")],
        [(330, "Customer ID"), (430, "600011122")],
        [(40, "Statement of Transactions in Current Account Number: 310200001111 in INR for the period "
              "01-12-2025 - 30-11-2026")],
    ], "bank_statement")
    assert d.fields["account_holder_name"].value == "KESAR FABRICATORS PRIVATE LIMITED"


def test_a_valuers_owner_list_that_wraps_onto_the_next_line_keeps_the_last_name_whole(cfg):
    d = _read(cfg, [
        [(40, "1"), (60, "Name of the applicant(s) and"), (250, "Applicant(s): Dr. Asha Rane, Vikram Shankar")],
        [(60, "owner(s)"), (250, "Rane")],
        [(250, "Owner(s) as per title document: Dr. Asha Rane, Vikram Shankar")],
        [(250, "Rane")],
        [(40, "2"), (60, "Type of property and current"), (250, "Residential flat; self-occupied")],
    ], "valuation_report")
    assert d.fields["owner_names"].value == ["Asha Rane", "Vikram Shankar Rane"]


def test_a_valuers_owner_list_on_one_line_does_not_take_the_next_row(cfg):
    d = _read(cfg, [
        [(60, "owner(s)"), (250, "Owner(s) as per title document: Dr. Asha Rane, Vikram Rane")],
        [(40, "2"), (60, "Type of property and current"), (250, "Residential flat")],
        [(250, "Joint Ownership")],
    ], "valuation_report")
    assert d.fields["owner_names"].value == ["Asha Rane", "Vikram Rane"]


PLOT = [
    [(40, "All that piece and parcel of the plot bearing Plot No. 17 in Shivneri Layout, Gat No. 231/2,")],
    [(40, "village Kaveripur, admeasuring 2,400 sq. ft., and bounded as follows:")],
    [(60, "East: 9 m wide layout road")],
]


def _deed(heading_rows: list[list[tuple]], schedule: list[list[tuple]] = PLOT) -> list[list[tuple]]:
    return [
        [(40, "SALE DEED")],
        [(40, "The Vendor sells the plot described in the Schedule hereunder written to the Purchaser.")],
        *heading_rows, *schedule,
        [(40, "IN WITNESS WHEREOF the parties have set their hands to this Deed.")],
    ]


@pytest.mark.parametrize("heading", [
    "SCHEDULE OF THE PROPERTY", "THE SCHEDULE ABOVE REFERRED TO", "SCHEDULE OF PROPERTY", "SCHEDULE",
    "DESCRIPTION OF THE PROPERTY", "THE SCHEDULE HEREINABOVE REFERRED TO", "SCHEDULE OF THE PROPERTY:"])
def test_a_deeds_schedule_is_read_under_each_heading_deeds_print(cfg, heading):
    d = _read(cfg, _deed([[(200, heading)]]), "property_title")
    value = d.fields["property_description"].value
    assert value and value.startswith("All that piece and parcel of the plot bearing Plot No. 17"), value
    assert "IN WITNESS" not in value and "Vendor sells" not in value


def test_a_schedule_ends_at_the_receipt_that_follows_it(cfg):
    d = _read(cfg, _deed([[(200, "THE SCHEDULE ABOVE REFERRED TO")]],
                         PLOT + [[(200, "RECEIPT")], [(40, "Received of and from the Purchaser the sum of Rs. 28,50,000.")]]),
              "property_title")
    value = d.fields["property_description"].value
    assert value.startswith("All that piece") and value.endswith("East: 9 m wide layout road"), value


def test_where_the_land_is_schedule_a_the_unit_sold_in_schedule_b_is_the_property(cfg):
    d = _read(cfg, _deed([[(200, "SCHEDULE 'A'")], [(180, "(Description of the land)")],
                          [(40, "All that piece and parcel of the land bearing Sy. No. 41/3 of Gandhinagar Village.")],
                          [(200, "SCHEDULE 'B'")], [(180, "(Description of the shop)")]],
                         [[(40, "All that piece and parcel of Shop No. G-14 on the ground floor, Malnadpura 560197.")]]),
                "property_title")
    value = d.fields["property_description"].value
    assert value == "All that piece and parcel of Shop No. G-14 on the ground floor, Malnadpura 560197."


def test_a_schedule_named_in_a_sentence_is_not_its_heading(cfg):
    d = _read(cfg, [
        [(40, "SALE DEED")],
        [(40, "The Vendor sells the plot more particularly described in the schedule of the property")],
        [(40, "hereunder written, free from every encumbrance, for the consideration stated.")],
        [(40, "IN WITNESS WHEREOF the parties have set their hands to this Deed.")],
    ], "property_title")
    assert d.fields["property_description"].value is None
