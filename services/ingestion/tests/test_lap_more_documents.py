"""More loan against property documents, read by their words and the rules without a model: Form 60, a lease agreement
(the rent agreement), the 7/12 land record, a list of directors and shareholders, the existing lender's foreclosure
letter, and an application form whose running header does not turn its list of enclosed documents into a cover page.
All names and numbers are fictional."""

from .test_verification_reports import _documents, _read

FORM_60 = [
    [(150, "FORM NO. 60")], [(60, "[See second proviso to rule 114B]")],
    [(40, "Form for declaration to be filed by a person who does not have either a Permanent Account Number")],
    [(40, "or General Index Register Number and who enters into any transaction specified in rule 114B")],
    [(40, "Father's name"), (260, "BHAGWAN EKNATH WAGHMARE")], [(40, "Date of birth"), (260, "27/02/1952")],
    [(40, "Amount of the transaction (Rs.)"), (260, "82,28,798")],
    [(40, "Nature of the transaction"), (260, "Joint owner of the property mortgaged to the Bank")],
    [(40, "Verification: I, DATTATRAY BHAGWAN WAGHMARE, do hereby declare that what is stated above is true.")],
    [(40, "Verified today, 30/11/2026, at Kaveripur.")],
]


def test_form_60_is_typed_and_read_for_its_declarant_and_date(cfg):
    d = _read(cfg, FORM_60)
    assert d.document_type == "form_60"
    assert d.fields["person_name"].value == "DATTATRAY BHAGWAN WAGHMARE"
    assert d.fields["declaration_date"].value == "2026-11-30"


LEASE = [
    [(150, "LEASE AGREEMENT")], [(120, "(Commercial premises, registered)")],
    [(40, "THIS LEASE AGREEMENT is made at Kalindipur on this 1st day of February 2024, BETWEEN Tankariya Engineering Works")],
    [(40, "Private Limited, a company incorporated under the Companies Act, 2013, hereinafter called the LESSOR;")],
    [(40, "AND Lakeview Analytics Services LLP, a limited liability partnership, hereinafter called the LESSEE.")],
    [(40, "WHEREAS the Lessor is the owner of Office No. 904, Aurum Business Square, Kalindipur, bearing Survey No. 211/1,")],
    [(40, "1. The Lessor lets for a term of thirty-six months commencing on 1st day of February 2024 and ending on")],
    [(40, "31st day of January 2027, with a lock-in period of eleven months.")],
    [(40, "2. The Lessee shall pay a monthly rent of Rs. 85,000/- on or before the seventh day of each month.")],
    [(40, "3. The Lessee has paid a security deposit of Rs. 5,10,000/- being six months rent.")],
]


def test_a_lease_agreement_is_the_rent_agreement_not_a_sale_deed(cfg):
    d = _read(cfg, LEASE)
    assert d.document_type == "rent_agreement"
    got = {k: v.value for k, v in d.fields.items()}
    assert got["landlord_name"].startswith("Tankariya Engineering Works") and got["tenant_name"].startswith("Lakeview")
    assert (got["monthly_rent"], got["start_date"], got["end_date"]) == (85000, "2024-02-01", "2027-01-31")


LAND = [
    [(60, "RECORD OF RIGHTS: VILLAGE FORM VII-XII (7/12 EXTRACT)")], [(60, "Revenue Department, State of Maharashtra")],
    [(40, "Village"), (150, "Wadgaon Budruk"), (330, "Taluka / District"), (430, "Kaveripur")],
    [(40, "Gat number"), (150, "118"), (330, "Total area"), (430, "4.80 H.R (about 11.86 acres)")],
    [(40, "Land use"), (150, "Agricultural, irrigated"), (330, "Tenure"), (430, "Bhumiswami")],
    [(40, "FORM VII: OCCUPANTS (HOLDERS)")], [(40, "Serial"), (120, "Name of the holder"), (400, "Area (H.R)")],
    [(40, "1"), (120, "Sanjay Dattatray Waghmare"), (400, "2.40")],
    [(40, "2"), (120, "Dattatray Bhagwan Waghmare"), (400, "2.40")],
    [(40, "FORM XII: CROPS GROWN (LAST THREE YEARS)")],
    [(40, "The holder's share of the crop income for 2025-26 is Rs. 3,42,000 as stated in the income tax return.")],
]


def test_a_land_record_gives_its_holders_gat_number_area_and_crop_income(cfg):
    d = _read(cfg, LAND)
    assert d.document_type == "land_record"
    got = {k: v.value for k, v in d.fields.items()}
    assert got["holder_names"] == ["Sanjay Dattatray Waghmare", "Dattatray Bhagwan Waghmare"]
    assert (got["gat_number"], got["area_hectare"], got["land_use"]) == ("118", 4.8, "Agricultural")
    assert got["agricultural_income"] == 342000


LIST = [
    [(60, "TANKARIYA ENGINEERING WORKS PRIVATE LIMITED")], [(100, "LIST OF DIRECTORS AND SHAREHOLDERS")],
    [(150, "as on 31/03/2026")], [(40, "A. Directors")],
    [(40, "Name"), (200, "DIN"), (300, "Designation")],
    [(40, "Hemant Ramanlal Tankariya"), (200, "03481127"), (300, "Managing Director")],
    [(40, "B. Shareholders (equity shares of Rs. 10 each)")],
    [(40, "Name of shareholder"), (200, "Folio"), (300, "Equity shares"), (400, "Holding")],
    [(40, "Hemant Ramanlal Tankariya"), (200, "F-001"), (300, "3,00,000"), (400, "60.00%")],
    [(40, "Jignesh Ramanlal Tankariya"), (200, "F-002"), (300, "2,00,000"), (400, "40.00%")],
]


