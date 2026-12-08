"""Bank statement and acknowledgement layouts the rules read (fields.yaml): a statement whose holder is the line
under its title and whose dates have two-digit years, one with a Mode column and a proprietor's firm, and the date
on an ITR acknowledgement. All names and numbers are fictional."""

from ingestion.contracts import FileSpec, IngestRequest
from ingestion.pipeline import Ingestor
from ingestion.stages.extract.normalise import to_date
from ingestion.store import Store
from ingestion.util import sha256_hex

from .docgen import make_pdf


def _read(cfg, rows: list[list[tuple]], doc_type: str):
    data = make_pdf([rows], size=8)
    f = FileSpec(file_id="f0", sha256=sha256_hex(data), original_name="doc.pdf", assigned_type=doc_type)
    req = IngestRequest(case_ref="C", config_version="test", files=[f], product="lap")
    return Ingestor(cfg, Store(), None, None).process_request(req, {"f0": data}).files[0].documents[0]


def test_a_date_with_a_two_digit_year_is_read_in_this_century():
    assert to_date("03/06/26") == "2026-06-03"
    assert to_date("31-12-25") == "2025-12-31"
    assert to_date("31/02/26") is None              # not a date
    assert to_date("03/06-26") is None              # mixed separators: not a date


def test_a_statement_titled_statement_of_account_with_two_digit_years(cfg):
    d = _read(cfg, [
        [(40, "Lowmoor Bank Limited")], [(40, "STATEMENT OF ACCOUNT")],
        [(40, "MRS ANJALI VIKRAM DESHPANDE"), (330, "Account Branch"), (420, ": Riverside")],
        [(330, "Account No"), (420, ": 50100012345678")],
        [(40, "Statement From  : 01/06/2026 To: 30/11/2026")],
        [(40, "Date"), (95, "Narration"), (330, "Withdrawal Amt."), (420, "Deposit Amt."), (500, "Closing Balance")],
        [(40, "03/06/26"), (95, "UPI-GROCER-1234"), (380, "5,399.00", "r"), (550, "2,81,051.00", "r")],
        [(40, "30/06/26"), (95, "NEFT CR-SALARY JUN"), (460, "1,69,530.00", "r"), (550, "4,50,581.00", "r")],
    ], "bank_statement")
    f = d.fields
    assert f["account_holder_name"].value == "MRS ANJALI VIKRAM DESHPANDE"
    assert f["account_number"].value == "50100012345678"
    assert (f["statement_period_start"].value, f["statement_period_end"].value) == ("2026-06-01", "2026-11-30")
    rows = d.tables["transactions"].rows
    assert [r.cells["date"] for r in rows] == ["2026-06-03", "2026-06-30"]


def test_a_statement_with_a_mode_column_and_a_proprietors_firm(cfg):
    d = _read(cfg, [
        [(40, "Lowmoor Bank Limited")],
        [(40, "KULKARNI TEXTILE TRADERS"), (330, "Your Base Branch"), (450, "Riverside")],
        [(40, "Prop: Suresh Kulkarni")],
        [(40, "Statement of Transactions in Current Account Number: 112900001234 in INR for the period "
               "01-12-2025 - 30-11-2026")],
        [(43, "DATE"), (115, "MODE**"), (163, "PARTICULARS"), (412, "DEPOSITS", "r"), (492, "WITHDRAWALS", "r"),
         (552, "BALANCE", "r")],
        [(43, "01-12-2025"), (163, "B/F"), (552, "9,07,006.00", "r")],
        [(43, "01-12-2025"), (115, "NET BANKING"), (163, "NEFT/ACME INTERIORS/25245"), (412, "1,07,750.00", "r"),
         (552, "10,14,756.00", "r")],
        [(43, "03-12-2025"), (115, "CASH"), (163, "CASH DEPOSIT-RIVERSIDE"), (412, "69,000.00", "r"),
         (552, "10,83,756.00", "r")],
    ], "bank_statement")
    f = d.fields
    assert f["account_holder_name"].value == "KULKARNI TEXTILE TRADERS"
    assert f["account_number"].value == "112900001234"
    assert (f["statement_period_start"].value, f["statement_period_end"].value) == ("2025-12-01", "2026-11-30")
    rows = d.tables["transactions"].rows
    assert len(rows) == 3 and rows[-1].cells["credit"] == 69000


def test_the_filing_date_on_an_itr_acknowledgement(cfg):
    d = _read(cfg, [
        [(40, "INDIAN INCOME TAX RETURN ACKNOWLEDGEMENT")], [(40, "Assessment Year"), (200, "2026-27")],
        [(40, "Town/City/District"), (150, "Riverside"), (300, "e-filing Acknowledgement 482900000000026")],
        [(300, "Number")],
        [(40, "State"), (150, "Karnataka"), (300, "Date"), (400, "24-07-2026")],
    ], "income_tax_return")
    assert d.fields["filing_date"].value == "2026-07-24"
