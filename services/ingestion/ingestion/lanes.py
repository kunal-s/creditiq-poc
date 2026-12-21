"""Files read side by side in worker processes, in two lanes.

Reading a file is pure Python, and its page checks hold one pdfium lock for a whole document (readers/pdfium_guard.py),
so files read on threads of one process take turns. Here each file is read in a process of its own:

- the digital lane (`INGEST_DIGITAL_WORKERS`, 4 by default): files whose every page carries its text;
- the OCR lane (`INGEST_OCR_FILE_WORKERS`, 2 by default): files with a page to read by OCR (a scan, a photograph, a
  PDF of pictures, a mixed file).

OCR itself stays with the service's own engines (`INGEST_OCR_WORKERS` processes, readers/ocr.py), which readers in either
lane reach through a local relay, so no more pages are read by OCR at once than there are engines. The lane is chosen
by a quick look at the file's text layer; what a file reads as never depends on its lane or on the process that read it.
One run (a file for a case under one configuration) is still read once at a time."""

from __future__ import annotations

import os
import threading
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import ExitStack
from functools import lru_cache
from multiprocessing import AuthenticationError, get_context
from multiprocessing.connection import Client, Connection, Listener

from PIL import Image

from .config.loader import ConfigStore, load_dir
from .config.models import IngestionConfig
from .contracts import IngestRequest
from .pageindex import Word
from .pipeline import Ingestor, _run_lock, run_id_for
from .readers.ocr import OcrEngine, OcrResult
from .readers.pdfium_guard import PDFIUM
from .settings import Settings
from .stages.integrity_page import IMAGE_KINDS
from .stages.quality import sniff
from .store import Store

DIGITAL = "digital"
OCR = "ocr"


class ReaderStopped(RuntimeError):
    """A reader process ended while reading a file. Its lane is started afresh; the file is read on the job's next try."""


# --- Which lane --------------------------------------------------------------------------------------------------


def needs_ocr(data: bytes, min_chars: int) -> bool:
    """Whether some page of the file is read by OCR: a picture file, or a PDF page with fewer than `min_chars`
    characters of text that draws a picture or a little text (a page with neither is blank and read as such)."""
    kind = sniff(data)
    if kind in IMAGE_KINDS:
        return True
    if kind != "pdf":
        return False
    import pypdfium2 as pdfium  # noqa: PLC0415
    import pypdfium2.raw as pdfium_c  # noqa: PLC0415

    with PDFIUM:
        try:
            doc = pdfium.PdfDocument(data)
        except pdfium.PdfiumError:
            return False   # locked or damaged: the quality gate says so at once, in either lane
        try:
            for index in range(len(doc)):
                page = doc[index]
                try:
                    text = page.get_textpage()
                    try:
                        chars = text.count_chars()
                    finally:
                        text.close()
                    if chars >= min_chars:
                        continue
                    if chars > 0 or any(o.type == pdfium_c.FPDF_PAGEOBJ_IMAGE for o in page.get_objects(max_depth=4)):
                        return True
                finally:
                    page.close()
            return False
        finally:
            doc.close()


def lane_of(req: IngestRequest, payloads: dict[str, bytes], cfg: IngestionConfig) -> str:
    q = cfg.quality.min_chars_text_layer
    return OCR if any(needs_ocr(payloads[f.file_id], q) for f in req.files if payloads.get(f.file_id)) else DIGITAL


# --- OCR through the service's engines ---------------------------------------------------------------------------


class OcrRelay:
    """In the service: its OCR engines served to the reader processes over a local socket that only a holder of the
    relay's key may use. Each reader connection is served on a thread of its own; the engines limit how many pages are
    read at once."""

    def __init__(self, engine: OcrEngine):
        self.engine = engine
        self.name = engine.name
        self.authkey = os.urandom(32)
        self._listener = Listener(family="AF_UNIX", authkey=self.authkey)
        self.address = self._listener.address
        self._closed = False
        threading.Thread(target=self._accept, name="ocr-relay", daemon=True).start()

    def _accept(self) -> None:
        while not self._closed:
            try:
                conn = self._listener.accept()
            except (AuthenticationError, EOFError, ConnectionError):
                continue   # a caller without the key, or one that went away
            except OSError:
                return     # the listener was closed
            threading.Thread(target=self._serve, args=(conn,), name="ocr-relay-reader", daemon=True).start()

    def _serve(self, conn: Connection) -> None:
        with conn:
            while True:
                try:
                    mode, size, pixels, dpi = conn.recv()
                except (EOFError, OSError):
                    return
                try:
                    res = self.engine.recognise(Image.frombytes(mode, size, pixels), dpi)
                    conn.send(("ok", [(w.text, w.x0, w.y0, w.x1, w.y1, w.conf) for w in res.words], res.mean_conf))
                except Exception as e:  # noqa: BLE001  the reader's page fails as it would in the service
                    conn.send(("error", f"{type(e).__name__}: {e}"))

    def close(self) -> None:
        self._closed = True
        self._listener.close()


