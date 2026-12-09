"""A file's running header or footer, and a page's own title, in page typing (keywords.yaml settings.zones.furniture,
settings.scoring.title_outranks, types.*.contains).

- The labels a running line carries are on every page whatever the page holds: they do not type each page.
- A part whose title the page prints outranks a part found only from labels many documents print.
- Pages printing the same running line are one document: a return's balance sheet and profit and loss schedules are
  the return's, not a set of audited statements; a bare page number binds nothing."""

from ingestion.pageindex import Page, Word, build_lines
from ingestion.stages import furniture
from ingestion.stages import keywords as K
from ingestion.stages import pages as pages_stage

RUNNING = "Acknowledgement Number : 900000000000001 Date of Filing : 01-Aug-2024"


def page(no: int, header: str | None, title: str | None, *body: str) -> Page:
    """A digital page: a running header at the very top, a large bold title below it, 10 pt body lines lower down."""
    words = []

    def line(text: str, y: float, size: float = 10.0, bold: bool = False) -> None:
        x = 40.0
        for tok in text.split():
            words.append(Word(tok, x, y, x + 0.6 * size * len(tok), y + size, size=size, bold=bold))
            x += 0.6 * size * len(tok) + 4

    if header:
        line(header, 20)
    if title:
        line(title, 60, 14, True)
    for k, text in enumerate(body):
        line(text, 200 + 16 * k)
    return Page(no, "text_layer", 600, 800, words, build_lines(no, words, y_tol=3, column_gap=12, boilerplate=[]))


def documents(cfg, pages):
    furniture.mark(pages, cfg.keywords.settings.zones.furniture)
    runs, _ = pages_stage.documents(pages_stage.type_pages(cfg, pages, None), pages)
    return [f"{t}[{r[0].no}-{r[-1].no}]" for t, r in runs]


def schedules(header: str) -> list[Page]:
    return [
        page(1, header, "INDIAN INCOME TAX RETURN", "Assessment Year 2024-25", "Name of the company and its address",
             "Part A General information"),
        page(2, header, "BALANCE SHEET AS ON 31ST DAY OF MARCH, 2024", "Equity and Liabilities", "Share capital",
             "Reserves and surplus", "Long-term borrowings", "Current liabilities"),
        page(3, header, "PROFIT AND LOSS ACCOUNT FOR THE FINANCIAL YEAR 2023-24", "Revenue from operations",
             "Other income", "Gross profit", "Finance costs"),
        page(4, header, None, "Rent, rates and taxes", "Repairs to building", "Insurance"),
        page(5, header, "COMPUTATION OF TOTAL INCOME", "Income from house property", "Income from other sources",
             "Gross total income", "Profits and gains of business or profession"),
        page(6, header, None, "Tax deducted at source", "Advance tax", "Self assessment tax", "Refund due"),
    ]


def test_the_labels_of_a_running_line_do_not_type_each_page(cfg):
    pages = [page(n, RUNNING, None, "Rent, rates and taxes", "Repairs to building") for n in range(1, 5)]
    furniture.mark(pages, cfg.keywords.settings.zones.furniture)
    assert furniture.lines(pages[2])                                   # the line is the file's running header
    assert K.part_scores(cfg.keywords, pages[2])["itr_acknowledgement_page"].score == 0.0

    reading = cfg.model_copy(deep=True)
    reading.keywords.settings.zones.furniture.content = True
    again = [page(n, RUNNING, None, "Rent, rates and taxes", "Repairs to building") for n in range(1, 5)]
    furniture.mark(again, reading.keywords.settings.zones.furniture)
    assert K.part_scores(reading.keywords, again[2])["itr_acknowledgement_page"].score > 0.0


def test_a_printed_title_outranks_labels_other_documents_print(cfg):
    p = page(1, None, "INDIAN INCOME TAX RETURN", "Acknowledgement Number 900000000000002", "Assessment Year 2024-25",
             "Date of filing 01/08/2024", "PAN ABCDE1234F")
    scores = K.part_scores(cfg.keywords, p)
    assert scores["itr_form"].titled and not scores["itr_acknowledgement_page"].titled
    assert scores["itr_acknowledgement_page"].score <= scores["itr_form"].score
    assert K.score_types(cfg, [p])[0]["type"] == "income_tax_return"      # the form, not an acknowledgement

    plain = cfg.model_copy(deep=True)
    plain.keywords.settings.scoring.title_outranks = False
    again = page(1, None, "INDIAN INCOME TAX RETURN", "Acknowledgement Number 900000000000002", "Assessment Year 2024-25",
                 "Date of filing 01/08/2024", "PAN ABCDE1234F")
    assert K.score_types(plain, [again])[0]["type"] == "itr_acknowledgement"


def test_a_returns_schedules_are_the_return_where_they_print_its_running_line(cfg):
    assert documents(cfg, schedules(RUNNING)) == ["income_tax_return[1-6]"]


def test_a_page_number_binds_nothing(cfg):
    out = documents(cfg, [p for p in schedules("Page 1 of 6")])
    assert any(d.startswith("audited_financial_statements") for d in out)


def test_binding_is_switched_off_by_configuration(cfg):
    off = cfg.model_copy(deep=True)
    off.keywords.settings.zones.furniture.binds = False
    assert any(d.startswith("audited_financial_statements") for d in documents(off, schedules(RUNNING)))
