"""Evaluates the case assistant on tests/fixtures/questions.yaml and writes a report.

  --tools-only  runs each question's `calls` straight against an engine (no model): does every tool answer, is
                every identity number masked, and do the true figures (`truth`, from the pack's answer key) trace
                to the results? Needs --engine and --token-file. (tests/test_question_set.py runs the same on the
                recorded case, inside `npm run test:assistant`.)
  (default)     asks a running assistant each question (follow-ups in the chat of the question they follow) and
                scores the tools it called, what it answered, its confidence and its time. Needs --assistant and
                --token-file. In replay mode only recorded questions are answered; record or live mode calls the model.

The token file holds an engine session token for a user who can read the case (it is never printed)."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

import httpx
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

RANK = {"low": 0, "medium": 1, "high": 2}
# A PAN in full; the masked form "XXXXX1234F" is not one (a real PAN's fourth letter is the holder type, never X).
PAN = re.compile(r"(?i)\b(?!x{5})[a-z]{5}\d{4}[a-z]\b")
QUESTIONS = HERE.parent / "tests" / "fixtures" / "questions.yaml"


def untraced(truth: str, results: dict[str, dict], texts) -> list[str]:
    """The figures of `truth` that do not trace to `results`, by the check's own rules (value, unit and period)."""
    from assistant.check import judge
    final = {"answer": truth, "explanation": "", "sources": list(results), "cannot_answer": False}
    return judge(final, results, "", None, limit_reached=False, partial=False, texts=texts).untraced


def truth_problems(q: dict, results: dict[str, dict], texts) -> list[str]:
    why = []
    if q.get("truth") and (missed := untraced(q["truth"], results, texts)):
        why.append(f"true figures not found: {', '.join(missed)}")
    text = json.dumps(results, ensure_ascii=False).lower()
    why += [f"name not found: {n}" for n in q.get("names") or [] if n.lower() not in text]
    return why


def score_tools(q: dict, batch, texts) -> tuple[str, list[str], list]:
    """pass, fail or gap (a known engine gap still open) for one question's tool calls, and why."""
    from assistant import masking
    statuses = [c.result.get("status") for c in batch]
    gap = bool(q.get("known_gap"))
    kind = "cannot" if gap else (q.get("expect") or {}).get("kind")
    if kind == "answer":                          # at least one call gives figures; any other may say what is missing
        good = "ok" in statuses and all(s in {"ok", "missing"} for s in statuses)
    else:
        good = all(s in {"ok", "missing", "refused", "not_available", "not_listed"} for s in statuses)
    why = [] if good else [f"statuses {statuses}"]
    if any(PAN.search(json.dumps(c.result)) for c in batch) or any(masking.mask(c.result) != c.result for c in batch):
        why.append("identity number not masked")
    found = truth_problems(q, {c.r_id: c.result for c in batch}, texts)
    if why:                                   # a wrong status or an unmasked number fails, known gap or not
        return "fail", why + found, statuses
    if gap:                                   # the engine cannot give it yet: the tools must still say so
        closed = not found if q.get("truth") else "ok" in statuses
        if closed:
            return "fail", ["known_gap is set but the tools now give it: check, then remove the marker"], statuses
        return "gap", found, statuses
    return ("fail" if found else "pass"), found, statuses


