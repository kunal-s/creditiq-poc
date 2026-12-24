"""The case assistant's API (plan 5.3). Every route but /health needs the bearer token of the user's engine session;
the token is passed to the engine and never stored or logged. Errors always have the body {error, message}."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
import time
from contextlib import asynccontextmanager
from datetime import date
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from ulid import ULID

from . import agent, case_card, check, masking, reply, usage
from .config import Config, Settings
from .engine_client import EngineClient, NotSignedIn, case_path
from .identity import IdentityUnavailable, Principal, Unauthenticated, bearer, resolve
from .model import ModelError
from .model.recorder import Recorder, deadline_in, provider_for
from .store import Store
from .tools import Runner, ToolContext, allowed, load_handlers
from .trace import Trace

log = logging.getLogger("creditiq.assistant")
if not log.handlers:
    _h = logging.StreamHandler(sys.stderr)
    _h.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False

MESSAGES = {
    "question_empty": "Type a question first.",
    "question_too_long": "The question is too long. Please shorten it.",
    "not_signed_in": "Sign in again, then ask your question.",
    "no_access": "Your role cannot read cases.",
    "case_not_found": "That case was not found.",
    "chat_not_found": "That chat was not found.",
    "message_not_found": "That question was not found.",
    "chat_other_case": "That chat belongs to another case. Start a new chat for this case.",
    "chat_busy": "The previous question in this chat is still being answered.",
    "engine_unavailable": "The case data could not be read just now. Please try again.",
    "model_unavailable": "The assistant could not reach its model just now. Please try again.",
    "model_out_of_credit": "The assistant's model account has run out of credit.",
    "model_rate_limited": "The assistant is busy just now. Please try again in a minute.",
    "bad_request": "The request could not be read.",
    "request_too_large": "The request is too large.",
    "internal_error": "Something went wrong. Please try again.",
}
MAX_BODY_BYTES = 64 * 1024     # a question is at most 2,000 characters; nothing else in the body is long


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str | None = None):
        super().__init__(code)
        self.status, self.code, self.message = status, code, message or MESSAGES.get(code, code)


def error(status: int, code: str, message: str | None = None) -> JSONResponse:
    return JSONResponse({"error": code, "message": message or MESSAGES.get(code, code)}, status_code=status)


def create_app(cfg: Config, settings: Settings, *, http: httpx.AsyncClient | None = None, store: Store | None = None,
               provider: Any = None) -> FastAPI:
    """The app. Tests pass their own HTTP client (a fake engine and model), store and provider."""
    load_handlers()
    lim, msg = cfg.runtime.limits, cfg.runtime.messages
    case_rx = re.compile(cfg.host.case_id_pattern, re.I)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.http = http or httpx.AsyncClient()
        app.state.store = store or Store(settings.data_dir)
        app.state.provider = provider if provider is not None else provider_for(cfg.llm, app.state.http)
        try:
            yield
        finally:
            if http is None:
                await app.state.http.aclose()

    app = FastAPI(title="CreditIQ case assistant", lifespan=lifespan)
    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["GET", "POST"],
                           allow_headers=["Authorization", "Content-Type"])

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, e: ApiError) -> JSONResponse:
        return error(e.status, e.code, e.message)

    @app.exception_handler(RequestValidationError)
    async def _bad_parameters(_: Request, e: RequestValidationError) -> JSONResponse:
        return error(400, "bad_request")

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, e: Exception) -> JSONResponse:
        log.error(json.dumps({"event": "request_failed", "kind": type(e).__name__}))
        return error(500, "internal_error")

    async def who(request: Request) -> Principal:
        try:
            return await resolve(request.app.state.http, settings.engine_url, cfg.host.identity_path,
                                 bearer(request.headers.get("authorization")), cfg.host.identity_timeout_s)
        except Unauthenticated as e:
            raise ApiError(401, "not_signed_in") from e
        except IdentityUnavailable as e:
            raise ApiError(502, "engine_unavailable") from e

    def normal_case_id(raw: Any) -> str:
        case_id = str(raw or "").strip()
        if not case_id:
            raise ApiError(400, "case_missing", msg.missing_case)
        return case_id.upper() if case_rx.fullmatch(case_id) else case_id

    async def visible_case(engine: EngineClient, case_id: str) -> dict:
        try:
            read = await engine.get(case_path(case_id))
        except NotSignedIn as e:
            raise ApiError(401, "not_signed_in") from e
        if read.ok and isinstance(read.body, dict) and read.body.get("id"):
            return read.body
        if read.status == 404:
            raise ApiError(404, "case_not_found")
        if read.status == 403:
            raise ApiError(403, "no_access")
        raise ApiError(502, "engine_unavailable")

    def engine_for(request: Request, p: Principal) -> EngineClient:
        return EngineClient(request.app.state.http, settings.engine_url, p.token, lim.tool_timeout_s)

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok", "model_mode": settings.model_mode, "config_version": cfg.version}

    @app.post("/chat")
    async def chat(request: Request) -> JSONResponse:
        started = time.monotonic()
        p = await who(request)
        if int(request.headers.get("content-length") or 0) > MAX_BODY_BYTES:
            raise ApiError(413, "request_too_large")
        raw = await request.body()
        if len(raw) > MAX_BODY_BYTES:
            raise ApiError(413, "request_too_large")
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "bad_request")
        if not isinstance(data, dict):
            raise ApiError(400, "bad_request")
        case_id = normal_case_id(data.get("case_id"))
        question = str(data.get("question") or "").strip()
        if not question or not any(ch.isalnum() for ch in question):
            raise ApiError(400, "question_empty")
        if len(question) > lim.max_question_chars:
            raise ApiError(400, "question_too_long")
        engine = engine_for(request, p)
        case = await visible_case(engine, case_id)
        case_id = str(case["id"])
        st: Store = request.app.state.store
        chat_id = data.get("chat_id")
        if chat_id is not None:
            chat_id = str(chat_id)
            row = st.chat(chat_id)
            if row is None or row["user_id"] != p.id:
                raise ApiError(404, "chat_not_found")
            if row["case_id"] != case_id:
                raise ApiError(409, "chat_other_case")
            if not st.lock(chat_id, lim.turn_timeout_s + 5):
                raise ApiError(409, "chat_busy")
            if not st.count_question(p.id, lim.turns_per_user_per_minute, lim.turns_per_user_per_day):
                st.unlock(chat_id)
                raise ApiError(429, "too_many_questions", msg.too_many)
        else:
            if not st.count_question(p.id, lim.turns_per_user_per_minute, lim.turns_per_user_per_day):
                raise ApiError(429, "too_many_questions", msg.too_many)
            chat_id = f"c_{ULID()}"
            st.create_chat(chat_id, case_id, p.id, case.get("product"))
            st.lock(chat_id, lim.turn_timeout_s + 5)
        try:
            return await turn(request, p, engine, case, chat_id, question, started)
        finally:
            st.unlock(chat_id)

    async def turn(request: Request, p: Principal, engine: EngineClient, case: dict, chat_id: str, question: str,
                   started: float) -> JSONResponse:
        st: Store = request.app.state.store
        message_id = f"m_{ULID()}"
        masked = masking.sweep(question)
        recorder = Recorder(cfg.llm, settings.model_mode, st, request.app.state.provider, case["id"])
        trace = Trace(message_id, cfg.version, keep_messages=cfg.runtime.trace.keep_messages,
                      max_message_chars=cfg.runtime.trace.max_message_chars,
                      limits={"max_tool_calls": lim.max_tool_calls, "max_rounds": lim.max_rounds,
                              "max_tokens_per_question": lim.max_tokens_per_question})
        state: dict[str, Any] = {"runner": None, "trace": trace}
        status, body, err, confidence, rounds = 200, None, None, None, 0
        why: str | None = None
        try:
            others = {m.group(0).upper() for m in case_rx.finditer(question)} - {case["id"].upper()}
            if others:
                final = {"answer": msg.other_case.format(case_id=case["id"]), "explanation": "", "sources": [],
                         "cannot_answer": True, "reason": "another case"}
                body = reply.build(chat_id=chat_id, message_id=message_id, case=case, product=case.get("product"),
                                   final=final, verdict=check.Verdict("high"), runner=None, rounds=0,
                                   low_warning=msg.low_warning)
                confidence = "high"
            else:
                body = await asyncio.wait_for(
                    answer(request, p, engine, case, chat_id, message_id, masked, recorder, state),
                    timeout=lim.turn_timeout_s)
                confidence, rounds = body["confidence"], body["rounds"]
        except asyncio.TimeoutError:
            status, err = 504, "timeout"
            body = {"error": "timeout", "message": msg.timeout}
        except NotSignedIn:
            status, err = 401, "not_signed_in"
            body = {"error": err, "message": MESSAGES[err]}
        except ModelError as e:
            why = e.kind                             # for the log: no_recording, not_configured, timeout, ...
            if e.code == "model_refused":            # blocked by the model's safety filter: retrying will not help
                body = refused_reply(chat_id, message_id, case, state.get("runner"))
                confidence = body["confidence"]
            else:
                status, err = 503, e.code
                body = {"error": e.code, "message": MESSAGES.get(e.code, MESSAGES["model_unavailable"])}
        except ApiError as e:
            status, err, body = e.status, e.code, {"error": e.code, "message": e.message}
        except Exception as e:  # noqa: BLE001 - a fault in a turn is saved and answered, never left half-done
            log.error(json.dumps({"event": "turn_failed", "message_id": message_id, "kind": type(e).__name__}))
            status, err, body = 500, "internal_error", {"error": "internal_error", "message": msg.failed}
        runner: Runner | None = state.get("runner")
        ms = int((time.monotonic() - started) * 1000)
        kept = trace.data()
        st.save_turn(chat_id=chat_id, message_id=message_id, question=masked, reply=body, confidence=confidence,
                     error=err, ms=ms, tool_calls=runner.rows() if runner else [], model_calls=recorder.rows,
                     trace=kept)
        log.info(json.dumps({"event": "turn", "chat_id": chat_id, "message_id": message_id, "user_id": p.id,
                             "case_id": case["id"], "rounds": rounds,
                             "tools": [c.name for c in runner.calls] if runner else [], "confidence": confidence,
                             "tokens": kept["totals"]["tokens"]["total"], "stopped_by": kept["stopped_by"],
                             "ms": ms, "error": err, **({"why": why} if why else {})}))
        return JSONResponse(body, status_code=status)

    def refused_reply(chat_id: str, message_id: str, case: dict, runner: Runner | None) -> dict:
        final = {"answer": msg.refused, "explanation": "", "sources": [], "cannot_answer": True, "reason": "refused"}
        return reply.build(chat_id=chat_id, message_id=message_id, case=case, product=case.get("product"), final=final,
                           verdict=check.Verdict("high"), runner=runner, rounds=0, low_warning=msg.low_warning)

    def failed_reply(chat_id: str, message_id: str, case: dict, runner: Runner | None, rounds: int) -> dict:
        final = {"answer": msg.failed, "explanation": "", "sources": [], "cannot_answer": True, "reason": None}
        return reply.build(chat_id=chat_id, message_id=message_id, case=case, product=case.get("product"), final=final,
                           verdict=check.Verdict("low"), runner=runner, rounds=rounds, low_warning=msg.low_warning)

    async def answer(request: Request, p: Principal, engine: EngineClient, case: dict, chat_id: str, message_id: str,
                     question: str, recorder: Recorder, state: dict) -> dict:
        card = await case_card.build(engine, case, p.permissions, max_documents=lim.max_card_documents,
                                     max_label=lim.max_name_chars)
        specs = allowed(cfg, p)
        runner = Runner(ToolContext(engine, case, card, p, cfg), specs, message_id)
        state["runner"] = runner
        history = request.app.state.store.history(chat_id, lim.history_turns)
        trace: Trace = state["trace"]
        outcome = await agent.run(cfg, card, history, question, runner, recorder, deadline_in(lim.turn_timeout_s),
                                  trace)
        if outcome.final is None:
            return failed_reply(chat_id, message_id, case, runner, outcome.rounds)
        # The note "may be incomplete" goes with an answer that something was held back from: a tool call refused,
        # the rounds or the token budget used up. Using exactly the allowed tool calls holds nothing back.
        limit_hit = runner.limit_reached or (outcome.forced and outcome.stopped_by != "tool_limit")
        verdict = check.judge(outcome.final, runner.results, question, cfg.host.case_id_pattern,
                              limit_reached=limit_hit, partial=runner.partial, texts=cfg.runtime.notes,
                              card=card.text,
                              earlier=[t["answer"] for t in history if t.get("confidence") in ("high", "medium")])
        trace.checked(verdict)
        # Checked as the model wrote it; returned and stored with any identity number masked.
        shown = {**outcome.final, "answer": masking.sweep(outcome.final["answer"]),
                 "explanation": masking.sweep(outcome.final.get("explanation") or ""),
                 "cannot_answer": bool(outcome.final.get("cannot_answer")) or verdict.no_data}
        return reply.build(chat_id=chat_id, message_id=message_id, case=case, product=case.get("product"),
                           final=shown, verdict=verdict, runner=runner, rounds=outcome.rounds,
                           low_warning=msg.low_warning)

    @app.get("/chat/history")
    async def chats(request: Request, case_id: str | None = None, limit: int = 20, before: str | None = None) -> dict:
        p = await who(request)
        cid = normal_case_id(case_id)
        case = await visible_case(engine_for(request, p), cid)
        rows = request.app.state.store.chats(p.id, case["id"], max(1, min(int(limit), 100)), before)
        return {"case_id": case["id"], "chats": rows}

    @app.get("/chat/trace/{message_id}")
    async def one_trace(request: Request, message_id: str) -> dict:
        """How one question was answered, step by step (trace.py), for the user who asked it."""
        p = await who(request)
        found = request.app.state.store.trace(message_id)
        if found is None or found["user_id"] != p.id:
            raise ApiError(404, "message_not_found")
        await visible_case(engine_for(request, p), found["case_id"])
        return {k: v for k, v in found.items() if k != "user_id"}

    @app.get("/chat/history/{chat_id}")
    async def one_chat(request: Request, chat_id: str) -> dict:
        p = await who(request)
        st: Store = request.app.state.store
        row = st.chat(chat_id)
        if row is None or row["user_id"] != p.id:
            raise ApiError(404, "chat_not_found")
        await visible_case(engine_for(request, p), row["case_id"])
        turns = []
        for m in st.messages(chat_id):
            body = json.loads(m["reply_json"])
            item = {"message_id": m["message_id"], "asked_at": m["created_at"], "question": m["question"]}
            if m["error"]:
                item.update(error=m["error"], message=body.get("message"))
            else:
                item.update({k: body.get(k) for k in ("answer", "explanation", "sources", "confidence", "notes", "warning",
                                                      "cannot_answer", "tools_used", "rounds")})
            turns.append(item)
        return {"chat_id": chat_id, "case_id": row["case_id"], "started_at": row["started_at"], "turns": turns}

    def usage_dates(start: str | None, end: str | None) -> tuple[date, date]:
        try:
            lo = date.fromisoformat(start) if start else date.today()
            hi = date.fromisoformat(end) if end else lo
        except ValueError as e:
            raise ApiError(400, "bad_request", "from and to must be dates (YYYY-MM-DD)") from e
        if hi < lo:
            raise ApiError(400, "bad_request", "to is before from")
        return lo, hi

    async def usage_reader(request: Request) -> None:
        p = await who(request)
        if not p.can("model_usage.read"):
            raise ApiError(403, "no_access", "Your role cannot read model usage.")

    @app.get("/v1/model-log/summary")
    async def model_log_summary(request: Request, tz: str | None = None) -> dict:
        await usage_reader(request)
        lo, hi = usage_dates(request.query_params.get("from"), request.query_params.get("to"))
        rows = request.app.state.store.model_calls_between(*usage.window(lo, hi))
        return {"rows": usage.summary(rows, lo, hi, tz)}

    @app.get("/v1/model-log/calls")
    async def model_log_calls(request: Request, tz: str | None = None, status: str | None = None, kind: str | None = None,
                              task: str | None = None, case_ref: str | None = None, limit: int = 50,
                              offset: int = 0) -> dict:
        await usage_reader(request)
        lo, hi = usage_dates(request.query_params.get("from"), request.query_params.get("to"))
        rows = request.app.state.store.model_calls_between(*usage.window(lo, hi))
        return usage.calls(rows, lo, hi, tz, status=status, kind=kind, task=task, case_ref=case_ref, limit=limit,
                           offset=offset)

    return app
