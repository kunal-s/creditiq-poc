"""Use-case runner: one turn from message to a terminal state.

The model decides which allowed tool to call next; this code decides whether a call is allowed and when the turn must
end. Every turn ends in exactly one of:
  answer    grounded in tool results, with a source for each fact
  ask_user  one specific question (a missing slot, or a low-confidence route)
  cannot_do what was found and what is missing (step limit, repeated call, no access, ungrounded, declined)
  confirm   an act use case with a draft to act on: the values to check, and the id to confirm them under. The act
            itself runs in actions.py, after the user presses the button; no model is involved in it.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.exceptions import UnexpectedModelBehavior, UsageLimitExceeded
from pydantic_ai.messages import (ModelMessage, ModelRequest, ModelResponse, SystemPromptPart, TextPart, ToolCallPart, ToolReturnPart,
                                  UserPromptPart)
from pydantic_ai.models import Model
from pydantic_ai.usage import UsageLimits

from .config import CopilotConfig, UseCase
from .identity import Principal
from .recording import cache_settings, sampling_settings
from .router import Route, route
from .store import Message, Session, Store
from .tools import ToolBlocked, ToolCaller, ToolDeps, build_tools, invoke, needs_no_arguments
from . import calllog

Terminal = Literal["answer", "ask_user", "cannot_do", "confirm"]
_TERMINAL = {"use_case": "answer", "ask": "ask_user", "clarify": "ask_user"}


class RunnerAnswer(BaseModel):
    text: str = Field(description="The reply, using only the tool results")
    rows: list[dict[str, str]] = Field(default_factory=list, description="Table rows when the output is a table")
    sources: list[str] = Field(default_factory=list, description="Names of the tools whose results support the reply")


@dataclass
class TurnResult:
    session_id: str
    turn_id: str
    terminal: Terminal
    text: str
    use_case: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)  # {tool, fetched_at}
    action: dict | None = None  # {id, use_case, fields, expires_at} for a "confirm" terminal
    format: str = "text"  # how to show the text: text, table or draft
    follow_ups: list[str] = field(default_factory=list)  # offered under an answer that found something
    charts: list[dict] = field(default_factory=list)  # pictures of a table's figures, as the tool laid them out


def _role(cfg: CopilotConfig) -> str | None:
    """Who the assistant is and how it writes: the start of every request."""
    return cfg.prompts[cfg.runtime.role].strip() if cfg.runtime.role else None


def _instructions(cfg: CopilotConfig, uc: UseCase, slots: dict, source: dict | None = None) -> str:
    """The use case's own instructions, given after the role."""
    text = cfg.prompts[uc.prompt].strip()
    if source is not None:  # a use case that writes from the previous answer: that answer, as data
        rows = ["; ".join(f"{k}: {v}" for k, v in r.items() if v not in (None, "")) for r in source["rows"] if isinstance(r, dict)]
        text += "\n\nThe answer to write from:\n" + "\n".join([source["text"], *rows])
    if uc.output.format == "table" and not uc.output.rows_from:  # a table the tool lays out is not copied by the model
        text += f"\n\nPut the findings in rows with exactly these columns: {', '.join(uc.output.columns)}."
    # Slots the open screen supplies (the case) are filled into the tool calls; the model does not need them, and a
    # prompt that names them could never be replayed on another case.
    stated = {k: v for k, v in slots.items() if k not in uc.context_slots}
    if stated:
        text += "\n\nResolved: " + ", ".join(f"{k}={v}" for k, v in sorted(stated.items()))
    return text


def _cannot(cfg: CopilotConfig, found: list[str], reason: str) -> str:
    words = cfg.runtime.messages
    missing = getattr(words.reasons, reason) or words.reasons.no_data
    if not found and words.cannot_do_nothing:
        return words.cannot_do_nothing.format(missing=missing)
    return words.cannot_do.format(found=", ".join(found) or "nothing", missing=missing)


def _ungrounded_cells(rows: list[dict], columns: list[str], evidence: str) -> bool:
    for r in rows:
        if set(r) - set(columns):
            return True
        for v in r.values():
            v = _plain(v)
            if v and v not in ("-", "none", "n/a") and v not in evidence:
                return True
    return False