def test_a_list_of_directors_and_shareholders_is_typed_with_its_holdings(cfg):
    d = _read(cfg, LIST)
    assert d.document_type == "directors_shareholders_list"
    assert d.fields["as_at_date"].value == "2026-03-31"
    holdings = d.tables["shareholders_table"]
    assert [r.cells["holding_percent"] for r in holdings.rows] == ["60.00%", "40.00%"]


FORECLOSURE = [
    [(60, "LARKSPUR CAPITAL FINANCE LIMITED")], [(60, "Date: 02/12/2026")], [(150, "FORECLOSURE LETTER")],
    [(40, "Borrower"), (260, "Tankariya Engineering Works Private Limited")],
    [(40, "Loan account number"), (260, "LCF/KLP/LAP/0027416")],
    [(40, "Principal outstanding (Rs.)"), (260, "2,03,53,157")], [(40, "Interest due (Rs.)"), (260, "1,56,580")],
    [(40, "Foreclosure charges (Rs.)"), (260, "0")], [(40, "Total payoff amount (Rs.)"), (260, "2,05,09,737")],
    [(40, "Valid until"), (260, "15/12/2026")],
]


def test_a_foreclosure_letter_gives_the_payoff_and_the_date_it_stands_until(cfg):
    d = _read(cfg, FORECLOSURE)
    assert d.document_type == "foreclosure_letter"
    got = {k: v.value for k, v in d.fields.items()}
    assert (got["principal_outstanding"], got["interest_due"], got["total_payoff_amount"]) == (20353157, 156580, 20509737)
    assert got["valid_until"] == "2026-12-15" and got["loan_account_number"] == "LCF/KLP/LAP/0027416"


def test_business_banking_never_reads_them_as_these_types(cfg):
    new = {"form_60", "rent_agreement", "land_record", "directors_shareholders_list", "foreclosure_letter"}
    for rows in (FORM_60, LEASE, LAND, LIST, FORECLOSURE):
        assert not {d.document_type for d in _documents(cfg, rows, product="bbg")} & new


NORTHSTAR = [
    [(40, "NORTHSTAR CREDIT INFORMATION COMPANY LIMITED")], [(40, "CONSUMER CREDIT INFORMATION REPORT")],
    [(40, "CONTROL NUMBER"), (150, "6118204577"), (330, "DATE"), (400, "26-11-2026")],
    [(40, "MEERA - CREDIT SCORE"), (200, "Credit score as of date of report. A higher score indicates a stronger record.")],
    [(40, "788"), (100, "Score factors are computed from the information reported by member institutions.")],
    [(40, "Score range: 300 - 900")], [(40, "PERSONAL INFORMATION")],
    [(40, "Name"), (150, "MEERA NITIN JOSHI"), (330, "Date of Birth"), (400, "14-03-1985")],
    [(40, "Identification Number"), (200, "AQBPJ6127K")], [(40, "ACCOUNT INFORMATION")],
    [(40, "Member Name"), (150, "Silverleaf Housing Finance Ltd"), (330, "Account Type"), (400, "Housing loan")],
    [(40, "DPD"), (100, "NOV-26"), (150, "OCT-26"), (200, "SEP-26"), (250, "AUG-26"), (300, "JUL-26"), (350, "JUN-26")],
    [(100, "000"), (150, "000"), (200, "000"), (250, "000"), (300, "000"), (350, "000")],
]

HIGHPOINT = [
    [(40, "HIGHPOINT CREDIT BUREAU PRIVATE LIMITED")], [(40, "CONSUMER CREDIT REPORT")],
    [(40, "HCB Ref #"), (150, "HCB26110098341"), (330, "Date of Issue"), (420, "27-11-2026")],
    [(40, "Name"), (150, "ADITYA VARMA PENDYALA"), (330, "DOB/Age"), (420, "05-09-1979 / 47 yrs")],
    [(40, "HIGHPOINT SCORE(S)")],
    [(40, "Score Name"), (150, "PERFORM Consumer"), (330, "Score"), (420, "756")],
    [(40, "Risk Band"), (150, "C - Low Risk"), (330, "Score Range"), (420, "300 - 900")],
    [(40, "ACCOUNT INFORMATION")],
    [(40, "Account Type"), (150, "AUTO LOAN"), (330, "Credit Grantor"), (420, "CORALSTONE BANK LTD")],
    [(40, "Payment History/Asset Classification")],
    [(40, "2026"), (100, "000/STD"), (160, "000/STD"), (220, "030/SMA"), (280, "000/STD")],
]


def test_a_northstar_report_gives_its_score_date_and_dpd_values(cfg):
    d = _read(cfg, NORTHSTAR)
    assert d.document_type == "consumer_bureau_report"
    got = {k: v.value for k, v in d.fields.items()}
    assert (got["score"], got["report_date"], got["date_of_birth"]) == (788, "2026-11-26", "1985-03-14")
    assert got["dpd_values"] == ["000"] * 6


def test_a_highpoint_report_gives_its_score_date_of_birth_and_dpd_values(cfg):
    d = _read(cfg, HIGHPOINT)
    assert d.document_type == "consumer_bureau_report"
    got = {k: v.value for k, v in d.fields.items()}
    assert (got["score"], got["date_of_birth"], got["report_date"]) == (756, "1979-09-05", "2026-11-27")
    assert got["dpd_values"] == ["000", "000", "030", "000"]
