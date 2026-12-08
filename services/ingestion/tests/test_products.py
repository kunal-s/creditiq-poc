"""Document types scoped by product (document_types.json `products`; IngestRequest.product): a case's files are
classified only among the switched-on types of its product or of every product, so the loan against property types
can never take, cut or bound a page of a business banking case. No product: every switched-on type, as before."""

import pytest
from pydantic import ValidationError

from ingestion.config.models import DocumentTypeDef
from ingestion.contracts import FileSpec, FillRequest, IngestRequest
from ingestion.pipeline import Ingestor
from ingestion.stages import pages as P
from ingestion.store import Store
from ingestion.util import sha256_hex

from .docgen import make_pdf
from .test_keywords import page
from .test_pages import B, title

# An individual's PAN card, as a copy prints it.
PAN_CARD = [title("Permanent Account Number Card"), "INCOME TAX DEPARTMENT GOVT. OF INDIA", "BQRPD4821K",
            "Name ANJALI ROHAN DESHPANDE", "Father's Name VASANT GOPAL KULKARNI", "Date of Birth 14/02/1986", "Signature"]
# A sanction letter and a commercial bureau report on one page (business banking, test_pages scenario 32).
SANCTION = [title("Sanction Letter"), "We are pleased to sanction the following credit facility",
            "Sanctioned amount Rs 2,50,00,000", "Rate of interest 10.5% per annum", "Tenure 60 months"]
BUREAU = [title("Commercial Credit Information Report"), "Credit rank 4", "Days past due 0", "Related parties",
          "Report date 10 October 2026"]


def lap_only(cfg) -> set[str]:
    return {d.document_type for d in cfg.document_types.documents if d.products == ["lap"]}


def test_business_banking_types_name_no_product_and_the_lap_types_name_lap(cfg):
    scoped = {d.document_type: d.products for d in cfg.document_types.documents}
    assert {"bank_statement", "income_tax_return", "company_pan", "commercial_bureau_report"} <= \
        {t for t, p in scoped.items() if p is None}
    assert {"pan_card", "aadhaar_masked", "salary_slip", "property_title", "valuation_report", "fi_report",
            "title_search_report", "encumbrance_certificate", "cersai_search_report", "rcu_report"} <= lap_only(cfg)
    assert cfg.document_types.enabled_ids("bbg") == cfg.document_types.enabled_ids() - lap_only(cfg)
    assert cfg.document_types.enabled_ids("lap") == cfg.document_types.enabled_ids()
    assert cfg.document_types.enabled_ids(None) == cfg.document_types.enabled_ids()


def test_a_product_sets_aside_the_other_products_types_and_their_keywords(cfg):
    bbg = cfg.for_product("bbg")
    assert bbg.hash == cfg.hash and bbg.version == cfg.version
    assert not set(bbg.keywords.types) & lap_only(cfg)
    used = {p for t in bbg.keywords.types.values() for p in t.parts}
    assert set(bbg.keywords.parts) == used and "pan_person" not in used and "pan_letter" in used
    # A part a LAP type shares with a business banking one stays: the business banking type uses it.
    assert "transactions" in bbg.keywords.parts and "bureau_report" in bbg.keywords.parts
    # Every type stays published: a person may still assign one of another product.
    assert set(bbg.document_types.by_id()) == set(cfg.document_types.by_id())
    assert not any(bbg.document_types.by_id()[t].enabled for t in lap_only(cfg))
    # The parts and types left are those of the published configuration, in its order.
    assert list(bbg.keywords.parts) == [p for p in cfg.keywords.parts if p in used]
    assert list(bbg.keywords.types) == [t for t in cfg.keywords.types if t not in lap_only(cfg)]


def test_no_product_or_a_product_with_nothing_to_set_aside_is_the_configuration_as_published(cfg):
    assert cfg.for_product(None) is cfg and cfg.for_product("lap") is cfg


def test_the_published_configuration_is_left_as_it_was(cfg):
    before = cfg.model_dump_json()
    cfg.for_product("bbg")
    assert cfg.model_dump_json() == before


def test_an_individuals_pan_card_is_a_pan_card_for_lap_and_never_for_business_banking(cfg):
    assert P.type_pages(cfg.for_product("lap"), [page(1, *PAN_CARD)], None).types_of(1) == ["pan_card"]
    assert P.type_pages(cfg, [page(1, *PAN_CARD)], None).types_of(1) == ["pan_card"]
    assert P.type_pages(cfg.for_product("bbg"), [page(1, *PAN_CARD)], None).types_of(1) == ["company_pan"]


