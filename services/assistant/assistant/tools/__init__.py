"""The tool registry and runner (plan 5.6, Story 5.1). A user is offered only the tools whose permission their role
holds; a call to any other tool, or with an input its schema refuses, is answered without an engine call so the
model can correct itself. Each result is shaped by its handler (engine ids, times, run ids, bounding boxes and
reviewer names are never copied), masked, its strings cut, and trimmed to max_result_chars. Results are numbered
R1, R2, ... in the order the model listed the calls, never the order they finished."""

from __future__ import annotations

import asyncio
import difflib
import json
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Awaitable, Callable

from ulid import ULID

from .. import masking
from ..case_card import Card
from ..config import Config, ToolSpec
from ..engine_client import EngineClient, NotSignedIn, Read
from ..identity import Principal
from ..numbers import rupees_text, to_display
from ..untrusted import clean
from . import inputs

Handler = Callable[["ToolContext", dict], Awaitable[dict]]
HANDLERS: dict[str, Handler] = {}

STATUSES = ("ok", "missing", "refused", "not_permitted", "not_available", "not_listed", "error")


def tool(name: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        HANDLERS[name] = fn
        return fn
    return register


@dataclass
class ToolContext:
    engine: EngineClient
    case: dict
    card: Card
    principal: Principal
    cfg: Config

    @property
    def case_id(self) -> str:
        return self.card.case_id

    def text(self, value: Any, name: bool = False) -> str | None:
        lim = self.cfg.runtime.limits
        return clean(value, lim.max_name_chars if name else lim.max_string_chars)

    def amount(self, inr: Any) -> dict:
        """A rupee amount in the display unit, with the rupee value kept for the check, and both written out for
        the model to copy ("₹1,32,30,430 (1.32 cr)"): left to itself it turns lakh into crore wrongly."""
        if inr is None:
            return {"value": None}
        shown = to_display(inr, self.card.divisor)
        unit = self.card.unit
        text = rupees_text(inr) if unit in ("rupees", "inr") else f"{rupees_text(inr)} ({shown:.2f} {unit})"
        return {"value": float(shown), "unit": unit, "inr": inr, "text": text}

    def docs(self, evidence: list | None, limit: int = 5) -> list[dict]:
        out: list[dict] = []
        for e in evidence or []:
            if not isinstance(e, dict):
                continue
            item = {"doc": self.card.d_of(e.get("document_id")), "page": e.get("page")}
            if item not in out:
                out.append(item)
            if len(out) >= limit:
                break
        return out


NOT_OPEN = "the assessment is not open yet"
# Where a figure can still be found while the assessment is not open: the document that prints it. Said in the
# result itself, at the point of choice: told only in the prompt, the model gave up on figures the documents hold.
# Each such text stays within max_string_chars (120), which every result string is cut to.
FROM_DOCUMENTS = ("read it with get_document_fields from the document that prints it; say it is as printed there, "
                  "not yet reviewed")


def engine_refusal(read: Read, instead: str | None = None) -> dict | None:
    """The tool result for an engine read that did not succeed, or None when it did (plan 5.6). `instead` says
    where the answer can still be found while the assessment is not open (a 409)."""
    if read.ok:
        return None
    if read.status == 403:
        return {"status": "not_permitted", "reason": "the user's role cannot see this data"}
    if read.status == 404:
        return {"status": "refused", "reason": "not on this case"}
    if read.status == 409:
        return {"status": "not_available", "reason": NOT_OPEN, **({"instead": instead} if instead else {})}
    return {"status": "error", "reason": "the case data could not be read just now"}


def closest(name: str, known: list[str], n: int = 5) -> list[str]:
    return difflib.get_close_matches(name, known, n=n, cutoff=0.0)[:n]


def norm_name(s: str) -> str:
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def allowed(cfg: Config, principal: Principal) -> list[ToolSpec]:
    """The tools the user's role may use, in the file's order, each with a handler."""
    return [t for t in cfg.tools.tools if principal.can(t.permission) and t.name in HANDLERS]


def model_tools(specs: list[ToolSpec]) -> list[dict]:
    return [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.input_schema}}
            for t in specs]


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _cut_strings(obj: Any, limit: int) -> Any:
    if isinstance(obj, dict):
        return {k: _cut_strings(v, limit) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_cut_strings(v, limit) for v in obj]
    if isinstance(obj, str):
        return clean(obj, limit)
    if isinstance(obj, Decimal):
        return float(obj)
    return obj


def _collections(node: Any, top: bool = True) -> list[Any]:
    """The lists and the maps of maps inside a result (never the result itself, never one value's own fields)."""
    found: list[Any] = []
    children = list(node.values()) if isinstance(node, dict) else node if isinstance(node, list) else []
    is_collection = isinstance(node, list) or (isinstance(node, dict) and node and all(isinstance(v, (dict, list)) for v in node.values()))
    if not top and is_collection and len(node) > 0:
        found.append(node)
    for child in children:
        if isinstance(child, (dict, list)):
            found.extend(_collections(child, top=False))
    return found


def trim(result: dict, max_chars: int) -> dict:
    """The result cut to `max_chars` of JSON by dropping the last items of its largest lists and maps of values."""
    if len(canonical(result)) <= max_chars:
        return result
    data = json.loads(canonical(result))
    left_out = 0
    while len(canonical(data)) > max_chars - 40:
        candidates = _collections(data)
        if not candidates:
            break
        biggest = max(candidates, key=lambda c: len(canonical(c)))
        if isinstance(biggest, list):
            biggest.pop()
        else:
            biggest.pop(next(reversed(biggest)))
        left_out += 1
    data["trimmed"] = True
    data["left_out"] = left_out
    return data


