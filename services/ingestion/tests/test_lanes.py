"""Reading in reader processes, a lane for digital files and one for files to OCR (ingestion/lanes.py)."""

from __future__ import annotations

import io
import os
import re
import shutil
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client

import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from ingestion import lanes as L
from ingestion.api import create_app
from ingestion.config import loader
from ingestion.contracts import IngestRequest
from ingestion.pageindex import Word
from ingestion.pipeline import Ingestor
from ingestion.readers.ocr import OcrResult
from ingestion.settings import Settings
from ingestion.store import Store

from .conftest import CONFIG, spec

TEXT = "Statement of account of Example Tools Private Limited for the period ending 31 March 2026"


def _text_pdf(text: str = TEXT) -> bytes:
    """A one-page PDF whose page carries its text (Helvetica, one line)."""
    stream = f"BT /F1 11 Tf 40 780 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for n, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % n + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    return out.getvalue()


def _picture(fmt: str) -> bytes:
    """A page that is only a picture of text, as a scan is."""
    img = Image.new("RGB", (1240, 1754), "white")
    ImageDraw.Draw(img).text((100, 100), TEXT, fill="black")
    buf = io.BytesIO()
    img.save(buf, fmt, resolution=150)
    return buf.getvalue()


def _blank_pdf() -> bytes:
    doc = pdfium.PdfDocument.new()
    doc.new_page(595, 842)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_a_file_with_every_page_s_text_goes_to_the_digital_lane():
    assert L.needs_ocr(_text_pdf(), 40) is False
    assert L.needs_ocr(_blank_pdf(), 40) is False          # a blank page is read as blank, not by OCR
    assert L.needs_ocr(b"a,b\n1,2\n", 40) is False           # a sheet is never OCR'd
    assert L.needs_ocr(b"not a document", 40) is False        # refused by the quality gate, in either lane


def test_a_picture_or_a_page_without_enough_text_goes_to_the_ocr_lane():
    assert L.needs_ocr(_picture("PNG"), 40) is True
    assert L.needs_ocr(_picture("PDF"), 40) is True
    assert L.needs_ocr(_text_pdf("Page 2"), 40) is True       # a few characters: the page is read by OCR


class _Engine:
    name = "fake"

    def __init__(self):
        self.seen: list[tuple] = []

    def recognise(self, img, dpi):
        self.seen.append((img.size, dpi))
        return OcrResult([Word("Statement", 10.0, 20.0, 60.0, 30.0, 0.98), Word("31.03.2026", 70.0, 20.0, 120.0, 30.0, 0.91)], 94.5)


def test_the_relay_gives_a_reader_the_service_engine_s_words():
    engine = _Engine()
    relay = L.OcrRelay(engine)
    try:
        remote = L.RemoteOcr(relay.address, relay.authkey, relay.name)
        res = remote.recognise(Image.new("L", (300, 200), "white"), 300)
        again = remote.recognise(Image.new("L", (300, 200), "white"), 300)   # one connection serves every page
        assert remote.name == "fake"
        assert [(w.text, w.x0, w.y0, w.x1, w.y1, w.conf) for w in res.words] == \
               [("Statement", 10.0, 20.0, 60.0, 30.0, 0.98), ("31.03.2026", 70.0, 20.0, 120.0, 30.0, 0.91)]
        assert res.mean_conf == 94.5 and again.mean_conf == 94.5
        assert engine.seen == [((300, 200), 300), ((300, 200), 300)]
        with pytest.raises(AuthenticationError):   # no one without the relay's key may use the engines
            Client(relay.address, authkey=os.urandom(32))
    finally:
        relay.close()


@pytest.fixture()
def stub_config(tmp_path, monkeypatch):
    """The shipped configuration with no model, read the same way in this process and in a reader process."""
    monkeypatch.setattr(loader, "_build", loader._build.unpinned)
    d = tmp_path / "cfg"
    shutil.copytree(CONFIG, d)
    llm = d / "llm.yaml"
    llm.write_text(re.sub(r"(?m)^provider: \w+", "provider: stub", llm.read_text()))
    return d


def _settings(tmp_path, cfg_dir) -> Settings:
    return Settings(tmp_path, cfg_dir, "127.0.0.1", 0, "", "replay", digital_workers=1, ocr_file_workers=1)


def test_a_reader_process_reads_a_file_as_the_service_s_own_thread_does(tmp_path, stub_config):
    st = _settings(tmp_path, stub_config)
    cfg = loader.load_dir(str(stub_config), version="dev")
    data = _text_pdf()
    req = IngestRequest(case_ref="CASE-1", config_version="dev", files=[spec("statement.pdf", data)])

    lanes = L.Lanes(st, lambda _cfg: None)
    try:
        assert L.lane_of(req, {"f1": data}, cfg) == L.DIGITAL
        in_process = lanes.read(req, {"f1": data}, cfg)
    finally:
        lanes.close()
    on_thread = Ingestor(cfg, Store(), None, None).process_request(req, {"f1": data}).model_dump(mode="json")
    assert in_process == on_thread
    assert in_process["files"][0]["status"] == "processed"


def test_a_reader_that_dies_is_replaced_and_the_file_is_answered_with_an_error(tmp_path, stub_config):
    st = _settings(tmp_path, stub_config)
    cfg = loader.load_dir(str(stub_config), version="dev")
    lanes = L.Lanes(st, lambda _cfg: None)
    try:
        with pytest.raises(L.ReaderStopped):
            lanes.submit(L.DIGITAL, cfg, os._exit, 3)
        assert lanes.submit(L.DIGITAL, cfg, abs, -4) == 4     # the lane was started afresh
    finally:
        lanes.close()


def test_the_service_reads_in_lanes_only_with_its_own_store(tmp_path, stub_config):
    st = _settings(tmp_path, stub_config)
    with_lanes = TestClient(create_app(st, Store(st.db_path)))
    assert with_lanes.get("/v1/health").json()["readers"] == {"digital": 1, "ocr": 1}
    on_threads = TestClient(create_app(st, Store()))
    assert on_threads.get("/v1/health").json()["readers"] == "threads"
    with_lanes.app.state.lanes.close()


def test_the_lane_sizes_come_from_the_environment(monkeypatch):
    monkeypatch.delenv("INGEST_DIGITAL_WORKERS", raising=False)
    monkeypatch.delenv("INGEST_OCR_FILE_WORKERS", raising=False)
    st = Settings.from_env()
    assert (st.digital_workers, st.ocr_file_workers, st.ocr_workers) == (4, 2, 2)
    monkeypatch.setenv("INGEST_DIGITAL_WORKERS", "6")
    monkeypatch.setenv("INGEST_OCR_FILE_WORKERS", "1")
    st = Settings.from_env()
    assert (st.digital_workers, st.ocr_file_workers) == (6, 1)
