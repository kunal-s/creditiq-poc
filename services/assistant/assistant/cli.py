"""The service's command line: serve | config-validate <dir> | import-recordings <file> | export-recordings <file> |
trace <message_id> [--json] [--messages] | trace --last N [--case <id>]. `serve` runs one uvicorn worker: the chat
lock and the question counts are kept in the store. `trace` reads the store of ASSISTANT_DATA_DIR (or the data root's
assistant folder) and prints how a question was answered, step by step."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import formula
from .config import ConfigError, default_folder, load, settings


def validate(folder: Path) -> list[str]:
    from .tools import check_handlers
    cfg = load(folder)
    problems = check_handlers(cfg)
    for entry in cfg.ratios.ratios:
        for text in [entry.expression] + [m.expression for m in entry.methods]:
            try:
                formula.names(text)
            except formula.FormulaError as e:
                problems.append(f"ratios.yaml {entry.key}: {e}")
    return problems


def _n(v: object) -> str:
    return f"{v:,}" if isinstance(v, int) else "-"


def _short(v: object, width: int = 110) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    s = " ".join(s.split())
    return s if len(s) <= width else s[: width - 1] + "…"


def trace_lines(found: dict, messages: bool = False) -> list[str]:
    """A trace as readable lines: the question, its totals and limits, then each step."""
    t = found.get("trace") or {}
    tot = t.get("totals") or {}
    tok = tot.get("tokens") or {}
    lim = t.get("limits") or {}
    out = [f"{found['message_id']} · {found['case_id']} · {found['asked_at']} · {found['ms']} ms",
           f"  Q: {_short(found['question'], 200)}",
           f"  A: {_short(found.get('answer') or found.get('error') or '', 200)}  [{found.get('confidence') or '-'}]"]
    if not t:
        return out + ["  (no trace: this question was answered before traces were kept)"]
    out += [f"  totals: {tot.get('model_calls', 0)} model call(s), {tot.get('tool_calls', 0)} tool call(s), "
            f"{tot.get('rounds', 0)} round(s); tokens {_n(tok.get('total'))} (input {_n(tok.get('input'))}, "
            f"cached {_n(tok.get('cached'))}, output {_n(tok.get('output'))}); stopped by: {t.get('stopped_by') or '-'}",
            f"  limits: tool calls {lim.get('max_tool_calls', '-')}, rounds {lim.get('max_rounds', '-')}, "
            f"tokens {_n(lim.get('max_tokens_per_question'))}; configuration {t.get('config_version', '-')}"]
    results = {r["r_id"]: r for r in found.get("tool_results") or []}
    for s in t.get("steps") or []:
        if s["kind"] == "model":
            ret = s.get("returned") or {}
            what = ("tools: " + ", ".join(f"{c['name']}({_short(c.get('arguments'), 60)})" for c in ret.get("tool_calls") or [])
                    if ret.get("kind") == "tools" else f"{ret.get('kind', 'answer')}: {_short(ret.get('text') or '', 80)}")
            out.append(f"  {s['step']:>2} model  round {s['round']} · tools {s['tools']} · {s.get('source') or '-'} · "
                       f"in {_n(s.get('input_tokens'))} (cached {_n(s.get('cached_tokens'))}) out {_n(s.get('output_tokens'))}"
                       f" · {s.get('ms', 0)} ms → {what}")
            if messages:
                for m in s.get("sent") or []:
                    body = m.get("content") if m.get("content") is not None else m.get("tool_calls")
                    out.append(f"         sent {m.get('role')}: {_short(body, 160)}")
        elif s["kind"] == "tools":
            for c in s.get("calls") or []:
                extra = (f"repeat of {c['repeat_of']}" if c.get("repeat_of") else
                         f"{c.get('status')} · {c.get('ms', 0)} ms · {_n(c.get('result_chars'))} chars")
                if c.get("reason"):
                    extra += f" · {c['reason']}"
                out.append(f"  {s['step']:>2} tool   round {s['round']} · {c['r_id']} {c['tool']} {_short(c.get('input'), 70)} → {extra}")
                if messages and c["r_id"] in results:
                    out.append(f"         result: {_short(results[c['r_id']]['result'], 160)}")
        elif s["kind"] == "stop":
            spent = f" (spent {_n(s.get('tokens_spent'))}, next call about {_n(s.get('next_call_estimate'))})" \
                if s.get("tokens_spent") is not None else ""
            out.append(f"  {s['step']:>2} stop   {s['why']}{spent}: tools off, answer from the results above")
    chk = t.get("check") or {}
    if chk:
        out.append(f"  check: {chk.get('confidence')}" + (f" · notes: {'; '.join(chk.get('notes') or [])}" if chk.get("notes") else ""))
    return out


def show_trace(store: object, args: argparse.Namespace) -> int:
    if args.last:
        for r in store.recent_messages(args.last, args.case):  # type: ignore[attr-defined]
            tot = r.get("totals") or {}
            tokens = (tot.get("tokens") or {}).get("total")
            print(f"{r['message_id']}  {r['asked_at'][:19]}  {r['case_id']}  {r.get('confidence') or r.get('error') or '-':<8}"
                  f"  tools {tot.get('tool_calls', '-')}  tokens {_n(tokens):>7}  {r.get('stopped_by') or '':<11}  "
                  f"{_short(r['question'], 70)}")
        return 0
    if not args.message_id:
        print("error: give a message id, or --last N", file=sys.stderr)
        return 1
    found = store.trace(args.message_id)  # type: ignore[attr-defined]
    if found is None:
        print(f"error: no question {args.message_id} in this store", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({k: v for k, v in found.items() if k != "user_id"}, indent=1, ensure_ascii=False))
    else:
        print("\n".join(trace_lines(found, args.messages)))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="assistant")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="run the service (one worker)")
    v = sub.add_parser("config-validate", help="check a configuration folder")
    v.add_argument("folder", nargs="?", default=None)
    i = sub.add_parser("import-recordings", help="add recorded model answers from a JSON file")
    i.add_argument("file")
    e = sub.add_parser("export-recordings", help="write the recorded model answers to a JSON file")
    e.add_argument("file")
    t = sub.add_parser("trace", help="show how a question was answered, step by step (or list the latest with --last)")
    t.add_argument("message_id", nargs="?", help="the m_... id of the question (the `turn` log line names it)")
    t.add_argument("--last", type=int, default=0, metavar="N", help="list the latest N questions with their totals")
    t.add_argument("--case", default=None, help="with --last: only this case's questions")
    t.add_argument("--json", action="store_true", help="the whole trace as JSON")
    t.add_argument("--messages", action="store_true", help="also print what each model call was sent")
    args = parser.parse_args(argv)
    try:
        if args.command == "config-validate":
            problems = validate(Path(args.folder) if args.folder else default_folder())
            for p in problems:
                print(f"error: {p}", file=sys.stderr)
            if not problems:
                print("configuration ok")
            return 1 if problems else 0
        cfg = load(default_folder())
        s = settings(cfg)
        from .store import Store
        if args.command == "import-recordings":
            rows = json.loads(Path(args.file).read_text(encoding="utf-8"))
            print(f"imported {Store(s.data_dir).import_recordings(rows)} recording(s)")
            return 0
        if args.command == "export-recordings":
            rows = Store(s.data_dir).all_recordings()
            Path(args.file).write_text(json.dumps(rows, indent=1, sort_keys=True), encoding="utf-8")
            print(f"exported {len(rows)} recording(s)")
            return 0
        if args.command == "trace":
            return show_trace(Store(s.data_dir), args)
        problems = validate(cfg.folder)
        if problems:
            for p in problems:
                print(f"error: {p}", file=sys.stderr)
            return 1
        import uvicorn
        from .api import create_app
        uvicorn.run(create_app(cfg, s), host="127.0.0.1", port=s.port, workers=1, log_level="warning")
        return 0
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
