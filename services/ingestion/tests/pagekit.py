"""Synthetic pages of positioned words, laid out as a PDF's text layer prints them, for tests of table reading.

A row is `(y, label, *cells)`. The label sits at `label_x` (or give `(x, text)` to place it elsewhere). Each cell is
right-aligned on the matching edge in `cols`; `None` leaves that column empty. Words are a fixed width per character,
so a gap between them stays well under the configured column gap and a gap between columns stays well over it."""

from __future__ import annotations

from ingestion.pageindex import Page, Word, build_lines

LABEL_X = 69.0
LABEL_CW, CELL_CW, SPACE = 5.0, 4.0, 3.0


def words(text: str, x0: float, y: float, cw: float = LABEL_CW) -> list[Word]:
    out, x = [], x0
    for t in text.split():
        out.append(Word(t, x, y, x + cw * len(t), y + 8))
        x += cw * len(t) + SPACE
    return out


def right(text: str, x1: float, y: float, cw: float = CELL_CW) -> list[Word]:
    """Words right-aligned so the last one ends at x1."""
    width = sum(cw * len(t) for t in text.split()) + SPACE * (len(text.split()) - 1)
    return words(text, x1 - width, y, cw)


def page(no: int, rows: list[tuple], *, cols: tuple[float, ...] = (497.0, 570.0), label_x: float = LABEL_X) -> Page:
    ws: list[Word] = []
    for y, label, *cells in rows:
        if label:
            x, text = label if isinstance(label, tuple) else (label_x, label)
            ws += words(text, x, y)
        for cell, x1 in zip(cells, cols):
            if cell is not None:
                ws += right(cell, x1, y)
    return Page(no, "text_layer", 595, 842, ws, build_lines(no, ws, y_tol=3, column_gap=12, boilerplate=[]))
