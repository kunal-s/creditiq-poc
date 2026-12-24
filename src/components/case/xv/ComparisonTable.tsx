import { ChevronRight, Lock } from "lucide-react";
import type { FindingOutcome, FindingSide, XvItem } from "@/api/types";
import { Chip } from "@/components/common/Panel";
import { StackTable } from "@/components/common/StackTable";
import { evidenceRequest, useDocViewer } from "@/components/docviewer/DocViewer";
import { t } from "@/config/terminology";
import {
  cardElementId,
  cellText,
  checkElementId,
  isIdentifier,
  periodLabel,
  periodsInOrder,
  widestGap,
  type AgreementRow,
  type CompareTable,
  sideStanding,
  type SideStanding,
} from "@/domain/crossVerification";
import { cn } from "@/lib/utils";
import { CheckBody, ComparePages, DiscrepancyBody } from "./DiscrepancyCard";
import { IncompleteDetail } from "./IncompleteList";
import { DECISION_TONE, SEVERITY_TONE, checkRow } from "./styles";

// An area's checks read side by side (F-19.7). A check of amounts (turnover, profit, a lender's
// amounts) is a block per year or lender, always open: its sources as cards side by side, each
// with its provenance, value and what it covers, a summed value's months a click away ("Rows"),
// then the gap, how it was checked and a discrepancy's decision. A check of text values run per
// account is a table with a row for each; checks run once for the case (an identifier, the
// company's name) share one table of the values found and the documents stating each. Selecting a
// table row opens its detail under it, across the full width. Every value, outcome and gap is the
// engine's; the screen only lays them out.
//
// Test ids (data-testid):
//   xv-compare-table       one check (data-rule): its table, or its blocks
//   xv-compare-block       a block of a check of amounts (data-rule, data-finding, data-outcome,
//                          data-expanded="true", and for a discrepancy data-severity and
//                          data-adjudicated; element id xv-card-<finding id> for a discrepancy,
//                          xv-check-<finding id> otherwise), headed by xv-block-heading with its
//                          result xv-compare-result
//   xv-agreement-table     the checks run once for the case
//   xv-agreement-source    a document stating a value, opening its page
//   xv-compare-row         a row (data-rule, data-finding, data-outcome, data-expanded, and for a
//                          discrepancy data-severity and data-adjudicated; element id
//                          xv-card-<finding id> for a discrepancy, xv-check-<finding id> otherwise),
//                          with its toggle xv-compare-toggle and result xv-compare-result
//   xv-compare-cell        a source's figure (data-differs), xv-compare-page when it opens its page
//   xv-agreement-value     a value found (data-differs) and the documents stating it
//   xv-compare-detail      the row's detail, under it (data-finding)

export type RowProps = {
  caseId: string;
  expanded: ReadonlySet<string>;
  onToggle: (findingId: string) => void;
};

/** A discrepancy or a check that could not run opens its detail under its row. */
function opens(item: XvItem): boolean {
  return item.finding.outcome === "fail" || item.finding.outcome === "incomplete";
}

const headCell = "px-3 py-1.5 text-left text-[11.5px] font-semibold text-muted-foreground";
const bodyCell = "px-3 py-2 align-top";

/** A check of amounts as one card: its name and the sources it compares, the latest completed
 * year in full (its sources side by side), then its other periods (the year to date, earlier
 * years) as rows, each opening its sources under it. A discrepancy in another period opens with
 * the board and is named in the card's header. */
