"""The service's command line: serve | config-validate <dir> | import-recordings <file> | export-recordings <file>.
`serve` runs one uvicorn worker: the chat lock and the question counts are kept in the store."""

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