_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in _NUMBER.findall(text)}


def _ungrounded_numbers(text: str, evidence: str) -> bool:
    """A figure in the reply that the tools did not return: the model worked it out or made it up."""
    return bool(_numbers(text) - _numbers(evidence))


def _misnamed(text: str, results: list) -> bool:
    """A result that says what it is (`summary.names`) must be called by one of those names: a reply that calls the
    figures by another name is presenting one measure as a different one."""
    said = _plain(text)
    for r in results:
        names = r.get("summary", {}).get("names") if isinstance(r, dict) and isinstance(r.get("summary"), dict) else None
        if names and not any(_plain(n) in said for n in names):
            return True
    return False


async def handle_turn(
    cfg: CopilotConfig, *, router_model: Model, runner_model: Model, caller: ToolCaller, store: Store,
    principal: Principal, session: Session, message: str, now: Callable[[], str],
) -> TurnResult:
    turn_id = f"t_{uuid.uuid4().hex[:10]}"
    sid, uid = session.session_id, principal.user_id

    def trace(event: str, **detail) -> None:
        store.trace(at=now(), session_id=sid, turn_id=turn_id, user_id=uid, event=event, detail=detail)

    store.add_message(sid, now(), "user", message)
    # Every model call of this turn is logged against the turn and the case open (copilot/calllog.py).
    with calllog.call_context(case_ref=(session.context or {}).get("case_id"), run_id=turn_id):
        return await _turn(cfg, router_model=router_model, runner_model=runner_model, caller=caller, store=store,
                           principal=principal, session=session, message=message, now=now, turn_id=turn_id, trace=trace)


async def _turn(cfg, *, router_model, runner_model, caller, store, principal, session, message, now, turn_id, trace) -> TurnResult:
    sid = session.session_id
    earlier = _earlier(store, session, principal.user_id)
    previous = next((m.content for m in reversed(earlier) if m.role == "user"), None)
    r: Route = await route(cfg, router_model, principal, session, message, previous=previous)
    trace("route", kind=r.kind, use_case=r.use_case, confidence=r.confidence, slots=sorted(r.slots))

    res = TurnResult(sid, turn_id, _TERMINAL.get(r.kind, "cannot_do"), r.message, r.use_case)
    # The answer before this message, for a use case that writes from it (read before anything of this turn is added).
    source = _previous_answer(earlier)
    session.pending_slot = None
    if r.kind == "ask":
        session.active_use_case, session.resolved_slots, session.pending_slot = r.use_case, r.slots, r.pending_slot
    elif r.kind == "use_case":
        uc = cfg.use_case(r.use_case)
        session.active_use_case, session.resolved_slots = uc.id, r.slots
        if uc.kind == "act":
            _propose(cfg, uc, session, res, now, trace)
        else:
            await _run(cfg, uc, runner_model, caller, principal, session, message, res, trace,
                       source if uc.from_answer else None, history=_history(cfg, earlier))
            _offer(cfg, uc, session, res, now, trace)
    _finish(store, session, res, now, trace)
    return res


def _earlier(store, session, user_id: str) -> list[Message]:
    """The conversation before this turn's question (which handle_turn has already stored)."""
    msgs = store.messages(session.session_id, user_id)
    return msgs[:-1] if msgs and msgs[-1].role == "user" else msgs


def _history(cfg: CopilotConfig, earlier: list[Message]) -> list[ModelMessage]:
    """The conversation's last questions and answers (runtime.session.history_turns), oldest first, as the model is
    given them: each question in the user's words and each answer's text as the assistant's reply. Each new turn only
    adds to the end, so a turn's whole prompt is the start of the next one's and the provider can reuse it. The oldest
    go first when they would take more than session.history_token_limit (about four characters a token)."""
    session_cfg = cfg.runtime.session
    if not session_cfg.history_turns:
        return []
    pairs, question = [], None
    for m in earlier:
        if m.role == "user":
            question = m.content
        elif m.role == "assistant" and question is not None:
            pairs.append((question, m.content))
            question = None
    pairs = pairs[-session_cfg.history_turns:]
    while pairs and sum(len(q) + len(a) for q, a in pairs) > session_cfg.history_token_limit * 4:
        pairs.pop(0)
    return [msg for q, a in pairs for msg in (ModelRequest(parts=[UserPromptPart(q)]), ModelResponse(parts=[TextPart(a)]))]