export function FigureBlocks({
  table,
  caseId,
  expanded,
  onToggle,
}: RowProps & { table: CompareTable }) {
  const { headline, others } = periodsInOrder(table.rows);
  const elsewhere = others.find((r) => r.item.finding.outcome === "fail");
  const latest = /^(FY\s+)?\d{4}-\d{2}$/.test(headline.label);
  return (
    <section
      className="min-w-0 overflow-hidden rounded border border-border bg-surface"
      aria-labelledby={`xv-check-${table.key}`}
      data-testid="xv-compare-table"
      data-rule={table.key}
    >
      <header className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-border px-4 py-2.5">
        <div className="min-w-0">
          <h3
            id={`xv-check-${table.key}`}
            className="text-[14px] font-semibold text-foreground"
            data-testid="xv-check-title"
          >
            {table.title}
          </h3>
          <p className="break-words text-[11.5px] text-muted-foreground">
            {table.columns.join(", ")}
          </p>
        </div>
        {elsewhere && (
          <Chip tone="critical">
            {t("crossVerification.table.discrepancyIn", { period: periodLabel(elsewhere.label) })}
          </Chip>
        )}
      </header>
      <FigureBlock
        item={headline.item}
        label={
          latest
            ? t("crossVerification.table.latestYear", { period: periodLabel(headline.label) })
            : periodLabel(headline.label)
        }
        caseId={caseId}
        bare
      />
      {others.length > 0 && (
        <div className="border-t border-border" data-testid="xv-other-periods">
          <p className="field-label px-4 pb-1 pt-2.5">
            {t("crossVerification.table.otherPeriods")}
          </p>
          <div className="overflow-x-auto">
            <StackTable className="stack-long-labels w-full border-collapse text-[12.5px]">
              <thead className="border-y border-border bg-surface-muted">
                <tr>
                  <th scope="col" className={headCell}>
                    {t("crossVerification.table.period")}
                  </th>
                  {table.columns.map((column) => (
                    <th key={column} scope="col" className={cn(headCell, "text-right")}>
                      {column}
                      <ReferenceMark shown={table.reference.includes(column)} />
                    </th>
                  ))}
                  <th scope="col" className={headCell}>
                    {t("crossVerification.table.result")}
                  </th>
                </tr>
              </thead>
              <tbody>
                {others.map((row) => (
                  <Row
                    key={row.item.finding.id}
                    item={row.item}
                    label={periodLabel(row.label)}
                    span={table.columns.length + 2}
                    caseId={caseId}
                    expanded={expanded}
                    onToggle={onToggle}
                    blocks
                  >
                    {row.cells.map((side, i) => (
                      <Cell
                        key={table.columns[i]}
                        caseId={caseId}
                        side={side}
                        outcome={row.item.finding.outcome}
                        amount
                      />
                    ))}
                  </Row>
                ))}
              </tbody>
            </StackTable>
          </div>
        </div>
      )}
    </section>
  );
}

/** One year or lender of a check of amounts: where it stands, then its sources side by side with
 * the gap, how it was checked and, for a discrepancy, what it is and the decision. */
function FigureBlock({
  item,
  label,
  caseId,
  bare = false,
}: {
  item: XvItem;
  label: string;
  caseId: string;
  /** Inside its check's card: no border of its own. */
  bare?: boolean;
}) {
  const f = item.finding;
  const fail = f.outcome === "fail";
  return (
    <article
      id={fail ? cardElementId(f.id) : checkElementId(f.id)}
      tabIndex={-1}
      className={cn(
        "min-w-0 overflow-hidden bg-surface",
        !bare && "rounded border border-border",
        checkRow,
      )}
      aria-labelledby={`xv-block-${f.id}`}
      data-testid="xv-compare-block"
      data-rule={f.rule_id}
      data-finding={f.id}
      data-outcome={f.outcome}
      data-expanded="true"
      data-severity={fail ? f.severity : undefined}
      data-adjudicated={fail ? (item.adjudicated ? "true" : "false") : undefined}
    >
      <header className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5 border-b border-border bg-surface-muted px-4 py-2">
        {/* Focused when Review or a link opens the block. */}
        <h4
          id={`xv-block-${f.id}`}
          tabIndex={-1}
          className="rounded-sm text-[13px] font-semibold text-foreground focus:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          data-testid="xv-block-heading"
        >
          {label}
        </h4>
        <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
          {/* A discrepancy's sit with its reference; any other block's here. */}
          {!fail && <ComparePages caseId={caseId} finding={f} />}
          <span data-testid="xv-compare-result">
            <Result item={item} />
          </span>
        </span>
      </header>
      {fail ? (
        <DiscrepancyBody caseId={caseId} item={item} lead />
      ) : (
        <>
          <CheckBody caseId={caseId} item={item} lead={f.outcome !== "pass"} />
          {f.outcome === "incomplete" && (
            <div className="px-4 py-3">
              <IncompleteDetail caseId={caseId} item={item} />
            </div>
          )}
        </>
      )}
    </article>
  );
}

