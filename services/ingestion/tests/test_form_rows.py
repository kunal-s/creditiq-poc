"""A return's balance sheet and profit and loss account, read as the form's rows (fields.yaml income_tax_return
table_keywords.*.form; stages/extract/formrows.py; contract zero_is_missing).

- Each row is "[index] label [item code] amount"; the item code is not the amount, and a label that wraps around its
  line of figures is joined from the lines above and below.
- The form prints each schedule twice (once per set of accounting standards); the one filled in is the reading kept.
- The trading account and the profit and loss account after it are one statement; a section of the form that does not
  name the statement ends it."""

from ingestion.pageindex import Page, Word, build_lines
from ingestion.stages import furniture
from ingestion.stages.extract import contract as table_contract
from ingestion.stages.extract import formrows

RUNNING = "Acknowledgement Number : 900000000000001 Date of Filing : 01-Aug-2024"


def page(no: int, *lines) -> Page:
    """A digital page; each line a string (one segment) or a tuple of (x, text) segments, 16 points apart."""
    words: list[Word] = []
    y = 20.0
    for spec in (RUNNING, *lines):
        bold = isinstance(spec, str) and spec.isupper()
        segs = [(40.0, spec)] if isinstance(spec, str) else spec
        size = 12.0 if bold else 10.0
        for x, text in segs:
            for tok in text.split():
                words.append(Word(tok, x, y, x + 5 * len(tok), y + size, size=size, bold=bold))
                x += 5 * len(tok) + 4
        y += 16
    return Page(no, "text_layer", 600, 800, words, build_lines(no, words, y_tol=3, column_gap=12, boilerplate=[]))


def row(index: str, label: str, code: str, amount: str):
    return ((40.0, index), (70.0, label), (420.0, code), (500.0, amount))


def balance_sheet(no: int, title: str, filled: bool) -> Page:
    v = (lambda s: s) if filled else (lambda s: "0")
    return page(no, title,
                row("A", "Share capital", "1A", v("1,00,000")),
                "Surplus i.e. Balance in profit and loss account",
                ((40.0, "viii"), (420.0, "Bviii"), (500.0, v("2,89,901"))),
                "(Debit balance to be shown as - ve figure)",
                row("D", "Total Shareholder's fund (Aiv + Bix + 1C)", "1D", v("3,89,901")),
                row("iv", "Other loans and advances", "iv", v("5,03,800")),
                row("vi", "Total Short-term borrowings (ie + ii + iii + iv + v)", "4A", v("5,03,800")),
                row("ii", "Others", "ii", v("30,000")),
                row("", "Total Equity and liabilities (1D+2+3E+4E)", "I", v("13,32,443")),
                row("ii", "Balances with Banks", "ii", v("1,91,555")),
                ((70.0, "Sl. No."), (300.0, "Nature"), (500.0, "Amount")),
                ((70.0, "Total"), (500.0, v("12,000"))),             # a small table within the schedule: no item code
                row("", "Total Assets (1F+2G)", "II", v("13,32,443")))


def statements(cfg):
    pages = [
        page(1, "INDIAN INCOME TAX RETURN", "Assessment Year 2024-25"),
        balance_sheet(2, "BALANCE SHEET AS ON 31ST DAY OF MARCH, 2024", True),
        balance_sheet(3, "BALANCE SHEET AS ON 31ST DAY OF MARCH, 2024 [INDIAN ACCOUNTING STANDARDS]", False),
        page(4, "PART A-TRADING ACCOUNT FOR THE FINANCIAL YEAR 2023-24",
             row("i", "Sale of goods", "i", "35,89,490"),
             row("D", "Total Revenue from operations (Aiv + B + Cix)", "4D", "35,89,490")),
        page(5, "PART A-P&L PROFIT AND LOSS ACCOUNT FOR THE FINANCIAL YEAR 2023-24",
             row("13", "Gross profit transferred from Trading Account (12+12b)", "13", "35,89,490"),
             row("ii", "Salaries and wages", "22i", "31,22,138"),
             row("ii", "Audit fee", "ii", "30,000"),
             row("i", "Rent", "i", "0"),
             row("53", "Net Profit before taxes (50-51iii-52)", "53", "3,87,402"),
             row("54", "Provision for current tax", "54", "97,501"),
             row("56", "Profit after tax (53 - 54 - 55)", "56", "2,89,901"),
             row("60", "Balance carried to balance sheet (58-59vi)", "60", "2,89,901")),
        page(6, "PART A-OI OTHER INFORMATION",
             row("5a", "The items falling within the scope of section 28", "5a", "7,000")),
    ]
    furniture.mark(pages, cfg.keywords.settings.zones.furniture)
    rules = cfg.fields.types["income_tax_return"]
    td = cfg.document_types.by_id()["income_tax_return"]
    out = {}
    for name in ("balance_sheet", "profit_and_loss"):
        kt = rules.table_keywords[name]
        cols = next(t for t in td.schema_.tables if t.name == name).columns
        readings = formrows.readings(cfg, kt, cols, pages, list(rules.table_keywords.values()))
        out[name] = (readings, table_contract.choose(rules.table_contracts[name], readings))
    return out


def figures(res) -> dict[str, float]:
    return {r["cells"]["particulars"]: r["cells"]["current_period"] for r in res.rows}


def test_each_row_reads_its_amount_not_its_item_code(cfg):
    readings, (chosen, verdict, _) = statements(cfg)["balance_sheet"]
    got = figures(chosen)
    assert got["Total Short-term borrowings (ie + ii + iii + iv + v)"] == 503800
    assert got["Total Assets (1F+2G)"] == 1332443
    assert "Total" not in got                                   # the small table's total is not one of the form's rows
    # The label wraps around its figures: the half above and the half below are one label.
    assert got["Surplus i.e. Balance in profit and loss account (Debit balance to be shown as - ve figure)"] == 289901


def test_the_schedule_filled_in_is_kept(cfg):
    readings, (chosen, verdict, _) = statements(cfg)["balance_sheet"]
    assert [r.page_start for r in readings] == [2, 3]           # the schedule printed twice: two readings
    assert chosen.page_start == 2 and verdict["met"]
    unfilled = cfg.fields.types["income_tax_return"].table_contracts["balance_sheet"]
    assert table_contract.evaluate(unfilled, readings[1].rows)["missing"] == ["total_assets"]


def test_the_trading_account_and_the_profit_and_loss_account_are_one_statement(cfg):
    readings, (chosen, verdict, _) = statements(cfg)["profit_and_loss"]
    assert len(readings) == 1 and (chosen.page_start, chosen.page_end) == (4, 5)
    assert verdict["met"]
    got = figures(chosen)
    assert got["Net Profit before taxes (50-51iii-52)"] == 387402
    assert "The items falling within the scope of section 28" not in got     # another section of the form