async def _look_up(cfg: CopilotConfig, uc: UseCase, deps: ToolDeps) -> tuple[str | None, list[ModelMessage]]:
    """The lookups of a use case whose tools need nothing from the model (the chosen document, the case's rejections),
    made before the model is asked, and the messages that give the model their answers as if it had asked for them.
    They come before the question, so every question about the same document starts the same way and the provider
    reuses that start; and the model is asked once, not twice. A lookup that fails ends the turn without the model,
    with the reason the model's own call would have ended it with."""
    calls, returns = [], []
    for i, name in enumerate(uc.tools, 1):
        try:
            data = await invoke(cfg.tool(name), deps, {})
        except ToolBlocked as e:
            return e.reason, []
        last = deps.calls[-1]
        if not last["ok"]:
            return ("unavailable" if last["error"] == "UNAVAILABLE" else "no_data"), []
        call_id = f"lookup_{i}"  # fixed, so the start of the prompt is the same on every turn
        calls.append(ToolCallPart(tool_name=name, args={}, tool_call_id=call_id))
        returns.append(ToolReturnPart(tool_name=name, content=data, tool_call_id=call_id))
    return None, [ModelResponse(parts=calls), ModelRequest(parts=returns)]


def _previous_answer(earlier: list[Message]) -> dict | None:
    """The conversation's latest answer that is not itself a draft: its text, table rows and sources."""
    for m in reversed(earlier):
        payload = m.payload or {}
        if m.role == "assistant" and m.terminal == "answer" and payload.get("format") != "draft" and not payload.get("done"):
            return {"text": m.content, "rows": payload.get("rows") or [], "sources": payload.get("sources") or []}
    return None


