"""The agent loop (plan 5.7). Each model call gets, in this order: the instructions, the allowed tools, the case
card, the last answered turns of this chat only (answers, never tool results), the question, then this turn's tool
calls and results. Code enforces the limits: at most max_rounds rounds that ask for tools; at most max_tool_calls
tool calls; at most max_tokens_per_question tokens before the final call; at most max_model_calls model calls. When a
limit is reached (or two rounds asked only for calls already made), the tools are turned off and one final call
answers from the results already collected, so a question is not left without an answer. A call repeated with the
same input is not run again; an answer that is not the JSON shape gets one retry, then the turn fails. Every step is
written to the question's trace (trace.py)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from .case_card import Card
from .config import Config
from .model import ModelReply
from .model.recorder import Recorder
from .tools import Runner, canonical, model_tools
from .trace import Trace, returned_of

CHARS_PER_TOKEN = 4      # for the estimate of a call's tokens before it is made (the counts come back after)
REPLY_ROOM = 400         # tokens kept for the next call's reply in that estimate

FINAL_NUDGE = ("No more tools can be called for this question. Answer now with what the tool results above give, "
               "as the JSON object only.")
JSON_NUDGE = ('That was not the JSON object asked for. Reply with only: {"answer": "...", "explanation": "...", '
              '"sources": ["R1"], "cannot_answer": false, "reason": null}')
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)
_RID = re.compile(r"^R\d{1,3}$")


@dataclass
class Outcome:
    final: dict | None
    rounds: int
    model_calls: int
    forced: bool
    stopped_by: str | None = None     # tool_limit, round_limit, token_limit or repeats: why the tools were turned off


def parse_final(text: str | None) -> dict | None:
    """The final answer object, or None when the text is not the JSON shape."""
    if not text or not text.strip():
        return None
    s = _FENCE.sub("", text.strip())
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(s[start:end + 1])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    answer, explanation = data.get("answer"), str(data.get("explanation") or "").strip()
    if (not isinstance(answer, str) or not answer.strip()) and data.get("cannot_answer") is True and explanation:
        answer, explanation = explanation, ""    # {"answer": null, "cannot_answer": true, "explanation": "...cannot..."}
    if not isinstance(answer, str) or not answer.strip():
        return None
    sources = data.get("sources") or []
    if not isinstance(sources, list):
        return None
    reason = data.get("reason")
    return {"answer": answer.strip(), "explanation": explanation,
            "sources": [s for s in sources if isinstance(s, str) and _RID.match(s)],
            "cannot_answer": bool(data.get("cannot_answer")), "reason": reason if isinstance(reason, str) else None}


JUST_BEFORE = "(The question just before this one: "


def opening(cfg: Config, card: Card, history: list[dict], question: str) -> list[dict]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": cfg.prompt},
                                      {"role": "system", "content": "Case card\n" + card.text}]
    for turn in history:
        messages.append({"role": "user", "content": turn["question"]})
        messages.append({"role": "assistant", "content": turn["answer"]})
    if history:
        # "How far apart are the two values?" right after the two valuations was answered with the revenue of two
        # turns back. The turn just before is named next to the question, so "those" and "that" point at it.
        question = f"{question}\n\n{JUST_BEFORE}{history[-1]['question']})"
    messages.append({"role": "user", "content": question})
    return messages


def _assistant_calls(reply: ModelReply, ids: list[str]) -> dict:
    return {"role": "assistant", "content": reply.text or None,
            "tool_calls": [{"id": cid, "type": "function", "function": {"name": tc.name, "arguments": tc.arguments}}
                           for cid, tc in zip(ids, reply.tool_calls)]}


def _chars(messages: list[dict]) -> int:
    n = 0
    for m in messages:
        n += len(m.get("content") or "")
        for tc in m.get("tool_calls") or []:
            n += len(((tc or {}).get("function") or {}).get("arguments") or "")
    return n


def next_call_estimate(messages: list[dict], sent_before: int, last_input: int | None) -> int:
    """The tokens the next call is expected to use: the last call's input (or, without a count, its characters / 4),
    what was added since (characters / 4) and room for the reply."""
    before = last_input if last_input is not None else _chars(messages[:sent_before]) // CHARS_PER_TOKEN
    return before + _chars(messages[sent_before:]) // CHARS_PER_TOKEN + REPLY_ROOM


def _stop_reason(lim: Any, rounds: int, repeat_streak: int, runner: Runner, spent: int, estimate: int | None) -> str | None:
    """Why the tools must now be turned off, or None while the model may still call them."""
    if rounds >= lim.max_rounds:
        return "round_limit"
    if repeat_streak >= 2:
        return "repeats"
    if rounds and runner.exhausted:
        return "tool_limit"
    if estimate is not None and spent + estimate > lim.max_tokens_per_question:
        return "token_limit"
    return None


async def run(cfg: Config, card: Card, history: list[dict], question: str, runner: Runner, recorder: Recorder,
              deadline: float, trace: Trace | None = None) -> Outcome:
    lim = cfg.runtime.limits
    trace = trace or Trace("", cfg.version, keep_messages=False)
    tools = model_tools(list(runner.specs.values()))
    messages = opening(cfg, card, history, question)
    rounds = calls = repeat_streak = spent = sent_before = 0
    last_input: int | None = None
    tools_off = retried = forced = False
    while calls < lim.max_model_calls:
        if not tools_off:
            estimate = next_call_estimate(messages, sent_before, last_input) if calls else None
            why = _stop_reason(lim, rounds, repeat_streak, runner, spent, estimate)
            if why:
                # A limit is reached: the tools go off and the model answers from the results it already has. This
                # final call is always made, so the question gets an answer.
                tools_off = forced = True
                trace.stop(why, spent=spent, next_estimate=estimate)
                messages.append({"role": "user", "content": FINAL_NUDGE})
        first_row = len(recorder.rows)
        reply = await recorder.complete(messages, tools, "none" if tools_off else "auto", deadline)
        calls += 1
        spent += (reply.input_tokens or 0) + (reply.output_tokens or 0)
        last_input, sent_before = reply.input_tokens, len(messages)
        asks_tools = bool(reply.tool_calls) and not tools_off
        final = None if reply.tool_calls else parse_final(reply.text)
        if asks_tools or not retried:
            rounds += 1
        trace.model(round_no=rounds, tools_on=not tools_off, reply=reply, rows=recorder.rows[first_row:],
                    messages=messages, returned=returned_of(reply, final is not None))
        if asks_tools:
            asked = reply.tool_calls[: 2 * lim.max_tool_calls]     # more in one round are dropped, not echoed back
            ids = [f"c{rounds}_{i}" for i in range(len(asked))]
            batch = await runner.run_round(rounds, [(cid, tc.name, tc.arguments) for cid, tc in zip(ids, asked)])
            trace.tools(round_no=rounds, batch=batch)
            messages.append(_assistant_calls(reply, ids))
            for call in batch:
                content = ({"ref": call.r_id, "status": "repeat", "note": f"the same call as {call.repeat_of}; see that result"}
                           if call.repeat_of else {"ref": call.r_id, **call.result})
                messages.append({"role": "tool", "tool_call_id": call.call_id, "content": canonical(content)})
            repeat_streak = repeat_streak + 1 if all(c.repeat_of for c in batch) else 0
            continue
        if final is not None:
            return Outcome(final, rounds, calls, forced, trace.stopped_by)
        if retried:
            break
        retried = tools_off = True
        messages.append({"role": "assistant", "content": reply.text or ""})
        messages.append({"role": "user", "content": JSON_NUDGE})
    return Outcome(None, rounds, calls, forced, trace.stopped_by)
