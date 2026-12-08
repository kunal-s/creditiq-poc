"""pdfium is not thread-safe: two threads inside it at once crash the whole engine (a segmentation fault in
libpdfium). The engine serves page images from a thread pool, and the side-by-side view asks for several pages at
once, so every call into pypdfium2, in any engine module, holds this one lock. The document service keeps its own
(services/ingestion/ingestion/readers/pdfium_guard.py): they run in separate processes."""

from __future__ import annotations

import threading

PDFIUM = threading.RLock()