async def _run(cfg, uc, model, caller, principal, session, message, res, trace, source: dict | None = None,
               history: list[ModelMessage] | None = None) -> None:
    g = cfg.runtime.guards
    deps = ToolDeps(principal, dict(session.resolved_slots), caller, max_steps=uc.max_steps, block_repeat=g.block_repeat_calls)
    if uc.from_answer:
        if source is None:
            res.terminal, res.text = "cannot_do", cfg.runtime.messages.no_answer or _cannot(cfg, [], "no_data")
            return
        deps.results.append({"text": source["text"], "rows": source["rows"]})  # the evidence the draft is checked against
    out, stop, looked_up = None, None, []
    if not uc.from_answer and needs_no_arguments(cfg, uc.tools):
        stop, looked_up = await _look_up(cfg, uc, deps)
    if stop is None:
        # The order is the request's: the role and the use case's instructions, what the lookups returned, the earlier
        # turns, then the question. Everything before the question is the same on every turn of the use case, so the
        # provider reuses it. Where a lookup's answer stands between the instructions and the question, the use case's
        # instructions are given again next to the question: a long document otherwise pushes them out of the model's
        # attention. A model given the lookups' answers is offered no tool to ask for them again (a model offered one
        # does ask, and that is a second call): it answers. One that names the tool anyway is told it has none, and a
        # second time ends the turn as a repeated lookup; the host is never asked twice.
        told = _instructions(cfg, uc, session.resolved_slots,
                             {"text": source["text"], "rows": source["rows"]} if uc.from_answer and source else None)
        agent = Agent(model, output_type=RunnerAnswer, instructions="\n\n".join(x for x in (_role(cfg), told) if x),
                      tools=[] if looked_up else build_tools(cfg, uc.tools), deps_type=ToolDeps, model_settings=sampling_settings(cfg.llm))
        earlier = [*looked_up, *(history or [])]
        prompt, given = (None, [*earlier, ModelRequest(parts=[SystemPromptPart(told), UserPromptPart(message)])]) if looked_up \
            else (message, earlier or None)
        try:
            out = (await agent.run(prompt, deps=deps, message_history=given,
                                   model_settings=cache_settings(cfg.llm, session.context),
                                   usage_limits=UsageLimits(request_limit=uc.max_steps + 2))).output
        except ToolBlocked as e:
            stop = e.reason
        except UsageLimitExceeded:
            stop = "step_limit"
        except UnexpectedModelBehavior as e:
            # Only a model that kept naming a lookup it was already given is a repeated lookup; any other misbehaviour
            # (an answer in the wrong shape, an empty reply) is raised as it came.
            if not looked_up or not any(f"Tool {name!r} exceeded max retries" in str(e) for name in uc.tools):
                raise
            stop = "repeat_call"
    for c in deps.calls:
        trace("tool_call", **c)
    ok = [c for c in deps.calls if c["ok"]]
    found = sorted({c["tool"] for c in ok})
    # A draft written from the previous answer called nothing: it stands on that answer, and on what that answer stood on.
    carried = [{"tool": x["tool"], "at": x.get("fetched_at", "")} for x in (source or {}).get("sources", []) if x.get("tool")]
    if uc.from_answer and source is not None:
        ok = ok or carried or [{"tool": uc.id, "at": ""}]

    res.terminal = "cannot_do"
    if any(c["error"] == "FORBIDDEN" for c in deps.calls):
        res.text = cfg.runtime.messages.forbidden
    elif stop and ok:
        res.text = _cannot(cfg, found, stop)
    elif not ok:  # a retry after a failed lookup is blocked too, but the true reason is that nothing came back
        # A tool that says in configured words why it found nothing (a document with one year has no trend) is heard.
        down = any(c["error"] == "UNAVAILABLE" for c in deps.calls)  # the host failed: not the same as nothing being there
        res.text = next((c["reply"] for c in deps.calls if c.get("reply")), None) or _cannot(cfg, found, "unavailable" if down else "no_data")
    elif (g.ground_table_cells and uc.output.format == "table" and not uc.output.rows_from
          and _ungrounded_cells(out.rows, uc.output.columns, _evidence(deps))):
        res.text = _cannot(cfg, found, "ungrounded")
    elif g.ground_text_numbers and (uc.kind == "read" or uc.from_answer) and _ungrounded_numbers(out.text, _evidence(deps)):
        res.text = _cannot(cfg, found, "ungrounded")
    elif _misnamed(out.text, deps.results):
        res.text = _cannot(cfg, found, "ungrounded")
    elif uc.empty_message and all(not data for data in deps.results):
        # Nothing came back: say so in the configured words. A model asked to draft from nothing will invent.
        res.terminal, res.text = "answer", uc.empty_message
        res.sources = [{"tool": c["tool"], "fetched_at": c["at"]} for c in ok]
    else:
        res.terminal, res.text = "answer", out.text
        if lines := _metric_lines(uc, deps.results):
            res.text = out.text.rstrip() + "\n\n" + "\n".join(lines)
        res.format = uc.output.format
        res.follow_ups = list(uc.follow_ups) if any(deps.results) else []
        res.columns = uc.output.columns if uc.output.format == "table" else []
        res.rows = out.rows if uc.output.format == "table" else []
        if uc.output.rows_from:
            res.columns, res.rows = _tool_table(uc, deps.results)
        res.charts = list(deps.charts) if res.rows else []  # a picture goes with the table it is of, never alone
        res.sources = [{"tool": c["tool"], "fetched_at": c["at"]} for c in ok]
        session.last_results = [{"tool": c["tool"], "ref": f"r_{i}", "fetched_at": c["at"]} for i, c in enumerate(ok, 1)]


def _tool_table(uc: UseCase, results: list) -> tuple[list[str], list[dict]]:
    """The table the tool laid out (`output.rows_from` of its last result that has one), exactly as given, under the
    use case's columns that some row fills: a bank statement's months and a statement's years share one column list."""
    key = uc.output.rows_from
    found = next((r[key] for r in reversed(results) if isinstance(r, dict) and isinstance(r.get(key), list)), [])
    rows = [{c: str(r[c]) for c in uc.output.columns if r.get(c) not in (None, "")} for r in found if isinstance(r, dict)]
    return [c for c in uc.output.columns if any(c in r for r in rows)], rows


