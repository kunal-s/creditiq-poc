"""HTTP surface. One call does the work (POST /v1/ingest); the rest are read-only views of what a
run stored, so the evidence viewer and a reviewer can see exactly what was read."""

from __future__ import annotations

import hmac
import json
import queue
import threading
from functools import lru_cache

from datetime import date

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as FormFile

from . import CONTRACT_VERSION, ENGINE_VERSION
from .config.loader import ConfigError, ConfigStore, load_dir
from .config.models import IngestionConfig
from .contracts import FillRequest, IngestRequest
from .lanes import Lanes, ReaderStopped
from .llm.calllog import call_context
from .llm.openai import MODEL_PROVIDERS, OpenAIProvider
from .llm.recorder import ModelClient
from .pipeline import Ingestor
from .readers.ocr import get_engine
from .settings import Settings
from .stages.quality import run_gate
from .llm.provider import ModelError
from .stages import transactions as txn_stage
from .stages.read import document_grade, read_document
from . import usage
from .store import Store
from .util import sha256_hex

LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}


def model_client(cfg: IngestionConfig, mode: str, store) -> ModelClient | None:
    """The model behind a configuration version: OpenAI or an Azure OpenAI deployment (both through the
    OpenAI-compatible sender), or none when the version names no model provider ("stub")."""
    import os

    if cfg.llm.provider not in MODEL_PROVIDERS:
        return None
    return ModelClient(OpenAIProvider(cfg.llm, os.environ.get(cfg.llm.api_key_env)), mode, store)