/** A check of text values: its sources across, a row for each account. */
export function CheckTable({
  table,
  caseId,
  expanded,
  onToggle,
}: RowProps & { table: CompareTable }) {
  const span = table.columns.length + 2;
  const indent = table.rows.some((r) => opens(r.item));
  return (
    <section
      className="min-w-0 overflow-hidden rounded border border-border bg-surface"
      aria-label={table.title}
      data-testid="xv-compare-table"
      data-rule={table.key}
    >
      <h3 className="px-3 py-2 text-[13px] font-semibold text-foreground">
        {table.title}
        {table.amounts && (
          <span className="font-normal text-muted-foreground">
            {" "}
            {t("crossVerification.table.unit")}
          </span>
        )}
      </h3>
      <div className="overflow-x-auto">
        <StackTable className="w-full border-collapse text-[12.5px]">
          <thead className="border-y border-border bg-surface-muted">
            <tr>
              <th scope="col" className={headCell}>
                {t(
                  `crossVerification.area.${table.rows[0]?.item.finding.area ?? "turnover"}.rowLabel`,
                )}
              </th>
              {table.columns.map((column) => (
                <th
                  key={column}
                  scope="col"
                  className={cn(headCell, table.amounts && "text-right")}
                >
                  {column}
                  <ReferenceMark shown={table.reference.includes(column)} />
                </th>
              ))}
              <th scope="col" className={headCell}>
                {t("crossVerification.table.result")}
              </th>
            </tr>
          </thead>
          <tbody>
            {table.rows.map((row) => (
              <Row
                key={row.item.finding.id}
                item={row.item}
                label={row.label}
                span={span}
                caseId={caseId}
                expanded={expanded}
                onToggle={onToggle}
                indent={indent}
              >
                {row.cells.map((side, i) => (
                  <Cell
                    key={table.columns[i]}
                    caseId={caseId}
                    side={side}
                    outcome={row.item.finding.outcome}
                    amount={table.amounts}
                  />
                ))}
              </Row>
            ))}
          </tbody>
        </StackTable>
      </div>
    </section>
  );
}

/** The checks run once for the case: each value found and the documents stating it. */
export function AgreementTable({
  rows,
  caseId,
  expanded,
  onToggle,
}: RowProps & { rows: AgreementRow[] }) {
  const indent = rows.some((r) => opens(r.item));
  return (
    <section
      className="min-w-0 overflow-hidden rounded border border-border bg-surface"
      data-testid="xv-agreement-table"
    >
      <div className="overflow-x-auto">
        <StackTable className="w-full border-collapse text-[12.5px]">
          <thead className="border-b border-border bg-surface-muted">
            <tr>
              <th scope="col" className={headCell}>
                {t("crossVerification.table.check")}
              </th>
              <th scope="col" className={headCell}>
                {t("crossVerification.table.found")}
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <Row
                key={row.item.finding.id}
                item={row.item}
                label={row.label}
                span={2}
                caseId={caseId}
                expanded={expanded}
                onToggle={onToggle}
                resultBeside
                indent={indent}
              >
                <td className={bodyCell}>
                  <ul className="space-y-1.5">
                    {row.groups.map((group) => (
                      <li
                        key={group.value}
                        className="min-w-0"
                        data-testid="xv-agreement-value"
                        data-differs={group.differs ? "true" : "false"}
                      >
                        <span
                          className={cn(
                            "break-words font-medium",
                            isIdentifier({
                              value: group.value,
                              label: "",
                              unit: "text",
                              differs: false,
                            }) && "font-mono text-[12px]",
                            group.differs ? "text-critical-text" : "text-foreground",
                          )}
                        >
                          {group.value}
                        </span>
                        {group.differs && (
                          <span className="sr-only">{t("crossVerification.column.differs")}</span>
                        )}
                        <ReferenceMark shown={group.reference} />
                        <Documents caseId={caseId} sides={group.sides} />
                      </li>
                    ))}
                  </ul>
                </td>
              </Row>
            ))}
          </tbody>
        </StackTable>
      </div>
    </section>
  );
}

/** Marks a column or value shown beside the comparison for reference: never compared. */
function ReferenceMark({ shown }: { shown: boolean }) {
  if (!shown) return null;
  // The space keeps the words apart where the heading is read as text (a stacked row's label).
  return (
    <>
      {" "}
      <span className="ml-1 inline-block align-middle" data-testid="xv-reference">
        <Chip tone="muted">{t("crossVerification.column.reference")}</Chip>
      </span>
    </>
  );
}

