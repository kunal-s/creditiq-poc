"""Before-and-after check of how pages are typed and split into documents, over a folder of sample files.

    PYTHONPATH=. .venv/bin/python scripts/regression_snapshot.py snapshot --out <dir>/before.json <folder> [<folder> ...]
    # make the change, then
    PYTHONPATH=. .venv/bin/python scripts/regression_snapshot.py snapshot --out <dir>/after.json <folder> [<folder> ...]
    PYTHONPATH=. .venv/bin/python scripts/regression_snapshot.py compare <dir>/before.json <dir>/after.json

Light on purpose: only the text a file carries is read (no OCR engine is loaded, no model is called, nothing is
extracted), in one process. A scanned page has no text and is left out; a file with none is listed as skipped.
It answers one question: which files' page types or document boundaries a change to page typing moved.

Snapshots name files and their page types: write them under the git-ignored workflow/ folder. What is printed
names a file only by the start of its hash, never by its name or path: a file's name often carries a PAN, a GSTIN
or a person's name, and printed lines end up in logs. Look a hash up in the snapshot to find the file.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
EXTS = {".pdf", ".xlsx", ".xls", ".csv"}


def corpus(folders: list[str]) -> list[tuple[str, str]]:
    """(sha256, first path) of each distinct file under the folders."""
    seen: dict[str, str] = {}
    for folder in folders:
        for dp, _, fs in sorted(os.walk(folder)):
            for f in sorted(fs):
                if Path(f).suffix.lower() in EXTS:
                    p = os.path.join(dp, f)
                    seen.setdefault(hashlib.sha256(Path(p).read_bytes()).hexdigest(), p)
    return sorted(seen.items(), key=lambda kv: kv[1])


def snapshot(a) -> None:
    from ingestion.config.loader import load_dir
    from ingestion.stages import furniture, pages as pages_stage
    from ingestion.stages.quality import run_gate
    from ingestion.stages.read import read_document

    cfg = load_dir(a.config_dir, version="dev")
    files = corpus(a.folders)
    print(f"{len(files)} distinct files", file=sys.stderr)
    out, t0 = {}, time.perf_counter()
    for k, (sha, path) in enumerate(files, 1):
        t = time.perf_counter()
        data = Path(path).read_bytes()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                gate = run_gate(data, Path(path).name, None, cfg.quality, cfg.routing)
                if gate.status == "rejected":
                    s = {"status": "rejected", "reason": gate.reason}
                else:
                    pages = [p for p in read_document(data, gate.kind, cfg.quality, cfg.routing, None) if p.text().strip()]
                    if not pages:
                        s = {"status": "skipped", "reason": "no text layer"}
                    else:
                        furniture.mark(pages, cfg.keywords.settings.zones.furniture)
                        typing = pages_stage.type_pages(cfg, pages, None)
                        runs, unplaced = pages_stage.documents(typing, pages)
                        s = {"status": "typed",
                             "pages": {str(p.no): ",".join(typing.types_of(p.no)) or "-" for p in pages},
                             "documents": [f"{t}[{r[0].no}-{r[-1].no}]" for t, r in runs],
                             "unplaced": unplaced}
        except Exception as e:  # noqa: BLE001 - a crash is a result to compare
            s = {"status": "crashed", "reason": f"{type(e).__name__}: {e}"[:300]}
        s["path"] = path
        out[sha] = s
        print(f"{k:4d}/{len(files)} {time.perf_counter() - t:5.1f}s {s['status']:8s} {sha[:12]}", file=sys.stderr, flush=True)
        if a.limit and k >= a.limit:
            break
    Path(a.out).write_text(json.dumps({"folders": a.folders, "files": out}, indent=1, ensure_ascii=False))
    st = {}
    for s in out.values():
        st[s["status"]] = st.get(s["status"], 0) + 1
    print(f"wrote {a.out}: {st}, {time.perf_counter() - t0:.0f}s", file=sys.stderr)


def compare(a) -> None:
    before = json.loads(Path(a.before).read_text())["files"]
    after = json.loads(Path(a.after).read_text())["files"]
    moved, typed = [], 0
    for sha in sorted(set(before) & set(after), key=lambda h: before[h]["path"]):
        b, c = before[sha], after[sha]
        if b["status"] == "typed":
            typed += 1
        lines = []
        if b["status"] != c["status"]:
            lines.append(f"  status: {b['status']} -> {c['status']} {c.get('reason', '')}")
        if b.get("documents") != c.get("documents"):
            lines.append(f"  documents: {' '.join(b.get('documents') or []) or '-'}\n          -> {' '.join(c.get('documents') or []) or '-'}")
        pb, pc = b.get("pages") or {}, c.get("pages") or {}
        diff = [f"p{n}:{pb.get(n)}->{pc.get(n)}" for n in sorted(set(pb) | set(pc), key=int) if pb.get(n) != pc.get(n)]
        if diff:
            lines.append(f"  pages: {' '.join(diff[:10])}{' ...' if len(diff) > 10 else ''}")
        if lines:
            moved.append(f"\n## {sha[:12]}\n" + "\n".join(lines))
    print(f"{typed} typed files compared, {len(moved)} changed; {len(set(before) ^ set(after))} in only one snapshot")
    print("\n".join(moved))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snapshot")
    s.add_argument("folders", nargs="+")
    s.add_argument("--out", required=True)
    s.add_argument("--config-dir", default=str(ROOT.parents[1] / "config" / "ingestion"))
    s.add_argument("--limit", type=int, default=0, help="stop after this many files (a timing trial)")
    c = sub.add_parser("compare")
    c.add_argument("before")
    c.add_argument("after")
    a = ap.parse_args()
    snapshot(a) if a.cmd == "snapshot" else compare(a)


if __name__ == "__main__":
    main()
