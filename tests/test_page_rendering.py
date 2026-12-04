"""Pages render on the API's threads at once, as the evidence viewer's column asks for them."""

from concurrent.futures import ThreadPoolExecutor

from engine import filetypes, pages
from tests.conftest import fixture_file


def test_many_pages_render_at_once_without_bringing_the_process_down():
    # PDFium is not thread-safe: without filetypes.PDFIUM this aborts the test process.
    pdf = fixture_file("itr_clear.pdf")
    with ThreadPoolExecutor(16) as pool:
        rendered = list(pool.map(lambda _: pages._render_pdf(pdf, 1), range(64)))
        counted = list(pool.map(lambda _: filetypes.pdf_page_count(pdf), range(64)))
    assert all(png.startswith(b"\x89PNG") for png in rendered)
    assert len(set(counted)) == 1