/** The documents stating a value, each opening every page it was read from. */
function Documents({ caseId, sides }: { caseId: string; sides: FindingSide[] }) {
  const viewer = useDocViewer();
  return (
    <span className="mt-0.5 block break-words text-[11.5px] text-muted-foreground">
      {sides.map((side, i) => {
        const page = side.evidence?.[0];
        const trace = evidenceRequest(caseId, side.evidence ?? []);
        return (
          <span key={`${side.label}-${i}`}>
            {i > 0 && ", "}
            {page && trace ? (
              <button
                type="button"
                onClick={() => viewer.open(trace)}
                title={t("crossVerification.table.openPage", { page: page.page })}
                className="text-left underline decoration-border underline-offset-2 hover:text-primary hover:decoration-primary"
                data-testid="xv-agreement-source"
              >
                {side.label}
              </button>
            ) : (
              side.label
            )}
          </span>
        );
      })}
    </span>
  );
}

/** A row: its label, the cells given, and the result (beside the label where `resultBeside`).
 * A discrepancy or a check that could not run opens its detail under it; a check that agrees has
 * nothing more to show than its row. */
function Row({
  item,
  label,
  span,
  caseId,
  expanded,
  onToggle,
  resultBeside = false,
  blocks = false,
  indent = true,
  children,
}: RowProps & {
  item: XvItem;
  label: string;
  span: number;
  resultBeside?: boolean;
  /** A period of a check of amounts: any outcome opens its sources as blocks. */
  blocks?: boolean;
  /** Some row of the table opens: a row that does not keeps its label in line with theirs. */
  indent?: boolean;
  children: React.ReactNode;
}) {
  const f = item.finding;
  const expandable = blocks || opens(item);
  const open = expandable && expanded.has(f.id);
  const detailId = `xv-detail-${f.id}`;
  const result = <Result item={item} />;
  return (
    <>
      <tr
        id={f.outcome === "fail" ? cardElementId(f.id) : checkElementId(f.id)}
        tabIndex={-1}
        className={cn("border-t border-border/70", open && "bg-surface-muted/60", checkRow)}
        data-testid="xv-compare-row"
        data-rule={f.rule_id}
        data-finding={f.id}
        data-outcome={f.outcome}
        data-expanded={open ? "true" : "false"}
        data-severity={f.outcome === "fail" ? f.severity : undefined}
        data-adjudicated={f.outcome === "fail" ? (item.adjudicated ? "true" : "false") : undefined}
      >
        <th
          scope="row"
          className={cn(
            bodyCell,
            "text-left font-normal",
            resultBeside ? "w-[17rem]" : "w-[14rem]",
          )}
        >
          {expandable ? (
            <button
              type="button"
              onClick={() => onToggle(f.id)}
              aria-expanded={open}
              aria-controls={open ? detailId : undefined}
              className="flex min-w-0 items-start gap-1 rounded-sm text-left font-medium text-foreground hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              data-testid="xv-compare-toggle"
            >
              <ChevronRight
                className={cn(
                  "mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform",
                  open && "rotate-90",
                )}
                aria-hidden
              />
              <span className="min-w-0 break-words">{label}</span>
            </button>
          ) : (
            // Block-level: an inline box led by an empty spacer would sit on the text baseline, a
            // line below the row's other cells.
            <span className="flex min-w-0 items-start gap-1 font-medium text-foreground">
              {indent && <span className="w-3.5 shrink-0" aria-hidden />}
              <span className="min-w-0 break-words">{label}</span>
            </span>
          )}
          {resultBeside && (
            <span
              className={cn("mt-1.5 block", indent && "pl-[18px]")}
              data-testid="xv-compare-result"
            >
              {result}
            </span>
          )}
        </th>
        {children}
        {!resultBeside && (
          <td className={cn(bodyCell, "w-px whitespace-nowrap")} data-testid="xv-compare-result">
            {result}
          </td>
        )}
      </tr>
      {open && (
        <tr data-testid="xv-compare-detail" data-finding={f.id}>
          <td colSpan={span} className="border-t border-border/70 bg-background !p-0">
            <div
              id={detailId}
              className="m-2 overflow-hidden rounded border border-border bg-surface"
            >
              <Detail caseId={caseId} item={item} blocks={blocks} />
            </div>
          </td>
        </tr>
      )}
    </>
  );
}

/** A value that agrees or differs: a pale tint over its cell, a dot and the word beside it. */
const STANDING_CELL: Record<SideStanding, string> = {
  agrees: "bg-positive-soft/50",
  differs: "bg-critical-soft/60",
  none: "",
};

/** A source's figure for the row, opening every page it was read from (a sum opens each line it
 * adds, highlighted); empty where the source states nothing for it. */
