"""pdfium is not thread-safe: two threads inside it at once can crash the whole engine (a segmentation fault in
libpdfium). The engine serves page images from a thread pool, and the side-by-side view asks for several pages at
once, so every pypdfium2 call in the engine holds one lock (engine/pdfium_guard.py).

The renders run in a child process, so a crash shows as a failed test instead of ending the test run."""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "files"
PDFS = sorted(FIXTURES.glob("*.pdf"))[:4]

CHILD = textwrap.dedent("""
    import sys
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path

    from engine import filetypes, pages

    blobs = [Path(p).read_bytes() for p in sys.argv[1:]]

    def work(i):
        data = blobs[i % len(blobs)]
        count = filetypes.pdf_page_count(data)
        filetypes.sniff(data)
        return len(pages._render_pdf(data, 1 + i % count))

    with ThreadPoolExecutor(max_workers=8) as pool:
        sizes = list(pool.map(work, range(160)))
    assert all(sizes), "a page rendered empty"
    print("rendered", len(sizes))
""")


def test_many_pages_rendered_at_once_do_not_crash_the_engine():
    # Arrange: real PDFs, eight threads, as the side-by-side view and several readers would ask at once
    assert PDFS, "the test needs the fixture PDFs"
    # Act
    run = subprocess.run([sys.executable, "-c", CHILD, *map(str, PDFS)], capture_output=True, text=True,
                         timeout=600, cwd=Path(__file__).resolve().parents[1])
    # Assert: the child finished normally (a pdfium crash ends it with a signal, a negative return code)
    assert run.returncode == 0, f"return code {run.returncode}: {run.stderr[-2000:]}"
    assert "rendered 160" in run.stdout
