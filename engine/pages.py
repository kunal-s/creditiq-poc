"""Page images of a document's source file (F-05.6, F-16).

PDF pages are rendered with pypdfium2 (Apache-2.0 / BSD-3-Clause) to PNG
with Pillow (MIT-CMU); the rendered page keeps the page's own aspect, so
normalised evidence boxes ([0, 1] from the top-left) map straight onto it.
PNG and JPEG pass through unchanged; TIFF frames are converted to PNG;
the pasted message is drawn as text. A workbook's sheets (and a CSV, one
sheet) are drawn as grids on the document-processing service's sheet layout
(services/ingestion/ingestion/readers/sheet.py: a column is SHEET_COL_W
units wide, a row SHEET_ROW_H tall, and the page ends at the last column and
row holding text), so the evidence box of a cell lands on that cell. Rendered images are cached under
`cases/<id>/pages/`.
"""

from __future__ import annotations

import io
import os
import sqlite3
from pathlib import Path

from . import filetypes
from .pdfium_guard import PDFIUM
from .store import case_files_dir, cases_dir

RENDER_DPI = 150


class PageError(LookupError):
    pass


def _cache_dir(root: Path, case_id: str) -> Path:
    path = cases_dir(root) / case_id / "pages"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700)
    return path


def _write_cache(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def page_image(conn: sqlite3.Connection, root: Path, case_id: str, document_id: str, page: int) -> tuple[bytes, str]:
    """(image bytes, media type) of absolute page `page` of the document's file."""
    doc = conn.execute("SELECT * FROM documents WHERE id = ? AND case_id = ?", (document_id, case_id)).fetchone()
    if doc is None:
        raise PageError(f"no document {document_id!r} in case {case_id!r}")
    return file_page_image(conn, root, case_id, doc["file_id"], page)


def file_page_image(conn: sqlite3.Connection, root: Path, case_id: str, file_id: str, page: int) -> tuple[bytes, str]:
    """(image bytes, media type) of page `page` of a received file, whatever
    documents it was split into: what the file's integrity checks point at."""
    file_row = conn.execute("SELECT * FROM files WHERE id = ? AND case_id = ?", (file_id, case_id)).fetchone()
    if file_row is None or not file_row["stored_name"]:
        raise PageError("the source file is not held")
    source = case_files_dir(case_id, root) / file_row["stored_name"]
    content_type = file_row["content_type"]
    if content_type in (filetypes.PNG, filetypes.JPEG):
        if page != 1:
            raise PageError(f"an image has one page, not {page}")
        return source.read_bytes(), content_type

    cached = _cache_dir(root, case_id) / f"{file_row['sha256']}-p{page}.png"
    if cached.is_file():
        return cached.read_bytes(), filetypes.PNG
    if content_type == filetypes.PDF:
        data = _render_pdf(source.read_bytes(), page)
    elif content_type == filetypes.TIFF:
        data = _render_tiff(source.read_bytes(), page)
    elif content_type in (filetypes.XLSX, filetypes.CSV):
        data = _render_sheet(_sheet_rows(source.read_bytes(), content_type, page))
    elif content_type == "text/plain":
        if page != 1:
            raise PageError(f"the message has one page, not {page}")
        data = _render_text(source.read_text(encoding="utf-8", errors="replace"))
    else:
        raise PageError(f"no page images for {content_type}")
    _write_cache(cached, data)
    return data, filetypes.PNG


def _render_pdf(data: bytes, page: int) -> bytes:
    """One page as PNG. Everything that touches pdfium, the closing of the page and its bitmap included, runs under
    the engine's one pdfium lock (engine/pdfium_guard.py)."""
    import pypdfium2 as pdfium

    with PDFIUM:
        pdf = pdfium.PdfDocument(data)
        try:
            if not 1 <= page <= len(pdf):
                raise PageError(f"page {page} is outside 1-{len(pdf)}")
            leaf = pdf[page - 1]
            bitmap = leaf.render(scale=RENDER_DPI / 72)
            try:
                image = bitmap.to_pil()
                out = io.BytesIO()
                image.save(out, format="PNG")
                return out.getvalue()
            finally:
                bitmap.close()
                leaf.close()
        finally:
            pdf.close()


def _render_tiff(data: bytes, page: int) -> bytes:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as img:
        frames = getattr(img, "n_frames", 1)
        if not 1 <= page <= frames:
            raise PageError(f"page {page} is outside 1-{frames}")
        img.seek(page - 1)
        out = io.BytesIO()
        img.convert("RGB").save(out, format="PNG")
        return out.getvalue()


def _render_text(text: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.load_default()
    lines: list[str] = []
    for raw in text.splitlines() or [""]:
        while len(raw) > 110:
            lines.append(raw[:110])
            raw = raw[110:]
        lines.append(raw)
    width, line_height = 1240, 16
    img = Image.new("RGB", (width, max(1754, 40 + line_height * len(lines))), "white")
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        draw.text((40, 30 + i * line_height), line, fill="black", font=font)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


# The document-processing service's sheet layout, in its units (readers/sheet.py).
SHEET_COL_W, SHEET_ROW_H = 100.0, 20.0
SHEET_PX = 2.0  # pixels per unit when drawn


def sheet_range_box(cell_range: str | None) -> list[float] | None:
    """The box of a cell or cell range ("D3", "A9:F9") in the sheet layout's units,
    the whole cells, as the page index measures a sheet; None if it is not a range."""
    from openpyxl.utils.cell import range_boundaries

    if not cell_range:
        return None
    try:
        c0, r0, c1, r1 = range_boundaries(cell_range.replace("$", ""))
    except (ValueError, TypeError):
        return None
    if None in (c0, r0, c1, r1):
        return None
    return [(c0 - 1) * SHEET_COL_W, (r0 - 1) * SHEET_ROW_H, c1 * SHEET_COL_W, r1 * SHEET_ROW_H]


def _cell_text(v) -> str:
    """A cell's text as the reader takes it (readers/sheet.py `_fmt`)."""
    import datetime as dt

    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (dt.datetime, dt.date)):
        return (v.date() if isinstance(v, dt.datetime) else v).isoformat()
    return str(v).strip()


def _sheet_rows(data: bytes, content_type: str, page: int) -> list[list[str]]:
    """The cells' text of sheet `page` (1-based, in workbook order), as the reader reads them."""
    if content_type == filetypes.CSV:
        import csv

        if page != 1:
            raise PageError(f"a CSV file has one sheet, not {page}")
        text = None
        for enc in ("utf-8-sig", "cp1252"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise PageError("the CSV file is not readable text")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        return [[_cell_text(v) for v in r] for r in csv.reader(io.StringIO(text), dialect)]

    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # a workbook openpyxl cannot open has no page to show
        raise PageError(f"the workbook cannot be opened: {e}") from e
    try:
        sheets = wb.worksheets
        if not 1 <= page <= len(sheets):
            raise PageError(f"sheet {page} is outside 1-{len(sheets)}")
        return [[_cell_text(v) for v in r] for r in sheets[page - 1].iter_rows(values_only=True)]
    finally:
        wb.close()


def _render_sheet(rows: list[list[str]]) -> bytes:
    """The sheet as a grid, to the last column and row holding text (the page's extent in the reader)."""
    from PIL import Image, ImageDraw, ImageFont

    filled = [(r, c) for r, row in enumerate(rows) for c, t in enumerate(row) if t.split()]
    n_rows = max((r for r, _ in filled), default=0) + 1
    n_cols = max((c for _, c in filled), default=0) + 1
    col_w, row_h = round(SHEET_COL_W * SHEET_PX), round(SHEET_ROW_H * SHEET_PX)
    img = Image.new("L", (n_cols * col_w + 1, n_rows * row_h + 1), 255)
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=max(9, round(row_h * 0.42)))
    for c in range(n_cols + 1):
        draw.line([(c * col_w, 0), (c * col_w, n_rows * row_h)], fill=215)
    for r in range(n_rows + 1):
        draw.line([(0, r * row_h), (n_cols * col_w, r * row_h)], fill=215)
    room = col_w - 6
    for r, c in filled:
        text = " ".join(rows[r][c].split())
        if font.getlength(text) > room:
            while text and font.getlength(text + "…") > room:
                text = text[:-1]
            text += "…"
        # The reader places a cell's text in the top half of its row.
        draw.text((c * col_w + 3, r * row_h + 2), text, fill=0, font=font)
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()