function Cell({
  caseId,
  side,
  outcome,
  amount,
}: {
  caseId: string;
  side: FindingSide | undefined;
  outcome: FindingOutcome;
  amount: boolean;
}) {
  const viewer = useDocViewer();
  const text = side ? cellText(side.value) : "";
  const page = side?.evidence?.[0];
  const trace = side ? evidenceRequest(caseId, side.evidence ?? []) : null;
  // A source that states nothing is not coloured.
  const standing: SideStanding =
    side && text ? sideStanding(outcome, side.differs, side.role) : "none";
  return (
    <td
      // On a phone a row is a card of its values: a source that states nothing is left out.
      className={cn(
        bodyCell,
        amount && "tabular text-right",
        !text && "max-sm:hidden!",
        STANDING_CELL[standing],
      )}
      data-testid="xv-compare-cell"
      data-differs={side?.differs ? "true" : "false"}
      data-standing={standing}
    >
      {!side || !text ? (
        <span className="sr-only">{t("crossVerification.table.notOnFile")}</span>
      ) : (
        <span
          className={cn(
            "inline-flex items-baseline gap-1.5",
            side.differs ? "text-critical-text" : "text-foreground",
          )}
        >
          {standing !== "none" && (
            <span
              className={cn(
                "size-1.5 shrink-0 self-center rounded-full",
                standing === "agrees" ? "bg-positive" : "bg-destructive",
              )}
              aria-hidden
            />
          )}
          {page && trace ? (
            <button
              type="button"
              onClick={() => viewer.open(trace)}
              title={t("crossVerification.table.openPage", { page: page.page })}
              className="break-words text-left underline decoration-border underline-offset-4 hover:decoration-primary"
              data-testid="xv-compare-page"
            >
              {text}
            </button>
          ) : (
            <span className="break-words">{text}</span>
          )}
          {standing !== "none" && (
            <span className="sr-only">{t(`crossVerification.column.${standing}`)}</span>
          )}
        </span>
      )}
      {side?.awaiting_review && (
        <span className="mt-1 block">
          <Chip tone="flag">{t("crossVerification.column.awaitingReview")}</Chip>
        </span>
      )}
    </td>
  );
}

/** Where the row stands, in the engine's terms: agrees, how far apart (with its severity, whether
 * it blocks submission, and any decision or escalation), not compared or not applicable. */
function Result({ item }: { item: XvItem }) {
  const f = item.finding;
  if (f.outcome === "pass")
    return <Chip tone="positive">{t("crossVerification.table.agrees")}</Chip>;
  if (f.outcome === "incomplete")
    return <Chip tone="flag">{t("crossVerification.figures.incomplete")}</Chip>;
  if (f.outcome === "error") return <Chip tone="flag">{t("crossVerification.figures.error")}</Chip>;
  if (f.outcome === "not_applicable")
    return <Chip tone="muted">{t("crossVerification.figures.notApplicable")}</Chip>;
  const gap = widestGap(f);
  return (
    <span className="flex flex-wrap gap-1">
      <Chip tone={SEVERITY_TONE[f.severity]}>{t(`severity.${f.severity}`)}</Chip>
      <Chip tone="critical">
        {gap === null
          ? t("crossVerification.column.differs")
          : t("crossVerification.table.apart", { pct: gap })}
      </Chip>
      {f.blocking && !item.adjudicated && (
        <Chip tone="critical">
          <Lock className="h-3 w-3" aria-hidden /> {t("crossVerification.card.blocksSubmission")}
        </Chip>
      )}
      {item.decision && (
        <Chip tone={DECISION_TONE[item.decision.decision]}>
          {t(`crossVerification.decided.${item.decision.decision}`)}
        </Chip>
      )}
      {item.escalation && !item.adjudicated && (
        <Chip tone={DECISION_TONE.escalate}>{t("crossVerification.decided.escalate")}</Chip>
      )}
    </span>
  );
}

/** The row's detail: a discrepancy's evidence and decision; for a period of a check of amounts,
 * its sources as blocks (and what would complete it); otherwise what would complete a check that
 * could not run. */
function Detail({ caseId, item, blocks }: { caseId: string; item: XvItem; blocks: boolean }) {
  const outcome = item.finding.outcome;
  if (outcome === "fail") return <DiscrepancyBody caseId={caseId} item={item} lead />;
  const complete = outcome === "incomplete" && (
    <div className="px-4 py-3">
      <IncompleteDetail caseId={caseId} item={item} />
    </div>
  );
  if (!blocks) return complete || <CheckBody caseId={caseId} item={item} />;
  return (
    <>
      <CheckBody caseId={caseId} item={item} lead={outcome === "not_applicable"} />
      {complete}
    </>
  );
}
