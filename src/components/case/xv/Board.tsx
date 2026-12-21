import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import type { CrossVerificationView, FindingArea } from "@/api/types";
import { QueryView } from "@/components/common/States";
import { EmptyState } from "@/components/shell/EmptyState";
import { t } from "@/config/terminology";
import {
  areaHeadingId,
  areaItems,
  areaSectionId,
  areasOf,
  cardElementId,
  checkElementId,
  itemById,
  itemByLink,
  scrollBehavior,
  useCrossVerification,
} from "@/domain/crossVerification";
import { AreaOverview } from "./AreaOverview";
import { AreaSection } from "./AreaSection";
import { BlockingBanner } from "./BlockingBanner";
import { BoardHeader } from "./BoardHeader";

// The Cross-checks tab: the cross-verification board (F-19; docs/cross-verification-architecture.md).
// Every source lined up against every other, from GET /api/cases/{id}/cross-verification, by
// area (identity, turnover, bank accounts, existing obligations: the areas the enabled rules
// cover, in the engine's order). A card per area says where it stands and carries up to three key
// figures the engine picked (the two PANs, the turnover in crores, an account without a statement,
// a lender's amounts), each opening its finding; the cards also choose which area's section shows.
// A section reads its checks side by side: a check of amounts as a block per year or lender (its
// sources as cards side by side, a summed figure's months on request), a check of text as a table,
// one table of the values found for the checks run once (identifiers, the name), and a card for a
// discrepancy with nothing to tabulate (a set of people), placed by their most serious
// discrepancy. A row opens its detail under it: the sources side by side, the gap on each leg, the
// rows and pages behind every figure, how it was checked (closed), and a discrepancy's decision.
// Then what could not be checked and what passed, where no table holds them. The engine
// decides, measures, ranks and counts; the board shows its view as given and never recomputes it.
// No rule code, run id or owner is shown on the reading path; a discrepancy's reference, which it
// keeps across re-runs, is under How this was checked.
//
// Test ids (data-testid):
//   xv-board                 the board
//   xv-header                the tab's header: xv-summary-line (how many discrepancies need a
//                            decision); no way off to the review queue: the case's
//                            discrepancies are decided on this board
//   xv-banner                the blocking banner, naming the engine's first_blocking
//                            discrepancy; xv-review-now (data-target) scrolls to and opens it
//   xv-overview              the area cards: xv-area-card-<area> each (data-status
//                            open|decided|incomplete|clear, data-active), selecting its section
//                            from xv-area-open-section (a button whose surface covers the card),
//                            with xv-area-open (the open discrepancies) and xv-area-severity, or
//                            xv-area-standing when nothing is open; xv-area-blocking,
//                            xv-area-others (decided and could-not-be-checked, when any),
//                            xv-area-top, and the engine's key figures xv-area-highlights: an
//                            xv-area-highlight button each (data-rule, data-outcome, data-finding;
//                            opens its finding) with xv-highlight-label, xv-highlight-fact
//                            (data-differs; its xv-highlight-value) and xv-highlight-note
//   xv-area-<area>           an area's section (also its element id; data-status), headed by the
//                            area's title (focused when its card is clicked) and purpose; then
//                            xv-discrepancies (its tables and cards), xv-incomplete and xv-passed
//   xv-compare-table, xv-compare-block, xv-agreement-table, xv-compare-row, xv-compare-detail
//                            and the rest of the comparison tables and blocks: see
//                            ComparisonTable.tsx
//   xv-card-<finding id>     a discrepancy with nothing to tabulate (also its element id), with
//                            data-expanded, data-rank, data-rule, data-severity and
//                            data-adjudicated; inside it xv-card-toggle
//   xv-column-<key>          a source column (data-active, data-differs): xv-column-value
//                            (xv-diff marks each character differing from the reference),
//                            xv-open-evidence (its rows), xv-trace (its page), xv-awaiting-review
//   xv-compare               opens the sources' pages side by side in the viewer
//   xv-gap-row               the gap on one line: an xv-gap-leg per leg (data-breached) and
//                            xv-tolerance-line (the limit); xv-mismatch instead for a check
//                            without amounts
//   xv-evidence-panel        the rows behind the active column (data-column): an
//                            xv-evidence-row per row (data-kind="row|total|excluded"), each
//                            with its page button xv-evidence-page
//   xv-line-by-line          the finding's line-by-line detail (closed unless it is the evidence
//                            itself): xv-detail-table
//   xv-reference             over a discrepancy's sources: its reference (kept across re-runs,
//                            quoted by the draft memo) and its policy, beside xv-compare
//   xv-adjudication          the decision form: radio inputs xv-decision-accept,
//                            xv-decision-dismiss and xv-decision-escalate, xv-comment,
//                            xv-save-decision, xv-decision-error (the server's message),
//                            xv-waiting-manager, xv-read-only
//   xv-recorded-decision     an accepted or dismissed discrepancy (data-decision), with
//                            xv-no-comment when it was recorded without one
//   xv-escalation-note       who escalated it, when and why
//   xv-reopened-note         a decided discrepancy reopened because its figures changed: the
//                            earlier decision and what changed
//   xv-incomplete            an area's checks that could not run and have no row in a table: an
//                            xv-incomplete-row each (data-rule; element id xv-check-<finding id>),
//                            with xv-request, xv-add-query or xv-on-query-list,
//                            xv-awaiting-review, xv-add-documents, xv-query-error
//   xv-passed                an area's passed checks with no row in a table (a closed details
//                            element): xv-passed-row and xv-not-applicable-row (data-rule;
//                            element id xv-check-<finding id>)
//   xv-agreed-members        a set check that agrees, shown in the area with its members' table
//                            (data-rule; element id xv-check-<finding id>)
//
// One area's section shows at a time: the area of the board's top discrepancy at first, or of the
// finding a link names. Review, a key figure and a link switch to their finding's area before
// opening it.
//
// A link from the draft CAM or the PD note (?finding=, a finding id or its XV reference) opens
// the board at that finding once it has loaded: a discrepancy open and focused, as Review leaves
// it, or any other check's row, as a key figure leaves it.

