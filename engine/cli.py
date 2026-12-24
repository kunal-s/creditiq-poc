"""creditiq CLI: case inspection, the configuration store (validate,
publish, version, diff), RBL's reference record (template, import, show;
F-25.1), cross-verification fields (try one against a case, the catalogue
of what documents are read for, the report of a case store) and the excluded-terms check. Scorecard commands land with F-26 in
docs/functional-requirements.md.

Publishing re-runs every case's checks afterwards (FRD principle 3), unless
--no-rerun is given.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import store
from .checks import excluded_terms
from .configstore import reader, writer

DEFAULT_DATA_ROOT = str(store.data_root())


def _cmd_case_list(args: argparse.Namespace) -> int:
    from . import cases, db

    conn = db.connect(Path(args.data_root))
    try:
        rows = cases.list_cases(conn)
    finally:
        conn.close()
    if not rows:
        print("no cases in the store yet")
        return 0
    for case in rows:
        print(f"{case.id}\t{case.borrower}\t{case.stage}")
    return 0


def _draft_fields(root: Path, path: str | None):
    """The verification fields to try: a draft file, checked as a publish would check it, or the
    published ones. Returns (config, problems)."""
    import yaml

    from . import xv_catalogue, xv_config

    if path is None:
        return reader.load_verification_fields(root), []
    try:
        config = xv_config.parse(yaml.safe_load(Path(path).read_text()))
    except Exception as exc:  # a schema error: shown as it is
        return None, [str(exc)]
    # A draft is checked as `config validate` checks it: against the authored document types (config/ingestion).
    catalogue = xv_catalogue.build(writer.load_ingestion_sections()["document_types"])
    return config, xv_catalogue.problems(config, catalogue, reader.load_statements(root))


def _cmd_xv_try(args: argparse.Namespace) -> int:
    """One verification field against one case, every step shown; nothing is recorded."""
    from . import cases, db, facts, xv_runner

    root = Path(args.data_root)
    config, problems = _draft_fields(root, args.file)
    if problems:
        print("the fields do not validate:", file=sys.stderr)
        for line in problems:
            print(f"  {line}", file=sys.stderr)
        if config is None:
            return 1
    field = config.by_id(args.field)
    if field is None:
        print(f"no verification field {args.field!r}", file=sys.stderr)
        return 1
    conn = db.connect(root)
    try:
        case = cases.get_case(conn, args.case_id)
        if case is None:
            print(f"no case {args.case_id!r}", file=sys.stderr)
            return 1
        result = xv_runner.trial(root, case, facts.compute(conn, root, case),
                                 facts.load_documents(conn, root, case.id), field, config)
    finally:
        conn.close()
    if args.json:
        print(json.dumps(result, indent=2, default=str))
        return 0
    print(f"{result['field']} {result['title']} · {result['case']} (as of {result['as_of']})")
    for step in result["steps"]:
        if step["line"]:
            print(f"\n== line {step['line']}")
        print("\ncollected:")
        for v in step["collected"] or [{"source": "(nothing)", "period": "", "value": "", "document": ""}]:
            flags = " [awaiting review]" if v.get("awaiting_review") else ""
            print(f"  {v['source']:<60} {str(v['period'] or ''):<16} {str(v['value']):>18}  {v['document']}{flags}")
        print("combined:")
        for v in step["combined"]:
            differ = "".join(f"\n      differs: {d['document']} {d['value']}" for d in v["documents_differ"])
            print(f"  {v['source']:<60} {str(v['period'] or ''):<16} {str(v['value']):>18}  "
                  f"({v['documents']} document{'s' if v['documents'] != 1 else ''}){differ}")
    print("\nfindings:")
    for f in result["findings"]:
        print(f"  [{f['outcome']}] {f['title']}: {f['explanation']}")
        for side in f["sides"]:
            print(f"      {side['source']}: {side['value']}{'  (differs)' if side['differs'] else ''}")
        for g in f["gaps"]:
            print(f"      gap {g['leg']}: {g['pct']}% ({g['amount']}) limit {g['limit']}"
                  f"{'  BREACHED' if g['breached'] else ''}")
    return 0


def _cmd_xv_catalogue(args: argparse.Namespace) -> int:
    """What each document type is read for, with the kind of each value: what a field can name."""
    from . import xv_catalogue

    catalogue = xv_catalogue.build(reader.published_ingestion_sections(Path(args.data_root))["document_types"])
    data = xv_catalogue.describe(catalogue)
    if args.type:
        data = {k: v for k, v in data.items() if k == args.type}
    print(json.dumps(data, indent=2))
    return 0


def _cmd_case_show(args: argparse.Namespace) -> int:
    from . import cases, db

    conn = db.connect(Path(args.data_root))
    try:
        case = cases.get_case(conn, args.case_id)
    finally:
        conn.close()
    if case is None:
        print(f"no case {args.case_id!r}", file=sys.stderr)
        return 1
    print(case.model_dump_json(indent=2))
    return 0


def _cmd_case_timings(args: argparse.Namespace) -> int:
    """F-02.4 / C9: stage timings of a case as CSV."""
    import csv

    from . import db

    conn = db.connect(Path(args.data_root))
    try:
        rows = conn.execute(
            "SELECT case_id, subject, stage, started_at, ms FROM stage_timings WHERE case_id = ? ORDER BY rowid",
            (args.case_id,),
        ).fetchall()
    finally:
        conn.close()
    writer_ = csv.writer(sys.stdout)
    writer_.writerow(["case_id", "subject", "stage", "started_at", "ms"])
    for row in rows:
        writer_.writerow(list(row))
    return 0


def _cmd_jobs_run(args: argparse.Namespace) -> int:
    """Run queued jobs until none is left (--once), or keep polling."""
    import time

    from . import jobs

    root = Path(args.data_root)
    while True:
        ran = jobs.run_pending(root)
        print(f"ran {ran} job(s)")
        if args.once:
            return 0
        time.sleep(args.poll)


def _cmd_jobs_list(args: argparse.Namespace) -> int:
    from . import db

    conn = db.connect(Path(args.data_root))
    try:
        for row in conn.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (args.limit,)):
            print(f"{row['id']}\t{row['case_id']}\t{row['kind']}\t{row['status']}\t{row['attempts']}\t{row['error'] or ''}")
    finally:
        conn.close()
    return 0


def _private(args: argparse.Namespace) -> Path | None:
    return Path(args.private_config) if getattr(args, "private_config", None) else None


def _cmd_config_validate(args: argparse.Namespace) -> int:
    sections = writer.load_authored_sections(_private(args))
    print(f"OK — {len(sections)} section(s) validate: {', '.join(sorted(sections))}")
    return 0


def _cmd_config_publish(args: argparse.Namespace) -> int:
    """Publish, then re-run every case's checks (FRD principle 3), so that its findings, review
    items, queries, CAM and PD note follow the new version at once (--no-rerun: on their next run)."""
    root = Path(args.data_root)
    at_risk = writer.app_edits_at_risk(data_root=root, private_dir=_private(args))
    if at_risk and not args.discard_app_edits:
        print("The version now published was edited on the Administration screen, and the configuration files\n"
              f"say otherwise for: {', '.join(at_risk)}. Publishing the files would undo those edits.\n"
              "Carry the edits into the files first (`creditiq config diff` shows them), or publish with\n"
              "--discard-app-edits to replace them.", file=sys.stderr)
        return 1
    record = writer.publish(data_root=root, author=args.author, note=args.note or "", private_dir=_private(args))
    print(json.dumps(record, indent=2))
    if args.no_rerun:
        print("cases not re-run (--no-rerun): each follows the new version on its next run")
        return 0
    return _rerun_cases(root)


def _rerun_cases(root: Path) -> int:
    """Re-run the checks of every case in the store (as an upload or a decision does). A case that
    fails is reported and the others still run."""
    from . import db, pipeline

    if not db.db_path(root).is_file():
        print("re-ran the checks of 0 case(s): no case store yet")
        return 0
    conn = db.connect(root)
    try:
        ran, errors = pipeline.refresh_all_cases(conn, root)
    finally:
        conn.close()
    for case_id, error in errors.items():
        print(f"{case_id}: could not be re-run: {error}", file=sys.stderr)
    failed = list(errors)
    print(f"re-ran the checks of {len(ran)} case(s)")
    if failed:
        print(f"{len(failed)} case(s) not re-run: {', '.join(failed)}", file=sys.stderr)
        return 1
    return 0


def _cmd_config_version(args: argparse.Namespace) -> int:
    try:
        record = reader.published_version(Path(args.data_root))
    except reader.NoPublishedConfig as e:
        print(str(e), file=sys.stderr)
        return 1
    print(json.dumps(record, indent=2))
    return 0


def _cmd_config_diff(args: argparse.Namespace) -> int:
    sections = writer.load_authored_sections(_private(args))
    dumps = {name: model.model_dump(mode="json") for name, model in sections.items()}
    # The document service's sections are published beside these (writer.publish):
    # leaving them out reported every one as removed, and hid a changed one.
    dumps.update({f"ingestion.{name}": data for name, data in writer.load_ingestion_sections().items()})
    authored_hashes = {name: writer.section_hash(dump) for name, dump in dumps.items()}
    try:
        published = reader.published_version(Path(args.data_root))
    except reader.NoPublishedConfig:
        print("no published version yet — every authored section is new:")
        for name in sorted(authored_hashes):
            print(f"  + {name}")
        return 3 if args.check else 0

    published_hashes = published["section_hashes"]
    changed = False
    for name in sorted(set(authored_hashes) | set(published_hashes)):
        a, p = authored_hashes.get(name), published_hashes.get(name)
        if a == p:
            continue
        changed = True
        if p is None:
            print(f"  + {name} (new)")
        elif a is None:
            print(f"  - {name} (removed)")
        else:
            print(f"  ~ {name} (changed)")
    if not changed:
        print("no changes since the published version")
    return 3 if args.check and changed else 0


def _cmd_reference_template(args: argparse.Namespace) -> int:
    from . import reference

    Path(args.out).write_bytes(reference.template(Path(args.data_root)))
    print(f"wrote {args.out}")
    return 0


def _cmd_reference_import(args: argparse.Namespace) -> int:
    from . import db, reference

    conn = db.connect(Path(args.data_root))
    try:
        record, problems = reference.import_record(conn, Path(args.data_root), args.case_id, Path(args.file), args.author)
    finally:
        conn.close()
    for line in reference.problem_lines(problems):
        print(line, file=sys.stderr)
    if record is None:
        print("refused: nothing was stored", file=sys.stderr)
        return 1
    approval = 1 if record.approval else 0
    print(f"imported {record.workbook_name} for {record.case_id}: {len(record.deviations)} deviation row(s), "
          f"{approval} approval row(s); awaiting confirmation by an RBL reviewer")
    return 0


def _cmd_reference_show(args: argparse.Namespace) -> int:
    from . import db, reference

    conn = db.connect(Path(args.data_root))
    try:
        record = reference.load(conn, args.case_id)
    finally:
        conn.close()
    if record is None:
        print(f"no reference record for {args.case_id}")
        return 1
    print(record.model_dump_json(indent=2))
    return 0


def _cmd_check_excluded_terms(args: argparse.Namespace) -> int:
    return excluded_terms.main(
        [
            "--names",
            args.names,
            *(["--root", args.root] if args.root else []),
            *(["--check", *args.check] if args.check else []),
        ]
    )


def _cmd_xv_report(args: argparse.Namespace) -> int:
    """The cross-verification report of a case store (engine/scoring.py), written as JSON; with --against,
    what moved since an earlier report."""
    from datetime import date

    from . import scoring

    root = Path(args.data_root).resolve()
    if args.refresh and root == Path(DEFAULT_DATA_ROOT).resolve():
        print("--refresh re-runs every case's checks: run it on a test copy (--data-root), not the team's data root",
              file=sys.stderr)
        return 2
    out = scoring.report(root, refresh=args.refresh, label=args.label, only=args.case or None)
    path = Path(args.out) if args.out else Path("workflow/reports") / f"xv-{args.label}-{date.today().isoformat()}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, sort_keys=True, default=str))
    print(f"{out['cases']} cases, outcomes {out['outcomes']}, errors {len(out['errors'])}: {path}")
    if args.against:
        lines = scoring.compare(json.loads(Path(args.against).read_text()), out)
        print("\n".join(lines) if lines else "nothing moved")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="creditiq")
    sub = parser.add_subparsers(dest="command", required=True)

    case = sub.add_parser("case", help="inspect the case store")
    case_sub = case.add_subparsers(dest="case_command", required=True)
    case_list = case_sub.add_parser("list", help="list cases in the store")
    case_list.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    case_list.set_defaults(func=_cmd_case_list)
    case_show = case_sub.add_parser("show", help="print one case as JSON")
    case_show.add_argument("case_id")
    case_show.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    case_show.set_defaults(func=_cmd_case_show)
    case_timings = case_sub.add_parser("timings", help="export a case's stage timings as CSV (F-02.4)")
    case_timings.add_argument("case_id")
    case_timings.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    case_timings.set_defaults(func=_cmd_case_timings)

    job = sub.add_parser("jobs", help="the processing job queue (F-02.3)")
    job_sub = job.add_subparsers(dest="jobs_command", required=True)
    job_run = job_sub.add_parser("run", help="run queued processing jobs")
    job_run.add_argument("--once", action="store_true", help="run until the queue is empty, then exit")
    job_run.add_argument("--poll", type=float, default=2.0)
    job_run.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    job_run.set_defaults(func=_cmd_jobs_run)
    job_list = job_sub.add_parser("list", help="list recent jobs")
    job_list.add_argument("--limit", type=int, default=20)
    job_list.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    job_list.set_defaults(func=_cmd_jobs_list)

    config = sub.add_parser("config", help="the config store (policy, checklist taxonomy)")
    config_sub = config.add_subparsers(dest="config_command", required=True)
    private_help = "a git-ignored directory whose <section>.yaml files replace config/'s (RBL's own norms and matrix)"
    config_validate = config_sub.add_parser("validate", help="validate every authored config/*.yaml section")
    config_validate.add_argument("--private-config", help=private_help)
    config_validate.set_defaults(func=_cmd_config_validate)
    config_publish = config_sub.add_parser(
        "publish", help="publish an immutable config version, then re-run every case's checks")
    config_publish.add_argument("--author", required=True)
    config_publish.add_argument("--note")
    config_publish.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    config_publish.add_argument("--private-config", help=private_help)
    config_publish.add_argument("--no-rerun", action="store_true",
                                help="publish only; each case follows the new version on its next run")
    config_publish.add_argument("--discard-app-edits", action="store_true",
                                help="publish the files even where they undo edits made on the Administration screen")
    config_publish.set_defaults(func=_cmd_config_publish)
    config_version = config_sub.add_parser("version", help="show the currently published version")
    config_version.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    config_version.set_defaults(func=_cmd_config_version)
    config_diff = config_sub.add_parser("diff", help="diff authored config against the published version")
    config_diff.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    config_diff.add_argument("--private-config", help=private_help)
    config_diff.add_argument("--check", action="store_true",
                             help="exit 3 when the authored configuration differs from the published one")
    config_diff.set_defaults(func=_cmd_config_diff)

    ref = sub.add_parser("reference", help="RBL's reference record for a case (F-25.1)")
    ref_sub = ref.add_subparsers(dest="reference_command", required=True)
    ref_template = ref_sub.add_parser("template", help="write the baseline workbook to fill from RBL's record")
    ref_template.add_argument("--out", required=True)
    ref_template.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    ref_template.set_defaults(func=_cmd_reference_template)
    ref_import = ref_sub.add_parser("import", help="validate and store a filled workbook (.xlsx) or its JSON form")
    ref_import.add_argument("case_id")
    ref_import.add_argument("file")
    ref_import.add_argument("--author", required=True, help="the user id of the person importing it")
    ref_import.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    ref_import.set_defaults(func=_cmd_reference_import)
    ref_show = ref_sub.add_parser("show", help="print a case's reference record as JSON")
    ref_show.add_argument("case_id")
    ref_show.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    ref_show.set_defaults(func=_cmd_reference_show)

    xv = sub.add_parser("xv", help="cross-verification fields")
    xv_sub = xv.add_subparsers(dest="xv_command", required=True)
    xv_try = xv_sub.add_parser("try", help="run one verification field against one case and show every step "
                                           "(nothing is recorded)")
    xv_try.add_argument("case_id")
    xv_try.add_argument("--field", required=True, help="the field's id, e.g. VF-05")
    xv_try.add_argument("--file", help="a draft verification_fields.yaml to try instead of the published one")
    xv_try.add_argument("--json", action="store_true", help="print the steps as JSON")
    xv_try.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    xv_try.set_defaults(func=_cmd_xv_try)
    xv_cat = xv_sub.add_parser("catalogue", help="the fields and tables each document type is read for, with kinds")
    xv_cat.add_argument("--type", help="one document type")
    xv_cat.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    xv_cat.set_defaults(func=_cmd_xv_catalogue)
    xv_rep = xv_sub.add_parser("report", help="what every check found on every case, the bank credits by category, "
                                              "the entities resolved and the model calls, as JSON")
    xv_rep.add_argument("--label", default="report", help="names the report, e.g. baseline")
    xv_rep.add_argument("--refresh", action="store_true",
                        help="refresh each case first as a publish does (no model calls); test copies only")
    xv_rep.add_argument("--case", action="append", help="only this case (repeatable)")
    xv_rep.add_argument("--out", help="where to write the JSON (default workflow/reports/xv-<label>-<date>.json)")
    xv_rep.add_argument("--against", help="an earlier report: print what moved")
    xv_rep.add_argument("--data-root", default=DEFAULT_DATA_ROOT)
    xv_rep.set_defaults(func=_cmd_xv_report)

    check = sub.add_parser("check", help="static checks")
    check_sub = check.add_subparsers(dest="check_command", required=True)
    excluded = check_sub.add_parser("excluded-terms", help="sweep for stakeholder names")
    excluded.add_argument("--names", required=True)
    excluded.add_argument("--root")
    excluded.add_argument("--check", nargs="+", metavar="NAME")
    excluded.set_defaults(func=_cmd_check_excluded_terms)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