class RemoteOcr:
    """In a reader process: the service's OCR engines, through the relay. Gives the words the engines give."""

    def __init__(self, address: str, authkey: bytes, name: str):
        self.name = name
        self._address, self._authkey = address, authkey
        self._conn: Connection | None = None
        self._lock = threading.Lock()

    def recognise(self, img: Image.Image, dpi: int) -> OcrResult:
        img = img.convert("RGB")
        with self._lock:
            if self._conn is None:
                self._conn = Client(self._address, authkey=self._authkey)
            self._conn.send((img.mode, img.size, img.tobytes(), dpi))
            reply = self._conn.recv()
        if reply[0] != "ok":
            raise RuntimeError(f"OCR failed: {reply[1]}")
        return OcrResult([Word(*w) for w in reply[1]], reply[2])


# --- In a reader process -----------------------------------------------------------------------------------------

_READER: dict = {}


def _start_reader(settings: Settings, relay: tuple[str, bytes, str] | None) -> None:
    _READER.update(settings=settings, store=Store(settings.db_path), ocr=RemoteOcr(*relay) if relay else None)


@lru_cache(maxsize=4)
def _config(version: str) -> IngestionConfig:
    st: Settings = _READER["settings"]
    if st.config_dir and version == "dev":
        return load_dir(str(st.config_dir), version="dev")
    return ConfigStore(st.data_root).load(version)


def _read(request_json: str, payloads: dict[str, bytes]) -> dict:
    from .api import model_client  # noqa: PLC0415  (the service's choice of model, as its own requests make it)

    st: Settings = _READER["settings"]
    store: Store = _READER["store"]
    req = IngestRequest.model_validate_json(request_json)
    cfg = _config(req.config_version)
    ingestor = Ingestor(cfg, store, model_client(cfg, st.model_mode, store), _READER["ocr"])
    return ingestor.process_request(req, payloads).model_dump(mode="json")


# --- In the service ----------------------------------------------------------------------------------------------


class Lanes:
    """The two lanes of reader processes, started on their first file. `ocr_engine` gives the service's OCR engines
    for a configuration (None when OCR is off or not installed); they are loaded once and served to both lanes."""

    def __init__(self, settings: Settings, ocr_engine):
        self.settings = settings
        self.sizes = {DIGITAL: settings.digital_workers, OCR: settings.ocr_file_workers}
        self._ocr_engine = ocr_engine
        self._relay: OcrRelay | None = None
        self._relay_ready = False
        self._pools: dict[str, ProcessPoolExecutor] = {}
        self._lock = threading.Lock()

    def _relay_for(self, cfg: IngestionConfig) -> OcrRelay | None:
        with self._lock:
            if not self._relay_ready:
                engine = self._ocr_engine(cfg)
                self._relay = OcrRelay(engine) if engine is not None else None
                self._relay_ready = True
            return self._relay

    def _pool(self, lane: str, cfg: IngestionConfig) -> ProcessPoolExecutor:
        relay = self._relay_for(cfg)
        with self._lock:
            pool = self._pools.get(lane)
            if pool is None:
                pool = self._pools[lane] = ProcessPoolExecutor(
                    max_workers=self.sizes[lane], mp_context=get_context("spawn"), initializer=_start_reader,
                    initargs=(self.settings, (relay.address, relay.authkey, relay.name) if relay else None))
            return pool

    def submit(self, lane: str, cfg: IngestionConfig, fn, *args):
        """Run `fn(*args)` in the lane and wait for it. A reader that dies takes its lane down: the lane is started
        afresh for the next file and this one is answered with ReaderStopped."""
        pool = self._pool(lane, cfg)
        try:
            return pool.submit(fn, *args).result()
        except BrokenProcessPool as e:
            with self._lock:
                if self._pools.get(lane) is pool:
                    del self._pools[lane]
            pool.shutdown(wait=False, cancel_futures=True)
            raise ReaderStopped("the reader stopped while reading this file; it is read again on the job's next try") from e

    def read(self, req: IngestRequest, payloads: dict[str, bytes], cfg: IngestionConfig) -> dict:
        """The request read in its lane. Blocking: call it from a worker thread."""
        lane = lane_of(req, payloads, cfg)
        with ExitStack() as held:
            # One run is read once at a time, whichever process reads it (pipeline._run_lock, here across processes).
            for run_id in sorted({run_id_for(req.case_ref, f.sha256, cfg, f.pages) for f in req.files}):
                held.enter_context(_run_lock(run_id))
            return self.submit(lane, cfg, _read, req.model_dump_json(), payloads)

    def close(self) -> None:
        with self._lock:
            pools, self._pools = list(self._pools.values()), {}
        for pool in pools:
            pool.shutdown(wait=False, cancel_futures=True)
        if self._relay is not None:
            self._relay.close()