@dataclass
class Call:
    """One tool call the model asked for, and what became of it."""

    round: int
    position: int
    call_id: str
    name: str
    raw_args: str
    r_id: str = ""
    result: dict = field(default_factory=dict)
    ran: bool = False
    repeat_of: str | None = None
    ms: int = 0


class Runner:
    """Runs the tool calls of one turn."""

    def __init__(self, ctx: ToolContext, specs: list[ToolSpec], message_id: str):
        self.ctx, self.specs, self.message_id = ctx, {t.name: t for t in specs}, message_id
        self.limits = ctx.cfg.runtime.limits
        self.calls: list[Call] = []
        self.results: dict[str, dict] = {}
        self._seen: dict[str, str] = {}
        self._counter = 0
        self._ran = 0
        self.limit_reached = False

    @property
    def exhausted(self) -> bool:
        """True once max_tool_calls tool calls have run: the answer must then come from their results."""
        return self._ran >= self.limits.max_tool_calls

    def _next_r(self) -> str:
        self._counter += 1
        return f"R{self._counter}"

    async def run_round(self, round_no: int, requested: list[tuple[str, str, str]]) -> list[Call]:
        """Runs one round's calls ([(call_id, name, arguments JSON)]); every call gets its R-id in list order."""
        batch: list[Call] = []
        to_run: list[tuple[Call, ToolSpec, dict]] = []
        for pos, (call_id, name, raw) in enumerate(requested):
            call = Call(round_no, pos, call_id, name, raw)
            batch.append(call)
            try:
                args = json.loads(raw) if raw and raw.strip() else {}
            except ValueError:
                args = None
            key = canonical({"tool": name, "input": args})
            if args is not None and key in self._seen:
                call.r_id = call.repeat_of = self._seen[key]
                continue
            call.r_id = self._next_r()
            spec = self.specs.get(name)
            if self._ran >= self.limits.max_tool_calls:
                self.limit_reached = True
                call.result = {"status": "refused", "reason": "call limit reached"}
            elif spec is None:
                call.result = {"status": "refused", "reason": "this tool is not available to this user"}
            elif args is None or not isinstance(args, dict):
                call.result = {"status": "refused", "reason": "the input is not a JSON object"}
            elif (p := inputs.problem(spec.input_schema, args)):
                call.result = {"status": "refused", "reason": p}
            else:
                call.ran = True
                self._ran += 1
                to_run.append((call, spec, args))
            if args is not None:
                self._seen[key] = call.r_id
        outcomes = await asyncio.gather(*(self._one(c, a) for c, _, a in to_run), return_exceptions=True)
        for (call, _, _), outcome in zip(to_run, outcomes):
            if isinstance(outcome, NotSignedIn):
                raise outcome
            if isinstance(outcome, BaseException):
                if isinstance(outcome, asyncio.CancelledError):
                    raise outcome
                call.result = {"status": "error", "reason": "the case data could not be read just now"}
        for call in batch:
            if not call.repeat_of:
                call.result = self._finish(call.result)
                self.results[call.r_id] = call.result
        for call in batch:                     # a repeat may point at a call earlier in this same round
            if call.repeat_of:
                call.result = self.results[call.repeat_of]
            self.calls.append(call)
        return batch

    async def _one(self, call: Call, args: dict) -> None:
        started = time.monotonic()
        try:
            call.result = await asyncio.wait_for(HANDLERS[call.name](self.ctx, args), self.limits.tool_timeout_s)
        except asyncio.TimeoutError:
            call.result = {"status": "error", "reason": "the case data could not be read in time"}
        finally:
            call.ms = int((time.monotonic() - started) * 1000)

    def _finish(self, result: dict) -> dict:
        result = dict(result or {})
        result.setdefault("status", "ok")
        if result["status"] not in STATUSES:
            result["status"] = "error"
        shaped = _cut_strings(masking.mask(result), self.limits.max_string_chars)
        return trim(shaped, self.limits.max_result_chars)

    def rows(self) -> list[dict]:
        """The tool_calls rows of this turn (masked, trimmed results), in list order."""
        return [{"id": str(ULID()), "message_id": self.message_id, "round": c.round, "r_id": c.r_id, "tool": c.name,
                 "input_json": masking.sweep(c.raw_args or "")[:2000], "status": c.result.get("status", "ok"),
                 "result_json": canonical(c.result), "ms": c.ms} for c in self.calls]

    @property
    def partial(self) -> bool:
        return any(c.result.get("trimmed") for c in self.calls)


def load_handlers() -> None:
    """Imports every tool module so its handler registers."""
    from . import (bank_conduct, checklist, cross_checks, document_fields, financial_lines,  # noqa: F401
                   monthly_series, parties, policy, ratios)


def check_handlers(cfg: Config) -> list[str]:
    """Problems between tools.yaml and the handlers: a tool with no handler, or a handler with no entry."""
    load_handlers()
    names = {t.name for t in cfg.tools.tools}
    problems = [f"tools.yaml names {n} but there is no handler for it" for n in sorted(names - HANDLERS.keys())]
    problems += [f"handler {n} has no entry in tools.yaml" for n in sorted(HANDLERS.keys() - names)]
    return problems