def _figure(v) -> str | None:
    if isinstance(v, dict):
        return ", ".join(f"**{n}** {k}" for k, n in v.items()) or None
    if isinstance(v, list):
        return ", ".join(f"**{x}**" for x in v) or None
    return None if v in (None, "") else f"**{v}**"


def _metric_lines(uc: UseCase, results: list) -> list[str]:
    """The use case's key figures, from the last tool result that carries a summary: written here, so they are exact."""
    summary = next((r["summary"] for r in reversed(results) if isinstance(r, dict) and isinstance(r.get("summary"), dict)), None)
    if not summary:
        return []
    lines = []
    for m in uc.metrics:
        main = _figure(summary.get(m.field))
        if main is None:
            continue
        extra = _figure(summary.get(m.detail)) if m.detail else None
        lines.append(f"- {m.label}: {main}" + (f" ({extra})" if extra else ""))
    return lines


def _later(at: str, seconds: int) -> str:
    return (datetime.fromisoformat(at) + timedelta(seconds=seconds)).isoformat(timespec="seconds")


def parse_draft(text: str, act) -> dict | None:
    """The subject and body of a draft written in the configured shape, or None when it does not have that shape."""
    lines = text.splitlines()
    at = next((i for i, ln in enumerate(lines) if ln.strip().startswith(act.subject_marker)), None)
    if at is None:
        return None
    subject = lines[at].strip()[len(act.subject_marker):].strip()
    body = "\n".join(lines[at + 1:]).strip()
    return {"subject": subject, "body": body} if subject and body else None


def _offer(cfg, uc, session, res: TurnResult, now, trace) -> None:
    """A finished draft that an act use case can send becomes the session's pending action, bound to this case."""
    act_uc = cfg.act_for(uc.id)
    if act_uc is None or res.terminal != "answer" or not res.sources:
        return
    parsed = parse_draft(res.text, act_uc.act)
    if parsed is None:
        return
    tool = cfg.tool(act_uc.act.tool)
    fields = {n: parsed.get(n, "") for n, p in tool.params.items() if not p.from_slot}
    session.pending_action = {
        "id": f"p_{uuid.uuid4().hex[:12]}", "use_case": act_uc.id, "fields": fields,
        "slots": dict(session.resolved_slots), "context": dict(session.context),
        "expires_at": _later(now(), cfg.runtime.session.pending_action_ttl_s),
    }
    trace("offer", use_case=act_uc.id, pending_id=session.pending_action["id"])


def _propose(cfg, uc, session, res: TurnResult, now, trace) -> None:
    """Show the confirmation card for the live draft, or say there is none. Nothing is called here."""
    p = session.pending_action
    if not p or p.get("use_case") != uc.id or p.get("expires_at", "") <= now() or p.get("context") != session.context:
        res.terminal, res.text = "cannot_do", uc.act.needs_draft
        return
    p["proposed"] = True  # the card has been shown; a reloaded panel shows it again until the action lapses
    res.terminal, res.text = "confirm", uc.act.confirm_text
    res.action = {"id": p["id"], "use_case": uc.id, "fields": p["fields"], "expires_at": p["expires_at"]}
    trace("propose", use_case=uc.id, pending_id=p["id"])


def _leaves(data) -> list[str]:
    if isinstance(data, dict):
        return [t for v in data.values() for t in _leaves(v)]
    if isinstance(data, list):
        return [t for v in data for t in _leaves(v)]
    return [] if data is None else [str(data)]


def _plain(text: str) -> str:
    return " ".join(text.lower().split())


def _evidence(deps: ToolDeps) -> str:
    """The tool results as the raw text of their values, not as JSON: a quote in a reason must match a quote in a cell."""
    return _plain("\n".join(t for data in deps.results for t in _leaves(data)))


def _finish(store, session, res: TurnResult, now, trace) -> None:
    store.add_message(session.session_id, now(), "assistant", res.text, res.terminal,
                      {"columns": res.columns, "rows": res.rows, "sources": res.sources, "format": res.format, "follow_ups": res.follow_ups,
                       **({"charts": res.charts} if res.charts else {}), **({"action": res.action} if res.action else {})}
                      if res.rows or res.sources or res.action or res.follow_ups else None)
    store.save(session, now())
    trace("terminal", terminal=res.terminal, use_case=res.use_case)
