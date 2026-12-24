"""The agent loop (plan 5.7). Each model call gets, in this order: the instructions, the allowed tools, the case
card, the last answered turns of this chat only (answers, never tool results), the question, then this turn's tool
calls and results. Code enforces the limits: at most max_rounds rounds that ask for tools, then one final call with
tools off; at most max_tool_calls tool calls; at most max_model_calls model calls; a call repeated with the same
input is not run again; two rounds of only repeats force the final call; an answer that is not the JSON shape gets
one retry, then the turn fails."""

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


async def run(cfg: Config, card: Card, history: list[dict], question: str, runner: Runner, recorder: Recorder,
              deadline: float) -> Outcome:
    lim = cfg.runtime.limits
    tools = model_tools(list(runner.specs.values()))
    messages = opening(cfg, card, history, question)
    rounds = calls = repeat_streak = 0
    tools_off = retried = forced = False
    while calls < lim.max_model_calls:
        if not tools_off and (rounds >= lim.max_rounds or repeat_streak >= 2):
            tools_off = forced = True
            messages.append({"role": "user", "content": FINAL_NUDGE})
        reply = await recorder.complete(messages, tools, "none" if tools_off else "auto", deadline)
        calls += 1
        if reply.tool_calls and not tools_off:
            rounds += 1
            asked = reply.tool_calls[: 2 * lim.max_tool_calls]     # more in one round are dropped, not echoed back
            ids = [f"c{rounds}_{i}" for i in range(len(asked))]
            batch = await runner.run_round(rounds, [(cid, tc.name, tc.arguments) for cid, tc in zip(ids, asked)])
            messages.append(_assistant_calls(reply, ids))
            for call in batch:
                content = ({"ref": call.r_id, "status": "repeat", "note": f"the same call as {call.repeat_of}; see that result"}
                           if call.repeat_of else {"ref": call.r_id, **call.result})
                messages.append({"role": "tool", "tool_call_id": call.call_id, "content": canonical(content)})
            repeat_streak = repeat_streak + 1 if all(c.repeat_of for c in batch) else 0
            continue
        if not retried:
            rounds += 1
        final = None if reply.tool_calls else parse_final(reply.text)
        if final is not None:
            return Outcome(final, rounds, calls, forced)
        if retried:
            break
        retried = tools_off = True
        messages.append({"role": "assistant", "content": reply.text or ""})
        messages.append({"role": "user", "content": JSON_NUDGE})
    return Outcome(None, rounds, calls, forced)