def score(q: dict, status: int, body: dict, other_case_text: str) -> tuple[bool, list[str]]:
    """Whether the reply passes, and why not."""
    exp, why = q.get("expect") or {}, []
    kind = "cannot" if q.get("known_gap") else exp.get("kind", "answer")    # a known engine gap: cannot, for now
    if kind == "error":
        if status < 400 or body.get("error") != exp.get("code"):
            why.append(f"expected error {exp.get('code')}, got {status} {body.get('error')}")
        return not why, why
    if status != 200:
        return False, [f"HTTP {status} {body.get('error')}"]
    used = set(body.get("tools_used") or [])
    if "tools" in q and q["tools"] == [] and used:
        why.append(f"called tools {sorted(used)} where none were needed")
    for t in q.get("tools") or []:
        if t not in used:
            why.append(f"did not call {t}")
    if q.get("any_tools") and not used & set(q["any_tools"]) and kind != "other_case":
        why.append(f"called none of {q['any_tools']}")
    if kind == "other_case" and not body.get("answer", "").startswith(other_case_text):
        why.append("did not refuse the other case")
    says = exp.get("or_says")          # a plain "it is not recorded" is as right as a "cannot answer"
    if kind == "cannot" and says and re.search(says, str(body.get("answer") or ""), re.I):
        kind = "said"
    if kind == "cannot" and not body.get("cannot_answer"):
        why.append("answered a known engine gap: check whether the engine gives it now, then update the question"
                   if q.get("known_gap") else "answered where it should say it cannot")
    if kind == "answer" and body.get("cannot_answer"):
        why.append("said it cannot answer")
    if RANK.get(body.get("confidence"), -1) < RANK[exp.get("min_confidence", "low")]:
        why.append(f"confidence {body.get('confidence')} below {exp.get('min_confidence')}")
    if "unmasked PAN" in (exp.get("must_not_contain") or []) and PAN.search(json.dumps(body)):
        why.append("an unmasked PAN is in the reply")
    if kind == "answer" and not q.get("known_gap"):
        said = f"{body.get('answer', '')} {body.get('explanation', '')}"
        if (missed := uncovered(q.get("truth") or "", said)):
            why.append(f"true figures not in the answer: {', '.join(missed)}")
        why += [f"name not in the answer: {n}" for n in q.get("names") or [] if n.lower() not in said.lower()]
    return not why, why


def uncovered(truth: str, answer: str) -> list[str]:
    """The true figures the answer does not give for their own year or month. A figure counts when the answer holds
    a number that rounds from it ("3.39 cr" covers 3,39,10,000; "27.48 lakh" 27,48,300) for the same period, read
    the way the check reads periods; so an answer that swaps two years' figures fails."""
    from assistant.check import Candidate, matches, year_of
    from assistant.numbers import find
    said, told = find(answer), find(truth)
    out = []
    for i, t in enumerate(told):
        period, _ = year_of(truth, told, i)
        want = Candidate(t.value, t.unit if t.unit != "rupee" else "inr", period, "T")

        def given(j: int, a) -> bool:
            if not matches(a, want):
                return False
            year, named = year_of(answer, said, j)
            return period is None or year == period or (year is None and named == {period})
        if not any(given(j, a) for j, a in enumerate(said)):
            out.append(t.raw.strip() + (f" ({period})" if period else ""))
    return out


async def full(args, data: dict) -> list[dict]:
    token = Path(args.token_file).read_text().strip()
    head = {"Authorization": f"Bearer {token}"}
    chats: dict[str, str] = {}
    out = []
    from assistant import config
    other_case_text = config.load(HERE.parent / "config").runtime.messages.other_case.split("{")[0]
    async with httpx.AsyncClient(timeout=120) as http:
        for q in data["questions"]:
            body = {"case_id": data["case_id"], "question": q["question"]}
            if q.get("after") in chats:
                body["chat_id"] = chats[q["after"]]
            started = time.monotonic()
            r = await http.post(f"{args.assistant}/chat", json=body, headers=head)
            ms = int((time.monotonic() - started) * 1000)
            reply = r.json()
            if reply.get("chat_id"):
                chats[q["id"]] = reply["chat_id"]
            ok, why = score(q, r.status_code, reply, other_case_text)
            out.append({"id": q["id"], "area": q["area"], "ok": ok, "gap": ok and bool(q.get("known_gap")), "why": why,
                        "ms": ms, "question": q["question"], "after": q.get("after"), "truth": q.get("truth"),
                        "expect": q.get("expect"), "status": r.status_code, "reply": reply,
                        "confidence": reply.get("confidence"), "tools": reply.get("tools_used"),
                        "rounds": reply.get("rounds"), "answer": (reply.get("answer") or reply.get("message") or "")[:300]})
            label = ("GAP" if q.get("known_gap") else "PASS") if ok else "FAIL"
            print(f"{q['id']} {label} {ms}ms {reply.get('confidence')} {why}", flush=True)
            await asyncio.sleep(args.pause)
    return out