export function CrossVerificationBoard({
  caseId,
  finding,
}: {
  caseId: string;
  /** The finding a link names, to open the board at. */
  finding?: string | undefined;
}) {
  const board = useCrossVerification(caseId);
  return (
    <div className="min-w-0 pb-10" data-testid="xv-board">
      <BoardHeader caseId={caseId} view={board.data} />
      <div className="min-w-0 space-y-6 px-4 py-5 sm:px-6">
        <QueryView query={board}>
          {(view) => <BoardBody caseId={caseId} view={view} linkedTo={finding} />}
        </QueryView>
      </div>
    </div>
  );
}

/** Scroll a discrepancy (its card, or its row in a comparison table) to the top and focus its
 * toggle. */
function focusCard(id: string) {
  const card = document.getElementById(cardElementId(id));
  card?.scrollIntoView({ behavior: scrollBehavior(), block: "start" });
  card
    ?.querySelector<HTMLElement>(
      '[data-testid="xv-card-toggle"], [data-testid="xv-compare-toggle"], [data-testid="xv-block-heading"]',
    )
    ?.focus({ preventScroll: true });
}

/** Scroll to the row of a check that could not run, passed or did not apply, opening the passed
 * checks if it is among them, and focus it. */
function focusRow(id: string) {
  const row = document.getElementById(checkElementId(id));
  if (!row) return;
  const list = row.closest("details");
  if (list && !list.open) list.open = true;
  row.scrollIntoView({ behavior: scrollBehavior(), block: "center" });
  // Marked as the row opened until the reader moves on.
  row.setAttribute("data-target", "true");
  row.addEventListener("blur", () => row.removeAttribute("data-target"), { once: true });
  row.focus({ preventScroll: true });
}