def test_a_business_banking_page_is_typed_as_if_no_lap_type_were_published(cfg):
    """The LAP types set aside are as if never published: the same page typing as a configuration without them."""
    without = cfg.model_copy(deep=True)
    off = lap_only(cfg)
    without.document_types.documents = [d for d in without.document_types.documents if d.document_type not in off]
    without.keywords.types = {n: t for n, t in without.keywords.types.items() if n not in off}
    used = {p for t in without.keywords.types.values() for p in t.parts}
    without.keywords.parts = {n: p for n, p in without.keywords.parts.items() if n in used}
    pages = lambda: [page(1, *SANCTION, *BUREAU), page(2, *PAN_CARD)]  # noqa: E731
    a, b = P.type_pages(cfg.for_product("bbg"), pages(), None), P.type_pages(without, pages(), None)
    assert [a.page_info(n) for n in (1, 2)] == [b.page_info(n) for n in (1, 2)]
    assert a.types_of(1) == ["sanction_letter", "commercial_bureau_report"]


def _pdf() -> bytes:
    return make_pdf([[[(72, "Permanent Account Number Card")], [(72, "INCOME TAX DEPARTMENT")], [(72, "BQRPD4821K")],
                      [(72, "Father's Name")], [(72, "VASANT GOPAL KULKARNI")], [(72, "Date of Birth")],
                      [(72, "14/02/1986")]]], size=B)


def _request(product: str | None, **spec) -> tuple[IngestRequest, dict]:
    data = _pdf()
    f = FileSpec(file_id="f0", sha256=sha256_hex(data), original_name="pan.pdf", **spec)
    return IngestRequest(case_ref="C", config_version="test", files=[f], product=product), {"f0": data}


@pytest.mark.parametrize("product, expected", [("lap", "pan_card"), (None, "pan_card"), ("bbg", "company_pan")])
def test_the_request_names_the_product_the_file_is_classified_for(cfg, product, expected):
    req, payloads = _request(product)
    r = Ingestor(cfg, Store(), None, None).process_request(req, payloads).files[0]
    assert r.status == "processed" and r.classification.type == expected


def test_the_product_does_not_change_the_run(cfg):
    a = Ingestor(cfg, Store(), None, None).process_request(*_request("bbg")).files[0]
    b = Ingestor(cfg, Store(), None, None).process_request(*_request("lap")).files[0]
    assert a.run_id == b.run_id


def test_a_person_may_assign_another_products_type(cfg):
    r = Ingestor(cfg, Store(), None, None).process_request(*_request("bbg", assigned_type="pan_card")).files[0]
    assert r.classification.type == "pan_card" and r.classification.tier == "person"
    assert r.documents and r.documents[0].fields["pan"].value == "BQRPD4821K"


def test_the_request_contracts_take_a_product_and_default_to_none():
    assert IngestRequest(case_ref="C", config_version="v", files=[]).product is None
    assert IngestRequest.model_validate({"case_ref": "C", "config_version": "v", "files": [], "product": "lap"}).product == "lap"
    fill = {"case_ref": "C", "config_version": "v", "file": {"file_id": "f", "sha256": "0", "original_name": "a.pdf"},
            "pages": [1], "fields": []}
    assert FillRequest.model_validate(fill).product is None
    assert FillRequest.model_validate({**fill, "product": "bbg"}).product == "bbg"


def test_a_type_names_at_least_one_product_when_it_names_any():
    base = {"document_type": "t", "display_name": "T", "category": "identity", "schema": {"fields": [], "tables": []}}
    with pytest.raises(ValidationError):
        DocumentTypeDef.model_validate({**base, "products": []})
    assert DocumentTypeDef.model_validate(base).offered_to("bbg")
    assert not DocumentTypeDef.model_validate({**base, "products": ["lap"]}).offered_to("bbg")
    assert not DocumentTypeDef.model_validate({**base, "products": ["lap"], "enabled": False}).offered_to("lap")


def test_the_aadhaar_keeps_only_the_last_four_digits_of_a_masked_number(cfg):
    data = make_pdf([[[(72, "Unique Identification Authority of India")], [(72, "To")], [(72, "Example Person")],
                      [(72, "Your Aadhaar No.: XXXX XXXX 6274")]],
                     [[(72, "Unique Identification Authority of India")], [(72, "Your Aadhaar No.: 5521 0386 9150")]]],
                    size=B)
    f = FileSpec(file_id="f0", sha256=sha256_hex(data), original_name="a.pdf", assigned_type="aadhaar_masked")
    for pages, last4 in (([1], "6274"), ([2], None)):
        r = Ingestor(cfg, Store(), None, None).process_file("C", f.model_copy(update={"pages": pages}), data, "lap")
        fields = r.documents[0].fields
        assert (fields["aadhaar_last4"].value if fields["aadhaar_last4"].status == "found" else None) == last4
        assert "0386" not in str(fields["aadhaar_last4"].value) and fields["is_masked"].value is (True if last4 else None)