def create_app(settings: Settings | None = None, store: Store | None = None) -> FastAPI:
    st = settings or Settings.from_env()
    db = store or Store(st.db_path)
    app = FastAPI(title="CreditIQ ingestion", version=ENGINE_VERSION)
    ocr_cache: dict = {}
    ocr_lock = threading.Lock()

    def auth(request: Request) -> None:
        if st.api_key:
            given = request.headers.get("x-api-key") or request.headers.get("authorization", "").removeprefix("Bearer ").strip()
            if not given or not hmac.compare_digest(given.encode(), st.api_key.encode()):
                raise HTTPException(401, "unauthorised")
        elif (request.client.host if request.client else "") not in LOOPBACK:
            raise HTTPException(401, "no API key is configured, so only local callers are served")

    def config_for(version: str) -> IngestionConfig:
        try:
            if st.config_dir and version == "dev":
                return _dev(str(st.config_dir))
            return ConfigStore(st.data_root).load(version)
        except ConfigError as e:
            raise HTTPException(409, str(e)) from e

    @lru_cache(maxsize=2)
    def _dev(path: str) -> IngestionConfig:
        return load_dir(path, version="dev")

    def ocr_engine(cfg: IngestionConfig):
        with ocr_lock:   # requests run side by side: the OCR engines are loaded once
            if "ocr" not in ocr_cache:
                ocr_cache["ocr"] = get_engine(cfg.routing.ocr, workers=st.ocr_workers)
        return ocr_cache["ocr"]

    def ingestor(cfg: IngestionConfig) -> Ingestor:
        return Ingestor(cfg, db, model_client(cfg, st.model_mode, db), ocr_engine(cfg))

    # Files read in reader processes, a lane for digital files and one for files to OCR (lanes.py), when the service
    # is set to and its store is its own file; otherwise (tests, an in-memory store) on the service's threads.
    lanes = Lanes(st, ocr_engine) if (st.digital_workers and st.ocr_file_workers and db.path == str(st.db_path)) else None
    app.state.lanes = lanes

    @app.get("/v1/health")
    def health():
        return {"ok": True, "service": "ingestion", "engine_version": ENGINE_VERSION, "contract_version": CONTRACT_VERSION,
                "model_mode": st.model_mode, "ocr": ocr_cache["ocr"].name if ocr_cache.get("ocr") else "not loaded",
                "readers": lanes.sizes if lanes else "threads",
                "versions": ConfigStore(st.data_root).versions() + (["dev"] if st.config_dir else [])}

    @app.post("/v1/ingest", dependencies=[Depends(auth)])
    async def ingest(request: Request):
        form = await request.form()
        try:
            req = IngestRequest.model_validate_json(str(form.get("request")))
        except Exception as e:
            raise HTTPException(400, f"bad request: {e}") from e
        payloads = {k: await v.read() for k, v in form.items() if isinstance(v, FormFile)}
        cfg = config_for(req.config_version)
        if lanes is not None:
            # In a reader process of the file's lane (lanes.py); the wait for it is on a worker thread.
            try:
                result = await run_in_threadpool(lambda: lanes.read(req, payloads, cfg))
            except ReaderStopped as e:
                raise HTTPException(503, str(e)) from e
            return JSONResponse(result)
        # Read on a worker thread, so that several requests (the engine sends a few files at once) are read side by
        # side; OCR among them is limited to the configured number of engines.
        result = await run_in_threadpool(lambda: ingestor(cfg).process_request(req, payloads).model_dump(mode="json"))
        return JSONResponse(result)

    @app.post("/v1/fill", dependencies=[Depends(auth)])
    async def fill(request: Request):
        """Epic 6: read a case's pending fields from named pages of one file (multipart: `request`, then the file)."""
        form = await request.form()
        try:
            req = FillRequest.model_validate_json(str(form.get("request")))
        except Exception as e:
            raise HTTPException(400, f"bad request: {e}") from e
        part = form.get(req.file.file_id)
        data = await part.read() if isinstance(part, FormFile) else None
        cfg = config_for(req.config_version)
        result = await run_in_threadpool(lambda: ingestor(cfg).fill(req, data).model_dump(mode="json"))
        return JSONResponse(result)

    @app.post("/v1/ingest/stream", dependencies=[Depends(auth)])
    async def ingest_stream(request: Request):
        """Server-Sent Events: one `stage` event per completed stage, then `result`."""
        form = await request.form()
        req = IngestRequest.model_validate_json(str(form.get("request")))
        payloads = {k: await v.read() for k, v in form.items() if isinstance(v, FormFile)}
        cfg = config_for(req.config_version)
        q: "queue.Queue[tuple[str, dict] | None]" = queue.Queue()

        def work():
            try:
                ing = ingestor(cfg)
                ing.on_stage = lambda name: q.put(("stage", {"stage": name}))
                q.put(("result", ing.process_request(req, payloads).model_dump(mode="json")))
            except Exception as e:  # noqa: BLE001
                q.put(("error", {"message": str(e)}))
            q.put(None)

        threading.Thread(target=work, daemon=True).start()

        def gen():
            while (item := q.get()) is not None:
                yield f"event: {item[0]}\ndata: {json.dumps(item[1])}\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.post("/v1/classify-transactions", dependencies=[Depends(auth)])
    def classify_transactions(body: txn_stage.ClassifyRequest):
        """File bank-statement transactions under the categories sent with the request. Answers come from
        recordings in replay mode (the default); a transaction with no recording is an error, never a guess."""
        cfg = config_for(body.config_version)
        model = model_client(cfg, st.model_mode, db)
        if model is None:
            raise HTTPException(409, "no model is configured")
        try:
            # The request names no case (by design: no case, borrower or account leaves the engine), so
            # these calls are logged without one.
            with call_context(case_ref=None, run_id=None):
                return txn_stage.classify(cfg, model, body).model_dump(mode="json")
        except ModelError as e:
            raise HTTPException(502, detail={"code": e.code, "message": str(e)}) from e

    @app.get("/v1/model-log/summary", dependencies=[Depends(auth)])
    def model_log_summary(start: date = Query(alias="from"), end: date = Query(alias="to"), tz: str = "UTC"):
        """The model call log by day, task and model (the Administration's Model usage section)."""
        return {"service": "ingestion", "rows": usage.summary(db.model_log_between(*usage.window(start, end)), start, end, tz)}

    @app.get("/v1/model-log/calls", dependencies=[Depends(auth)])
    def model_log_calls(start: date = Query(alias="from"), end: date = Query(alias="to"), tz: str = "UTC",
                        status: str | None = None, kind: str | None = None, task: str | None = None,
                        case_ref: str | None = None, limit: int = 50, offset: int = 0):
        """The model calls in the range that match, newest first."""
        return usage.calls(db.model_log_between(*usage.window(start, end)), start, end, tz, status=status, kind=kind,
                           task=task, case_ref=case_ref, limit=limit, offset=offset)

    @app.post("/v1/parse", dependencies=[Depends(auth)])
    async def parse(file: UploadFile = File(...), config_version: str = Form("dev")):
        """Stages 1 and 2 only: what the extractor will read. No model is called."""
        cfg = config_for(config_version)
        data = await file.read()
        gate = run_gate(data, file.filename or "", file.content_type or "", cfg.quality, cfg.routing)
        if gate.status == "rejected":
            return {"sha256": sha256_hex(data), "gate": gate.to_json(), "pages": []}
        ing = ingestor(cfg)
        pages = read_document(data, gate.kind, cfg.quality, cfg.routing, ing.ocr, db)
        return {"sha256": sha256_hex(data), "gate": gate.to_json(), "grade": document_grade(pages),
                "pages": [{**p.summary(), "text": p.text()} for p in pages]}

    @app.get("/v1/types", dependencies=[Depends(auth)])
    def types(config_version: str = "dev"):
        cfg = config_for(config_version)
        return {"config": {"version": cfg.version, "hash": cfg.hash}, "types": [d.model_dump(by_alias=True, mode="json") for d in cfg.document_types.documents]}

    @app.get("/v1/runs", dependencies=[Depends(auth)])
    def runs(case_ref: str):
        return db.list_runs(case_ref)

    @app.get("/v1/runs/{run_id}", dependencies=[Depends(auth)])
    def run(run_id: str):
        r = db.get_run(run_id)
        if not r:
            raise HTTPException(404, "no such run")
        return r

    @app.get("/v1/runs/{run_id}/stages", dependencies=[Depends(auth)])
    def stages(run_id: str):
        return db.get_stages(run_id)

    @app.get("/v1/page-text", dependencies=[Depends(auth)])
    def page_text(case_ref: str, sha256: str, first: int = Query(1, ge=1), last: int = Query(1, ge=1)):
        """The text of pages `first` to `last` of one file of a case, as read: for the engine's read of one
        document's content (the case assistant). At most 200 pages in one call."""
        if last < first or last - first >= 200:
            raise HTTPException(422, "ask for 1 to 200 pages, first to last")
        return {"pages": db.page_texts(case_ref, sha256, first, last)}

    @app.get("/v1/runs/{run_id}/pages/{page_no}", dependencies=[Depends(auth)])
    def page(run_id: str, page_no: int):
        p = db.get_page(run_id, page_no)
        if not p:
            raise HTTPException(404, "no such page")
        return p

    return app