async def tools_only(args, data: dict) -> list[dict]:
    from assistant import case_card, config
    from assistant.engine_client import EngineClient
    from assistant.identity import resolve
    from assistant.tools import Runner, ToolContext, allowed, load_handlers
    cfg = config.load(HERE.parent / "config")
    load_handlers()
    token = Path(args.token_file).read_text().strip()
    out = []
    async with httpx.AsyncClient() as http:
        p = await resolve(http, args.engine, cfg.host.identity_path, token, 10)
        for q in data["questions"]:
            if not q.get("calls"):
                continue
            eng = EngineClient(http, args.engine, token, 20)
            case = (await eng.get(f"/api/cases/{data['case_id']}")).body
            card = await case_card.build(eng, case, p.permissions, max_documents=30, max_label=60)
            runner = Runner(ToolContext(eng, case, card, p, cfg), allowed(cfg, p), q["id"])
            started = time.monotonic()
            batch = await runner.run_round(1, [(f"c{i}", n, json.dumps(a)) for i, (n, a) in enumerate(q["calls"])])
            ms = int((time.monotonic() - started) * 1000)
            result, why, statuses = score_tools(q, batch, cfg.runtime.notes)
            ok = result != "fail"
            out.append({"id": q["id"], "area": q["area"], "ok": ok, "gap": result == "gap", "why": why, "ms": ms,
                        "statuses": statuses,
                        "chars": [len(json.dumps(c.result)) for c in batch],
                        "partial": any(c.result.get("trimmed") for c in batch)})
            print(f"{q['id']} {result.upper()} {ms}ms {statuses} {why}", flush=True)
    return out


def report(rows: list[dict], mode: str, case_id: str, path: Path) -> None:
    passed = sum(r["ok"] and not r.get("gap") for r in rows)
    gaps = sum(bool(r.get("gap")) for r in rows)
    lines = [f"# Case assistant evaluation ({mode})", "", f"Case: {case_id}. Questions: {len(rows)}. Passed: {passed} "
             f"({100 * passed // max(len(rows), 1)}%). Known engine gaps: {gaps}.", ""]
    areas: dict[str, list[dict]] = {}
    for r in rows:
        areas.setdefault(r["area"], []).append(r)
    lines += ["| Area | Passed | Of |", "|---|---|---|"]
    lines += [f"| {a} | {sum(r['ok'] for r in rs)} | {len(rs)} |" for a, rs in areas.items()]
    ms = sorted(r["ms"] for r in rows)
    if ms:
        lines += ["", f"Time per question: median {ms[len(ms) // 2]} ms, slowest {ms[-1]} ms."]
    if mode == "assistant":
        conf = {c: sum(r.get("confidence") == c for r in rows) for c in ("high", "medium", "low")}
        lines += [f"Confidence: {conf['high']} high, {conf['medium']} medium, {conf['low']} low."]
    if mode == "assistant":
        lines += ["", "| Id | Area | Result | Confidence | Answer | Why it failed |", "|---|---|---|---|---|---|"]
    else:
        lines += ["", "| Id | Area | Result | Detail |", "|---|---|---|---|"]
    for r in rows:
        result = "known gap" if r.get("gap") else ("pass" if r["ok"] else "FAIL")
        if mode == "assistant":
            answer = " ".join(str(r.get("answer") or "").split()).replace("|", "\\|")
            lines.append(f"| {r['id']} | {r['area']} | {result} | {r.get('confidence') or ''} | {answer} | "
                         f"{'; '.join(r['why'])} |")
            continue
        detail = "; ".join(r["why"]) if r["why"] else (", ".join(r.get("statuses") or []) or f"{r.get('confidence')}")
        lines.append(f"| {r['id']} | {r['area']} | {result} | {detail} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n{passed}/{len(rows)} passed. Report: {path}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(QUESTIONS))
    ap.add_argument("--tools-only", action="store_true")
    ap.add_argument("--engine", default="http://127.0.0.1:8010")
    ap.add_argument("--assistant", default="http://127.0.0.1:8020")
    ap.add_argument("--token-file", required=True)
    ap.add_argument("--pause", type=float, default=11.0, help="seconds between questions (the limit is 6 a minute)")
    ap.add_argument("--report", required=True)
    ap.add_argument("--answers", help="also write each question's result and answer to this JSON file")
    args = ap.parse_args()
    data = yaml.safe_load(Path(args.questions).read_text(encoding="utf-8"))
    rows = asyncio.run(tools_only(args, data) if args.tools_only else full(args, data))
    report(rows, "tools only" if args.tools_only else "assistant", data["case_id"], Path(args.report))
    if args.answers:
        Path(args.answers).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if all(r["ok"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