function BoardBody({
  caseId,
  view,
  linkedTo,
}: {
  caseId: string;
  view: CrossVerificationView;
  linkedTo?: string | undefined;
}) {
  const linked = itemByLink(view, linkedTo);
  const linkedId = linked?.finding.id ?? null;
  const linkedFails = linked?.finding.outcome === "fail";
  const areas = areasOf(view);
  const areaOf = (id: string | null | undefined): FindingArea | undefined =>
    itemById(view, id)?.finding.area ?? undefined;
  // One area's section at a time: the linked finding's, else the top discrepancy's, else the first.
  const [chosen, setChosen] = useState<FindingArea | undefined>(
    () => areaOf(linkedId) ?? areaOf(view.top_finding_id) ?? areas[0]?.area,
  );
  const active = areas.some((a) => a.area === chosen) ? chosen : areas[0]?.area;
  // Every discrepancy's card is open, its evidence and decision in view; a link to a check that
  // is not a discrepancy opens the board at that check's row instead, with the cards closed.
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(
    () =>
      new Set(
        linked && !linkedFails
          ? []
          : view.items.filter((i) => i.finding.outcome === "fail").map((i) => i.finding.id),
      ),
  );
  const toggle = (id: string) =>
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const adjudicateNow = (id: string) => {
    flushSync(() => {
      setChosen(areaOf(id) ?? active);
      setExpanded((current) => new Set(current).add(id));
    });
    focusCard(id);
  };
  // A card selects its area's tab; the page moves only as far as it takes to show the section.
  const openArea = (area: FindingArea) => {
    flushSync(() => setChosen(area));
    // The heading, not the whole section: a section taller than the window would otherwise be
    // brought in by its foot.
    const heading = document.getElementById(areaHeadingId(area));
    heading?.scrollIntoView({ behavior: scrollBehavior(), block: "nearest" });
    heading?.focus({ preventScroll: true });
  };
  // A key figure opens its finding: a discrepancy's card, as Adjudicate now does; any other
  // finding's row.
  const openFinding = (id: string) => {
    const item = itemById(view, id);
    if (!item) return;
    if (item.finding.outcome === "fail") adjudicateNow(id);
    else {
      flushSync(() => setChosen(item.finding.area ?? active));
      focusRow(id);
    }
  };

  // The linked finding is shown once, when its card is open (the card the board opened with, or
  // one opened for a link followed while the board is open), and a frame later: once the router
  // has scrolled the page it rendered to the top.
  const shown = useRef<string | null>(null);
  useEffect(() => {
    if (!linkedId || shown.current === linkedId) return;
    if (linkedFails && !expanded.has(linkedId)) {
      setExpanded((current) => new Set(current).add(linkedId));
      return;
    }
    const frame = requestAnimationFrame(() => {
      shown.current = linkedId;
      if (linkedFails) focusCard(linkedId);
      else focusRow(linkedId);
    });
    return () => cancelAnimationFrame(frame);
  }, [linkedId, linkedFails, expanded]);

  if (view.items.length === 0) {
    return (
      <EmptyState
        title={t("crossVerification.emptyTitle")}
        description={t("crossVerification.emptyDescription")}
      />
    );
  }
  return (
    <>
      <BlockingBanner view={view} onAdjudicate={adjudicateNow} />
      <AreaOverview view={view} active={active} onOpen={openArea} onOpenFinding={openFinding} />
      {/* One area's section at a time, the one its card selected; the others stay in the page,
          hidden, so their place, ids and open rows survive a change of area. */}
      {areas.map((area) => (
        <div key={area.area} hidden={area.area !== active}>
          <AreaSection
            caseId={caseId}
            area={area}
            items={areaItems(view, area.area)}
            expanded={expanded}
            onToggle={toggle}
          />
        </div>
      ))}
    </>
  );
}
