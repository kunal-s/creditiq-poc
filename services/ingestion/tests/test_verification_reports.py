"""The verification documents of a loan against property (L-15, L-22): a field investigation (FI) report, an advocate's
title search report, an encumbrance certificate and a CERSAI search result are told apart by their words and read
for their key fields by the rules, without a model. All names and numbers are fictional."""

from ingestion.contracts import FileSpec, IngestRequest
from ingestion.pipeline import Ingestor
from ingestion.store import Store
from ingestion.util import sha256_hex

from .docgen import make_pdf


def _documents(cfg, rows: list[list[tuple]], product: str = "lap", assigned: str | None = None):
    data = make_pdf([rows], size=8)
    f = FileSpec(file_id="f0", sha256=sha256_hex(data), original_name="doc.pdf", assigned_type=assigned)
    req = IngestRequest(case_ref="C", config_version="test", files=[f], product=product)
    return Ingestor(cfg, Store(), None, None).process_request(req, {"f0": data}).files[0].documents


def _read(cfg, rows: list[list[tuple]], product: str = "lap"):
    return _documents(cfg, rows, product)[0]


FI = [
    [(150, "FIELD INVESTIGATION REPORT")], [(170, "RESIDENCE VERIFICATION")],
    [(40, "Date of visit"), (200, "30/11/2026")],
    [(40, "Agency"), (200, "Meridian Field Verification Services Private Limited")],
    [(40, "Report date"), (200, "01/12/2026")],
    [(40, "Applicant name"), (200, "Meera Nitin Joshi")],
    [(40, "Occupation / business activity"), (200, "Salaried: Senior Manager, Brightwave Analytics")],
    [(40, "Verification type"), (200, "Residence verification")],
    [(40, "Address verified"), (200, "Flat 703, B Wing, Neelkamal Heights, Sahyadripur 411947")],
    [(40, "PIN"), (200, "411947")], [(40, "Years at address"), (200, "8 years")],
    [(40, "POINTS VERIFIED")], [(40, "Neighbour check"), (200, "Two neighbours confirmed")],
    [(40, "Outcome"), (200, "Positive")],
    [(40, "Remarks"), (200, "Address found as declared; no adverse remark.")],
]


def test_a_residence_fi_report_is_typed_and_read_for_its_outcome_and_address(cfg):
    d = _read(cfg, FI)
    assert d.document_type == "fi_report"
    got = {k: v.value for k, v in d.fields.items()}
    assert got["applicant_name"] == "Meera Nitin Joshi"
    assert got["fi_type"] == "Residence verification"
    assert got["address_verified"].endswith("Sahyadripur 411947")
    assert (got["pin"], got["years_at_address"], got["outcome"]) == ("411947", 8, "Positive")
    assert got["report_date"] == "2026-12-01"
    assert got["agency"] == "Meridian Field Verification Services Private Limited"


def test_an_office_fi_report_says_it_is_an_office_verification(cfg):
    rows = [r if r[0][1] != "RESIDENCE VERIFICATION" else [(170, "OFFICE VERIFICATION")] for r in FI]
    rows = [[(40, "Verification type"), (200, "Office verification")] if r[0][1] == "Verification type" else r
            for r in rows]
    d = _read(cfg, rows)
    assert d.document_type == "fi_report" and d.fields["fi_type"].value == "Office verification"


TITLE = [
    [(40, "BHAGWAT AND KULKARNI, ADVOCATES")], [(40, "Date: 01/12/2026")],
    [(40, "LEGAL SCRUTINY AND TITLE SEARCH REPORT")],
    [(40, "3.  Owner(s) as per the title chain: Meera Nitin Joshi, Nitin Prabhakar Joshi")],
    [(40, "4.  Period searched: 01/01/2009 to 01/12/2026")],
    [(40, "5.  Documents examined")], [(40, "6.  Chain of title")],
    [(40, "7.  Encumbrances found: Nil.")], [(40, "9.  Opinion: Clear with conditions")],
    [(40, "10.  Documents to be deposited")],
]


def test_a_title_search_report_gives_its_advocate_owners_and_opinion(cfg):
    d = _read(cfg, TITLE)
    assert d.document_type == "title_search_report"
    assert d.fields["advocate"].value == "BHAGWAT AND KULKARNI, ADVOCATES"
    assert d.fields["owners"].value == ["Meera Nitin Joshi", "Nitin Prabhakar Joshi"]
    assert d.fields["opinion"].value == "Clear with conditions"
    assert d.fields["encumbrances_found"].value == "Nil."
    assert d.fields["report_date"].value == "2026-12-01"


EC = [
    [(40, "Office of the Sub-Registrar, Godavaripet")], [(40, "FORM 15 - ENCUMBRANCE CERTIFICATE")],
    [(40, "Certificate No."), (200, "GDP/EC/2026/2203"), (330, "Date of issue"), (420, "01/12/2026")],
    [(40, "Issuing office"), (200, "Sub-Registrar, Godavaripet")],
    [(40, "Property description"), (200, "Residential house, H.No. 8-2-311/14, Godavaripet 500187")],
    [(40, "Period searched"), (200, "From 01/01/2009 to 30/11/2026")],
    [(40, "Date"), (100, "Nature of transaction"), (230, "Executant"), (330, "Claimant"), (430, "Document No.")],
    [(40, "14/06/2019"), (100, "Sale deed"), (230, "Kondapalli Rao"), (330, "Aditya Pendyala"), (430, "4471/2019")],
]


def test_an_encumbrance_certificate_gives_its_period_and_office(cfg):
    d = _read(cfg, EC)
    assert d.document_type == "encumbrance_certificate"
    got = {k: v.value for k, v in d.fields.items()}
    assert (got["period_from"], got["period_to"]) == ("01/01/2009", "30/11/2026")
    assert got["issuing_office"] == "Sub-Registrar, Godavaripet"
    assert got["certificate_number"] == "GDP/EC/2026/2203" and got["issue_date"] == "2026-12-01"


CERSAI = [
    [(40, "CENTRAL REGISTRY OF SECURITY INTERESTS")], [(40, "SEARCH RESULT - ASSET BASED SEARCH")],
    [(40, "Search date"), (200, "01/12/2026")], [(40, "SEARCH CRITERIA")],
    [(40, "Property searched"), (200, "Flat 703, B Wing, Neelkamal Heights, Sahyadripur 411947")],
    [(40, "Security interests found"), (200, "1")],
    [(40, "Security interest ID"), (120, "Asset ID"), (200, "Secured creditor"), (330, "Amount (Rs.)"),
     (420, "Status")],
    [(40, "200018834127"), (120, "100018834011"), (200, "Silverleaf Housing Finance"), (330, "45,00,000"),
     (420, "Subsisting")],
]


def test_a_cersai_search_gives_its_date_and_the_number_of_charges(cfg):
    d = _read(cfg, CERSAI)
    assert d.document_type == "cersai_search_report"
    assert d.fields["search_date"].value == "2026-12-01" and d.fields["charges_found"].value == 1
    assert "Neelkamal Heights" in d.fields["searched_for"].value


def test_business_banking_never_reads_them_as_these_types(cfg):
    for rows in (FI, TITLE, EC, CERSAI):
        types = {d.document_type for d in _documents(cfg, rows, product="bbg")}
        assert not types & {"fi_report", "title_search_report", "encumbrance_certificate", "cersai_search_report"}
