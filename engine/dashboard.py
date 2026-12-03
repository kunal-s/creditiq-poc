"""The opening Workbench (F-01.4), one page of cases at a time.

The page's filters (stage, the person's own cases, cases with open review items) are applied here, over every case the
person may see, so the screen asks for one page and its counts in one request instead of the whole book. A case row is
built in full (files needing a person and the like) only for the cases on the page and the few needing attention.
Readiness, which reads every document's fields, is counted for all cases in progress in a separate request, so the page
is shown before it is ready."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from . import cases, completeness
from .config import feature_enabled
from .contracts import Dashboard, DashboardReadiness, StageCount

COMPLETED = "Completed"
#: The cases with open review items named on the Workbench, most first.
ATTENTION = 3
#: The page size when the screen names none, and the most one page may hold.
DEFAULT_LIMIT = 10
MAX_LIMIT = 100


def _visible(conn: sqlite3.Connection, only_created_by: str | None) -> list[sqlite3.Row]:
    """Every case the person may see, newest first (the order of the case list)."""
    if only_created_by is None:
        return conn.execute("SELECT * FROM cases ORDER BY created_at DESC").fetchall()
    return conn.execute("SELECT * FROM cases WHERE created_by = ? ORDER BY created_at DESC", (only_created_by,)).fetchall()


def _open_review_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Open review items by case, counted as a case row counts them (cases._open_reviews)."""
    skip = "" if feature_enabled("integrity_checks") else " AND kind <> 'integrity'"
    rows = conn.execute("SELECT case_id, COUNT(*) FROM review_items WHERE status = 'open'" + skip + " GROUP BY case_id")
    return {case_id: n for case_id, n in rows}


def _matches(row: sqlite3.Row, open_items: int, *, stage: str, mine: str | None, review: bool) -> bool:
    """The Workbench's filters: no stage means every case not completed."""
    if stage and row["stage"] != stage:
        return False
    if not stage and row["stage"] == COMPLETED:
        return False
    if mine is not None and row["created_by"] != mine:
        return False
    return not review or open_items > 0


def page(conn: sqlite3.Connection, *, only_created_by: str | None, user_id: str, limit: int = DEFAULT_LIMIT,
         offset: int = 0, stage: str = "", mine: bool = False, review: bool = False) -> Dashboard:
    rows = _visible(conn, only_created_by)
    open_items = _open_review_counts(conn)
    matching = [r for r in rows if _matches(r, open_items.get(r["id"], 0), stage=stage,
                                           mine=user_id if mine else None, review=review)]
    limit = max(1, min(limit, MAX_LIMIT))
    offset = max(0, offset)
    shown = matching[offset:offset + limit]

    in_progress = [r for r in rows if r["stage"] != COMPLETED]
    by_stage: dict[str, int] = {}
    for r in rows:
        by_stage[r["stage"]] = by_stage.get(r["stage"], 0) + 1
    flagged = sorted((r for r in rows if open_items.get(r["id"], 0) > 0), key=lambda r: -open_items[r["id"]])
    return Dashboard(
        items=[cases.summary(conn, r) for r in shown],
        total=len(matching),
        offset=offset,
        limit=limit,
        cases=len(rows),
        in_progress=len(in_progress),
        borrowers=len({r["borrower"] for r in in_progress}),
        open_review_items=sum(open_items.get(r["id"], 0) for r in rows),
        stages=[StageCount(stage=s, count=n) for s, n in by_stage.items()],
        flagged=len(flagged),
        attention=[cases.summary(conn, r) for r in flagged[:ATTENTION]],
        names={r["id"]: r["borrower"] for r in rows},
    )


def readiness(conn: sqlite3.Connection, root: Path, *, only_created_by: str | None) -> DashboardReadiness:
    """Ready for credit and open blocking items over the cases in progress the person may see."""
    ready = blocking = 0
    ids = [r["id"] for r in _visible(conn, only_created_by) if r["stage"] != COMPLETED]
    for case_id in ids:
        case = cases.get_case(conn, case_id)
        if case is None:
            continue
        result, _ = completeness.evaluate(conn, root, case)
        ready += int(result.ready_for_credit)
        blocking += result.blocking_open
    return DashboardReadiness(in_progress=len(ids), ready=ready, blocking=blocking)
