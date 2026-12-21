import type { XvArea, XvItem } from "@/api/types";
import { t } from "@/config/terminology";
import {
  areaHeadingId,
  areaSectionId,
  blockRank,
  comparisonTables,
  inComparison,
  useAreaPurpose,
  withOutcome,
} from "@/domain/crossVerification";
import { cn } from "@/lib/utils";
import { AgreedMembers } from "./AgreedMembers";
import { AgreementTable, CheckTable, FigureBlocks } from "./ComparisonTable";
import { DiscrepancyCard } from "./DiscrepancyCard";
import { IncompleteList } from "./IncompleteList";
import { PassedList } from "./PassedList";
import { AREA_STATUS } from "./styles";

/** One area of the board: its checks side by side in comparison tables (each row opening its
 * evidence, and a discrepancy's decision, under it), then what the tables cannot hold: a
 * discrepancy with no figures to set side by side (a set of people), a set that agrees (with its
 * members), and a check that could not run or passed without any figure. */
export function AreaSection({
  caseId,
  area,
  items,
  expanded,
  onToggle,
}: {
  caseId: string;
  area: XvArea;
  /** The area's items, in the engine's order. */
  items: XvItem[];
  /** The findings whose detail is open: every discrepancy at first. */
  expanded: ReadonlySet<string>;
  onToggle: (findingId: string) => void;
}) {
  const status = AREA_STATUS[area.status];
  const Icon = status.icon;
  const purposeOf = useAreaPurpose(caseId);
  // What the tables hold is not listed again below them.
  const outside = items.filter((i) => !inComparison(i));
  // A set that agrees shows its members in the area; it is not folded into the passed list.
  const agreedSets = withOutcome(outside, "pass").filter(
    (i) => (i.finding.detail?.rows.length ?? 0) > 0,
  );
  const rest = outside.filter((i) => !agreedSets.includes(i));
  const props = { caseId, expanded, onToggle };
  const { tables, agreement } = comparisonTables(items);
  // The tables and the cards of discrepancies with nothing to tabulate, each placed by its most
  // serious discrepancy, so the area reads in the engine's ranking.
  const blocks = [
    ...(agreement.length > 0
      ? [
          {
            key: "agreement",
            rank: blockRank(agreement.map((r) => r.item)),
            node: <AgreementTable rows={agreement} {...props} />,
          },
        ]
      : []),
    ...tables.map((table) => ({
      key: table.key,
      rank: blockRank(table.rows.map((r) => r.item)),
      node: table.amounts ? (
        <FigureBlocks table={table} {...props} />
      ) : (
        <CheckTable table={table} {...props} />
      ),
    })),
    ...withOutcome(rest, "fail").map((item) => ({
      key: item.finding.id,
      rank: blockRank([item]),
      node: (
        <DiscrepancyCard
          caseId={caseId}
          item={item}
          expanded={expanded.has(item.finding.id)}
          onToggle={() => onToggle(item.finding.id)}
        />
      ),
    })),
    ...agreedSets.map((item) => ({
      key: item.finding.id,
      rank: blockRank([item]),
      node: <AgreedMembers caseId={caseId} item={item} />,
    })),
  ].sort((a, b) => a.rank - b.rank);
  return (
    <section
      id={areaSectionId(area.area)}
      aria-labelledby={areaHeadingId(area.area)}
      className="min-w-0 scroll-mt-4 space-y-3"
      data-testid={areaSectionId(area.area)}
      data-status={area.status}
    >
      <header className="flex flex-wrap items-end justify-between gap-x-4 gap-y-1 border-b border-border pb-2">
        <div className="min-w-0">
          {/* Focused when the area's card on the overview is clicked. */}
          <h2
            id={areaHeadingId(area.area)}
            tabIndex={-1}
            className="flex items-center gap-2 rounded-sm text-[16px] font-semibold tracking-tight text-foreground focus:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <Icon className={cn("h-4 w-4 shrink-0", status.text)} aria-hidden />
            <span className="min-w-0 break-words">
              {t(`crossVerification.area.${area.area}.title`)}
            </span>
          </h2>
          <p className="mt-0.5 break-words text-[12px] text-muted-foreground">
            {purposeOf(area.area)}
          </p>
        </div>
      </header>

      {/* The tables and the discrepancy cards, in the order of their most serious discrepancy. */}
      {blocks.length > 0 && (
        <div className="min-w-0 space-y-4" data-testid="xv-discrepancies">
          {blocks.map((block) => (
            <div key={block.key} className="min-w-0">
              {block.node}
            </div>
          ))}
        </div>
      )}

      <IncompleteList
        caseId={caseId}
        items={[...withOutcome(rest, "error"), ...withOutcome(rest, "incomplete")]}
        count={withOutcome(rest, "error").length + withOutcome(rest, "incomplete").length}
      />
      <PassedList
        caseId={caseId}
        passed={withOutcome(rest, "pass")}
        notApplicable={withOutcome(rest, "not_applicable")}
        counts={{
          passed: withOutcome(rest, "pass").length,
          notApplicable: withOutcome(rest, "not_applicable").length,
        }}
      />
    </section>
  );
}
