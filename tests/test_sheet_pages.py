"""F-05.6, F-16: a workbook's sheets, and a CSV, are shown as pages in the evidence
viewer, drawn on the document-processing service's sheet layout, so a value read
from a cell is shown on that cell."""

import io

import pytest
from PIL import Image

from engine import filetypes, pages
from engine.pipeline import _norm_bbox, _source_box


def _workbook() -> bytes:
    import xlsxwriter

    out = io.BytesIO()
    wb = xlsxwriter.Workbook(out, {"in_memory": True})
    wb.add_worksheet("Company").write_row(0, 0, ["Name", "Test Traders Private Limited"])
    directors = wb.add_worksheet("Directors")
    directors.write_row(1, 1, ["DIRECTOR 01", "DIRECTOR 02"])
    directors.write_row(4, 0, ["PAN", "AAAPA1234A", "BBBPB5678B"])
    wb.close()
    return out.getvalue()


def _size(png: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(png)) as img:
        return img.size


def test_each_sheet_of_a_workbook_is_a_page_to_its_last_column_and_row_with_text():
    data = _workbook()
    col, row = round(pages.SHEET_COL_W * pages.SHEET_PX), round(pages.SHEET_ROW_H * pages.SHEET_PX)
    second = pages._render_sheet(pages._sheet_rows(data, filetypes.XLSX, 2))
    assert _size(second) == (3 * col + 1, 5 * row + 1)  # columns A-C, rows 1-5
    first = pages._render_sheet(pages._sheet_rows(data, filetypes.XLSX, 1))
    assert _size(first) == (2 * col + 1, 1 * row + 1)
    with pytest.raises(pages.PageError):
        pages._sheet_rows(data, filetypes.XLSX, 3)


def test_a_csv_is_one_sheet():
    data = b"Name,Test Traders\nPAN,AAAPA1234A\n"
    col, row = round(pages.SHEET_COL_W * pages.SHEET_PX), round(pages.SHEET_ROW_H * pages.SHEET_PX)
    assert _size(pages._render_sheet(pages._sheet_rows(data, filetypes.CSV, 1))) == (2 * col + 1, 2 * row + 1)
    with pytest.raises(pages.PageError):
        pages._sheet_rows(data, filetypes.CSV, 2)


def test_a_value_read_from_a_cell_is_boxed_on_that_cell():
    # The Directors sheet above: three columns, five rows; the PAN of the first director is B5.
    dims = (3 * pages.SHEET_COL_W, 5 * pages.SHEET_ROW_H)
    assert _norm_bbox(_source_box(None, "B5"), dims) == [0.3333, 0.8, 0.6667, 1.0]
    assert _norm_bbox(_source_box(None, "A5:C5"), dims) == [0.0, 0.8, 1.0, 1.0]
    # A box read from the page wins; a value with neither has none.
    assert _source_box([1.0, 2.0, 3.0, 4.0], "B5") == [1.0, 2.0, 3.0, 4.0]
    assert _source_box(None, None) is None and _source_box(None, "not a cell") is None
